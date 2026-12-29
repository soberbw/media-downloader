# -*- coding: utf-8 -*-
"""离线提速回归：用本地假服务器量并发路径，既验正确性也防退化成串行。

用法：python tests/test_speed.py
"""
import http.server
import os
import shutil
import socketserver
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core
import hls
import netdisk
import sph

TMP = os.path.join(ROOT, "Temp", "speedtest")
DELAY = 0.15
ok = True


def check(name, cond, extra=""):
    global ok
    ok = ok and cond
    print(("PASS " if cond else "FAIL ") + name + ("  " + extra if extra else ""))


class SlowServer(http.server.BaseHTTPRequestHandler):
    delay = DELAY

    def log_message(self, *a):
        pass

    def do_HEAD(self):
        time.sleep(self.delay)
        self.send_response(200)
        self.send_header("Content-Length", "9999")
        self.end_headers()

    def do_GET(self):
        time.sleep(self.delay)
        body = self.path.strip("/").replace("/", "_").encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve():
    shutil.rmtree(TMP, ignore_errors=True)
    os.makedirs(TMP)
    socketserver.TCPServer.allow_reuse_address = True
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), SlowServer)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d" % srv.server_address[1]


def test_images(base):
    urls = ["%s/img/%02d.jpg" % (base, i) for i in range(9)]
    t0 = time.monotonic()
    files = core.download_images(urls, os.path.join(TMP, "imgs"),
                                 lambda **kw: None, tag="图片")
    dt = time.monotonic() - t0
    names = [f["name"] for f in files]
    check("图集 9 张并发", len(files) == 9 and names == ["%02d.jpg" % i for i in range(1, 10)],
          "%.2fs（串行约 %.2fs）" % (dt, 9 * DELAY))
    check("图集没有退化为串行", dt < 9 * DELAY * 0.65, "%.2fs" % dt)


def test_hls(base):
    text = "#EXTM3U\n#EXT-X-TARGETDURATION:1\n" + "".join(
        "#EXTINF:1.0,\n%s/seg/%d.ts\n" % (base, i) for i in range(8)) + "#EXT-X-ENDLIST\n"
    out = os.path.join(TMP, "x.part.ts")
    t0 = time.monotonic()
    hls._py_pull(base, text, out, {"User-Agent": "t"}, "", lambda **kw: None, "下载中")
    dt = time.monotonic() - t0
    want = b"".join(("seg_%d.ts" % i).encode() for i in range(8))
    check("HLS 8 片并发且顺序一致", open(out, "rb").read() == want,
          "%.2fs（串行约 %.2fs）" % (dt, 8 * DELAY))
    check("HLS 没有退化为串行", dt < 8 * DELAY * 0.65, "%.2fs" % dt)


def test_quark():
    saved_api, saved_op = netdisk._qck_api, netdisk._new_opener
    folders = ["d%d" % i for i in range(4)]

    def fake_api(op, path, obj=None, params=None):
        if "token" in path:
            return {"stoken": "tok", "title": "并发分享"}
        fid = (params or {}).get("pdir_fid")
        if fid == "0":
            return {"list": [{"fid": f, "dir": True, "file_name": f} for f in folders]}
        time.sleep(DELAY)
        return {"list": [{"fid": fid + "_f", "dir": False, "file_name": fid + ".mp4",
                          "size": 123, "share_fid_token": "sft"}]}
    try:
        netdisk._qck_api = fake_api
        netdisk._new_opener = lambda *a, **k: (object(), object())
        t0 = time.monotonic()
        shot = netdisk.quark_resolve("https://pan.quark.cn/s/abc123")
        dt = time.monotonic() - t0
        check("夸克 4 个子目录并发", len(shot["files"]) == 4,
              "%.2fs（串行约 %.2fs）" % (dt, 4 * DELAY))
        check("夸克没有退化为串行", dt < 4 * DELAY * 0.65, "%.2fs" % dt)
    finally:
        netdisk._qck_api, netdisk._new_opener = saved_api, saved_op


def test_head():
    def sizer(u):
        time.sleep(DELAY)
        return 1000 if "264" in u else 500
    t0 = time.monotonic()
    pick = sph._pick_media({"h264": "u_264", "h265": "u_265"}, "best", sizer=sizer)
    dt = time.monotonic() - t0
    check("视频号双路 HEAD 并行", pick == "u_264" and dt < 2 * DELAY * 0.7,
          "%.2fs（串行约 %.2fs）" % (dt, 2 * DELAY))


def main():
    srv, base = serve()
    try:
        test_images(base)
        test_hls(base)
        test_quark()
        test_head()
    finally:
        srv.shutdown()
    print("\n== 结果：%s ==" % ("全部通过" if ok else "有失败项"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
