# -*- coding: utf-8 -*-
"""常驻后台（关窗口缩托盘）+ 无感自动更新的接线回归。

跑法：python tests/test_background_tray.py
不启动 Electron、不联网：起一个隔离服务测配置/接口，其余用静态断言 + 语法检查看住桌面壳接线。
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OP = urllib.request.build_opener(urllib.request.ProxyHandler({}))
OK = [0]
FAIL = []


def check(cond, msg):
    if cond:
        OK[0] += 1
        print("  ok " + msg, flush=True)
    else:
        FAIL.append(msg)
        print("  FAIL " + msg, flush=True)


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def get_json(url, timeout=6):
    with OP.open(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def post_json(url, obj=None, timeout=8):
    req = urllib.request.Request(
        url, data=json.dumps(obj or {}).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json"})
    with OP.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def wait_port(pf, limit=40):
    for _ in range(int(limit / 0.15)):
        try:
            v = open(pf, encoding="utf-8").read().strip()
            if v:
                return int(v)
        except (OSError, ValueError):
            pass
        time.sleep(0.15)
    return 0


print("=== 1. 默认配置与设置接口 ===")
server_src = read("server.py")
check('"background": True' in server_src, "默认常驻后台（关窗口缩托盘）")
check('if "background" in data:' in server_src and 'CFG["background"] = bool(data["background"])' in server_src,
      "设置接口能保存 background 开关")

tmp = tempfile.mkdtemp(prefix="vdl_bg_")
env = os.environ.copy()
env.update({"VDL_FORCE_NEW": "1", "VDL_NO_OPEN": "1",
            "VDL_NO_AUTO_UPDATE": "1", "VDL_DATA_DIR": tmp})
pf = os.path.join(tmp, "port.txt")
env["VDL_PORT_FILE"] = pf
logf = open(os.path.join(tmp, "srv.log"), "wb")
srv = subprocess.Popen([sys.executable, "server.py", "none"], cwd=ROOT, env=env,
                       stdout=logf, stderr=subprocess.STDOUT)
try:
    port = wait_port(pf)
    check(bool(port), "隔离服务起来了（端口 %s）" % port)
    if port:
        base = "http://127.0.0.1:%d" % port
        st = get_json(base + "/api/state")
        cfg0 = st.get("config") or {}
        check(cfg0.get("background") is True, "新装 / 老配置读出来默认是开")
        check(cfg0.get("auto_update") is not False, "自动更新默认开着")

        r1 = post_json(base + "/api/config", {"background": False})
        check(r1.get("ok") and (r1.get("config") or {}).get("background") is False,
              "关掉常驻后台立即生效")
        saved = json.loads(open(os.path.join(tmp, "config.json"), encoding="utf-8").read())
        check(saved.get("background") is False, "写进了 config.json，重启后桌面壳能直接读")
        r2 = post_json(base + "/api/config", {"background": True})
        check(r2.get("ok") and (r2.get("config") or {}).get("background") is True,
              "重新打开常驻后台也立即生效")

        w1 = post_json(base + "/api/winstate", {"hidden": True})
        check(w1.get("ok") and w1.get("hidden") is True, "/api/winstate 能收下「窗口缩起来了」")
        w2 = post_json(base + "/api/winstate", {"hidden": False})
        check(w2.get("ok") and w2.get("hidden") is False, "再报「窗口回来了」也正常")
finally:
    try:
        srv.terminate()
    except Exception:
        pass
    try:
        srv.wait(timeout=5)
    except Exception:
        srv.kill()
    logf.close()

print("=== 2. 缩到后台时不必再等十分钟安静期 ===")
check("_WIN_HIDDEN = [False]" in server_src, "服务端记着窗口是不是缩在后台")
ready = server_src[server_src.index("def _ready_to_apply"):server_src.index("def _apply_on_quit")]
check("_WIN_HIDDEN[0]" in ready, "_ready_to_apply 看窗口状态")
check("/api/winstate" in server_src and "_WIN_HIDDEN[0] = bool(data.get(\"hidden\"))" in server_src,
      "接口收到后更新窗口状态")

probe = r'''
import os, sys, time
sys.path.insert(0, r"{root}")
import server
server._UPD_PREPARED = {{"version": "9.9.9", "at": time.time()}}
server._UPD["state"] = "waiting"
server._LAST_USER[0] = time.time()          # 刚碰过鼠标，安静期没到
server._WIN_HIDDEN[0] = False
a = server._ready_to_apply()
server._WIN_HIDDEN[0] = True
b = server._ready_to_apply()
print("READY", a is None, b is not None)
'''.format(root=ROOT)
env2 = os.environ.copy()
env2["VDL_DATA_DIR"] = tmp
pr = subprocess.run([sys.executable, "-c", probe], cwd=ROOT, env=env2,
                    capture_output=True, text=True)
check("READY True True" in pr.stdout,
      "窗口缩起来且没任务时立刻可装，窗口在人面前仍等安静期 (%s)" % (pr.stdout.strip() or pr.stderr.strip()[-120:]))

print("=== 3. 无感自动更新：开关随时生效，换版后窗口能自己接回 ===")
check("CFG.get(\"auto_update\", True)\n        and os.environ.get(\"VDL_NO_AUTO_UPDATE\")" not in server_src,
      "启动时不再因为开关关着就不起后台检查线程（运行中打开也能用）")
loop = server_src[server_src.index("def _auto_check_loop"):server_src.index("def _update_worker")]
check("if CFG.get(\"auto_update\", True):" in loop, "检查线程每轮现读开关")
check("start_update()" in server_src[server_src.index('elif p == "/api/config"'):server_src.index('elif p == "/api/extract_audio"')],
      "运行中重新打开自动更新会立刻查一次")
check("def _silent_restart_mark" in server_src and ".silent-restart" in server_src
      and "if relaunch:" in server_src, "换版重启前留便签，告诉桌面壳这是无感重启")

main_js = read("electron/main.js")
check("Tray" in main_js and "Menu.buildFromTemplate" in main_js, "桌面壳有托盘图标和菜单")
check("'打开主界面'" in main_js and "label: '退出'" in main_js, "托盘菜单有「打开主界面」和「退出」")
check("win.on('close'" in main_js and "e.preventDefault();" in main_js and "win.hide();" in main_js,
      "开了常驻后台，点 × 只是隐藏窗口不退出")
check("if (quitting) return;" in main_js and "backgroundRun || closeAction === 'tray'" in main_js,
      "真退出 / 没开常驻后台时关闭照常放行")
check("askCloseWithTasks" in main_js and "缩到后台继续" in main_js and "仍然退出" in main_js
      and "记住我的选择" in main_js,
      "有任务没下完时关窗先问一句：缩到后台继续 / 仍然退出，可记住选择")
check("app.on('before-quit'" in main_js and "quitting = true" in main_js,
      "系统退出 / 托盘退出不会被「隐藏窗口」拦住")
check("cfg0.background !== false" in main_js,
      "壳启动就读配置，关得快也记得上次的常驻设置")
check("ipcMain.on('bg:set'" in main_js and "ipcMain.on('app:quit'" in main_js,
      "设置里改开关 / 点彻底退出都能到桌面壳")
check("tellServer('/api/winstate'" in main_js and "win.on('minimize'" in main_js,
      "最小化 / 缩托盘会告诉服务端，自动更新挑这时机")
check("second-instance" in main_js and "silentRestart" in main_js and "readRestartMark()" in main_js,
      "更新拉起的第二个进程不会把旧窗口晾在断掉的页面上")
check("win.webContents.reload()" in main_js and "win.loadURL(u)" in main_js,
      "无感重启后把现有窗口切到新服务（同端口则重载）")
check("ipcMain.on('app:recover'" in main_js and "recoverPage" in main_js
      and "/api/ping" in main_js, "服务换版期间页面断线后，壳会盯着新服务起来再接回")
check("requestSingleInstanceLock" in main_js and "createWindow(); return;" in main_js,
      "单实例锁和空壳重建的旧保障还在")
check("render-process-gone" in main_js and "did-fail-load" in main_js and "unresponsive" in main_js,
      "页面加载失败 / 渲染进程崩溃 / 无响应都会自动重连重载，不再停在米黄空窗")
check("pageStuck" in main_js and "if (pageStuck)" in main_js and "    showMain();\n" in main_js,
      "空窗时再点桌面图标：先把窗口顶到前面，再把页面接回来（不只是 focus 空窗）")

pre = read("electron/preload.js")
check("setBackground" in pre and "quit: () => ipcRenderer.send('app:quit')" in pre
      and "recover" in pre, "preload 把常驻后台 / 退出 / 重连接口交给页面")

print("=== 4. 设置界面（高级 → 退出） ===")
html = read("web/index.html")
main_pane = html[html.index('id="setMain"'):html.index('id="setAdv"')]
adv_pane = html[html.index('id="setAdv"'):html.index('class="drawer-foot set-foot"')]
check('id="cfgBackground"' in main_pane and "关窗口后常驻后台" in main_pane,
      "「关窗口后常驻后台」挪到常用页（日常偏好，不是高级功能）")
check('id="bgRow" hidden' in main_pane and 'id="bgChip"' in main_pane,
      "整行默认藏着（浏览器里不摆），桌面壳里才露出来")
check('id="quitGrp"' in adv_pane and 'id="quitHint"' in adv_pane and 'id="quitApp"' in adv_pane,
      "高级页「退出」只留彻底退出（和状态说明）")

app_js = read("web/app.js")
check("cfg.background" in app_js and "#cfgBackground" in app_js, "设置面板回填常驻后台开关")
check("appControls.setBackground" in app_js, "勾选后立刻同步给桌面壳")
check("关窗口后缩到右下角托盘继续下载" in app_js, "打开后说明改成「缩到托盘继续下载」")
check("appControls.quit" in app_js, "「彻底退出」优先走桌面壳（托盘一起收掉）")
check("pollFails" in app_js and "appControls.recover" in app_js,
      "轮询连续失败时请桌面壳把窗口接回新服务")
check("/api/winstate" in app_js and "visibilitychange" in app_js,
      "浏览器模式也会上报最小化状态")

css = read("web/style.css")
check(".chip[hidden] { display: none; }" in css and ".row-c .bg-chip" in css,
      "开关隐藏样式和高级页布局样式都在")

print("=== 5. 语法 ===")
for rel in ("electron/main.js", "electron/preload.js", "web/app.js"):
    r = subprocess.run(["node", "--check", os.path.join(ROOT, rel)],
                       capture_output=True, text=True)
    check(r.returncode == 0, "%s 语法正确 %s" % (rel, r.stderr.strip()[:100]))

print("\n通过 %d 项，失败 %d 项" % (OK[0], len(FAIL)))
if FAIL:
    for f in FAIL:
        print("  - " + f)
    sys.exit(1)
