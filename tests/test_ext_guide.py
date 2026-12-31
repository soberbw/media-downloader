# -*- coding: utf-8 -*-
"""扩展安装引导回归：拖文件夹 + 图文三步（不依赖服务和浏览器）。

跑法：python tests/test_ext_guide.py
"""
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import login  # noqa: E402

ok = 0


def log(*a):
    print(*a, flush=True)


def check(cond, msg):
    global ok
    assert cond, msg
    ok += 1
    log("  OK", msg)


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


log("=== 1. 图文三步 ===")
html = read("web/index.html")
panel = html[html.index('id="acctDrawer"'):html.index('id="histDrawer"')]
how = panel[panel.index('id="extHow"'):panel.index('id="logins"')]
check(how.count('class="gstep"') == 3, "三步各有一张卡片")
check(how.count('class="gpic"') == 3, "三步各有一张图")
check(how.count("<svg") <= 1, "图是成品示意图（只有折叠箭头一个内联 svg）")
for _i in (1, 2, 3):
    check('src="/img/guide-%d.webp"' % _i in how, "第 %d 步用自己的那张示意图" % _i)
check("ext-step1" not in how, "「点按钮」不再是第一步（按钮就在上面，点了才看到这页）")
check("data-full" not in how, "图本身就是整张示意图，点开不再换成另一张")
# 三张图必须是三张不同的图：第 2、3 步以前共用一张整页截图，点开一模一样
check('guide-2.webp' in how.split('class="gstep"')[2] and 'guide-3.webp' in how.split('class="gstep"')[3],
      "第 2 步是「开发者模式」，第 3 步是「加载未打包」，各画各的")
_gpic = {}
for _i in (1, 2, 3):
    _p = os.path.join(ROOT, "web", "img", "guide-%d.webp" % _i)
    check(os.path.isfile(_p), "示意图 guide-%d.webp 在包里" % _i)
    _b = open(_p, "rb").read() if os.path.isfile(_p) else b""
    check(_b[:4] == b"RIFF" and _b[8:12] == b"WEBP" and 20000 <= len(_b) <= 150000,
          "guide-%d.webp 是压缩后的 WebP（%d KB，原尺寸 1440×810）" % (_i, len(_b) // 1024))
    _gpic[_i] = _b
check(len(set(_gpic.values())) == 3, "三张图内容互不相同（不再重复）")
check(html.count('src="/img/guide-1.webp" width="1440" height="810"') == 1
      and html.count('src="/img/guide-2.webp" width="1440" height="810"') == 2
      and html.count('src="/img/guide-3.webp" width="1440" height="810"') == 2,
      "三张图在教程和安装弹窗里共 5 处引用，尺寸统一 1440×810")
check("管理扩展程序" in how.split('class="gstep"')[1]
      and "开发者模式" in how.split('class="gstep"')[2]
      and "加载未打包的扩展程序" in how.split('class="gstep"')[3],
      "第 1 步讲菜单「扩展程序 → 管理扩展程序」，第 2 步开发者模式，第 3 步加载未打包")
for _i in (1, 2, 3):
    check(not os.path.isfile(os.path.join(ROOT, "web", "img", "guide-%d.svg" % _i)),
          "旧的矢量 guide-%d.svg 已换掉" % _i)
# 旧的糊截图（小缩图被放大）/ 重复整页图已经不用了，别留在包里
for _n in ("ext-step2", "ext-step3", "ext-step4", "ext-page", "ext-page-menu"):
    check(not os.path.isfile(os.path.join(ROOT, "web", "img", _n + ".png")),
          "旧截图 %s.png 已移出包" % _n)
check("egToggle" in how and "egBody" in how,
      "怎么装可折叠：默认收起，点一下展开")
check("aria-expanded" in how, "折叠按钮带 aria-expanded 可达性标记")
check("看步骤" in how and "eg-go" in how and "3 步图解" in how,
      "折叠条写明「看步骤」并带步骤数，一眼看得出能点")
check("eg-m-open" in how and "eg-m-close" in how and "收起" in how,
      "展开后胶囊换成「收起」，仍可折回")
check("点开看" not in how, "没有「点开看四步」这种已经点开还让人点的字")
check(how.index("管理扩展程序") < how.index("开发者模式") < how.index("加载未打包"),
      "顺序是：进扩展页 → 开发者模式 → 加载文件夹")
check("地址栏" not in how, "全程不教往浏览器地址栏里粘东西")
_steps = how.split('class="gstep"')          # [前缀, 第1步, 第2步, 第3步]
check("粘贴" not in _steps[1] and "Ctrl" not in _steps[1],
      "第一步只走浏览器菜单，不提复制粘贴")
check("粘贴" in _steps[3] and "Ctrl+V" in _steps[3],
      "第三步说了在加载弹窗里粘贴（Ctrl+V）地址直达")
check("选中刚才那个扩展文件夹" in how, "说的是刚选中的那个文件夹，不用记英文目录名")
check("加载未打包的扩展程序" in how, "按钮名用新版 Chrome 的叫法")
check("旧版叫" in how and "加载已解压" in how, "老版本叫法也给了，免得找不到")
check("开发者模式" in how and "右上角" in how, "说清了开发者模式在右上角")
check("管理扩展程序" in how or "扩展程序" in how, "给了从浏览器菜单进扩展页的另一条路")
check("左上角" in how, "说清了加载按钮在左上角")
check(".crx" not in how and "zip" not in how.lower() and "改后缀" not in how,
      "没让人去拖 Chrome 已拒收的 crx / 压缩包")
check("一键安装（30 秒）" in panel and 'id="btnExtSetup"' in panel,
      "账号面板按钮统一叫「一键安装（30 秒）」，和首页横幅同一个名字")
check('id="extFolder"' not in how and 'id="extPage"' not in how,
      "点不开的「只开文件夹 / 只开安装页」已删掉")
check("ext-acts small" not in how, "没有残留的次要按钮行")
check("<p" not in how.replace("<path", ""), "没有说明段落 <p>")
FLUFF = ["不上传", "只读取", "只发到本机", "127.0.0.1", "无痕窗口",
         "不用管", "一次就够", "更省事", "什么都不用做"]
check(not [w for w in FLUFF if w in panel], "账号面板没混进废话")

css = read("web/style.css")
check(".gsteps" in css and ".gpic" in css and ".gt" in css, "图文样式已落地")
check(".ext-guide" in css and ".eg-h" in css, "常驻的「怎么装」标题有自己的样式")
check(".ext-guide[hidden]" in css and ".eg-go" in css, "装好后整块能藏起来（flex 会吃掉 [hidden]）；展开胶囊有样式")
eg_css = css[css.index(".eg-h {"):css.index(".eg-body {")]
check("border: 1px solid var(--line)" in eg_css and "background: #fbfaf9" in eg_css,
      "折叠条是整条描边浅底的按钮，不是灰色小字")
check("color: #1c1917" in eg_css and "#a8a29e" not in eg_css.split(".eg-go")[0],
      "主文案用深色，不再淡成提示文字")
check('.eg-h[aria-expanded="true"] .eg-m-open { display: none; }' in css,
      "展开后「看步骤」换「收起」靠 aria-expanded 联动")

js = read("web/app.js")
check("toast(r.msg" in js, "一键按钮原样显示服务端给的下一步")
check('$("#extPage")' not in js and '$("#extFolder")' not in js,
      "前端不再绑定那两个点不开的按钮")
check("在浏览器右上角点" in how and "管理扩展程序" in how,
      "第一步写清了怎么进扩展页")

log("=== 2. 一键装 = 选中文件夹 + 复制地址 ===")
tmp = tempfile.mkdtemp(prefix="extguide_")
real_ext, real_popen, real_platform = login.EXT_DIR, login.subprocess.Popen, sys.platform
real_copy = login.copy_to_clipboard
real_native = login._win_show_in_folder
real_openb = login._open_browser_window
saved_noopen = os.environ.pop("VDL_NO_OPEN", None)
calls, copied, opened = [], [], []
try:
    login.EXT_DIR = tmp
    login._win_show_in_folder = lambda t: False      # 这里测命令行兜底分支
    login.subprocess.Popen = lambda args, *a, **k: calls.append(args if isinstance(args, str) else list(args))
    login.copy_to_clipboard = lambda t: (copied.append(t), True)[1]
    login._open_browser_window = lambda: (opened.append(1), True)[1]

    sys.platform = "win32"
    okw, _ = login.open_ext_dir()
    last = calls[-1]
    check(okw and isinstance(last, str) and last.startswith('explorer.exe /select,"')
          and last.endswith('"'),
          "Windows 用整串 explorer /select,\"路径\" 选中文件夹本身（列表传参会多开窗口）")

    oks, msgs = login.setup_ext()
    check(oks and "文件夹已选中" in msgs, "一键装把文件夹选中")
    check("扩展程序" in msgs and "管理扩展程序" in msgs,
          "下一步给的是浏览器菜单那条路")
    check("地址已复制" in msgs and "粘贴" in msgs and "Ctrl+V" in msgs,
          "顺手复制地址，提示在加载弹窗里粘贴（Ctrl+V）直达")
    check(copied and os.path.normpath(copied[-1]) == os.path.normpath(tmp),
          "放进剪贴板的就是扩展文件夹的路径")
    check(len(calls) == 2, "只开文件管理器：不弹浏览器")
    check(hasattr(login, "copy_to_clipboard") and not hasattr(login, "open_ext_page"),
          "复制的是文件夹地址，不自动开安装页（chrome:// 外部程序打不开）")
    check(not login.open_in_default_browser("chrome://extensions/")[0],
          "系统关联入口仍然挡住内部页地址")

    login.copy_to_clipboard = lambda t: False
    okf, msgf = login.setup_ext()
    check(okf and "地址已复制" not in msgf and "管理扩展程序" in msgf,
          "复制失败时不假称已复制，仍指路浏览器菜单")
    login.copy_to_clipboard = lambda t: (copied.append(t), True)[1]

    sys.platform = "darwin"
    okm, _ = login.open_ext_dir()
    check(okm and calls[-1][0] == "open" and calls[-1][1] == "-R",
          "Mac 用 Finder 的 open -R 选中文件夹本身")
    oksm, msgm = login.setup_ext()
    check(oksm and "Cmd+V" in msgm, "Mac 上提示用 Cmd+V 粘贴")

    sys.platform = "linux"
    okl, _ = login.open_ext_dir()
    check(okl and calls[-1][0] == "xdg-open", "Linux 退回打开上级目录，不报错")

    login.EXT_DIR = tmp + "/nope"
    bad, msg = login.setup_ext()
    check(not bad and "没找到扩展文件夹" in msg, "文件夹不在时说清原因，不假装成功")

    os.environ["VDL_NO_OPEN"] = "1"
    login.EXT_DIR = tmp
    n = len(calls)
    okq, _ = login.setup_ext()
    check(okq and len(calls) == n, "测试环境下不会真弹文件管理器")

    # 3 步引导里的单步动作：url = 复制扩展页地址 + 开浏览器新窗口
    os.environ.pop("VDL_NO_OPEN", None)
    copied.clear()
    opened.clear()
    oku, msgu = login.setup_ext("url")
    check(oku and copied and copied[-1] == "chrome://extensions",
          "step=url：复制的是 chrome://extensions")
    check("扩展页地址已复制" in msgu and "Ctrl+V" in msgu and "回车" in msgu,
          "step=url：说清地址已复制，粘贴回车就到")
    check(len(opened) == 1, "step=url：顺手打开浏览器新窗口，省得用户自己切")
    okd, msgd = login.setup_ext("dir")
    check(okd and copied and os.path.normpath(copied[-1]) == os.path.normpath(tmp),
          "step=dir：只复制扩展文件夹路径，不动文件管理器")
    check("加载已解压" in msgd and "粘贴" in msgd, "step=dir：说清粘在哪个弹窗里")
    okshow, msgshow = login.setup_ext("show")
    check(okshow and "已选中扩展文件夹" in msgshow, "step=show：在文件夹里选中扩展目录")
    login._open_browser_window = lambda: False
    oku2, msgu2 = login.setup_ext("url")
    check(oku2 and "切到浏览器" in msgu2, "开不了浏览器窗口时不假称开了，改说「切到浏览器」")

    # 打开浏览器新窗口：只对 Chromium 系默认浏览器做，VDL_NO_OPEN 时不动
    login._open_browser_window = real_openb           # 换回真实现
    real_db = login.default_browser
    login.default_browser = lambda: {"exe": "C:/Program Files/Google/Chrome/Application/chrome.exe",
                                     "chromium": True}
    os.environ["VDL_NO_OPEN"] = "1"
    check(login._open_browser_window() is True, "VDL_NO_OPEN 下不真弹窗、仍报成功")
    login.default_browser = lambda: {"exe": "/usr/bin/firefox", "chromium": False}
    os.environ.pop("VDL_NO_OPEN", None)
    check(login._open_browser_window() is False, "默认浏览器不是 Chromium 时就不开")
    login.default_browser = real_db
finally:
    login.EXT_DIR, login.subprocess.Popen = real_ext, real_popen
    login._win_show_in_folder = real_native
    login.copy_to_clipboard = real_copy
    login._open_browser_window = real_openb
    sys.platform = real_platform
    if saved_noopen is None:
        os.environ.pop("VDL_NO_OPEN", None)
    else:
        os.environ["VDL_NO_OPEN"] = saved_noopen
    shutil.rmtree(tmp, ignore_errors=True)

log("=== 2b. 首页横幅 + 3 步引导弹窗（提醒明显点） ===")
banner = html[html.index('id="extBanner"'):html.index('class="tabs"')]
check('id="extBanner"' in html and 'class="ext-banner"' in html,
      "首页顶部有「还没装小助手」的横幅")
check("一键安装" in banner and 'id="ebGo"' in banner,
      "横幅上直接有一键安装按钮")
check("还差一步" in banner and "只需一次" in banner,
      "横幅一句话说清：只差这一步、装一次就好")
check('id="ebX"' in banner and "先不装" in banner,
      "可以先不装（本次会话隐藏，不打扰）")
check('id="setDot"' in html and "设置" in html[:html.index('id="setDot"')][-200:],
      "设置按钮上带提醒红点，横幅关了也还能看见")
check(".ext-banner[hidden] { display: none; }" in css
      and ".icon-btn .dot[hidden] { display: none; }" in css,
      "横幅 / 红点靠 hidden 能真的藏住（不被 flex/宽度样式吃掉）")
gstart = html.index('id="extGuide"')
guide = html[gstart:html.index('class="toast"')]
check(guide.count("egs-row") == 3, "引导弹窗是 3 步：开扩展页 → 开发者模式 → 加载已解压")
for _id in ("egUrl", "egDir", "egShow", "egDone", "egOk", "egWait", "closeGuide"):
    check('id="%s"' % _id in guide, "引导弹窗有 #%s" % _id)
check("复制扩展页地址并打开浏览器" in guide and "复制扩展文件夹路径" in guide,
      "每步都有能一键完成的按钮，少让用户敲路径")
check("自动变成「已连接」" in guide and "不用再点别的" in guide,
      "底部说清装好会自动认出来，不用手动点确认")
check('id="egPic2" src="/img/guide-2.webp"' in guide and 'id="egPic3" src="/img/guide-3.webp"' in guide,
      "引导弹窗里的两张图也换成同一套清晰的示意图（第 2、3 步不再共用一张图）")
check("加载已解压的扩展程序" in guide and "开发者模式" in guide,
      "步骤里连按钮 / 开关的准确名字都给了")
check(".egs-card" in css and ".ext-banner" in css and ".icon-btn .dot" in css,
      "横幅 / 红点 / 引导弹窗样式都在")
check("#extGuide" in js, "前端接上了引导弹窗")
check("closeAllDrawers(true)" in js and '"#tipDrawer", "#extGuide"' in js,
      "#extGuide 进统一的打开 / 关闭 / 点遮罩关闭流程")
check("EXT_HIDE_KEY" in js and "sessionStorage" in js,
      "「先不装」只在本次会话隐藏，下次打开还会提醒")
check("extBannerReady" in js and "2500" in js,
      "横幅等 2.5 秒再出现：装过的人不会被误闪一下")
check("renderExtBanner" in js and "syncExtGuide" in js and "openExtGuide" in js,
      "横幅 / 引导弹窗的状态函数都在")
check('msg.type === "apphello"' in read("browser-extension/background.js"),
      "扩展后台收到软件界面的招呼就立刻探活")

log("=== 2c. 扩展探活刷新「最近见过」 ===")
real_rep = dict(login._EXT_REPORT)
real_seen = dict(login._EXT_SEEN_SAVED)
real_save = login._save_ext_report
try:
    login._save_ext_report = lambda: None            # 不碰真实的数据文件
    login._EXT_REPORT.update(version="1.2.11", platforms=[], at=0)
    login._EXT_SEEN_SAVED["at"] = 0
    login.note_ext_seen()
    check(login._EXT_REPORT["at"] > 0, "探活一次就刷新 last seen")
    info = login.extension_info()
    check(info["known"] is True and info["seen_at"] == login._EXT_REPORT["at"],
          "extension_info().known 立刻变真：首页横幅不冤枉装过的老用户")
finally:
    login._EXT_REPORT.clear()
    login._EXT_REPORT.update(real_rep)
    login._EXT_SEEN_SAVED.clear()
    login._EXT_SEEN_SAVED.update(real_seen)
    login._save_ext_report = real_save

log("=== 3. 扩展本体没被动过 ===")
import json  # noqa: E402
m = json.loads(read("browser-extension/manifest.json"))
check(m["manifest_version"] == 3, "还是 MV3（Chrome 已不收 MV2）")
check(os.path.isfile(os.path.join(ROOT, "browser-extension", "manifest.json")),
      "随包扩展目录完整，拖的就是它")

log("\n全部通过：%d 项" % ok)
