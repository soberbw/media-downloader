# -*- coding: utf-8 -*-
"""博主主页「作品 / 喜欢 / 合集 / 音乐」：真浏览器 + 接口桩。

跑法：python tests/test_creator_kinds_ui.py
不联网、不真下载：验证类型标签、合集卡片、返回合集、原声下载参数。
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


BILI = "https://space.bilibili.com/946974"
BCOL = "https://space.bilibili.com/946974/lists/2046621?type=season"
DY = "https://www.douyin.com/user/MS4wLjABAAAAA_BGtlfF0CIMiMxfExFbuJ1GMd4CYIn-hY4VnEwIxnk"
DCOL = "https://www.douyin.com/collection/7307028773256300571"

BILI_C = {"id": "bili:946974", "platform": "bilibili", "platform_name": "B站",
          "name": "影视飓风", "url": BILI, "avatar": "", "fans": 19404151}
DY_C = {"id": "douyin:MS4wLjABAAAAA_BGtlfF0CIMiMxfExFbuJ1GMd4CYIn-hY4VnEwIxnk",
        "platform": "douyin", "platform_name": "抖音", "name": "纪占伟",
        "url": DY, "avatar": "", "fans": 3300}


def work(i, platform, title):
    return {"id": platform + ":" + str(i),
            "url": ("https://www.bilibili.com/video/BV1aaaa%04d" % i) if platform == "bilibili"
                   else ("https://www.douyin.com/video/700%d" % i),
            "title": title, "author": "作者", "duration": 60, "date": "2026-12-01",
            "platform": platform}


def main():
    from playwright.sync_api import sync_playwright
    tmp = tempfile.mkdtemp(prefix="vdl_ckinds_")
    srv, logf, port = start_srv(tmp)
    base = "http://127.0.0.1:%d" % port
    state = {"resolve": [], "download": []}

    def resp(route, obj):
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(obj, ensure_ascii=False))

    def handle(route):
        url = route.request.url
        if url.endswith("/api/login/state"):
            resp(route, {"default_browser": None,
                         "extension": {"synced": True, "known": True, "missing": [],
                                       "last_sync": {"at": 0, "ok": 0, "failed": [], "missing": []}},
                         "sites": []})
            return
        if url.endswith("/api/creator/resolve"):
            d = json.loads(route.request.post_data or "{}")
            state["resolve"].append(d)
            q = str(d.get("q") or "")
            kind = str(d.get("kind") or "works")
            if q == BILI:
                if kind == "likes":
                    resp(route, {"ok": True, "mode": "videos", "kind": "likes",
                                 "creator": BILI_C, "items": [], "total": 0,
                                 "has_more": False, "next": "",
                                 "types": ["works", "likes", "collections"],
                                 "hint": "对方没公开点赞（喜欢）列表，或者列表是空的"})
                elif kind == "collections":
                    resp(route, {"ok": True, "mode": "collections", "kind": "collections",
                                 "creator": BILI_C, "total": 2, "has_more": False, "next": "",
                                 "types": ["works", "likes", "collections"],
                                 "collections": [
                                     {"id": "bili-season:946974:2046621", "platform": "bilibili",
                                      "platform_name": "B站", "type": "season", "list_id": "2046621",
                                      "name": "样片日记", "count": 26, "desc": "拍摄花絮",
                                      "cover": "", "url": BCOL},
                                     {"id": "bili-series:946974:555", "platform": "bilibili",
                                      "platform_name": "B站", "type": "series", "list_id": "555",
                                      "name": "教程系列", "count": 3, "desc": "",
                                      "cover": "", "url": BILI + "/lists/555?type=series"}]})
                else:
                    resp(route, {"ok": True, "mode": "videos", "kind": "works",
                                 "creator": BILI_C, "total": 2, "has_more": False, "next": "",
                                 "types": ["works", "likes", "collections"],
                                 "items": [work(1, "bilibili", "作品一"), work(2, "bilibili", "作品二")]})
            elif q == BCOL:
                resp(route, {"ok": True, "mode": "videos", "kind": "collections",
                             "creator": BILI_C, "total": 2, "has_more": False, "next": "",
                             "types": ["works", "likes", "collections"],
                             "collection": {"id": "bili-season:946974:2046621", "name": "样片日记",
                                            "url": BCOL, "type": "season", "list_id": "2046621"},
                             "items": [work(11, "bilibili", "合集第一集"),
                                       work(12, "bilibili", "合集第二集")]})
            elif q == DY:
                if kind == "music":
                    resp(route, {"ok": True, "mode": "videos", "kind": "music",
                                 "creator": DY_C, "total": 0, "has_more": False, "next": "",
                                 "types": ["works", "likes", "collections", "music"],
                                 "items": [
                                     {"id": "douyin-music:111", "url": "https://sf/a.mp3",
                                      "title": "原声一", "author": "纪占伟", "duration": 30,
                                      "platform": "douyin", "kind": "audio", "audio_label": "音乐"},
                                     {"id": "douyin-music:222", "url": "https://sf/b.mp3",
                                      "title": "原声二", "author": "纪占伟", "duration": 20,
                                      "platform": "douyin", "kind": "audio", "audio_label": "音乐"}]})
                elif kind == "collections":
                    resp(route, {"ok": True, "mode": "collections", "kind": "collections",
                                 "creator": DY_C, "total": 1, "has_more": False, "next": "",
                                 "types": ["works", "likes", "collections", "music"],
                                 "collections": [
                                     {"id": "douyin-mix:7307028773256300571", "platform": "douyin",
                                      "platform_name": "抖音", "type": "mix",
                                      "list_id": "7307028773256300571", "name": "日常",
                                      "count": 6, "desc": "", "cover": "", "url": DCOL}]})
                else:
                    resp(route, {"ok": True, "mode": "videos", "kind": "works",
                                 "creator": DY_C, "total": 2, "has_more": False, "next": "",
                                 "types": ["works", "likes", "collections", "music"],
                                 "items": [work(1, "douyin", "抖音作品一"),
                                           work(2, "douyin", "抖音作品二")]})
            elif q == DCOL:
                resp(route, {"ok": True, "mode": "videos", "kind": "collections",
                             "creator": DY_C, "total": 2, "has_more": False, "next": "",
                             "types": ["works", "likes", "collections", "music"],
                             "collection": {"id": "douyin-mix:7307028773256300571",
                                            "name": "日常", "url": DCOL, "type": "mix",
                                            "list_id": "7307028773256300571"},
                             "items": [work(21, "douyin", "合集里的第一条")]})
            else:
                resp(route, {"ok": False, "mode": "videos", "items": [],
                             "error": "unexpected q: " + q + " kind=" + kind})
            return
        if url.endswith("/api/creator/download"):
            d = json.loads(route.request.post_data or "{}")
            state["download"].append(d)
            items = d.get("items") or []
            resp(route, {"ok": True, "count": len(items), "added": items, "skipped": []})
            return
        route.continue_()

    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=EXE, headless=True)
            ctx = b.new_context(viewport={"width": 1280, "height": 900})
            pg = ctx.new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.route("**/api/**", handle)
            pg.goto(base + "/", wait_until="domcontentloaded", timeout=30000)
            pg.locator('.tab[data-tab="creator"]').click()
            pg.fill("#cQuery", BILI)
            pg.locator("#cGo").click()
            pg.wait_for_selector(".chead", timeout=8000)

            types = pg.locator("#cTypes .ctype").all_inner_texts()
            check(types == ["作品", "喜欢", "合集"],
                  "B站 账号只显示 作品 / 喜欢 / 合集（没有原声）")
            check(pg.locator("#cTypes .ctype.on").inner_text() == "作品", "默认停在作品")
            check(pg.locator(".msong").count() == 2, "作品列表正常")

            pg.locator('#cTypes .ctype[data-k="likes"]').click()
            pg.wait_for_function(
                "() => (document.querySelector('.chead')||{}).textContent.includes('影视飓风') "
                "&& (((document.querySelector('#cHint')||{}).textContent || '') + "
                "((document.querySelector('#cResults')||{}).textContent || '')).includes('没公开')",
                timeout=8000)
            last = state["resolve"][-1]
            check(last.get("kind") == "likes" and last.get("q") == BILI,
                  "切到「喜欢」带上 kind=likes，用主页地址请求")
            check(pg.locator("#cTypes .ctype").count() == 3,
                  "喜欢列表为空/没公开时，头像和标签还在，能切回去")
            check(pg.locator("#cTypes .ctype.on").inner_text() == "喜欢", "标签停在喜欢")
            one = pg.evaluate("""() => {
              const t = ((document.querySelector('#cHint')||{}).textContent || '') +
                        ((document.querySelector('#cResults')||{}).textContent || '');
              return t.split('没公开').length - 1;
            }""")
            check(one == 1, "「喜欢没公开」只提示一次，提示行和空列表下面不重复")

            pg.locator('#cTypes .ctype[data-k="collections"]').click()
            pg.wait_for_selector(".ccol", timeout=8000)
            check(pg.locator(".ccol").count() == 2, "合集标签下列出 TA 的合集卡片")
            ct = pg.inner_text("#cResults")
            check("样片日记" in ct and "26 条作品" in ct and "教程系列" in ct,
                  "合集卡片有名字、条数和说明")
            check(pg.locator("#cDlAll").count() == 0, "合集列表页不直接挂「下载全部作品」")

            pg.locator(".ccol").first.click()
            pg.wait_for_selector("#cColBack", timeout=8000)
            last = state["resolve"][-1]
            check(last.get("q") == BCOL and last.get("kind") == "collections",
                  "点合集卡片进入该合集：带合集地址 + kind=collections")
            check(pg.locator(".msong").count() == 2, "合集里列出它的作品")
            check(pg.locator("#cColBack").is_visible() and
                  "样片日记" in pg.inner_text(".chead"),
                  "合集里显示「返回合集列表」，头部还是这个号")
            check(pg.locator("#cDlAll").is_visible() and
                  pg.locator("#cDlAll").inner_text() == "下载全部作品",
                  "合集里也能一键下载全部")
            pg.locator("#cColBack").click()
            pg.wait_for_selector(".ccol", timeout=8000)
            check(state["resolve"][-1].get("kind") == "collections" and
                  state["resolve"][-1].get("q") == BILI,
                  "返回合集列表回到主页地址")

            pg.locator('#cTypes .ctype[data-k="works"]').click()
            pg.wait_for_function("() => document.querySelectorAll('.msong').length === 2 && "
                                 "document.querySelector('#cDlAll') && "
                                 "document.querySelector('#cDlAll').textContent.includes('下载全部作品')",
                                 timeout=8000)
            check(pg.locator("#cColBack").count() == 0, "切回作品后不再显示返回合集")

            # 切换 作品 / 喜欢 / 合集 时，类型标签和提示行位置不能变，页面不能跳
            def layout():
                return pg.evaluate("""() => {
                  const r = (s) => { const e = document.querySelector(s); if (!e) return null;
                    const b = e.getBoundingClientRect();
                    return {top: Math.round(b.top), h: Math.round(b.height)}; };
                  return {types: r('#cTypesHost'), hint: r('#cHint'),
                          txt: ((document.querySelector('#cHint') || {}).textContent || '')};
                }""")
            m_works = layout()
            pg.locator('#cTypes .ctype[data-k="collections"]').click()
            pg.wait_for_selector(".ccol", timeout=8000)
            m_cols = layout()
            pg.locator('#cTypes .ctype[data-k="likes"]').click()
            pg.wait_for_function(
                "() => (document.querySelector('#cTypes .ctype.on')||{}).textContent === '喜欢'",
                timeout=8000)
            m_likes = layout()
            check(m_works["types"] == m_cols["types"] == m_likes["types"],
                  "作品/合集/喜欢 切换时类型标签行位置、高度不变，按钮不跳")
            check(m_works["hint"]["h"] == m_cols["hint"]["h"] == m_likes["hint"]["h"] > 0
                  and all(m["txt"].strip() for m in (m_works, m_cols, m_likes)),
                  "提示固定占一行，不会有时多一行字把页面顶下去")

            # 抖音：四个标签，合集和原声
            pg.fill("#cQuery", DY)
            pg.locator("#cGo").click()
            pg.wait_for_function(
                "() => (document.querySelector('.chead')||{}).textContent.includes('纪占伟')",
                timeout=8000)
            types = pg.locator("#cTypes .ctype").all_inner_texts()
            check(types == ["作品", "喜欢", "合集", "音乐"], "抖音 账号显示四个标签（含音乐）")
            check(state["resolve"][-1].get("kind") == "works", "换账号重新查时回到作品")

            pg.locator('#cTypes .ctype[data-k="collections"]').click()
            pg.wait_for_selector(".ccol", timeout=8000)
            check(pg.locator(".ccol").count() == 1 and "日常" in pg.inner_text(".ccol"),
                  "抖音合集卡片正常")
            pg.locator(".ccol").first.click()
            pg.wait_for_selector("#cColBack", timeout=8000)
            check(state["resolve"][-1].get("q") == DCOL and
                  pg.locator(".msong").count() == 1, "进入抖音合集列出里面作品")

            pg.locator('#cTypes .ctype[data-k="music"]').click()
            pg.wait_for_function("() => document.querySelectorAll('.msong').length === 2 && "
                                 "document.querySelector('#cDlAll').textContent.includes('下载全部原声')",
                                 timeout=8000)
            last = state["resolve"][-1]
            check(last.get("q") == DY and last.get("kind") == "music",
                  "合集里切「音乐」回到主页地址，带 kind=music")
            check("原声一" in pg.inner_text("#cResults") and pg.locator("#cColBack").count() == 0,
                  "音乐列表显示用过的原声，返回合集按钮消失")
            pg.locator("#cBatch").click()
            pg.wait_for_function(
                "() => (document.querySelector('#toast')||{}).textContent.includes('已加入 2 个下载任务')",
                timeout=8000)
            dl = state["download"][-1]["items"]
            check(dl[0]["kind"] == "audio" and dl[0]["audio_label"] == "音乐" and
                  dl[0]["url"] == "https://sf/a.mp3",
                  "下载原声时把 kind=audio / audio_label=音乐 交给后端入队")

            check(not errs, "页面没有 JS 报错：%s" % (errs,))
            b.close()
    finally:
        stop_srv(srv, logf)

    log("\n全部通过：%d 项" % ok)


if __name__ == "__main__":
    main()
