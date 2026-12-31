# -*- coding: utf-8 -*-
"""首页「还差一步」横幅 + 3 步引导弹窗真浏览器回归。

跑法：python tests/test_ext_banner_ui.py
服务用完自动关，VDL_NO_OPEN=1 不会真弹文件夹 / 浏览器。
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = r"C:/Program Files/Google/Chrome/Application/chrome.exe"
OP = urllib.request.build_opener(urllib.request.ProxyHandler({}))
ok = 0


def log(*a):
    print(*a, flush=True)


def check(cond, msg):
    global ok
    assert cond, msg
    ok += 1
    log("  OK", msg)


def find_port(pf):
    for _ in range(150):
        if os.path.isfile(pf):
            try:
                v = int(open(pf, encoding="utf-8").read().strip() or 0)
            except (OSError, ValueError):
                v = 0
            if v:
                return v
        time.sleep(0.15)
    return 0


def start_srv(data_dir, log_name="srv.log"):
    env = os.environ.copy()
    env.update({"VDL_FORCE_NEW": "1", "VDL_NO_OPEN": "1",
                "VDL_NO_AUTO_UPDATE": "1", "VDL_DATA_DIR": data_dir})
    pf = os.path.join(data_dir, "port.txt")
    env["VDL_PORT_FILE"] = pf
    logf = open(os.path.join(data_dir, log_name), "wb")
    srv = subprocess.Popen([sys.executable, "server.py", "none"], cwd=ROOT, env=env,
                           stdout=logf, stderr=subprocess.STDOUT)
    port = find_port(pf)
    assert port, "没起带新代码的服务（可能被旧桌面版占了）"
    return srv, logf, port


def stop_srv(srv, logf):
    srv.terminate()
    try:
        srv.wait(timeout=5)
    except Exception:
        srv.kill()
    logf.close()


def main():
    from playwright.sync_api import sync_playwright
    tmp = tempfile.mkdtemp(prefix="vdl_banner_")
    srv, logf, port = start_srv(tmp)
    base = "http://127.0.0.1:%d" % port
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=EXE, headless=True)
            ctx = b.new_context(viewport={"width": 1280, "height": 900})
            pg = ctx.new_page()
            pg.goto(base + "/", wait_until="domcontentloaded", timeout=30000)
            pg.wait_for_selector("#extBanner", state="visible", timeout=3000)
            # 记下这次状态，再打开时首帧就按缓存摆好（不会 2.5 秒后才把下面整块内容顶下去）
            pg.reload(wait_until="domcontentloaded")
            first = pg.evaluate("() => !document.querySelector('#extBanner').hidden")
            check(first is True, "记着上次状态：再打开首帧就摆好横幅，不把页面顶一下")
            check(not pg.evaluate("() => document.querySelector('#setDot').hidden"),
                  "没装小助手：首页顶部横幅出现，设置按钮亮红点")
            dot = pg.locator("#setDot").bounding_box()
            check(dot and dot["width"] >= 4 and dot["height"] >= 4, "红点是真的看得见的小圆点")
            y_banner = pg.locator("#extBanner").bounding_box()["y"]
            y_tabs = pg.locator("#tabs").bounding_box()["y"]
            check(y_banner < y_tabs, "横幅在标签页上面，一打开就能看到")

            pg.locator("#ebGo").click()
            pg.wait_for_timeout(500)
            check(pg.evaluate("() => document.querySelector('#extGuide').classList.contains('on')"),
                  "点「一键安装」打开 3 步引导弹窗")
            check(pg.evaluate("() => !document.querySelector('#egWait').hidden && document.querySelector('#egOk').hidden"),
                  "底部是「装好后自动变成已连接」的等待态")
            imgs = pg.evaluate("""() => Array.from(document.querySelectorAll('#extGuide img.egs-pic'))
                                  .map(i => [i.naturalWidth, i.getBoundingClientRect().width])""")
            check(len(imgs) == 2 and all(w > 0 for w, _ in imgs), "两张步骤截图都真加载出来了")

            pg.locator("#egUrl").click()
            pg.wait_for_timeout(500)
            t1 = pg.inner_text("#toast")
            check("扩展页地址已复制" in t1 and "Ctrl+V" in t1 and "回车" in t1,
                  "第 1 步：复制扩展页地址 + 打开浏览器新窗口，粘上回车就到")
            pg.locator("#egDir").click()
            pg.wait_for_timeout(400)
            t2 = pg.inner_text("#toast")
            check("扩展文件夹路径已复制" in t2 and "粘贴" in t2,
                  "第 3 步：复制扩展文件夹路径，粘进「加载已解压」弹窗")
            pg.locator("#egShow").click()
            pg.wait_for_timeout(400)
            check("已选中扩展文件夹" in pg.inner_text("#toast"), "「在文件夹里显示」能选中扩展目录")

            # 模拟扩展装好并同步上来：底部立刻翻「已连接」，随后自动关掉
            body = json.dumps({
                "ext_version": "1.2.11", "platforms": ["bilibili"],
                "items": [{"platform": "bilibili",
                           "cookies": [{"name": "SESSDATA", "value": "x",
                                        "domain": ".bilibili.com", "path": "/"}]}],
                "missing": [],
            }).encode("utf-8")
            req = urllib.request.Request(base + "/api/login/extension", data=body,
                                         headers={"Content-Type": "application/json",
                                                  "X-VDL-Ext": "1"})
            r = json.loads(OP.open(req, timeout=10).read().decode("utf-8"))
            check(r.get("ok") is True, "服务端收到扩展同步")
            pg.wait_for_selector("#egOk", state="visible", timeout=6000)
            check(pg.evaluate("() => document.querySelector('#egWait').hidden"),
                  "装好后底部变成「已连接，之后不用再装了」")
            pg.wait_for_function("() => !document.querySelector('#extGuide').classList.contains('on')",
                                 timeout=6000)
            pg.wait_for_timeout(300)
            check(pg.evaluate("() => document.querySelector('#extBanner').hidden && document.querySelector('#setDot').hidden"),
                  "连上后引导自动关闭，横幅和红点也一起消失")
            check(pg.evaluate("() => !document.querySelector('.wrap').inert"), "关掉弹窗后页面恢复可点")

            pg.reload(wait_until="domcontentloaded")
            pg.wait_for_timeout(3800)
            check(pg.evaluate("() => document.querySelector('#extBanner').hidden"),
                  "已经装过小助手的人刷新页面不会再被催")
            b.close()
    finally:
        stop_srv(srv, logf)

    # 「先不装」：本次会话隐藏，刷新也不冒出来
    tmp2 = tempfile.mkdtemp(prefix="vdl_banner2_")
    srv2, logf2, port2 = start_srv(tmp2)
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=EXE, headless=True)
            pg = b.new_page(viewport={"width": 1280, "height": 900})
            pg.goto("http://127.0.0.1:%d/" % port2, wait_until="domcontentloaded", timeout=30000)
            pg.wait_for_selector("#extBanner", state="visible", timeout=8000)
            pg.locator("#ebX").click()
            pg.wait_for_timeout(300)
            check(pg.evaluate("() => document.querySelector('#extBanner').hidden && document.querySelector('#setDot').hidden"),
                  "点 × 先不装：横幅和红点都收起")
            pg.reload(wait_until="domcontentloaded")
            pg.wait_for_timeout(3700)
            check(pg.evaluate("() => document.querySelector('#extBanner').hidden"),
                  "同一会话里刷新也保持收起，不反复打扰")
            b.close()
    finally:
        stop_srv(srv2, logf2)

    log("\n全部通过：%d 项" % ok)


if __name__ == "__main__":
    main()
