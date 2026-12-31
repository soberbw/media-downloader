# -*- coding: utf-8 -*-
"""任务列表：暂停 / 继续按钮与「暂停全部 / 继续全部」真浏览器回归。

跑法：python tests/test_pause_ui.py
不联网、不真下载：/api/state 用接口桩，只验证界面按钮和发出去的请求。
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


def main():
    from playwright.sync_api import sync_playwright
    tmp = tempfile.mkdtemp(prefix="vdl_pause_ui_")
    srv, logf, port = start_srv(tmp)
    base = "http://127.0.0.1:%d" % port
    calls = []
    tasks = [
        {"id": "A", "status": "running", "title": "正在下载的视频", "url": "https://example.com/a",
         "platform": "bilibili", "platform_name": "B站", "percent": 42, "speed": 1.2,
         "size": 10485760, "stage": "下载中", "can_cancel": True, "can_pause": True},
        {"id": "B", "status": "paused", "title": "暂停中的视频", "url": "https://example.com/b",
         "platform": "bilibili", "platform_name": "B站", "percent": 37, "stage": "已暂停",
         "can_cancel": True, "can_pause": False},
        {"id": "C", "status": "error", "error_code": "interrupted", "title": "上次没下完",
         "url": "https://example.com/c", "platform": "bilibili", "platform_name": "B站",
         "error": "上次下载没完成", "stage": "下载中断", "can_cancel": True, "can_pause": False},
        {"id": "D", "status": "error", "error_code": "network", "title": "真失败",
         "url": "https://example.com/d", "platform": "bilibili", "platform_name": "B站",
         "error": "网络超时", "stage": "失败", "can_cancel": True, "can_pause": False},
    ]
    state = {"tasks": tasks, "config": {"out_dir": tmp}, "version": "test",
             "update": {}, "platforms": [], "mode": "browser"}

    def handler(route):
        if route.request.method == "POST":
            calls.append((route.request.url.split("/api/")[-1], route.request.post_data_json))
            route.fulfill(json={"ok": True, "count": 1})
        else:
            route.fulfill(json=state)

    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=EXE, headless=True)
            ctx = b.new_context(viewport={"width": 1180, "height": 860})
            page = ctx.new_page()
            page.route("**/api/**", handler)
            page.goto(base + "/", wait_until="domcontentloaded", timeout=30000)
            page.locator('.task[data-id="A"]').wait_for()
            check(page.locator('.task[data-id="A"] .pause').is_visible(),
                  "下载中的任务有「暂停」按钮")
            check(page.locator('.task[data-id="B"]').get_attribute("class").find("paused") >= 0,
                  "暂停任务卡片带 paused 样式")
            check("已暂停" in page.locator('.task[data-id="B"] .status').inner_text()
                  and "37.0%" in page.locator('.task[data-id="B"] .status').inner_text(),
                  "暂停任务显示已暂停和保留的进度")
            check(page.locator('.task[data-id="B"] .retry').inner_text() == "继续下载"
                  and page.locator('.task[data-id="C"] .retry').inner_text() == "继续下载"
                  and page.locator('.task[data-id="D"] .retry').inner_text() == "重试",
                  "暂停 / 中断显示「继续下载」，真失败显示「重试」")
            check(page.locator('#resumeAll').is_visible()
                  and page.locator('#resumeAll').inner_text() == "继续全部 2",
                  "「继续全部」只数暂停 + 中断（2 条）")
            check(page.locator('#pauseAll').is_visible()
                  and not page.locator('#pauseAll').is_disabled(),
                  "有在下的任务时「暂停全部」可点")
            page.locator('#taskMore').click()
            page.wait_for_timeout(120)
            check(page.locator('#retryFailed').is_visible()
                  and page.locator('#retryFailed').inner_text() == "重试失败 1",
                  "「重试失败」在「⋯」菜单里，只数真失败，不把中断算进去")
            page.locator('#taskMore').click()
            page.wait_for_timeout(100)

            page.locator('.task[data-id="A"] .pause').click()
            page.wait_for_timeout(150)
            check(any(c[0] == "pause" and c[1] == {"id": "A"} for c in calls),
                  "点单条暂停发 /api/pause {id}")

            calls.clear()
            page.locator('#pauseAll').click()
            page.wait_for_timeout(150)
            check(any(c[0] == "pause_all" for c in calls), "点「暂停全部」发 /api/pause_all")
            check("暂停" in page.locator('#toast.on').inner_text()
                  and "下次打开" in page.locator('#toast.on').inner_text(),
                  "暂停提示说明进度保留、下次打开可继续")

            # 点完暂停后页面刷新为暂停态
            state["tasks"] = [dict(tasks[0], status="paused", stage="已暂停", can_pause=False),
                              dict(tasks[1], status="paused", stage="已暂停", can_pause=False),
                              tasks[2], tasks[3]]
            page.evaluate("poll()")
            page.locator('.task[data-id="A"].paused').wait_for()
            check(page.locator('#pauseAll').is_disabled(), "全部暂停后「暂停全部」变灰")
            check(page.locator('#resumeAll').inner_text() == "继续全部 3",
                  "「继续全部」变成 3 条（含刚暂停的）")
            # 「进行中」筛选里也能看到暂停的任务
            page.locator('#filters [data-f="live"]').click()
            page.wait_for_timeout(100)
            shown = page.evaluate('''() => [...document.querySelectorAll('#tasks .task:not([hidden])')].map(e => e.dataset.id)''')
            check(shown == ["A", "B"], "「进行中」筛选包含已暂停的任务: %r" % (shown,))
            page.locator('#filters [data-f="all"]').click()

            calls.clear()
            page.locator('.task[data-id="B"] .retry').click()
            page.wait_for_timeout(150)
            check(any(c[0] == "retry" and c[1] == {"id": "B"} for c in calls),
                  "点暂停卡片的「继续下载」发 /api/retry {id}")

            calls.clear()
            page.locator('#resumeAll').click()
            page.wait_for_timeout(150)
            check(any(c[0] == "resume_all" for c in calls), "点「继续全部」发 /api/resume_all")
            check("已继续" in page.locator('#toast.on').inner_text(), "继续全部有明确提示")

            # 暂停中的任务可以取消
            calls.clear()
            page.locator('.task[data-id="B"] .cancel').click()
            page.wait_for_timeout(150)
            check(any(c[0] == "cancel" and c[1] == {"id": "B"} for c in calls),
                  "暂停中的任务可以取消")

            # 设置里的去重规则说明
            page.locator('#openSet').click()
            page.locator('#dedupeNote').wait_for()
            note = page.locator('#dedupeNote').inner_text()
            tip = page.locator('#dedupeNote').get_attribute("title") or ""
            check("自动去重" in note and "自动跳过" in tip and "文件被删除后" in tip
                  and "重新下载" in tip,
                  "设置里写明去重规则（一句摘要 + 悬停看完整说明：已有文件自动跳过，删除后会重下）")

            # 窄窗也不溢出
            page.set_viewport_size({"width": 420, "height": 700})
            page.locator('#closeSet').click()
            page.wait_for_timeout(300)
            box = page.locator('.lh-right').bounding_box()
            vw = page.viewport_size["width"]
            check(box and box["x"] >= 0 and box["x"] + box["width"] <= vw + 1,
                  "窄窗下任务头按钮不溢出: %r" % (box,))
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
