# -*- coding: utf-8 -*-
"""界面精简回归：空态轻提示、「⋯」菜单、两步确认、设置折叠、同步摘要、历史空态等。

跑法：python tests/test_ui_trim.py
不联网、不真下载：/api/* 全部用接口桩，只验证界面按钮、文案和发出去的请求。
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


PLATS = [
    {"id": "douyin", "name": "抖音", "level": "full"},
    {"id": "bilibili", "name": "B站", "level": "full"},
    {"id": "xiaohongshu", "name": "小红书", "level": "full"},
    {"id": "kuaishou", "name": "快手", "level": "full"},
    {"id": "douyin_dup", "name": "抖音", "level": "full"},   # 故意的重复项：列表里只该出现一次
]


def main():
    from playwright.sync_api import sync_playwright
    tmp = tempfile.mkdtemp(prefix="vdl_ui_trim_")
    srv, logf, port = start_srv(tmp)
    base = "http://127.0.0.1:%d" % port
    calls = []
    state = {
        "tasks": [], "config": {"out_dir": tmp, "out_dir_ask": False,
                                "auto_update": True, "name_tpl": ""},
        "version": "1.24.42", "update": {"state": "idle", "current": "1.24.42"},
        "platforms": PLATS, "mode": "browser", "default_browser": "",
    }
    history = {"items": []}
    check_upd = {"ok": True, "has_update": False, "current": "1.24.42"}

    def handler(route):
        req = route.request
        url = req.url
        path = url.split("/api/", 1)[-1].split("?", 1)[0]
        if req.method == "POST":
            body = req.post_data_json
            calls.append((path, body))
            if path == "config":
                state["config"].update(body or {})
                route.fulfill(json={"ok": True, "config": state["config"]})
            elif path == "pickfile":
                route.fulfill(json={"ok": True, "path": "C:/tmp/cookies.txt"})
            elif path == "pickdir":
                route.fulfill(json={"ok": True, "path": tmp + "/新位置"})
            else:
                route.fulfill(json={"ok": True, "count": 1})
            return
        if path == "state":
            route.fulfill(json=state)
        elif path == "login/state":
            route.fulfill(json={"sites": [], "status": {}, "extension": None,
                                "default_browser": None})
        elif path == "history":
            q = ""
            if "q=" in url:
                q = url.split("q=", 1)[1].split("&", 1)[0]
            items = history["items"]
            if q:
                from urllib.parse import unquote
                q = unquote(q)
                items = [x for x in items if q in json.dumps(x, ensure_ascii=False)]
            route.fulfill(json={"items": items})
        elif path == "check_update":
            route.fulfill(json=check_upd)
        else:
            route.fulfill(json={})

    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=EXE, headless=True)
            ctx = b.new_context(viewport={"width": 1180, "height": 860})
            page = ctx.new_page()
            page.route("**/api/**", handler)
            page.goto(base + "/", wait_until="domcontentloaded", timeout=30000)
            page.locator("#idleTip").wait_for(state="visible")

            # —— 1. 空状态：说明句删掉，只留带文件夹图标的「下载位置」入口，点开弹设置窗 ——
            tip = page.locator("#idleTip").inner_text()
            check("粘贴链接就开始下载" not in tip and "支持" not in tip,
                  "空态不再堆说明句: %r" % tip)
            dirbtn = page.locator("#idleDir")
            check(dirbtn.is_visible() and "下载位置" in dirbtn.inner_text()
                  and tmp in dirbtn.inner_text()
                  and dirbtn.locator("svg").count() == 1,
                  "空态只留带文件夹小图标的「下载位置」入口（显示当前路径）: %r" % dirbtn.inner_text())
            check(page.locator("#idleDirSet").is_visible()
                  and page.locator("#idleDirSet svg").count() == 1,
                  "胶囊右段是下载位置设置小齿轮")
            before_line = page.evaluate("getComputedStyle(document.querySelector('#idleDir'), '::after').opacity")
            dirbtn.hover()
            page.wait_for_timeout(180)
            deco = page.evaluate("""() => {
              const b = document.querySelector('#idleDir');
              const s = getComputedStyle(b);
              const span = getComputedStyle(b.querySelector('.idle-dir-p'));
              const line = getComputedStyle(b, '::after');
              return [s.textDecorationLine, span.textDecorationLine, line.opacity,
                      line.height, line.left, line.right];
            }""")
            check(deco[0] == "none" and deco[1] == "none" and before_line == "0"
                  and float(deco[2]) > 0.2 and deco[3] == "1px"
                  and deco[4] != "auto" and deco[5] != "auto",
                  "鼠标移上去是一整条连续下划线（不再逐段断开）: %r %r" % (before_line, deco))
            calls.clear()
            dirbtn.click()
            page.wait_for_timeout(250)
            check(any(p == "open" for p, b in calls)
                  and not page.locator("#dirPop").evaluate("e => e.classList.contains('on')"),
                  "点胶囊左段直接打开下载文件夹（原顶栏打开下载位置并过来了）: %r" % (calls,))
            calls.clear()
            page.locator("#idleDirSet").click()
            page.wait_for_timeout(300)
            check(page.locator("#dirPop").evaluate("e => e.classList.contains('on')"),
                  "点小齿轮弹出位置设置窗")
            check(page.locator("#dirPopPath").input_value() == tmp, "弹窗里显示当前下载位置")
            check(page.locator("#dirDefault").is_checked(), "「默认此位置」默认勾着")
            calls.clear()
            page.locator("#dirPopPick").click()
            page.wait_for_timeout(350)
            check(page.locator("#dirPopPath").input_value() == tmp + "/新位置"
                  and any(p == "config" and b.get("out_dir") == tmp + "/新位置"
                          for p, b in calls),
                  "弹窗里点「更改」能换下载位置并保存")
            calls.clear()
            page.locator("#dirDefChip").click()
            page.wait_for_timeout(250)
            check(any(p == "config" and b.get("out_dir_ask") is True for p, b in calls),
                  "取消勾选「默认此位置」：保存为每次下载前选位置")
            calls.clear()
            page.locator("#dirDefChip").click()
            page.wait_for_timeout(250)
            check(any(p == "config" and b.get("out_dir_ask") is False for p, b in calls),
                  "重新勾上：恢复默认用这个位置")
            calls.clear()
            page.locator("#dirPopOpen").click()
            page.wait_for_timeout(300)
            check(any(p == "open" for p, b in calls)
                  and not page.locator("#dirPop").evaluate("e => e.classList.contains('on')"),
                  "弹窗里「打开文件夹」也能打开并收起弹窗")
            page.locator("#idleDirSet").click()
            page.wait_for_timeout(250)
            page.locator("#closeDirPop").click()
            page.wait_for_timeout(250)
            check(not page.locator("#dirPop").evaluate("e => e.classList.contains('on')"),
                  "关闭下载位置弹窗")
            check(page.locator("#tasksBlock").is_hidden(), "没有任务时任务区整块收起")
            page.locator('.tabs [data-tab="music"]').click()
            page.wait_for_timeout(350)
            check(page.locator("#idleTip").is_hidden(), "搜索页不显示链接下载的空态提示")
            page.locator('.tabs [data-tab="video"]').click()
            page.wait_for_timeout(350)
            check(page.locator("#idleTip").is_visible(), "切回链接下载页空态提示回来")

            # —— 2. 顶栏：历史 / 设置 / 投喂（最右，样式与旁边一致）；打开下载位置已并到空态胶囊 ——
            order = page.evaluate(
                '''() => [...document.querySelectorAll('.head-actions button')].map(b => b.id)''')
            check(order == ["openHist", "openSet", "openTip"],
                  "顶栏按钮顺序：%r" % order)
            check(page.locator("#openDir").count() == 0
                  and "打开下载位置" not in page.locator("header").inner_text(),
                  "顶栏不再单独占一个「打开下载位置」")
            styles = page.evaluate('''() => ["openHist", "openSet", "openTip"].map(id => {
              const s = getComputedStyle(document.getElementById(id));
              return [s.fontSize, s.height, s.paddingLeft, s.color, s.borderColor].join("|");
            })''')
            check(len(set(styles)) == 1,
                  "投喂和旁边按钮字号 / 高度 / 内边距 / 配色完全一致: %r" % styles)

            # —— 3. 设置：支持网站直接展开（不折叠、不重复）、说明句已删、模板恢复默认、自定义直达、自动更新开关 ——
            page.locator("#openSet").click()
            page.locator("#drawer").wait_for(state="visible")
            page.wait_for_timeout(200)
            check(page.locator("#supSum").count() == 0, "支持网站不再有折叠摘要按钮")
            sup_list = page.locator("#support")
            sup_txt = sup_list.inner_text() if sup_list.is_visible() else ""
            check(sup_list.is_visible() and "抖音" in sup_txt and "B站" in sup_txt,
                  "支持网站默认直接展开列全: %r" % sup_txt)
            check(sup_list.locator(".pl-item").count() == 4,
                  "支持网站列表去重后是 4 项: %d" % sup_list.locator(".pl-item").count())
            check(sup_txt.count("抖音") == 1, "重复的平台只出现一次: %r" % sup_txt)
            check(page.locator("#dedupeNote").count() == 0
                  and page.locator("#netSplitNote").count() == 0,
                  "设置里不再显示去重 / 分流说明句（用户要求删掉）")
            page.locator("#nameCustom").click()
            page.wait_for_timeout(250)
            check(page.locator("#setAdv").is_visible(), "「自定义…」直达高级页")
            check(page.evaluate("document.activeElement && document.activeElement.id") == "cfgNameTpl",
                  "「自定义…」顺手把焦点放到命名模板输入框")
            page.evaluate(
                '''() => { const el = document.querySelector('#cfgNameTpl');
                     el.value = '{title}_自己改的'; el.dispatchEvent(new Event('input', {bubbles:true})); }''')
            calls.clear()
            page.locator("#tplReset").click()
            page.wait_for_timeout(150)
            check(page.locator("#cfgNameTpl").input_value() == "{date}_{platform}_{author}_{title}",
                  "「恢复默认」把命名模板填回默认值")
            check(any(c[0] == "config" and c[1].get("name_tpl") == "{date}_{platform}_{author}_{title}"
                      for c in calls), "恢复默认后立刻保存")
            calls.clear()
            page.evaluate(
                '''() => { const el = document.querySelector('#cfgAutoUpdate');
                     el.checked = false; el.dispatchEvent(new Event('change', {bubbles:true})); }''')
            page.wait_for_timeout(150)
            check(any(c[0] == "config" and c[1].get("auto_update") is False for c in calls),
                  "高级页的「后台自动更新」开关改完立刻保存")
            check("已关闭后台自动更新" in page.locator("#toast.on").inner_text(),
                  "自动更新开关有明确提示")
            page.locator("#cfgCookies").fill("")
            calls.clear()
            page.locator("#pickCookies").click()
            page.wait_for_timeout(200)
            check(page.locator("#cfgCookies").input_value() == "C:/tmp/cookies.txt",
                  "Cookie 文件可以用「选择文件」对话框挑，不用手打路径")
            check(any(c[0] == "config" and c[1].get("cookies_file") == "C:/tmp/cookies.txt"
                      for c in calls), "选完 Cookie 文件立刻保存")
            check(page.locator(".set-foot .auto-saved").inner_text() == "改动自动保存"
                  and page.locator("#saveCfg").inner_text() == "关闭",
                  "设置底部写明自动保存，右下角按钮改叫「关闭」")

            # —— 4. 更新状态：有任务时不让「现在就换」；检查到最新后不被轮询刷掉 ——
            busy = [{"id": "R", "status": "running", "title": "在下的", "url": "https://example.com/r",
                     "platform": "bilibili", "platform_name": "B站", "percent": 10, "speed": 1,
                     "stage": "下载中", "can_cancel": True, "can_pause": True}]
            res = page.evaluate('''([t]) => {
              render([t]);
              renderUpdateStatus({state: 'waiting'});
              const busyMsg = $('#updMsg').textContent, busyNow = !!$('#updNow');
              render([]);
              renderUpdateStatus({state: 'waiting'});
              return {busyMsg, busyNow, freeMsg: $('#updMsg').textContent, freeNow: !!$('#updNow')};
            }''', [busy[0]])
            check(res["busyMsg"] == "新版已下好，下完这批会自动换上" and not res["busyNow"],
                  "有任务在跑时只说会自动换，不给「现在就换」: %r" % res)
            check("现在就换" in res["freeMsg"] and res["freeNow"],
                  "没任务时才提供「现在就换」")
            calls.clear()
            page.locator("#setBack").click()
            page.wait_for_timeout(250)
            check(page.locator("#setMain").is_visible(), "「返回」回到常用页")
            page.locator("#checkUpd").click()
            page.wait_for_timeout(250)
            check(page.locator("#updMsg").inner_text() == "已是最新版",
                  "手动检查无更新时显示「已是最新版」")
            kept = page.evaluate('''() => {
              renderUpdateStatus({state: 'idle', detail: ''});
              return $('#updMsg').textContent;
            }''')
            check(kept == "已是最新版", "「已是最新版」不会被下一轮轮询清掉: %r" % kept)
            page.locator("#closeSet").click()
            page.wait_for_timeout(300)

            # —— 5. 任务头「⋯」菜单 + 两步确认 + 任务卡「⋯」菜单 ——
            err = {"id": "E", "status": "error", "error_code": "network", "title": "失败的那条",
                   "url": "https://example.com/e", "platform": "bilibili", "platform_name": "B站",
                   "error": "网络超时", "stage": "失败", "can_cancel": True, "can_pause": False}
            state["tasks"] = [dict(busy[0]), dict(err)]
            page.evaluate("poll()")
            page.locator('.task[data-id="R"]').wait_for()
            check(page.locator("#taskMore").is_visible(), "有任务时任务头出现「⋯」")
            check(page.locator("#retryFailed").is_hidden()
                  and page.locator("#cancelAll").is_hidden()
                  and page.locator("#clearBtn").is_hidden(),
                  "重试失败 / 取消进行中 / 清空已结束 默认都收在「⋯」菜单里")
            page.locator("#taskMore").click()
            page.wait_for_timeout(120)
            check(page.locator("#taskMorePop").is_visible()
                  and page.locator("#retryFailed").is_visible()
                  and page.locator("#retryFailed").inner_text() == "重试失败 1"
                  and page.locator("#cancelAll").is_visible()
                  and page.locator("#clearBtn").is_visible(),
                  "点「⋯」展开三个批量操作")
            page.locator("#cancelAll").click()
            page.wait_for_timeout(100)
            check(page.locator("#cancelAll").inner_text() == "再点一次确认"
                  and not any(c[0] == "cancel_all" for c in calls),
                  "「取消进行中」第一下只变成确认文案，不发请求")
            page.locator("#cancelAll").click()
            page.wait_for_timeout(200)
            check(any(c[0] == "cancel_all" for c in calls), "再点一下才真的取消")
            page.keyboard.press("Escape")
            page.wait_for_timeout(100)
            check(page.locator("#taskMorePop").is_hidden(), "按 Esc 收起菜单")
            page.locator("#taskMore").click()
            page.wait_for_timeout(100)
            page.locator(".composer").click(position={"x": 5, "y": 5})
            page.wait_for_timeout(100)
            check(page.locator("#taskMorePop").is_hidden(), "点别处也收起菜单")

            page.locator('#filters [data-f="error"]').click()
            page.wait_for_timeout(150)
            page.locator("#taskMore").click()
            page.wait_for_timeout(120)
            check(page.locator("#clearBtn").inner_text() == "清空失败记录",
                  "在「失败」筛选下清理按钮专管失败记录")
            page.locator("#clearBtn").click()
            page.wait_for_timeout(100)
            check(page.locator("#clearBtn").inner_text() == "再点一次确认"
                  and not any(c[0] == "clear" for c in calls), "「清空已结束」也要点两下")
            page.keyboard.press("Escape")
            page.locator('#filters [data-f="all"]').click()
            page.wait_for_timeout(150)

            # 任务卡：「提取音频」直接摆在操作行外面（不用进⋯），只有失败才露出「⋯」放诊断
            check(page.locator('.task[data-id="R"] .acts .more').is_hidden(),
                  "普通进行中的任务不显示「⋯」")
            done = {"id": "D", "status": "done", "title": "下好的视频", "url": "https://example.com/d",
                    "platform": "bilibili", "platform_name": "B站", "filepath": tmp + "/d.mp4",
                    "size": 1048576, "stage": "已完成"}
            page.evaluate('''([d]) => { render([d]); }''', [done])
            page.wait_for_timeout(150)
            ex = page.locator('.task[data-id="D"] .acts .extract_audio')
            check(ex.is_visible() and page.locator('.task[data-id="D"] .acts > .extract_audio').count() == 1
                  and page.locator('.task[data-id="D"] .more-pop .extract_audio').count() == 0,
                  "「提取音频」直接摆在任务卡操作行里（不在⋯菜单里）")
            check(page.locator('.task[data-id="D"] .acts .more').is_hidden(),
                  "已完成的视频没有失败项，不再显示⋯")
            calls.clear()
            ex.click()
            page.wait_for_timeout(250)
            check(any(c[0] == "extract_audio" and c[1].get("id") == "D" for c in calls),
                  "点外面的「提取音频」立刻发起提取")
            page.evaluate('''([r, e]) => { render([r, e]); }''', [busy[0], err])
            page.wait_for_timeout(150)
            more = page.locator('.task[data-id="E"] .acts .more')
            check(more.is_visible(), "失败任务有「⋯」")
            check(page.locator('.task[data-id="E"] .diagnose').is_hidden(),
                  "「复制诊断信息」收在卡片菜单里")
            more.click()
            page.wait_for_timeout(120)
            check(page.locator('.task[data-id="E"] .diagnose').is_visible(),
                  "点卡片「⋯」才看到诊断入口")
            page.evaluate('''() => {
              Object.defineProperty(navigator.clipboard, 'writeText', {configurable: true,
                value: async t => { window.__diag = t; }});
            }''')
            page.locator('.task[data-id="E"] .diagnose').click()
            page.wait_for_timeout(150)
            diag = page.evaluate("window.__diag || ''")
            check("平台：bilibili" in diag and "错误分类：network" in diag,
                  "复制诊断带平台和错误分类: %r" % diag)
            check("已复制诊断信息" in page.locator("#toast.on").inner_text(),
                  "复制诊断后有明确提示")

            # —— 6. 历史抽屉：空历史不摆「导出 / 清空」，有记录才出现；搜索无结果时底部保留 ——
            history["items"] = []
            page.locator("#openHist").click()
            page.locator("#histDrawer").wait_for(state="visible")
            page.wait_for_timeout(250)
            check("还没有下载记录" in page.locator("#histList").inner_text(),
                  "空历史只留一句空话")
            check(page.locator("#histFoot").is_hidden(), "空历史时底部「导出 / 清空」收起来")
            page.locator("#closeHist").click()
            page.wait_for_timeout(250)
            history["items"] = [
                {"title": "旧视频", "platform_name": "B站", "author": "某UP", "size": 1234567,
                 "done_at": 1731198000, "path": "C:/a.mp4"},
                {"title": "搜不到的关键词", "platform_name": "抖音", "author": "某人", "size": 2345,
                 "done_at": 1731198000, "path": "C:/b.mp4"},
            ]
            page.locator("#openHist").click()
            page.wait_for_timeout(300)
            check(page.locator("#histFoot").is_visible(), "有历史记录时底部按钮出现")
            check(page.locator("#clearHist").inner_text() == "清空下载历史…",
                  "清空按钮文案写明清的是历史，不删文件")
            page.locator("#clearHist").click()
            page.wait_for_timeout(100)
            check(page.locator("#clearHist").inner_text() == "再点一次确认清空"
                  and not any(c[0] == "history_clear" for c in calls),
                  "清空历史也要点两下确认")
            page.locator("#histQ").fill("旧视频")
            page.wait_for_timeout(400)
            check(page.locator("#histList .hitem").count() == 1 and page.locator("#histFoot").is_visible(),
                  "搜索过滤时底部仍可导出 / 清空")
            page.locator("#histQ").fill("绝对搜不到的内容")
            page.wait_for_timeout(400)
            check("没有匹配的下载记录" in page.locator("#histList").inner_text()
                  and page.locator("#histFoot").is_visible(),
                  "搜索无结果提示且底部不消失")
            page.locator("#closeHist").click()
            page.wait_for_timeout(250)

            # —— 7. 同步说明：长清单收成一行摘要，点开看详情 ——
            res = page.evaluate('''async () => {
              extInfo = {synced: true, exists: true, version: '1.2', disk_version: '1.2',
                last_sync: {at: 1731198000, ok: 1,
                  failed: [{name: '抖音', msg: '抖音 cookie 过期了'}], missing: [{name: 'B站'}]}};
              renderSyncNote();
              const box = $('#syncNote');
              const before = {text: box.textContent, open: box.classList.contains('open'),
                              more: box.querySelector('.more').textContent, hidden: box.hidden};
              box.click();
              await new Promise(r => setTimeout(r, 30));
              return {before, after: {open: box.classList.contains('open'),
                                      more: box.querySelector('.more').textContent}};
            }''')
            check(not res["before"]["hidden"] and "上次同步" in res["before"]["text"]
                  and "1 个没同步上" in res["before"]["text"],
                  "同步说明默认显示一行摘要: %r" % res["before"])
            check(res["before"]["more"] == "详情 ›" and not res["before"]["open"],
                  "摘要里有「详情 ›」入口且默认收着")
            check(res["after"]["open"] and res["after"]["more"] == "收起",
                  "点摘要展开同步详情")
            b.close()
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=5)
        except Exception:
            srv.kill()
        logf.close()
    print("全部通过：%d 项" % ok)


if __name__ == "__main__":
    main()
