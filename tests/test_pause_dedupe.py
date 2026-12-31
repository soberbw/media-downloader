# -*- coding: utf-8 -*-
"""批量下载：暂停 / 继续 / 重启后保留暂停与中断任务 / 不重复下载。

纯逻辑（不联网、不下载）：用假线程拦截自动开跑，直接检验 Manager 状态机与 queue.json。
跑法：runtime/python tests/test_pause_dedupe.py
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


class DummyThread(object):
    def __init__(self, target=None, args=(), kwargs=None, daemon=None, **kw):
        self.target, self.args = target, args

    def start(self):
        pass


def main():
    old_thread = core.threading.Thread
    old_env = os.environ.get("VDL_DATA_DIR")
    core.threading.Thread = DummyThread
    try:
        with tempfile.TemporaryDirectory(prefix="vdl_pause_") as root:
            os.environ["VDL_DATA_DIR"] = root
            out = os.path.join(root, "out")
            os.makedirs(out)
            cfg = {"out_dir": out, "concurrency": 2, "proxy": "", "quality": "best"}
            m = core.Manager(cfg)

            u1 = "https://www.bilibili.com/video/BV1xx411c7mD"
            u2 = "https://www.bilibili.com/video/BV1ab411c7mX"
            u3 = "https://www.bilibili.com/video/BV1cd411c7mZ"

            t1, why = m.add(u1, title="测试视频", author="UP主", thumb="http://x/t.jpg",
                            referer="https://www.bilibili.com/")
            check(t1 is not None and not why and t1.status == "queued", "新任务入队")
            check(t1.to_dict().get("can_pause") is True, "排队中任务可暂停")

            t_dup, why = m.add(u1)
            check(t_dup is None and "已经在列表里" in why, "排队中重复链接不再加一条")

            # 单条暂停：状态 / 进度保留到 queue.json（含标题、封面、Referer）
            check(m.pause(t1.id) is True and t1.status == "paused"
                  and t1.stage == "已暂停", "单条暂停生效")
            rows = json.load(open(os.path.join(root, "queue.json"), encoding="utf-8"))
            row = rows[0]
            check(row["status"] == "paused" and row["title"] == "测试视频"
                  and row["author"] == "UP主" and row["thumb"] == "http://x/t.jpg"
                  and row["referer"] == "https://www.bilibili.com/",
                  "暂停状态与标题 / 封面 / Referer 已写入 queue.json")

            t_dup2, why2 = m.add(u1)
            check(t_dup2 is None and "继续下载" in why2, "暂停中的链接不重复加，提示点继续下载")

            t2, _ = m.add(u2, title="第二个")
            check(m.pause_all() == 1 and t1.status == "paused" and t2.status == "paused",
                  "暂停全部：在下的那条也停了，已暂停的保持不变")
            m.workers.clear()           # 假线程里模拟工作线程在暂停点退出
            m.running = 0
            check(t2.to_dict().get("can_pause") is False, "暂停中的任务不再显示暂停")
            check(m.resume_all() == 2 and t1.status == "queued" and t2.status == "queued",
                  "继续全部：两条重新排队")

            # 模拟重启前一个在下、一个暂停：t1 running（会变成中断），t2 保持 paused
            t1.status, t1.stage = "running", "下载中"
            check(m.pause(t2.id) is True, "第二条再暂停")
            m._save_queue_locked()
            m2 = core.Manager(cfg)
            r1 = m2.tasks[t1.id]
            r2 = m2.tasks[t2.id]
            check(r1.status == "error" and r1.error_code == "interrupted",
                  "重启后上次下到一半的任务标为中断，可继续下载")
            check(r2.status == "paused" and r2.stage == "已暂停"
                  and r2.title == "第二个",
                  "重启后已暂停的任务仍是已暂停（标题等字段保住）")
            check(r1.thumb == "http://x/t.jpg" and r1.referer == "https://www.bilibili.com/",
                  "重启后中断任务也带着封面 / Referer，续传不缺参数")

            # 启动整理：留着暂停 + 中断，清掉普通失败 / 已取消等旧记录
            extra_err = core.Task("90", u3, "bilibili", "B站")
            extra_err.status, extra_err.stage, extra_err.error_code = "error", "失败", "network"
            extra_cancel = core.Task("91", "https://example.com/x", "unknown", "未知平台")
            extra_cancel.status, extra_cancel.stage = "canceled", "已取消"
            m2.tasks[extra_err.id] = extra_err
            m2.tasks[extra_cancel.id] = extra_cancel
            m2._save_queue_locked()
            m3 = core.Manager(cfg)
            n_drop = m3.prune_on_start()
            check(n_drop == 2 and set(m3.tasks) == {t1.id, t2.id},
                  "启动整理只留暂停中 / 中断的任务，普通失败与已取消清掉")
            check(m3.tasks[t2.id].status == "paused"
                  and m3.tasks[t1.id].error_code == "interrupted", "留下的状态没被改坏")

            # 重启后：中断 / 暂停的链接再次提交，不重复建任务
            t_dup3, why3 = m3.add(u1)
            check(t_dup3 is None and "继续下载" in why3, "中断中的链接重复提交不新建")
            t_dup4, why4 = m3.add(u2)
            check(t_dup4 is None and "继续下载" in why4, "暂停中的链接重启后重复提交也不新建")

            check(m3.resume_all() == 2
                  and m3.tasks[t1.id].status == "queued"
                  and m3.tasks[t2.id].status == "queued"
                  and m3.tasks[t1.id].error_code == "" and m3.tasks[t1.id].error == "",
                  "重启后「继续全部」把中断 + 暂停一起重新排队")

            # 历史去重：以前下过且文件还在 → 跳过；文件被删 → 正常重下
            done_file = os.path.join(out, "old.mp4")
            with open(done_file, "wb") as f:
                f.write(b"x" * 16)
            m3.history.insert(0, {"key": core.video_key(u3), "path": done_file,
                                  "failed_count": 0, "title": "旧下载"})
            m3._save_history()
            t_old, why5 = m3.add(u3)
            check(t_old is None and "以前下过" in why5, "历史里下过且文件还在：不重复下")
            os.remove(done_file)
            t_old2, why6 = m3.add(u3)
            check(t_old2 is not None and not why6, "历史文件已删：允许重新下")
            m3.workers.discard(t_old2.id)   # 假线程里模拟工作线程结束

            # 列表里已下好且文件在 → 不重复；文件没了 → 允许重下
            t_old2.status = "done"
            t_old2.filepath = done_file
            with open(done_file, "wb") as f:
                f.write(b"y" * 16)
            t_done, why7 = m3.add(u3)
            check(t_done is None and "已经在列表里" in why7, "列表里已完成且文件存在：不重复下")
            os.remove(done_file)
            m3.history = [h for h in m3.history if h.get("key") != core.video_key(u3)]
            t_old3, why8 = m3.add(u3)
            check(t_old3 is not None and not why8, "已完成任务的文件被删后可重下")

            # 暂停中的任务可以取消（从列表里去掉）
            t_old3.status = "queued"
            check(m3.pause(t_old3.id) is True, "可以暂停排队中的任务")
            check(m3.cancel(t_old3.id) is True and t_old3.status == "canceled",
                  "暂停中的任务可以取消")
            check(t_old3.to_dict().get("can_pause") is False, "已取消不能暂停")

            # batch 批次里同一条多次出现：add_blocks 只加一次，其余进 skipped
            core.threading.Thread = DummyThread
            res = core.add_blocks(m3, [{"text": u1 + "\n" + u1}])
            # u1 此时在 m3 里是 queued（resume_all 后），所以全部跳过
            check(not res["added"] and len(res["skipped"]) == 1, "同一批次重复链接只留一条且不新建")
    finally:
        core.threading.Thread = old_thread
        if old_env is None:
            os.environ.pop("VDL_DATA_DIR", None)
        else:
            os.environ["VDL_DATA_DIR"] = old_env
    print("全部通过：%d 项" % ok)


if __name__ == "__main__":
    main()
