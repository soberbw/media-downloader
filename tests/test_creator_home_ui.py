# -*- coding: utf-8 -*-
"""合集 / 主页：搜创作者 → 点头像进主页 → 一键下载全部作品（真浏览器 + 接口桩）。

跑法：python tests/test_creator_home_ui.py
不联网、不真下载：只验证界面串联和请求参数（展开剩余页、去重、全选后加入）。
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


DOUYIN_URL = "https://www.douyin.com/user/MS4wLjABAAAAJKuwo57fQDgVt3Rty-AAsKm3wLPnSapVsp5qzb07zo"


def main():
    from playwright.sync_api import sync_playwright
    tmp = tempfile.mkdtemp(prefix="vdl_creator_")
    srv, logf, port = start_srv(tmp)
    base = "http://127.0.0.1:%d" % port
    state = {"resolve": [], "download": []}

    creators = [
        {"id": "bili:946974", "platform": "bilibili", "platform_name": "B站",
         "name": "影视飓风", "url": "https://space.bilibili.com/946974",
         "avatar": "", "fans": 19404151, "desc": "无限进步"},
        {"id": "douyin:MS4wLjABAAAAJKuwo57fQDgVt3Rty-AAsKm3wLPnSapVsp5qzb07zo",
         "platform": "douyin", "platform_name": "抖音", "name": "测试创作者",
         "url": DOUYIN_URL, "avatar": "", "fans": 12345, "desc": "抖音主页"},
        {"id": "youtube:UCtest", "platform": "youtube", "platform_name": "YouTube",
         "name": "测试创作者 YouTube", "url": "https://www.youtube.com/channel/UCtest",
         "avatar": "", "fans": 1020000, "desc": "@handle"},
    ]
    page1 = {
        "ok": True, "mode": "videos", "total": 0, "has_more": True, "next": "cursor2",
        "creator": {"id": "douyin:MS4wLjABAAAAJKuwo57fQDgVt3Rty-AAsKm3wLPnSapVsp5qzb07zo",
                    "platform": "douyin", "platform_name": "抖音",
                    "name": "测试创作者", "fans": 12345,
                    "url": DOUYIN_URL, "avatar": ""},
        "items": [
            {"id": "douyin:1", "url": "https://www.douyin.com/video/1", "title": "第一条",
             "author": "测试创作者", "duration": 10, "date": "2026-12-01", "platform": "douyin"},
            {"id": "douyin:2", "url": "https://www.douyin.com/video/2", "title": "第二条",
             "author": "测试创作者", "duration": 20, "date": "2026-12-02", "platform": "douyin"},
        ],
    }
    page2 = {
        "ok": True, "mode": "videos", "total": 0, "has_more": False, "next": "",
        "creator": page1["creator"],
        "items": [
            # 故意和第一页重复一条：前端要去重，不能把同一条下两遍
            {"id": "douyin:2", "url": "https://www.douyin.com/video/2", "title": "第二条",
             "author": "测试创作者", "duration": 20, "date": "2026-12-02", "platform": "douyin"},
            {"id": "douyin:3", "url": "https://www.douyin.com/video/3", "title": "第三条",
             "author": "测试创作者", "duration": 30, "date": "2026-12-03", "platform": "douyin"},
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
        if url.endswith("/api/creator/resolve"):
            d = json.loads(req.post_data or "{}")
            state["resolve"].append(d)
            q = str(d.get("q") or "")
            if q == "影视飓风":
                route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "ok": True, "mode": "creators", "q": q, "creators": creators,
                    "total": 3,
                    "hint": "点账号卡片进入主页，可勾选或一键下载 TA 的全部作品；抖音 / 小红书 / 快手 也能直接贴主页链接",
                }, ensure_ascii=False))
            elif q == DOUYIN_URL and str(d.get("cursor") or "") == "":
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(page1, ensure_ascii=False))
            elif q == DOUYIN_URL and str(d.get("cursor") or "") == "cursor2":
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(page2, ensure_ascii=False))
            else:
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps({"ok": False, "mode": "videos", "items": [],
                                               "error": "unexpected q: " + q}, ensure_ascii=False))
            return
        if url.endswith("/api/creator/download"):
            d = json.loads(req.post_data or "{}")
            state["download"].append(d)
            items = d.get("items") or []
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"ok": True, "count": len(items),
                                           "added": items, "skipped": []}, ensure_ascii=False))
            return
        route.continue_()

    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=EXE, headless=True)
            ctx = b.new_context(viewport={"width": 1280, "height": 900})
            pg = ctx.new_page()
            pg.route("**/api/**", handle)
            pg.goto(base + "/", wait_until="domcontentloaded", timeout=30000)
            pg.locator('.tab[data-tab="creator"]').click()
            pg.fill("#cQuery", "影视飓风")
            pg.locator("#cGo").click()
            pg.wait_for_selector(".ccard", timeout=8000)
            cards = pg.locator(".ccard")
            check(cards.count() == 3, "按名字搜创作者：三个平台的主页卡片都列出来了")
            txt = pg.inner_text("#cResults")
            check("B站" in txt and "抖音" in txt and "YouTube" in txt,
                  "每张卡片标清平台，抖音 / YouTube 不再是「只能贴链接」")
            check(pg.locator(".ccard .cgo").first.inner_text() == "进入主页",
                  "卡片按钮改叫「进入主页」，点了进 TA 的主页")
            check("全部作品" in pg.inner_text("#cHint"), "提示说明点进主页可下载全部作品")

            pg.locator(".ccard").nth(1).click()
            pg.wait_for_selector("#cDlAll", timeout=8000)
            check(pg.input_value("#cQuery") == DOUYIN_URL, "点卡片后切换成这个账号的主页")
            head = pg.inner_text(".chead")
            check("测试创作者" in head and "抖音" in head and "1.2 万 粉丝" in head,
                  "主页头部有头像占位、名字、平台、粉丝数")
            check(pg.locator(".chead .copen").get_attribute("href") == DOUYIN_URL,
                  "主页头部保留「主页 ↗」外链")
            check(pg.locator(".msong").count() == 2, "主页里列出第一批作品")
            check(pg.locator("#cDlAll").is_visible(), "主页上有显眼的「下载全部作品」按钮")
            check(pg.locator("#cMoreAll").is_visible(), "还有剩余页时显示「全部展开」")
            check("已选 2 / 2" in pg.inner_text("#cCount"), "默认全选已展开作品")

            pg.locator("#cDlAll").click()
            pg.wait_for_function(
                "() => (document.querySelector('#toast')||{}).textContent.includes('已加入 3 个下载任务')",
                timeout=8000)
            cur_reqs = [d for d in state["resolve"] if str(d.get("cursor") or "") == "cursor2"]
            check(len(cur_reqs) == 1 and cur_reqs[0]["q"] == DOUYIN_URL,
                  "「下载全部作品」自动用 next 游标翻完剩余页")
            dl = state["download"][-1]["items"] if state["download"] else []
            urls = [x.get("url") for x in dl]
            check(len(urls) == 3 and len(set(urls)) == 3,
                  "翻页去重后 3 条全部加入下载（重复的那条没下两遍）")
            check(pg.locator(".msong").count() == 3 and "已选 3 / 3" in pg.inner_text("#cCount"),
                  "展开后列表和计数同步到 3 条且全选")
            b.close()
    finally:
        stop_srv(srv, logf)

    log("\n全部通过：%d 项" % ok)


if __name__ == "__main__":
    main()
