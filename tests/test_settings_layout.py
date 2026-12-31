# -*- coding: utf-8 -*-
"""设置弹窗的尺寸 / 滚动条这件事。

背景：默认窗口（1220×880）里设置面板本来是要滚的，右边还常驻一条灰白
滚动条 —— 一打开就看见一道竖杠，用户明确说丑。这次改成：

  ① 面板放大到 700 宽、默认窗口下装得下全部内容，压根不用滚
  ② 滚动条平时全透明，只有滚的时候才浮出来（所以不能写 scrollbar-width /
     scrollbar-color —— Chromium 121+ 里它们会盖掉 ::-webkit-scrollbar）
  ③ 窗口矮/窄时先收起「支持网站」这块参考信息，而不是让面板滚起来
  ④ 真的溢出时，边缘那一行淡出收尾，不做硬切

这些都是样式表层面的事实，用静态断言看住，不用开浏览器。
跑法：python tests/test_settings_layout.py
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSS = open(os.path.join(ROOT, "web", "style.css"), encoding="utf-8").read()
JS = open(os.path.join(ROOT, "web", "app.js"), encoding="utf-8").read()
HTML = open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8").read()

OK, FAIL = [0], []


def check(cond, msg):
    if cond:
        OK[0] += 1
        print("  ok  " + msg)
    else:
        FAIL.append(msg)
        print("  FAIL " + msg)


def rule(sel, src=None):
    """取某条规则的大括号内容（第一条匹配）。"""
    src = src if src is not None else CSS
    m = re.search(re.escape(sel) + r"\s*\{([^}]*)\}", src)
    return m.group(1) if m else ""


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


print("== 面板尺寸：高度跟着内容走，不写死 ==")
set_card = norm(rule(".set-card"))
check("max-width: 700px" in set_card, "面板保持 700 宽")
check("min-height: min(748px, calc(100vh - 44px))" in set_card,
      "常用页按内容自动撑开，只给短页垫一个底")
check(re.search(r"(?<![-\w])height\s*:", set_card) is None,
      "没有固定 height —— 内容再多也自动长高，不靠下滑才看得全")
check("620px" not in set_card and "668px" not in set_card, "没有残留旧的固定高度")

print("== 滚动条：平时隐形，滚动才浮出来 ==")
body_rule = norm(rule(".drawer-body"))
check("scrollbar-width" not in body_rule and "scrollbar-color" not in body_rule,
      "没写 scrollbar-width / scrollbar-color（它们会盖掉 webkit 那套，透明就失效了）")

thumb = norm(rule(".drawer-body::-webkit-scrollbar-thumb"))
check("background: transparent" in thumb, "滚动条滑块默认全透明")
check("border: 3px solid transparent" in thumb and "background-clip: padding-box" in thumb,
      "滑块靠透明边框收成细条，不占宽度")
check(".drawer-body.is-scrolling::-webkit-scrollbar-thumb" in CSS, "滚动时才变色的那条规则在")
check("rgba(28, 25, 23, .17)" in CSS, "浮出来时是很淡的一层，不是灰白门框")
check("::-webkit-scrollbar-track" in CSS and "background: transparent" in norm(rule(".drawer-body::-webkit-scrollbar-track")),
      "滑轨透明，不会出现一条竖着的槽")

print("== 溢出时两端淡出，不做硬切 ==")
check(".drawer-body.fade-bot" in CSS and "mask-image" in CSS, "底部淡出规则在")
check(".drawer-body.fade-top.fade-bot" in CSS, "上下都溢出时两个淡出能叠在一起")
check("function syncDrawerFade" in JS, "有算「还有没有内容在下面」的函数")
check("fade-top" in JS and "fade-bot" in JS, "滚动时真的在切这两个类")
check("refreshDrawerFades()" in JS, "开面板 / 换页时会重算，类不会残留")
check(re.search(r"function showDrawer[\s\S]{0,400}refreshDrawerFades\(\)", JS) is not None,
      "showDrawer 里调了，第一次打开就是对的")
check(re.search(r"function setPane[\s\S]{0,400}refreshDrawerFades\(\)", JS) is not None,
      "换到高级页时也重算（那页内容短，不该留着淡出）")
check("ResizeObserver" in JS, "窗口拉大拉小时跟着重算")

print("== 窗口矮 / 窄：收支持网站，而不是让它滚 ==")
m = re.search(r"@media\s*\(max-height:\s*800px\),\s*\(max-width:\s*760px\)\s*\{([\s\S]*?)\n\}", CSS)
check(m is not None, "矮窗（800 以下）/ 窄窗那条媒体查询在")
if m:
    block = m.group(1)
    check("#supBox { display: none; }" in block, "这一档里把「支持网站」收起来")
    check("height:" not in block.replace("min-height:", ""), "不再把卡片钉死成一个矮高度")

m2 = re.search(r"@media\s*\(max-height:\s*800px\)\s*\{([\s\S]*?)\n\}", CSS)
check(m2 is not None, "矮窗的紧凑档（800）在")
if m2:
    block2 = m2.group(1)
    check(".set-card .set-body .row { padding: 5px 0; }" in block2, "紧凑档收行距")
    check(".drawer-foot.set-foot { padding: 8px 26px 10px; }" in block2, "紧凑档收底部按钮条")
    check(".set-card .set-body { padding-bottom: 4px; }" in block2,
          "紧凑档收底部内边距，600 高也能全露出来")

m3 = re.search(r"@media\s*\(max-height:\s*740px\)\s*\{([\s\S]*?)\n\}", CSS)
check(m3 is not None and ".set-note { display: none; }" in m3.group(1),
      "窗口压到 740 以下时说明小字收起，控件仍在一屏里")

# 顺序要紧：紧凑档的选择器必须比基础规则权重高（.drawer-foot / .acct-entry
# 的基础规则排在样式表更后面，同权重会被按顺序盖回去）
check(".drawer-foot.set-foot" in CSS and ".set-card .set-body .acct-entry" in CSS,
      "紧凑档规则用更高权重，不被后面出现的基础规则盖掉")

print("== 按作者分文件夹的开关不另占一行 ==")
check(".row-c.name-row { flex-direction: row;" in CSS, "文件名下拉和开关并排")
check(".row-c.name-row select { flex: 1 1 0;" in CSS, "下拉自动让位收缩，窄窗也不横向溢出")
check(".row-c.name-row .chip { flex: 0 0 auto; white-space: nowrap; }" in CSS, "开关不换行")
check('id="cfgAuthorDir"' in HTML and "name-row" in HTML, "开关放在文件名那一行里")
check(HTML.count('class="row-c chips"') == 1, "没有为开关多加一行独立的 chips 行")

print("== 别把别的弹窗带坏 ==")
check('id="drawer"' in HTML and "class=\"drawer-body set-body\"" in HTML, "设置页还是 set-body 那个容器")
check(".cms-card .drawer-body" in CSS, "影视接口自己的内边距没被顺手改掉")

print("\n=== %d 项通过，%d 项失败 ===" % (OK[0], len(FAIL)))
raise SystemExit(1 if FAIL else 0)
