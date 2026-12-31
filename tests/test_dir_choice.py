# -*- coding: utf-8 -*-
"""下载位置弹窗 + 「默认此位置」/「每次下载选位置」（离线回归）。

验证：
- 每个任务可以带自己的 out_dir，_run 优先用它，不影响全局下载目录；
- add_blocks 把整批 / 单块的 out_dir 落到任务上；
- 服务端默认 out_dir_ask=False，能通过 /api/config 保存，四个入队接口都接 out_dir；
- 界面有下载位置弹窗、文件夹小图标、默认此位置勾选，空态不再堆提示句。

跑法：python tests/test_dir_choice.py
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core  # noqa: E402

ok = 0


def check(cond, msg):
    global ok
    assert cond, msg
    ok += 1
    print("  OK", msg)


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


class FakeM:
    def __init__(self):
        self.calls = []
        self.seq = 0
        self.tasks = {}

    def next_batch(self):
        self.seq += 1
        return self.seq

    def add(self, url, batch=0, **kw):
        t = core.Task(str(self.seq), url, "bilibili", "B站", batch=batch)
        for k, v in kw.items():
            if v:
                setattr(t, k, v)
        return t, ""


def fake_run(chain, t, out_dir, progress, opt):
    progress(title="clip", author="")
    p = os.path.join(out_dir, "clip.mp4")
    with open(p, "wb") as f:
        f.write(b"x" * 64)
    return p


def main():
    print("=== 1. 单任务保存位置 ===")
    print("check add_blocks out_dir -> Task")
    seen = []

    class CapM(FakeM):
        def add(self, url, batch=0, **kw):
            seen.append(kw.get("out_dir", ""))
            return super().add(url, batch=batch, **kw)

    cm = CapM()
    core.add_blocks(cm, [{"text": "https://www.bilibili.com/video/BV1xx411c7mD"}],
                    out_dir="/tmp/batch")
    check(seen == ["/tmp/batch"], "整批指定的 out_dir 传给每条任务: %r" % seen)

    seen.clear()
    core.add_blocks(cm, [
        {"text": "https://www.bilibili.com/video/BV1ab411c7mX", "out_dir": "/tmp/one"},
        {"text": "https://www.bilibili.com/video/BV1cd411c7mZ"},
    ], out_dir="/tmp/batch2")
    check(seen == ["/tmp/one", "/tmp/batch2"], "单块 out_dir 优先，其余用整批的: %r" % seen)

    print("=== 2. _run 优先用任务自己的目录 ===")
    old_run, old_chain = core.engines.run, core.engines.chain_for
    core.engines.run = fake_run
    core.engines.chain_for = lambda p: []
    old_env = os.environ.get("VDL_DATA_DIR")
    try:
        with tempfile.TemporaryDirectory(prefix="vdl_dirc_") as root:
            os.environ["VDL_DATA_DIR"] = os.path.join(root, "data")
            out_a = os.path.join(root, "default_out")
            out_b = os.path.join(root, "chosen_out")
            os.makedirs(out_a)
            os.makedirs(out_b)
            m = core.Manager({"out_dir": out_a, "quality": "best", "author_dir": False})
            t1 = core.Task("1", "https://www.bilibili.com/video/BV1xx411c7mD",
                           "bilibili", "B站")
            t1.out_dir = out_b
            t1.duration = 3
            m._run(t1)
            check(t1.status == "done" and os.path.dirname(t1.filepath) == out_b,
                  "任务自带目录生效，不写进全局默认目录")
            check(not os.path.exists(os.path.join(out_a, "clip.mp4")),
                  "默认目录里没有这次的文件")
            t2 = core.Task("2", "https://www.bilibili.com/video/BV1ab411c7mX",
                           "bilibili", "B站")
            t2.duration = 3
            m._run(t2)
            check(os.path.dirname(t2.filepath) == out_a,
                  "任务没指定目录时照旧用全局设置")
    finally:
        core.engines.run, core.engines.chain_for = old_run, old_chain
        if old_env is None:
            os.environ.pop("VDL_DATA_DIR", None)
        else:
            os.environ["VDL_DATA_DIR"] = old_env

    print("=== 3. 服务端开关与入队接口 ===")
    server = read("server.py")
    check('"out_dir_ask": False' in server, "默认「默认此位置」开着（out_dir_ask=False）")
    check('CFG["out_dir_ask"] = bool(data["out_dir_ask"])' in server,
          "/api/config 能保存 out_dir_ask")
    check(server.count("out_dir=task_dir") >= 4, "四个入队接口都接任务级 out_dir")
    check("task_dir, derr = normalize_dir(data.get(\"out_dir\"))" in server,
          "任务级 out_dir 也会检查目录是否可写")

    print("=== 4. 界面与交互 ===")
    html = read("web/index.html")
    js = read("web/app.js")
    css = read("web/style.css")
    check('id="dirPop"' in html and 'id="dirPopPath"' in html and 'id="dirPopPick"' in html
          and 'id="dirDefault"' in html and 'id="closeDirPop"' in html,
          "下载位置弹窗结构齐全：路径、更改、默认此位置、关闭")
    check("默认此位置" in html and "每次下载前先选一次位置" in html,
          "弹窗写明勾选 / 不勾选分别怎么走")
    check("idle-dir" in js and "id=\\\"idleDir\\\"" in js.replace("'", '\\"')
          or 'id="idleDir"' in js,
          "空态生成下载位置入口")
    js_dir = js[js.index("function renderIdleTip"):js.index("function armedClick")]
    check("粘贴链接就开始下载" not in js_dir and "支持 B站" not in js_dir,
          "空态不再显示说明句")
    check("<svg" in js_dir and "idle-dir-p" in js_dir,
          "下载位置入口带文件夹小图标和当前路径")
    check("function openDirPop" in js and "openPicker(_dirPickBtn" in js
          and 'out_dir_ask: !want' in js,
          "点入口弹窗、改位置、切换默认此位置都接上了")
    check(js.count("out_dir: taskDir") >= 4 and js.count("out_dir_ask") >= 5,
          "入队前按「每次选位置」弹选择框，并把本次目录传给后端")
    check("cfg.out_dir_ask" in js and "dirPopPath" in js,
          "前端按配置回填弹窗和拦截下载")
    check("#dirPop" in js and '"#dirPop"' in js,
          "弹窗进统一的关闭 / 遮罩 / Esc 流程")
    check(".idle-tip .idle-dir-pill" in css and ".idle-dir-set" in css and ".dir-card" in css,
          "两段式入口胶囊（打开文件夹 + 设置）和弹窗样式都在")
    check('id="openDir"' not in html and "打开下载位置" not in html
          and "function openOutDir" in js and 'id="idleDirSet"' in js.replace("'", '\"')
          and 'id="dirPopOpen"' in html and ">打开目录</button>" in html and ">更改</button>" in html,
          "顶栏「打开下载位置」删掉并进空态胶囊左段，弹窗里是「打开目录」和「更改」")

    print("ALL PASS (%d)" % ok)


if __name__ == "__main__":
    main()
