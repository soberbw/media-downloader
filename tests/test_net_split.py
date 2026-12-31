# -*- coding: utf-8 -*-
"""国内直连 / 国外走代理：省梯子流量。

跑法：python tests/test_net_split.py（或 runtime/python.exe）
验的是：国内平台无论系统 / 环境变量 / 老配置里有什么代理，一律直连；
       境外平台才走系统代理或本机常见端口上的梯子；各模块的请求不偷偷走默认代理。
"""
import http.server
import json
import os
import sys
import threading
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core  # noqa: E402
import creator  # noqa: E402
import search  # noqa: E402
import sources  # noqa: E402
import cms  # noqa: E402

PASS = 0


def check(cond, msg):
    global PASS
    if not cond:
        raise AssertionError(msg)
    PASS += 1
    print("  OK", msg)


class _Body(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = json.dumps({"ok": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class EnvProxyOff:
    """临时把环境变量代理指到一个死端口，证明直连请求没被它们带走。"""

    KEYS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
            "http_proxy", "https_proxy", "all_proxy", "no_proxy")

    def __enter__(self):
        self.saved = {k: os.environ.get(k) for k in self.KEYS}
        for k in self.KEYS:
            os.environ.pop(k, None)
        os.environ["HTTP_PROXY"] = "http://127.0.0.1:1"
        os.environ["HTTPS_PROXY"] = "http://127.0.0.1:1"
        os.environ["ALL_PROXY"] = "http://127.0.0.1:1"
        os.environ["NO_PROXY"] = ""
        os.environ["no_proxy"] = ""
        return self

    def __exit__(self, *a):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _proxy_of(op):
    for h in op.handlers:
        if isinstance(h, urllib.request.ProxyHandler):
            return h.proxies
    return {}


def main():
    print("=== 1. resolve_proxy：国内直连、国外走代理 ===")
    orig_sys, orig_local = core.system_proxy, core.local_proxy
    try:
        core.system_proxy = lambda: "http://127.0.0.1:7891"
        core.local_proxy = lambda: "http://127.0.0.1:7892"
        domestic = ("bilibili", "douyin", "xiaohongshu", "kuaishou", "weibo",
                    "ixigua", "acfun", "xinpianchang", "weixin", "netease",
                    "qqmusic", "kugou", "hongguo", "cms", "direct", "unknown",
                    "netdisk:quark", "bt")
        for p in domestic:
            check(core.resolve_proxy(p, "http://127.0.0.1:7890") == "",
                  "国内 %s 即使配了代理也直连" % p)
        overseas = ("youtube", "twitter", "tiktok", "instagram", "vimeo",
                    "twitch", "reddit", "suno", "book")
        for p in overseas:
            check(core.resolve_proxy(p, "http://127.0.0.1:7890")
                  == "http://127.0.0.1:7890",
                  "境外 %s 用设置里的代理" % p)
            check(core.resolve_proxy(p, "") == "http://127.0.0.1:7891",
                  "境外 %s 没配代理时用系统代理" % p)
        core.system_proxy = lambda: None
        check(core.resolve_proxy("youtube", "") == "http://127.0.0.1:7892",
              "境外：系统代理没开时用本机梯子端口")
        core.local_proxy = lambda: ""
        check(core.resolve_proxy("youtube", "") == "",
              "境外：都没有代理就直连（TUN 模式）")
    finally:
        core.system_proxy, core.local_proxy = orig_sys, orig_local

    print("=== 2. http_get 显式直连，不吃环境变量代理 ===")
    check(_proxy_of(core._DIRECT_OPENER) == {}, "http_get 的直连 opener 不带任何代理")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Body)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_port
    try:
        with EnvProxyOff():
            r = core.http_get(base + "/ping", timeout=5)
            check(json.loads(r.read().decode())["ok"] is True,
                  "环境变量代理指向死端口时 http_get 仍能直连成功")
            r = cms._fetch(base + "/cms", timeout=5)
            check(json.loads(r)["ok"] is True, "cms._fetch 直连成功")
            r = sources._fetch(base + "/src", timeout=5)
            check(json.loads(r)["ok"] is True, "sources._fetch 直连成功")
            r = sources._fetch_json(base + "/json", timeout=5)
            check(r["ok"] is True, "sources._fetch_json 直连成功")
    finally:
        srv.shutdown()

    print("=== 3. creator 的 opener / yt-dlp 按平台分流 ===")
    creator._opener_cache.clear()
    op_cn = creator._opener("bilibili", {"proxy": "http://127.0.0.1:7890"})
    check(_proxy_of(op_cn) == {}, "creator B站 opener 显式直连")
    op_yt = creator._opener("youtube", {"proxy": "http://127.0.0.1:7890"})
    check(_proxy_of(op_yt) == {"http": "http://127.0.0.1:7890",
                               "https": "http://127.0.0.1:7890"},
          "creator YouTube opener 走代理")
    creator._opener_cache.clear()

    captured = {}

    class FakeYDL:
        def __init__(self, opts):
            captured.clear()
            captured.update(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=False):
            return {"entries": []}

    fake_mod = type(sys)("yt_dlp")
    fake_mod.YoutubeDL = FakeYDL
    saved = sys.modules.get("yt_dlp")
    sys.modules["yt_dlp"] = fake_mod
    try:
        try:
            creator._ytdlp_flat("https://space.bilibili.com/123/video",
                                {"proxy": "http://127.0.0.1:7890"})
        except Exception:
            pass
        check(captured.get("proxy") == "", "_ytdlp_flat B站显式直连（proxy=''）")
        try:
            creator._ytdlp_flat("https://www.youtube.com/channel/UCtest",
                                {"proxy": "http://127.0.0.1:7890"})
        except Exception:
            pass
        check(captured.get("proxy") == "http://127.0.0.1:7890",
              "_ytdlp_flat YouTube 走代理")

        core.system_proxy = lambda: "http://127.0.0.1:7893"
        core.local_proxy = lambda: ""
        search.search_youtube("test", 2, None)
        check(captured.get("proxy") == "http://127.0.0.1:7893",
              "search_youtube 自动挑系统代理")
        core.system_proxy = lambda: None
        search.search_youtube("test", 2, "")
        check(captured.get("proxy") == "", "search_youtube 没代理时显式直连")
    finally:
        core.system_proxy, core.local_proxy = orig_sys, orig_local
        if saved is None:
            sys.modules.pop("yt_dlp", None)
        else:
            sys.modules["yt_dlp"] = saved

    print("=== 4. 搜索源按来源分流 ===")
    core.system_proxy = lambda: "http://127.0.0.1:7894"
    core.local_proxy = lambda: ""
    try:
        check(sources._source_proxy("bili", "http://127.0.0.1:7890") == "",
              "B站搜索源直连")
        check(sources._source_proxy("youtube", "") == "http://127.0.0.1:7894",
              "YouTube 搜索源走梯子")
        check(sources._source_proxy("mixkit", "") == "http://127.0.0.1:7894",
              "Mixkit 搜索源走梯子")
        check(sources._source_proxy("custom1", "http://127.0.0.1:7890")
              == "http://127.0.0.1:7890", "自定义源保留传入值（先直连再兜底）")
    finally:
        core.system_proxy, core.local_proxy = orig_sys, orig_local

    print("=== 5. 其它模块的 opener 为直连 ===")
    import login
    import server
    check(_proxy_of(login._DIRECT_OPENER) == {}, "login 登录态校验直连")
    check(_proxy_of(server._PING_OPENER) == {}, "server 封面 / 试听 / 探活直连")
    with open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8") as f:
        html = f.read()
    check("netSplitNote" not in html and "省流量：国内直连" not in html,
          "设置里不再堆国内直连 / 境外代理的说明句（行为本身生效即可）")

    print("ALL PASS (%d)" % PASS)


if __name__ == "__main__":
    main()
