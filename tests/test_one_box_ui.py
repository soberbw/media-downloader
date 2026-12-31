# -*- coding: utf-8 -*-
"""「三个框不用想该粘哪个」：真浏览器 + 接口桩。

覆盖：
1. 在「链接下载」框只打名字回车 → 自动切到「搜索」并搜出结果，不再只弹一句提示；
2. 搜名字时结果上方顺手给出「可能是博主主页」卡片（B站 / 抖音 / YouTube）；
3. 点这张卡片 → 切到「合集 / 主页」，列出 TA 的全部作品，可一键下载；
4. 在「搜索」框里敲 / 粘链接 → 自动按链接走（主页进合集页），不会把网址当关键词搜。

跑法：python tests/test_one_box_ui.py
不联网、不真下载：/api/search、/api/creator/* 全部用桩。
"""
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = r"C:/Program Files/Google/Chrome/Application/chrome.exe"
ok = 0
DOUYIN_URL = "https://www.douyin.com/user/MS4wLjABAAAAJKuwo57fQDgVt3Rty-AAsKm3wLPnSapVsp5qzb07zo"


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


def start_srv(data_dir):
    env = os.environ.copy()
    env.update({"VDL_FORCE_NEW": "1", "VDL_NO_OPEN": "1",
                "VDL_NO_AUTO_UPDATE": "1", "VDL_DATA_DIR": data_dir})
    pf = os.path.join(data_dir, "port.txt")
    env["VDL_PORT_FILE"] = pf
    logf = open(os.path.join(data_dir, "srv.log"), "wb")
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
    tmp = tempfile.mkdtemp(prefix="vdl_onebox_")
    srv, logf, port = start_srv(tmp)
    base = "http://127.0.0.1:%d" % port
    state = {"search": [], "resolve": []}

    creators = [
        {"id": "bili:946974", "platform": "bilibili", "platform_name": "B站",
         "name": "影视飓风", "url": "https://space.bilibili.com/946974",
         "avatar": "", "fans": 19404151, "desc": "无限进步"},
        {"id": "douyin:MS4wLjABAAAAJKuwo57fQDgVt3Rty-AAsKm3wLPnSapVsp5qzb07zo",
         "platform": "douyin", "platform_name": "抖音", "name": "影视飓风",
         "url": DOUYIN_URL, "avatar": "", "fans": 12345, "desc": "抖音主页"},
        {"id": "youtube:UCtest", "platform": "youtube", "platform_name": "YouTube",
         "name": "影视飓风 MediaStorm", "url": "https://www.youtube.com/channel/UCtest",
         "avatar": "", "fans": 1020000, "desc": "@mediastorm"},
        # 名字完全对不上：搜歌时不该被摆出来凑数
        {"id": "bili:1", "platform": "bilibili", "platform_name": "B站",
         "name": "完全不相关的人", "url": "https://space.bilibili.com/1",
         "avatar": "", "fans": 1, "desc": ""},
    ]
    video = {
        "id": "bilibili:BV1test", "url": "https://www.bilibili.com/video/BV1test",
        "title": "测试视频一条", "author": "影视飓风", "cover": "",
        "platform": "bilibili", "kind": "video", "duration": 125,
        "source": "bili", "source_name": "B站", "views": 1000, "date": "2026-12-01",
    }
    page1 = {
        "ok": True, "mode": "videos", "total": 2, "has_more": False, "next": "",
        "creator": {"id": "douyin:MS4wLjABAAAAJKuwo57fQDgVt3Rty-AAsKm3wLPnSapVsp5qzb07zo",
                    "platform": "douyin", "platform_name": "抖音",
                    "name": "影视飓风", "fans": 12345,
                    "url": DOUYIN_URL, "avatar": ""},
        "items": [
            {"id": "douyin:1", "url": "https://www.douyin.com/video/1", "title": "第一条",
             "author": "影视飓风", "duration": 10, "date": "2026-12-01", "platform": "douyin"},
            {"id": "douyin:2", "url": "https://www.douyin.com/video/2", "title": "第二条",
             "author": "影视飓风", "duration": 20, "date": "2026-12-02", "platform": "douyin"},
        ],
    }

    def handle(route):
        req = route.request
        url = req.url
        if url.endswith("/api/login/state"):
            route.fulfill(status=200, content_type="application/json", body=json.dumps({
                "default_browser": None,
                "extension": {"synced": True, "known": True, "missing": [],
                              "last_sync": {"at": 0, "ok": 0, "failed": [], "missing": []}},
                "sites": [],
            }, ensure_ascii=False))
            return
        if url.endswith("/api/search/intent"):
            route.fulfill(status=200, content_type="application/json", body=json.dumps({
                "ok": True, "kind": "video", "weak": False, "label": "视频",
            }, ensure_ascii=False))
            return
        if url.endswith("/api/search"):
            d = json.loads(req.post_data or "{}")
            state["search"].append(d)
            route.fulfill(status=200, content_type="application/json", body=json.dumps({
                "ok": True, "items": [video], "pending": [], "token": "", "done": True,
                "sources": [{"id": "bili", "name": "B站", "state": "ok", "count": 1}],
            }, ensure_ascii=False))
            return
        if url.endswith("/api/creator/resolve"):
            d = json.loads(req.post_data or "{}")
            state["resolve"].append(d)
            q = str(d.get("q") or "")
            if q == "影视飓风":
                route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "ok": True, "mode": "creators", "q": q, "creators": creators,
                    "total": 4, "hint": "点账号卡片进入主页，可勾选或一键下载 TA 的全部作品",
                }, ensure_ascii=False))
            elif q == DOUYIN_URL:
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(page1, ensure_ascii=False))
            else:
                route.fulfill(status=200, content_type="application/json", body=json.dumps(
                    {"ok": False, "mode": "creators", "creators": [], "error": "没有"},
                    ensure_ascii=False))
            return
        route.continue_()

    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=EXE, headless=True)
            ctx = b.new_context(viewport={"width": 1280, "height": 900})
            pg = ctx.new_page()
            pg.route("**/api/**", handle)
            pg.goto(base + "/", wait_until="domcontentloaded", timeout=30000)

            # 1) 停在「链接下载」框，只打名字回车 → 自动切到「搜索」开搜
            check(pg.locator("#composer").is_visible(), "默认在「链接下载」框")
            pg.fill("#input", "影视飓风")
            check("回车" in pg.inner_text("#detected") or "没有链接" in pg.inner_text("#detected"),
                  "框里只打名字时，下方就提示「回车直接搜这个名字」")
            pg.press("#input", "Enter")
            pg.wait_for_selector("#musicPanel", state="visible", timeout=8000)
            check(pg.input_value("#mQuery") == "影视飓风",
                  "在「链接下载」框打名字回车，自动切到「搜索」并带上关键词")
            pg.wait_for_function(
                "() => document.querySelectorAll('#mResults .msong').length >= 1",
                timeout=8000)
            check(any(s.get("q") == "影视飓风" for s in state["search"]),
                  "确实按这个名字搜了（不是只弹一句「请切到搜索」）")

            # 2) 结果上方给出「可能是博主主页」卡片，名字对不上的不凑数
            pg.wait_for_selector("#mCreators .ccard", timeout=8000)
            check(pg.locator("#mCreators").is_visible(), "搜名字时结果上方出现博主主页卡片条")
            names = pg.locator("#mCreators .ccard .cname").all_inner_texts()
            check(len(names) == 3 and "完全不相关的人" not in names,
                  "只留名字对得上的账号（B站 / 抖音 / YouTube 各一），不相关的过滤掉")
            chint = pg.inner_text("#mCreators")
            check("全部作品" in chint and "进入主页" in chint,
                  "卡片条说清「点进去看 TA 的全部作品」")
            check(pg.locator("#mCreators .ccard").nth(1).get_attribute("data-i") == "1",
                  "抖音那张卡片排在第 2 张")

            # 3) 点卡片 → 进「合集 / 主页」，列出 TA 的作品
            pg.locator("#mCreators .ccard").nth(1).click()
            pg.wait_for_selector("#cDlAll", timeout=8000)
            check(pg.locator("#creatorPanel").is_visible() and pg.locator("#musicPanel").is_hidden(),
                  "点卡片后切到「合集 / 主页」")
            check(pg.input_value("#cQuery") == DOUYIN_URL, "查找框里带上 TA 的主页链接")
            head = pg.inner_text(".chead")
            check("影视飓风" in head and "抖音" in head, "主页头部显示 TA 的名字和平台")
            check(pg.locator("#cResults .msong").count() == 2, "列出 TA 的全部作品（2 条）")
            check(pg.locator("#cDlAll").is_visible(), "主页上有「下载全部作品」按钮")

            # 4) 回「搜索」框，敲链接回车 → 按链接走，不当关键词搜
            pg.locator('.tab[data-tab="music"]').click()
            n_search = len(state["search"])
            pg.fill("#mQuery", "https://www.douyin.com/user/MS4wLjABAAAAJKuwo57fQDgVt3Rty-AAsKm3wLPnSapVsp5qzb07zo")
            pg.press("#mQuery", "Enter")
            pg.wait_for_selector("#creatorPanel", state="visible", timeout=8000)
            pg.wait_for_selector("#cDlAll", timeout=8000)
            check(len(state["search"]) == n_search, "搜索框里敲链接回车：不会把网址当关键词去搜资源")
            check(pg.input_value("#cQuery") == DOUYIN_URL and pg.locator("#cQuery").input_value().startswith("http"),
                  "自动按链接路由到「合集 / 主页」并列出作品")
            check(pg.locator("#cResults .msong").count() == 2, "主页作品列表已经出来")

            # 5) 回「搜索」框，粘贴链接（paste 事件）→ 同样按链接路由
            pg.locator('.tab[data-tab="music"]').click()
            pg.fill("#mQuery", "")
            n_search = len(state["search"])
            pg.evaluate(
                """(u) => {
                    const inp = document.querySelector('#mQuery');
                    inp.focus();
                    const dt = new DataTransfer();
                    dt.setData('text/plain', u);
                    inp.dispatchEvent(new ClipboardEvent('paste', {
                        clipboardData: dt, bubbles: true, cancelable: true }));
                }""", DOUYIN_URL)
            pg.wait_for_selector("#creatorPanel", state="visible", timeout=8000)
            check(len(state["search"]) == n_search, "搜索框里粘贴主页链接：不会把链接粘进搜索词里")
            check(pg.input_value("#cQuery") == DOUYIN_URL, "粘贴链接同样自动进「合集 / 主页」")
            b.close()
    finally:
        stop_srv(srv, logf)

    log("\n全部通过：%d 项" % ok)


if __name__ == "__main__":
    main()
