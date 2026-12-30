# -*- coding: utf-8 -*-
"""下载 openhongguo CLI（红果短剧匿名解析组件）放到 bin/ 里。

为什么不在仓库里放二进制：6.5MB 的 exe 进 git 会把仓库撑肿，而且每个平台 / 架构
各要一份。跟 aria2c / ffmpeg 一样，打包时现取。

跑法：
    python tools/fetch_ohg.py                       # 当前平台
    python tools/fetch_ohg.py --platform darwin --arch arm64
    python tools/fetch_ohg.py --force               # 已经有了也重下

来源：https://github.com/beilunyang/openhongguo （Apache-2.0，v0.4.2）
校验：内置官方 checksums.txt 里的 SHA-256，对不上不落盘。
"""
import argparse
import hashlib
import io
import os
import platform
import sys
import tarfile
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "bin")

VERSION = "0.4.2"
TAG = "v" + VERSION
REPO = "beilunyang/openhongguo"

# 官方 openhongguo-cli_v0.4.2_checksums.txt
SHA256 = {
    ("darwin", "amd64"): "268ad9e8dbf173517862950dfe3d67f9a587b8f454a2dc768a2894e7be3b0413",
    ("darwin", "arm64"): "6de8d73cb3636b4396193746eb658d4aef2688cb479d91a03d91282503a4545d",
    ("linux", "amd64"): "9fcee959f0a0c004b3efc324759686bd8c3cf66f525c701ad46dbffd387943e2",
    ("linux", "arm64"): "da66c645363e1936d35de5600e68c1ec9ffebc421a1de2f894cc88e5322dea66",
    ("windows", "amd64"): "ce9a603fe49697659b1c553da5aef2b3e9948b95a10071d5575969ff168b1c81",
    ("windows", "arm64"): "af51472caf533984e31bbe57fe899e2d4ee23c88476066377f1e04bd83b0316e",
}

MIN_SIZE = 2 * 1024 * 1024      # 正常 ohg 在 6MB 左右，小于 2MB 肯定不对
MIRRORS = (
    "https://github.com/%s/releases/download/%s/%s",
    "https://ghfast.top/https://github.com/%s/releases/download/%s/%s",
    "https://gh-proxy.com/https://github.com/%s/releases/download/%s/%s",
)


def _default_platform():
    p = sys.platform
    if p.startswith("win"):
        return "windows"
    if p == "darwin":
        return "darwin"
    return "linux"


def _default_arch():
    m = (platform.machine() or "").lower()
    if m in ("aarch64", "arm64", "armv8", "armv8l"):
        return "arm64"
    return "amd64"


def asset_name(plat, arch):
    ext = "zip" if plat == "windows" else "tar.gz"
    return "openhongguo-cli_v%s_%s_%s.%s" % (VERSION, plat, arch, ext)


def target_name(plat):
    return "ohg.exe" if plat == "windows" else "ohg"


def _download(url, timeout=90):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _extract(blob, asset, plat):
    """从压缩包里取出 ohg 可执行文件和 LICENSE。"""
    binary, lic = None, None
    if asset.endswith(".zip"):
        zf = zipfile.ZipFile(io.BytesIO(blob))
        for n in zf.namelist():
            base = os.path.basename(n).lower()
            if base == target_name(plat):
                binary = zf.read(n)
            elif base == "license":
                lic = zf.read(n)
    else:
        tf = tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz")
        for m in tf.getmembers():
            if not m.isfile():
                continue
            base = os.path.basename(m.name).lower()
            f = tf.extractfile(m)
            if f is None:
                continue
            if base == target_name(plat):
                binary = f.read()
            elif base == "license":
                lic = f.read()
    return binary, lic


def fetch(force=False, plat="", arch="", out=""):
    plat = (plat or _default_platform()).lower()
    arch = (arch or _default_arch()).lower()
    if (plat, arch) not in SHA256:
        print("!! 不支持的平台: %s/%s（可选: %s）" % (
            plat, arch, ", ".join("%s/%s" % k for k in sorted(SHA256))))
        return ""
    asset = asset_name(plat, arch)
    want_sha = SHA256[(plat, arch)]
    target = out or os.path.join(BIN, target_name(plat))
    lic_path = os.path.join(os.path.dirname(target), "ohg.LICENSE.txt")

    if os.path.isfile(target) and not force:
        size = os.path.getsize(target)
        if size >= MIN_SIZE:
            print("已有 %s（%.1f MB），跳过。要重下加 --force" % (
                os.path.basename(target), size / 1048576.0))
            return target

    os.makedirs(os.path.dirname(target), exist_ok=True)
    last = None
    for tpl in MIRRORS:
        url = tpl % (REPO, TAG, asset) if tpl.startswith("https://github") else \
            tpl % (REPO, TAG, asset)
        try:
            print("下载:", url)
            blob = _download(url)
            got = hashlib.sha256(blob).hexdigest()
            if got != want_sha:
                last = "校验和对不上（%s…）" % got[:12]
                print("失败:", last)
                continue
            binary, lic = _extract(blob, asset, plat)
            if not binary or len(binary) < MIN_SIZE:
                last = "包里没找到 %s 或体积不对" % target_name(plat)
                print("失败:", last)
                continue
            tmp = target + ".part"
            with open(tmp, "wb") as f:
                f.write(binary)
            if plat != "windows":
                try:
                    os.chmod(tmp, 0o755)
                except OSError:
                    pass
            os.replace(tmp, target)
            if lic:
                with open(lic_path, "wb") as f:
                    f.write(lic)
            print("已写入: %s（%.1f MB）" % (target, len(binary) / 1048576.0))
            if lic:
                print("许可文件:", lic_path)
            return target
        except Exception as e:                      # noqa: BLE001 —— 换镜像继续
            last = "%s: %s" % (type(e).__name__, str(e)[:120])
            print("失败:", last)
    print("!! 全部下载失败:", last)
    print("   手动办法：下载 %s，解压后把 %s 放到 %s" % (
        asset, target_name(plat), os.path.dirname(target)))
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--platform", default="")
    ap.add_argument("--arch", default="")
    ap.add_argument("--out", default="", help="自定义落盘路径（默认 bin/ohg）")
    a = ap.parse_args()
    p = fetch(force=a.force, plat=a.platform, arch=a.arch, out=a.out)
    return 0 if p else 1


if __name__ == "__main__":
    sys.exit(main())
