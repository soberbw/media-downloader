# -*- coding: utf-8 -*-
"""按作者归档：下好的作品归到「下载目录 / 作者名 /」里。

纯逻辑（不联网、不下载）：打桩 engines.run 在 out_dir 里放个假文件，
看 Manager._run 收尾后文件落在哪。跑法：python tests/test_author_dir.py
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core

ok = 0


def check(cond, msg):
    global ok
    assert cond, msg
    ok += 1
    print("  OK", msg)


def fake_run(chain, t, out_dir, progress, opt):
    """在 out_dir 根下写出假成品，模拟真实引擎（真实引擎不知道作者文件夹这回事）。"""
    author = getattr(t, "_author", "")
    progress(title="视频标题", author=author)
    if getattr(t, "_images", False):
        folder = os.path.join(out_dir, "图文标题 - %s（图集）" % (author or "作者"))
        os.makedirs(folder, exist_ok=True)
        files = []
        for i in (1, 2):
            p = os.path.join(folder, "图%d.jpg" % i)
            with open(p, "wb") as f:
                f.write(b"\xff\xd8" + b"x" * 32)
            files.append({"name": os.path.basename(p), "size": os.path.getsize(p)})
        return folder, files
    name = getattr(t, "_name", "视频标题")
    path = os.path.join(out_dir, name + ".mp4")
    with open(path, "wb") as f:
        f.write(b"\x00" * 64)
    if getattr(t, "_sidecar", False):
        with open(os.path.join(out_dir, name + ".txt"), "w", encoding="utf-8") as f:
            f.write("简介")
    return path


def make_task(tid, url, platform, pname, author="", **kw):
    t = core.Task(tid, url, platform, pname)
    t._author = author
    t.duration = 3            # 别让收尾去调 ffprobe
    for k, v in kw.items():
        setattr(t, k, v)
    return t


def main():
    old_run, old_chain = core.engines.run, core.engines.chain_for
    core.engines.run = fake_run
    core.engines.chain_for = lambda p: []
    old_env = os.environ.get("VDL_DATA_DIR")
    try:
        # 1) 作者名 → 文件夹名
        print("=== 作者文件夹名 ===")
        check(core.author_folder("bilibili", "星球研究所") == "星球研究所",
              "B站 UP主 直接用名字当文件夹名")
        bad = core.author_folder("douyin", 'A/B:C*?"<>|')
        check(bad and not any(c in bad for c in '\\/:*?"<>|'), "非法字符换成空格")
        check(core.author_folder("bilibili", "") == ""
              and core.author_folder("bilibili", "   ") == "", "空作者不建文件夹")
        check(core.author_folder("douyin", "未知作者") == ""
              and core.author_folder("xhs", "抖音创作者") == "",
              "占位作者名不建文件夹（免得全塞进一个「未知作者」）")
        check(core.author_folder("netease", "周杰伦") == ""
              and core.author_folder("suno", "某音乐人") == "",
              "音乐按歌手本来就会散，不按作者分")
        check(core.author_folder("book", "某人") == ""
              and core.author_folder("direct", "某人") == ""
              and core.author_folder("netdisk:quark", "某人") == ""
              and core.author_folder("bt", "某人") == "", "电子书 / 直链 / 网盘 / BT 不归档")
        check(core.author_folder("bilibili", "星球研究所", audio_label="音效") == "",
              "音效不按作者分")

        with tempfile.TemporaryDirectory(prefix="vdl_author_") as root:
            os.environ["VDL_DATA_DIR"] = os.path.join(root, "data")
            out = os.path.join(root, "out")
            os.makedirs(out)
            cfg = {"out_dir": out, "quality": "best", "proxy": "", "name_tpl": "",
                   "concurrency": 2, "author_dir": True}
            m = core.Manager(cfg)

            # 2) 普通视频：落到 作者/ 下，附件文件夹一起搬，历史记新路径
            print("=== 视频按作者归档 ===")
            t1 = make_task("1", "https://www.bilibili.com/video/BV1xx411c7mD",
                           "bilibili", "B站", "星球研究所", _sidecar=True)
            m._run(t1)
            expect_dir = os.path.join(out, "星球研究所")
            check(t1.status == "done", "任务完成")
            check(os.path.dirname(t1.filepath) == expect_dir,
                  "成品落进「下载目录/作者名/」")
            check(os.path.isfile(t1.filepath) and t1.filepath.endswith(".mp4"),
                  "文件真实存在")
            check(not os.path.exists(os.path.join(out, "视频标题.mp4")),
                  "下载目录根下不留散文件")
            side = os.path.join(expect_dir, "视频标题", "视频标题.txt")
            check(os.path.isfile(side), "简介等附件文件夹跟着视频一起搬进作者目录")
            check(m.history and m.history[0]["path"] == t1.filepath,
                  "历史记录里存的是新路径（打开 / 去重才找得到）")

            # 3) 同名再来一条：不覆盖，加 (2)，附件文件夹也跟着改名
            t2 = make_task("2", "https://www.bilibili.com/video/BV1ab411c7mX",
                           "bilibili", "B站", "星球研究所", _sidecar=True)
            m._run(t2)
            check(os.path.dirname(t2.filepath) == expect_dir
                  and os.path.basename(t2.filepath) == "视频标题 (2).mp4",
                  "同作者重名文件自动加 (2)")
            check(os.path.isfile(os.path.join(expect_dir, "视频标题 (2)", "视频标题.txt")),
                  "重名时附件文件夹也跟着变成 (2)")
            check(os.path.isfile(t1.filepath) and os.path.isfile(t2.filepath),
                  "两条都在，没互相覆盖")

            # 4) 关掉开关：回到下载目录根下
            print("=== 开关 / 例外 ===")
            cfg["author_dir"] = False
            out2 = os.path.join(root, "out2")
            os.makedirs(out2)
            m2 = core.Manager(dict(cfg, out_dir=out2))
            t3 = make_task("3", "https://www.bilibili.com/video/BV1cd411c7mZ",
                           "bilibili", "B站", "星球研究所")
            m2._run(t3)
            check(os.path.dirname(t3.filepath) == out2
                  and not os.path.exists(os.path.join(out2, "星球研究所")),
                  "关掉「按作者建文件夹」就还放在根下")

            cfg["author_dir"] = True
            out3 = os.path.join(root, "out3")
            os.makedirs(out3)
            m3 = core.Manager(dict(cfg, out_dir=out3))
            t4 = make_task("4", "https://www.bilibili.com/video/BV1ef411c7mQ",
                           "bilibili", "B站", "")
            m3._run(t4)
            check(os.path.dirname(t4.filepath) == out3, "没有作者就放根下")
            t5 = make_task("5", "https://www.douyin.com/video/7123456789012345678",
                           "douyin", "抖音", "未知作者")
            m3._run(t5)
            check(os.path.dirname(t5.filepath) == out3,
                  "「未知作者」不建文件夹，免得全塞一起")
            t6 = make_task("6", "https://music.163.com/song?id=123",
                           "netease", "网易云音乐", "周杰伦")
            m3._run(t6)
            check(os.path.dirname(t6.filepath) == out3, "音乐按原样留在根下")

            # 5) 图集：整个文件夹搬进作者目录
            out4 = os.path.join(root, "out4")
            os.makedirs(out4)
            m4 = core.Manager(dict(cfg, out_dir=out4))
            t7 = make_task("7", "https://www.xiaohongshu.com/explore/0123456789abcdef01234567",
                           "xiaohongshu", "小红书", "测试博主", _images=True)
            m4._run(t7)
            in_author = os.path.join(out4, "测试博主")
            check(t7.status == "done" and os.path.isdir(t7.filepath)
                  and os.path.dirname(t7.filepath) == in_author
                  and len(os.listdir(t7.filepath)) == 2,
                  "图集整个文件夹归到作者目录，图片都在")
            check(t7.to_dict().get("kind") == "images", "任务类型仍是图集")

            # 6) 新装 / 老配置里没这个键：默认开启
            out5 = os.path.join(root, "out5")
            os.makedirs(out5)
            m5 = core.Manager({"out_dir": out5, "quality": "best"})
            t8 = make_task("8", "https://www.bilibili.com/video/BV1gh411c7mR",
                           "bilibili", "B站", "新博主")
            m5._run(t8)
            check("author_dir" not in m5.cfg
                  and os.path.dirname(t8.filepath) == os.path.join(out5, "新博主"),
                  "老配置 / 新装没这个键时按默认开启处理")

        # 7) 默认值 / 设置面板接线
        print("=== 默认值与设置 ===")
        src_core = open(os.path.join(ROOT, "core.py"), encoding="utf-8").read()
        src_srv = open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
        html = open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8").read()
        appjs = open(os.path.join(ROOT, "web", "app.js"), encoding="utf-8").read()
        check('"author_dir": True' in src_srv, "server 默认开启按作者归档")
        check('if "author_dir" in data' in src_srv, "/api/config 能保存这个开关")
        check('id="cfgAuthorDir"' in html and "按作者建文件夹" in html,
              "设置面板「文件名」一行里有「按作者建文件夹」勾选")
        check("按作者建文件夹：" in html, "悬停提示里写明按作者建文件夹的规则")
        check('$("#cfgAuthorDir").checked = cfg.author_dir !== false' in appjs,
              "打开设置时默认勾上")
        check('author_dir: $("#cfgAuthorDir").checked' in appjs
              and '["#cfgAuthorDir", () => ({ author_dir:' in appjs,
              "改动即时保存")
        check('self.cfg.get("author_dir", True)' in src_core,
              "core 默认按开启处理、读配置开关")
    finally:
        core.engines.run, core.engines.chain_for = old_run, old_chain
        if old_env is None:
            os.environ.pop("VDL_DATA_DIR", None)
        else:
            os.environ["VDL_DATA_DIR"] = old_env
    print("全部通过：%d 项" % ok)


if __name__ == "__main__":
    main()
