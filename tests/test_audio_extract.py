# -*- coding: utf-8 -*-
"""「只要音频 mp3」兜底抽音轨的离线回归。

用法：python tests/test_audio_extract.py
"""
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core
import paths

TMP = os.path.join(ROOT, "Temp", "audioextract")
ok = True


def check(name, cond, extra=""):
    global ok
    ok = ok and cond
    print(("PASS " if cond else "FAIL ") + name + ("  " + extra if extra else ""))


def find_ffmpeg():
    for p in (paths.ffmpeg_path(), shutil.which("ffmpeg"),
              r"D:\Desktop\音视频下载器\程序\bin\ffmpeg.exe"):
        if p and os.path.isfile(p):
            return p
    return ""


def make_video(ff, out, with_audio=True):
    cmd = [ff, "-y", "-hide_banner", "-loglevel", "error",
           "-f", "lavfi", "-i", "color=c=black:s=160x120:d=1.5"]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440:duration=1.5",
                "-shortest", "-c:a", "aac"]
    cmd += ["-c:v", "mpeg4", "-q:v", "8", out]
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.returncode == 0 and os.path.isfile(out) and os.path.getsize(out) > 0


def main():
    ff = find_ffmpeg()
    if not ff:
        print("SKIP 本机没有可用的 ffmpeg，跳过音频抽取测试")
        return 0
    paths.ffmpeg_path = lambda: ff
    shutil.rmtree(TMP, ignore_errors=True)
    os.makedirs(TMP)

    # 1) 视频 -> mp3：产出、删原文件、写 ID3、进度回调
    src = os.path.join(TMP, "sample.mp4")
    check("生成测试视频", make_video(ff, src))
    seen = []

    def prog(**kw):
        seen.append(kw)

    out = core.extract_audio_mp3(src, prog, title="抖音测试标题", author="测试作者")
    check("返回 mp3 路径", out.lower().endswith(".mp3"), out)
    check("mp3 存在且非空", os.path.isfile(out) and os.path.getsize(out) > 1024)
    check("原视频已删除", not os.path.exists(src))
    check("进度报告了提取音频", any("提取音频" in str(x.get("stage", "")) for x in seen))
    with open(out, "rb") as f:
        head = f.read(4096)
    check("写入 ID3 标题/作者", head[:3] == b"ID3" and b"TIT2" in head and b"TPE1" in head)

    # 1b) keep_source=True：提取 mp3 但保留原视频（任务卡「提取音频」按钮用）
    src2 = os.path.join(TMP, "keep.mp4")
    check("生成保留原片测试视频", make_video(ff, src2))
    out2 = core.extract_audio_mp3(src2, keep_source=True)
    check("保留原片时 mp3 产出",
          out2.lower().endswith(".mp3") and os.path.isfile(out2)
          and os.path.getsize(out2) > 1024, out2)
    check("保留原片时原视频还在", os.path.isfile(src2))

    # 2) 已经是 mp3：原样返回，不重复转码
    same = core.extract_audio_mp3(out, prog)
    check("mp3 直通不重复处理", same == out and os.path.isfile(out))

    # 3) 没有音轨的视频：报清楚原因，原文件保留
    mute = os.path.join(TMP, "mute.mp4")
    check("生成无音轨视频", make_video(ff, mute, with_audio=False))
    try:
        core.extract_audio_mp3(mute, prog)
        check("无音轨应报错", False)
    except RuntimeError as e:
        check("无音轨报错且保留原文件",
              "没有音轨" in str(e) and os.path.isfile(mute), str(e))

    # 4) 缺 ffmpeg 时也不静默留下 mp4 冒充音频
    paths.ffmpeg_path = lambda: ""
    try:
        core.extract_audio_mp3(mute, prog)
        check("缺 ffmpeg 应报错", False)
    except RuntimeError as e:
        check("缺 ffmpeg 报错清晰", "缺少 ffmpeg" in str(e), str(e))

    shutil.rmtree(TMP, ignore_errors=True)
    print("OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
