# -*- coding: utf-8 -*-
"""红果短剧（hongguoduanju.com）：全部分集 + 最高 1080p。

为什么走 openhongguo CLI（tools/fetch_ohg.py 取到 bin/ohg）：
  - 官网网页接口不登录只放出前 5 集（第 6 集起没有 vid），最高 720p；
  - App 匿名线路能列出整部剧的全部分集、拿到 1080p 流，下载时用内容密钥
    解密成标准 mp4。CLI 负责签名与解密，这里只做薄封装：
    · 解析链接 → series_id / 第几集
    · 剧集列表 → 合集面板（勾选批量下载）
    · 单集下载 → 先问流信息拿体积/时长（进度条按已收字节走），再下载解密
  - 匿名设备档案放在用户数据目录（OHG_CONFIG_DIR），不随分发包外传。

上游签名一旦变化，App 线路可能暂时取不到播放地址；报错会翻成人话，
列表与下载都失败时不影响其它平台。
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request

import paths

# 红果是国内站：显式直连，别跟着系统 / 环境变量代理走梯子
_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

CACHE_TTL = 300

_cache = {}                 # series_id -> (ts, info, episodes)
_cache_lock = threading.RLock()
_init_lock = threading.RLock()   # 首次请求（注册匿名设备）串行，避免多个进程同时建档


# ---------------------------------------------------------------- 链接解析
SHARE_HOSTS = ("novelquickapp.com",)
_MOBILE_UA = ("Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36")
_share_cache = {}


def _host(url):
    try:
        import urllib.parse
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except Exception:
        return ""


def is_hongguo(url):
    h = _host(url)
    return (h == "hongguoduanju.com" or h.endswith(".hongguoduanju.com")
            or h in SHARE_HOSTS or any(h.endswith("." + s) for s in SHARE_HOSTS))


def parse(url):
    """链接 → {series_id, episode(int|None), vid}；不是红果返回 None。

    认这几种：
      · hongguoduanju.com/detail?series_id=…、/player/<sid>[/<vid>]（带不带 ?ep=N）
      · App 分享短链 novelquickapp.com/s/xxx：静态解析不了，返回 None，
        由 resolve_share() 跟一次重定向拿到 video_series_id / vid。
    """
    if not is_hongguo(url):
        return None
    import urllib.parse
    try:
        sp = urllib.parse.urlsplit(url)
    except Exception:
        return None
    path = sp.path or ""
    q = urllib.parse.parse_qs(sp.query or "")
    sid = ""
    m = re.search(r"/player/(\d{6,})", path) or re.search(r"/detail/(\d{6,})", path)
    if m:
        sid = m.group(1)
    if not sid:
        for key in ("series_id", "seriesId", "video_series_id", "id"):
            if q.get(key) and str(q[key][0]).isdigit():
                sid = str(q[key][0])
                break
    if not sid:
        m = re.search(r"(?:^|/)(\d{15,25})(?:/|$)", path)
        if m:
            sid = m.group(1)
    if not sid:
        return None

    ep = None
    m = re.search(r"/player/\d+/e(\d+)(?:/|$)", path)
    if m:
        ep = int(m.group(1))
    if ep is None:
        for key in ("ep", "episode", "episode_no", "episodeNo"):
            if q.get(key) and str(q[key][0]).isdigit():
                ep = int(q[key][0])
                break
    vid = ""
    m = re.search(r"/player/\d+/(v1_[\w-]+)", path)
    if m:
        vid = m.group(1)
    if not vid and q.get("vid"):
        # 分享落地页：vid 是 App 的分集 id（纯数字），和 episodes 的 id 对得上
        vid = str(q["vid"][0]).strip()
    if ep is not None and ep <= 0:
        ep = None
    return {"series_id": sid, "episode": ep, "vid": vid}


def resolve_share(url, timeout=15):
    """App 分享短链（novelquickapp.com/s/xxx）→ 跟一次重定向 → parse 结果。

    短链本身不带剧集 id，302 到 ...video-list-share-ssr?video_series_id=…&vid=…
    才拿得到。失败抛人话异常。
    """
    if not url:
        return None
    p = parse(url)
    if p:
        return p
    if _host(url) not in SHARE_HOSTS and not any(_host(url).endswith("." + s) for s in SHARE_HOSTS):
        return None
    with _cache_lock:
        hit = _share_cache.get(url)
        if hit and time.time() - hit[0] < 1800:
            return dict(hit[1])
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": _MOBILE_UA,
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        })
        with _DIRECT_OPENER.open(req, timeout=timeout) as r:
            final = r.geturl()
    except Exception as e:
        raise RuntimeError("红果分享链接打不开，检查网络后重试；"
                           "也可以换成官网 hongguoduanju.com 的播放页链接（%s）"
                           % str(e)[:60])
    p = parse(final)
    if not p:
        raise RuntimeError("红果分享链接里没找到剧集编号，换成官网 hongguoduanju.com 的播放页链接再试")
    with _cache_lock:
        if len(_share_cache) > 100:
            _share_cache.clear()
        _share_cache[url] = (time.time(), dict(p))
    return p


def episode_url(series_id, number):
    """一集一条能进任务队列的规范链接（也是合集里的链接）。"""
    return "https://hongguoduanju.com/player/%s?ep=%d" % (series_id, int(number))


def series_url(series_id):
    return "https://hongguoduanju.com/detail?series_id=%s" % series_id


# ---------------------------------------------------------------- CLI 调用
def _config_dir():
    d = os.path.join(paths.data_dir(), "hongguo")
    os.makedirs(d, exist_ok=True)
    return d


def _cli():
    p = paths.ohg_path()
    if p and os.path.isfile(p):
        return p
    raise RuntimeError("暂时还下不了：红果短剧需要内置解析组件（bin/ohg），"
                       "这个包没带全，请重新下载完整安装包")


def _env():
    env = dict(os.environ)
    cfg = _config_dir()
    env["OHG_CONFIG_DIR"] = cfg
    # CLI 解密要调 ffmpeg：把随包的 bin 放在 PATH 最前面，不依赖用户自己装
    ff = paths.ffmpeg_path()
    if ff:
        d = os.path.dirname(ff)
        for key in ("PATH", "Path"):
            if key in env or key == "PATH":
                env[key] = d + os.pathsep + (env.get(key) or "")
    return env


def _flags():
    # Windows 下不弹黑框
    return 0x08000000 if os.name == "nt" else 0


def _human_error(rc, err, out=""):
    raw = (err or out or "").strip()
    last = raw.splitlines()[-1] if raw else ""
    low = raw.lower()
    if "ffmpeg" in low and ("not installed" in low or "not found" in low or "executable" in low):
        return "缺少 ffmpeg，红果短剧解密需要它（随包应带在 bin 里），请重新下载完整安装包"
    if "output file already exists" in low:
        return "目标文件已存在，换一个保存目录再试"
    if "content_gone" in low or "content gone" in low:
        return "这部剧已经下架或者找不到了，换个链接再试"
    if "has no episode" in low:
        m = re.search(r"has no episode (\d+)", low)
        return "这部剧没有第%s集（可能还没更新到这一集）" % (m.group(1) if m else "这一")
    if "invalid arguments" in low and ("quality" in low or "definition" in low):
        return "这个清晰度暂时没有，换「最高画质」或「720p」再试"
    if any(k in low for k in ("timeout", "deadline exceeded", "connection reset",
                              "connection refused", "no such host", "tls handshake",
                              "unexpected eof", "broken pipe", "network is unreachable")):
        return "连接红果服务器超时或中断，检查网络后重试"
    if any(k in low for k in ("too many requests", "rate limit", "429", "412", "403",
                              "risk", "风控", "频繁")):
        return "红果这边暂时风控了，等一会儿再重试"
    if "invalid arguments" in low:
        return "红果的请求没被接受：" + re.sub(r"^ohg:\s*invalid arguments:\s*", "", last)[:100]
    msg = re.sub(r"^ohg:\s*", "", last).strip()
    return "红果解析失败：" + (msg[:120] or ("退出码 %s" % rc))


def _run_cli(args, timeout=60):
    cli = _cli()
    try:
        p = subprocess.run([cli] + list(args), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=timeout,
                           env=_env(), cwd=_config_dir(), creationflags=_flags())
    except subprocess.TimeoutExpired:
        raise RuntimeError("连接红果服务器超时，检查网络后重试")
    out = (p.stdout or b"").decode("utf-8", "replace")
    err = (p.stderr or b"").decode("utf-8", "replace")
    return p.returncode, out, err


def _run_json(args, timeout=60):
    rc, out, err = _run_cli(args, timeout)
    if rc != 0:
        raise RuntimeError(_human_error(rc, err, out))
    try:
        return json.loads(out)
    except ValueError:
        raise RuntimeError("红果返回的内容看不懂，可能接口变了，稍后再试")


# ---------------------------------------------------------------- 剧集数据
def _norm_episodes(data):
    items = data.get("items") if isinstance(data, dict) else data
    eps = []
    seen = set()
    for it in items or []:
        if not isinstance(it, dict):
            continue
        try:
            n = int(it.get("number") or 0)
        except (TypeError, ValueError):
            n = 0
        if n <= 0 or n in seen:
            continue
        seen.add(n)
        cover = str(it.get("cover_url") or "")
        if cover.startswith("//"):
            cover = "https:" + cover
        eps.append({
            "id": str(it.get("id") or ""),
            "episode": n,
            "title": str(it.get("title") or ("第%d集" % n)),
            "duration": int(it.get("duration_seconds") or 0),
            "cover": cover,
            "playable": it.get("playable", True) is not False,
        })
    eps.sort(key=lambda x: x["episode"])
    return eps


def series_bundle(series_id, refresh=False):
    """返回 (info, episodes)。缓存 5 分钟；首次调用顺带注册匿名设备。"""
    sid = str(series_id)
    now = time.time()
    if not refresh:
        with _cache_lock:
            hit = _cache.get(sid)
            if hit and now - hit[0] < CACHE_TTL:
                return hit[1], hit[2]
    with _init_lock:
        if not refresh:
            with _cache_lock:
                hit = _cache.get(sid)
                if hit and time.time() - hit[0] < CACHE_TTL:
                    return hit[1], hit[2]
        info = _run_json(["info", sid, "--json"], timeout=40)
        if isinstance(info, list):
            info = info[0] if info else {}
        if not isinstance(info, dict):
            info = {}
        data = _run_json(["episodes", sid, "--json"], timeout=60)
        eps = _norm_episodes(data)
        if not eps:
            raise RuntimeError("这部剧还没放出可下载的分集")
        with _cache_lock:
            if len(_cache) > 50:
                _cache.clear()
            _cache[sid] = (time.time(), info, eps)
        return info, eps


def clear_cache():
    with _cache_lock:
        _cache.clear()


def _number_from_vid(series_id, vid):
    """网页播放页链接只带 vid；官网公开的 episode-summaries 能对上前 5 集。"""
    if not vid:
        return None
    try:
        import core
        url = ("https://www.hongguoduanju.com/api/player/episode-summaries"
               "?series_id=%s&scope=all" % series_id)
        r = core.http_get(url, {
            "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                           "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://www.hongguoduanju.com/",
        }, timeout=15)
        data = json.loads(r.read().decode("utf-8", "replace"))
        for e in data.get("episodeSummaries") or []:
            if e.get("item_id") == vid:
                try:
                    return int(e.get("episode_no") or 0) or None
                except (TypeError, ValueError):
                    return None
    except Exception:
        return None
    return None


# ---------------------------------------------------------------- 合集面板
def resolve_series(url, page=1, limit=30):
    """给 creator.resolve 用：一部剧 → 全部分集一次列完（不分页）。"""
    p = parse(url) or resolve_share(url)
    if not p:
        raise RuntimeError("这不是红果短剧的剧集链接，请贴 hongguoduanju.com 的播放页或详情页地址")
    sid = p["series_id"]
    info, eps = series_bundle(sid)
    title = str(info.get("title") or "").strip() or "红果短剧"
    cover = eps[0]["cover"] if eps else ""
    total = len(eps)
    cap = 2000
    items = []
    for e in eps[:cap]:
        items.append({
            "id": "%s:%d" % (sid, e["episode"]),
            "url": episode_url(sid, e["episode"]),
            "title": e["title"],
            "cover": e["cover"],
            "thumb": e["cover"],
            "author": title,
            "duration": e["duration"],
            "date": "",
            "platform": "hongguo",
            "platform_name": "红果短剧",
        })
    creator = {
        "name": title,
        "avatar": cover,
        "url": series_url(sid),
        "link_label": "打开原页 ↗",
        "platform_name": "红果短剧",
        "desc": str(info.get("right_text") or ("全%d集" % total)),
        "fans": 0,
        "id": sid,
    }
    return {
        "ok": True,
        "mode": "videos",
        "creator": creator,
        "items": items,
        "total": total,
        "has_more": total > len(items),
        "next": "",
        "hint": "全 %d 集已列出，默认全选；可取消勾选后下载" % total,
    }


# ---------------------------------------------------------------- 清晰度 / 流
_DEFS = ["144p", "240p", "360p", "480p", "540p", "720p", "1080p", "1440p", "2160p"]


def quality_of(opt_quality):
    """设置页的 best / 1080 / 720 / audio → CLI 的清晰度。"""
    q = str(opt_quality or "best").strip().lower()
    if q in ("", "best"):
        return "best"
    if q == "audio":
        return "720p"      # 抽 mp3 不必拉 1080p，省一半流量
    m = re.match(r"^(\d{3,4})p?$", q)
    if m:
        return m.group(1) + "p"
    return "best"


def _norm_def(v):
    s = str(v or "").strip().lower()
    if s in ("4k",):
        return "2160p"
    if s.endswith("p") and s[:-1].isdigit():
        return s
    if s.isdigit():
        return s + "p"
    return ""


def _rank(d):
    return _DEFS.index(d) if d in _DEFS else 99


def pick_stream(streams, want):
    """按期望清晰度挑一路流：有同档用同档，没有就往下取最接近的。"""
    cand = []
    for s in streams or []:
        if not isinstance(s, dict) or not s.get("url"):
            continue
        d = _norm_def(s.get("definition") or s.get("quality"))
        if not d:
            continue
        try:
            size = int(s.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        cand.append((d, size, s))
    if not cand:
        return None
    want = _norm_def(want) or "best"
    if want == "best":
        return max(cand, key=lambda x: _rank(x[0]))
    below = [c for c in cand if _rank(c[0]) <= _rank(want)]
    if below:
        return max(below, key=lambda x: _rank(x[0]))
    return min(cand, key=lambda x: _rank(x[0]))


def _resolve_play(sid, ep):
    data = _run_json(["play", str(sid), "--episode", str(ep), "--json"], timeout=45)
    if not isinstance(data, dict):
        raise RuntimeError("红果返回的播放信息看不懂，稍后再试")
    return data


# ---------------------------------------------------------------- 单集下载
def _kill(proc):
    try:
        proc.kill()
    except Exception:
        pass
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


def _download_tmp(sid, ep, definition, tmp_out, expected, progress, timeout):
    """跑 `ohg play --download`，轮询临时文件大小报进度；取消/超时就杀掉进程。"""
    cli = _cli()
    cmd = [cli, "play", str(sid), "--episode", str(ep),
           "--quality", definition, "--download", tmp_out]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env=_env(), cwd=_config_dir(), creationflags=_flags())
    started = time.time()
    last_t, last_b, speed = started, 0, 0.0
    stage = "正在下载第%d集（%s）…" % (ep, definition)
    try:
        while True:
            try:
                so, se = proc.communicate(timeout=0.3)
                break
            except subprocess.TimeoutExpired:
                now = time.time()
                if now - started > timeout:
                    _kill(proc)
                    raise RuntimeError("下载超时，请重试")
                size = 0
                try:
                    size = os.path.getsize(tmp_out)
                except OSError:
                    size = 0
                if now - last_t >= 0.5:
                    inst = max(0.0, (size - last_b) / (now - last_t) / 1048576.0)
                    speed = inst if speed <= 0 else speed * 0.55 + inst * 0.45
                    last_t, last_b = now, size
                kw = {"stage": stage, "speed": round(speed, 2)}
                if expected > 0:
                    kw["percent"] = min(99.0, size * 100.0 / expected)
                progress(**kw)      # 用户点取消时这里会抛 DownloadCanceled
    except BaseException:
        if proc.poll() is None:
            _kill(proc)
        raise
    out = (so or b"").decode("utf-8", "replace")
    err = (se or b"").decode("utf-8", "replace")
    return proc.returncode, out, err


def download(t, out_dir, progress, opt):
    """引擎入口：下载一集，返回最终文件路径。"""
    import core
    p = parse(t.url) or resolve_share(t.url)
    if not p:
        raise RuntimeError("这不是红果短剧的链接，请贴 hongguoduanju.com 的播放页地址")
    sid = p["series_id"]
    vid = str(p.get("vid") or "")
    ep = p.get("episode")
    if ep is None and not vid:
        raise RuntimeError("这是整部剧的链接，请到「合集 / 主页」展开分集后再下载")

    progress(stage="正在解析…", percent=0, speed=0)
    info, eps = series_bundle(sid)
    if ep is None and vid:
        if vid.startswith("v1_"):
            # 官网播放页只有前 5 集的 vid，问一次官网的分集摘要对出集数
            ep = _number_from_vid(sid, vid)
        else:
            # App 分享链接里的 vid 就是 episodes 的分集 id
            hit = next((e for e in eps if e["id"] == vid), None)
            if hit:
                ep = hit["episode"]
        if ep is None:
            raise RuntimeError("没找到这条链接对应的集数，请开「合集 / 主页」展开后选这一集")
    title = str(info.get("title") or "").strip()
    meta = next((e for e in eps if e["episode"] == ep), None)
    if meta is None:
        raise RuntimeError("这部剧没有第%d集（一共 %d 集）" % (ep, len(eps)))
    if title or meta:
        progress(title=meta["title"] if meta else ("第%d集" % ep),
                 author=title or t.author, thumb=(meta or {}).get("cover") or "",
                 duration=(meta or {}).get("duration") or 0, percent=0, speed=0)

    want = quality_of(opt.get("quality"))
    data = _resolve_play(sid, ep)
    if data.get("duration_seconds"):
        progress(duration=int(data["duration_seconds"]))
    chosen = pick_stream(data.get("streams") or [], want)
    if not chosen:
        raise RuntimeError("红果没给出可用的视频流，稍后再试")
    definition, expected, stream = chosen
    progress(stage="正在下载第%d集（%s）…" % (ep, definition), percent=0,
             speed=0, total=expected or 0)

    os.makedirs(out_dir, exist_ok=True)
    tmpdir = tempfile.mkdtemp(prefix=".hg_%s_" % t.id, dir=out_dir)
    tmp_out = os.path.join(tmpdir, "ep.mp4")
    timeout = 600 if expected < 60 * 1024 * 1024 else 1200
    try:
        rc, out, err = _download_tmp(sid, ep, definition, tmp_out, expected,
                                     progress, timeout)
        if rc != 0:
            raise RuntimeError(_human_error(rc, err, out))
        if not os.path.isfile(tmp_out) or os.path.getsize(tmp_out) <= 0:
            raise RuntimeError("红果没返回视频文件，请重试")
        base = core.safe_name("%s 第%d集" % (title or "红果短剧", ep), 90) + ".mp4"
        target = core.unique_path(os.path.join(out_dir, base))
        try:
            os.replace(tmp_out, target)
        except OSError:
            shutil.move(tmp_out, target)
        progress(percent=100, speed=0, stage="正在收尾…")
        return target
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
