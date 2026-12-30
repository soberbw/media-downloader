# -*- coding: utf-8 -*-
"""创作者主页 / 合集：搜名字找号、贴主页列作品、分页展开、勾选批量下载。

设计原则：
  - B 站走官方 WBI 接口（带用户自己的 Cookie），列表带标题 / 封面 / 时长 / 日期，最快最全；
  - YouTube / 微博 / B站合集 / 其它 yt-dlp 认识的频道或列表走扁平解析，不拉视频本身；
  - 抖音 / 小红书主页有 JS 反爬，列不出来时给明确可执行的提示，不假装「搜不到」。
"""
import html
import http.cookiejar
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import bili_web
import core
import paths as paths_mod

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
BILI_REFERER = "https://www.bilibili.com/"

CACHE_TTL = 240
MAX_ITEMS = 2000
_page_cache = {}
_cache_lock = threading.RLock()
_wbi_cache = {"at": 0.0, "mix": "", "op": None}
_opener_cache = {}


def _https(u):
    u = str(u or "").strip()
    if u.startswith("//"):
        return "https:" + u
    if u.startswith("http://"):
        return "https://" + u[7:]
    return u


def _fans(n):
    try:
        n = int(n or 0)
    except (TypeError, ValueError):
        return 0
    return n


def _dur(s):
    """'22:33' / '1:02:03' -> 秒。给前端显示用，解析不出来就是 0。"""
    s = str(s or "").strip()
    if not s:
        return 0
    if s.isdigit():
        return int(s)
    parts = s.split(":")
    try:
        vals = [int(float(x)) for x in parts]
    except ValueError:
        return 0
    sec = 0
    for v in vals:
        sec = sec * 60 + v
    return sec


def _fmt_date(ts):
    try:
        return time.strftime("%Y-%m-%d", time.localtime(int(ts)))
    except (TypeError, ValueError, OSError):
        return ""


def _cookie_path(pid):
    return os.path.join(paths_mod.cookie_dir(), "%s.txt" % pid)


def _opener(pid, cfg):
    """复用带 Cookie 的 opener，避免每翻一页都重读 Cookie 文件。"""
    proxy = ((cfg or {}).get("proxy") or "").strip()
    ck = ((cfg or {}).get("cookies_file") or "").strip()
    if ck and not os.path.isabs(ck):
        ck = os.path.join(paths_mod.data_dir(), ck)
    if not ck or not os.path.isfile(ck):
        ck = _cookie_path(pid)
    mt = os.path.getmtime(ck) if os.path.isfile(ck) else 0
    key = (pid, proxy, ck, mt, int(time.time() // 300))
    with _cache_lock:
        hit = _opener_cache.get(key)
        if hit and time.time() - hit[0] < 300:
            return hit[1]
    handlers = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({
            "http": proxy, "https": proxy,
        }))
    cj = None
    if ck and os.path.isfile(ck):
        try:
            cj = http.cookiejar.MozillaCookieJar(ck)
            cj.load(ignore_discard=True, ignore_expires=True)
        except Exception:
            cj = None
    if cj is None:
        cj = http.cookiejar.CookieJar()
    handlers.append(urllib.request.HTTPCookieProcessor(cj))
    op = urllib.request.build_opener(*handlers)
    op.vdl_jar = cj          # 给 _ensure_buvid 补匿名设备 Cookie 用
    with _cache_lock:
        _opener_cache.clear()
        _opener_cache[key] = (time.time(), op)
    return op


# 匿名设备指纹（没登录 / Cookie 里没有 buvid3 时补上）：B 站风控对缺 buvid3 的请求
# 更容易回 -352，取一次能管很久；登录用户 cookie 文件里本来就有，直接跳过
_buvid_cache = {"at": 0.0, "b3": "", "b4": ""}


def _ensure_buvid(op):
    jar = getattr(op, "vdl_jar", None)
    if jar is None:
        return
    try:
        if any(c.name == "buvid3" and c.value for c in jar):
            return
    except Exception:
        return
    now = time.time()
    with _cache_lock:
        b3, b4 = _buvid_cache["b3"], _buvid_cache["b4"]
        fresh = bool(b3) and now - _buvid_cache["at"] < 12 * 3600
    if not fresh:
        b3 = b4 = ""
        try:
            req = urllib.request.Request(
                "https://api.bilibili.com/x/frontend/finger/spi",
                headers={"User-Agent": UA, "Referer": "https://www.bilibili.com/"})
            with op.open(req, timeout=8) as r:
                d = json.loads(r.read().decode("utf-8", "ignore"))
            data = d.get("data") or {}
            b3 = str(data.get("b_3") or "")
            b4 = str(data.get("b_4") or "")
            if b3:
                with _cache_lock:
                    _buvid_cache.update({"at": now, "b3": b3, "b4": b4})
        except Exception:
            return
    if not b3:
        return
    exp = int(now) + 365 * 86400
    for name, val in (("buvid3", b3), ("buvid4", b4), ("b_nut", str(int(now)))):
        if not val:
            continue
        try:
            jar.set_cookie(http.cookiejar.Cookie(
                version=0, name=name, value=val, port=None, port_specified=False,
                domain=".bilibili.com", domain_specified=True, domain_initial_dot=True,
                path="/", path_specified=True, secure=True, expires=exp,
                discard=False, comment=None, comment_url=None, rest={}, rfc2109=False))
        except Exception:
            pass


def _wbi_mixin(cfg, fresh=False):
    now = time.time()
    if not fresh and now - _wbi_cache["at"] < 600 and _wbi_cache["mix"]:
        return _wbi_cache["mix"]
    if fresh:
        # bili_web 自己也缓存了 10 分钟，不动它的话「强制刷新」拿回来的还是旧密钥
        try:
            bili_web._WBI_CACHE["at"] = 0.0
        except Exception:
            pass
    try:
        mix = bili_web._wbi_keys(_opener("bilibili", cfg))
    except Exception:
        mix = ""
    if not mix:
        # 刷新失败（比如 nav 也被风控了）就先用旧密钥，别把签名丢了裸奔
        mix = _wbi_cache["mix"]
    if mix:
        _wbi_cache.update({"at": now, "mix": mix})
    return mix


_BILI_RISK_MSG = ("B站风控拦了一下（列表暂时取不到），等几秒再点「查找」重试就行；"
                  "如果一直不行，去「账号」面板登录一下 B站，登录态更不容易被风控")
_BILI_HEADERS = {
    "User-Agent": UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Origin": "https://www.bilibili.com",
    "Sec-Fetch-Site": "same-site",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Dest": "empty",
    "sec-ch-ua": '"Chromium";v="131", "Not_A Brand";v="24", "Google Chrome";v="131"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
}


def _bili_api(path, params, cfg, referer=BILI_REFERER, signed=True, retry=True):
    """调 B 站网页接口。

    `arc/search` 这类接口会间歇性回 -352（风控校验失败）或 HTTP 412（请求被拦截），
    本质是 IP/会话级的短时风控，几秒后自己就恢复。以前直接把错误抛给用户，界面上只
    剩「风控校验失败」和一片空白；这里补上浏览器头 + 匿名 buvid，被拦了等一会儿刷新
    WBI 密钥重试（最多 3 次），仍不行再给出「等几秒再点查找」的人话提示。
    """
    params = dict(params or {})
    for attempt in range(3):
        mix = _wbi_mixin(cfg, fresh=attempt > 0) if signed else ""
        if mix:
            qs = bili_web._signed(params, mix)
            url = "https://api.bilibili.com" + path + "?" + qs
        else:
            url = "https://api.bilibili.com" + path + "?" + urllib.parse.urlencode(params)
        headers = dict(_BILI_HEADERS)
        headers["Referer"] = referer
        req = urllib.request.Request(url, headers=headers)
        try:
            op = _opener("bilibili", cfg)
            _ensure_buvid(op)
            with op.open(req, timeout=12) as r:
                d = json.loads(r.read().decode("utf-8", "ignore"))
        except urllib.error.HTTPError as e:
            if e.code in (412, 429) and attempt < 2:
                _wbi_cache["at"] = 0.0
                time.sleep(1.6 + attempt * 1.6)
                continue
            if e.code == 412:
                raise RuntimeError(_BILI_RISK_MSG)
            raise RuntimeError("B站接口没连上：%s" % str(e)[:100])
        except Exception as e:
            raise RuntimeError("B站接口没连上：%s" % str(e)[:100])
        code = d.get("code")
        if code in (0, None):
            return d.get("data") or {}
        # -352 风控 / -412 拦截：等几秒、刷新密钥再试；-403 多半是 WBI 密钥过期
        if code in (-352, -412) and attempt < 2:
            _wbi_cache["at"] = 0.0
            time.sleep(1.6 + attempt * 1.6)
            continue
        if code == -403 and signed and retry:
            _wbi_cache["at"] = 0.0
            return _bili_api(path, params, cfg, referer, signed, False)
        if code in (-352, -412):
            raise RuntimeError(_BILI_RISK_MSG)
        msg = str(d.get("message") or "返回异常")
        if code == -403:
            msg += "（去「账号」面板刷新一下 B站 Cookie 再试）"
        raise RuntimeError("B站：%s" % msg[:100])


def _creator_card_bili(x):
    mid = str(x.get("mid") or "")
    name = html.unescape(str(x.get("uname") or x.get("name") or "未命名"))
    face = _https(x.get("face") or x.get("avatar"))
    sign = str(x.get("usign") or x.get("sign") or "")
    official = x.get("official_verify") or {}
    if official.get("desc"):
        sign = str(official.get("desc"))
    return {
        "id": "bili:" + mid,
        "platform": "bilibili",
        "platform_name": "B站",
        "name": name,
        "url": "https://space.bilibili.com/" + mid,
        "avatar": face,
        "fans": _fans(x.get("fans")),
        "desc": sign[:90],
        "verified": official.get("type") in (0, 1),
    }


def search_creators(q, cfg):
    """按名字找创作者，目前 B站 用户名搜索最稳；其它平台可贴主页链接。"""
    q = str(q or "").strip()
    if not q:
        return {"ok": False, "error": "先输入创作者名字"}
    data = _bili_api("/x/web-interface/wbi/search/type",
                     {"search_type": "bili_user", "keyword": q, "page": 1},
                     cfg, referer="https://www.bilibili.com/")
    raw = data.get("result") or []
    cards = [_creator_card_bili(x) for x in raw if str(x.get("mid") or "")]
    # 完全同名且粉丝多的排最前（影视飓风这种大号一眼就能认出来）
    cards.sort(key=lambda c: (c["name"].lower() == q.lower(), c["fans"]), reverse=True)
    return {
        "ok": bool(cards),
        "mode": "creators",
        "q": q,
        "creators": cards[:20],
        "total": int(data.get("numResults") or len(cards)),
        "hint": "按名字搜索目前走 B站；抖音 / 小红书 / YouTube 请直接贴主页链接",
        "error": "" if cards else "没搜到这个创作者，试试直接贴主页链接",
    }


_creator_meta_cache = {}


def _bili_creator(mid, cfg, fallback_name=""):
    now = time.time()
    hit = _creator_meta_cache.get(mid)
    if hit and now - hit[0] < 300:
        return hit[1]
    info, stat = {}, {}
    try:
        info = _bili_api("/x/space/wbi/acc/info", {"mid": mid}, cfg,
                         referer="https://space.bilibili.com/%s" % mid)
    except Exception:
        pass
    try:
        stat = _bili_api("/x/relation/stat", {"vmid": mid}, cfg, signed=False,
                         referer="https://space.bilibili.com/%s" % mid)
    except Exception:
        pass
    c = {
        "id": "bili:" + str(mid),
        "platform": "bilibili",
        "platform_name": "B站",
        "name": html.unescape(str(info.get("name") or fallback_name or "B站 UP 主")),
        "url": "https://space.bilibili.com/%s" % mid,
        "avatar": _https(info.get("face")),
        "fans": _fans(stat.get("follower")),
        "desc": str(info.get("sign") or "")[:90],
    }
    if c["name"] != "B站 UP 主":
        _creator_meta_cache[mid] = (now, c)
    return c


def _bili_space_search(mid, name, cfg, page, limit, order, keyword, creator=None):
    """主页接口被风控时的兜底：用 B站搜索接口按 UP 主名字搜视频，再按 mid 过滤。

    搜索结果里会混进别人的视频，所以按 mid 过滤后每页条数不固定；一页不够就顺着
    往下多翻两页搜索，尽量凑够 limit 条。拿不到任何结果返回 None，交回原错误。
    """
    name = str(name or "").strip()
    if not name or name == "B站 UP 主":
        return None
    kw = name if not keyword else (name + " " + str(keyword))
    cur = max(1, int(page or 1))
    collected, seen = [], set()
    num_pages = 0
    last_page = cur
    raw_any = False
    for _ in range(3):
        params = {"search_type": "video", "keyword": kw,
                  "order": order if order in ("pubdate", "click", "stow") else "pubdate",
                  "page": cur, "page_size": 50}
        data = _bili_api("/x/web-interface/wbi/search/type", params, cfg,
                         referer="https://search.bilibili.com/")
        res = data.get("result") or []
        try:
            num_pages = int(data.get("numPages") or 0)
        except (TypeError, ValueError):
            num_pages = 0
        if res:
            raw_any = True
        for r0 in res:
            if str(r0.get("mid")) != str(mid):
                continue
            bvid = str(r0.get("bvid") or "")
            low = bvid.lower()
            if not bvid or low in seen:
                continue
            seen.add(low)
            title = html.unescape(re.sub(r"<[^>]+>", "", str(r0.get("title") or "")))
            pic = _https(r0.get("pic"))
            try:
                views = int(r0.get("play") or 0)
            except (TypeError, ValueError):
                views = 0
            collected.append({
                "id": "bilibili:" + low,
                "url": "https://www.bilibili.com/video/" + bvid,
                "title": title,
                "author": html.unescape(str(r0.get("author") or name)),
                "cover": pic, "thumb": pic,
                "duration": _dur(r0.get("duration")),
                "date": _fmt_date(r0.get("pubdate")),
                "platform": "bilibili",
                "views": views,
            })
        last_page = cur
        if not res or (num_pages and cur >= num_pages):
            break
        cur += 1
        if len(collected) >= max(limit, 30):
            break
    if creator is None:
        creator = _bili_creator(mid, cfg, name)
    if not collected:
        return None if not raw_any else {
            "ok": True, "mode": "videos", "creator": creator,
            "items": [], "total": 0, "has_more": False, "next": "",
            "order": order, "keyword": keyword,
            "hint": "B站主页接口被风控拦了，搜索兜底也没找到这个号的作品；稍等几秒再点「查找」重试",
        }
    has_more = bool(num_pages and last_page < num_pages)
    return {
        "ok": True, "mode": "videos", "creator": creator,
        "items": collected, "total": 0, "has_more": has_more,
        "next": str(last_page + 1) if has_more else "",
        "order": order, "keyword": keyword,
        "hint": "B站主页接口被风控拦了，先用搜索接口兜底列出（可能不全；稍等几秒再点「查找」可刷新完整列表）",
    }


def _bili_space(mid, cfg, page=1, limit=30, order="pubdate", keyword="",
                name_hint=""):
    # B站 单页最多认 50 条，ps=60 会直接报「请求错误」
    limit = max(5, min(50, int(limit or 30)))
    params = {"mid": mid, "ps": limit, "pn": page,
              "order": order or "pubdate", "platform": "web"}
    if keyword:
        params["keyword"] = keyword
    try:
        data = _bili_api("/x/space/wbi/arc/search", params, cfg,
                         referer="https://space.bilibili.com/%s/video" % mid)
    except RuntimeError as e:
        # 主页接口被风控（-352 / 412）时，用搜索接口按名字兜底列一批，别让页面空着。
        # 匿名状态下 acc/info 也可能一起被拦：优先用前端点进来时带的 UP 主名字，
        # 有名字就不再去等 acc/info 重试，直接查搜索接口，省掉十来秒的空等。
        fb = None
        try:
            name = str(name_hint or "").strip()
            creator = None
            if not name:
                meta = _bili_creator(mid, cfg)
                name = str(meta.get("name") or "").strip()
                if name and name != "B站 UP 主":
                    creator = meta
                else:
                    name = ""
            if name:
                if creator is None:
                    creator = {"id": "bili:" + str(mid), "platform": "bilibili",
                               "platform_name": "B站", "name": name,
                               "url": "https://space.bilibili.com/%s" % mid,
                               "avatar": "", "fans": 0, "desc": ""}
                fb = _bili_space_search(mid, name, cfg, page, limit, order,
                                        keyword, creator)
        except Exception:
            fb = None
        if fb is not None and fb.get("items"):
            return fb
        raise e
    pg = data.get("page") or {}
    vlist = (data.get("list") or {}).get("vlist") or []
    total = int(pg.get("count") or 0)
    creator = _bili_creator(mid, cfg, vlist[0].get("author") if vlist else "")
    items = []
    for v in vlist:
        bvid = str(v.get("bvid") or "")
        if not bvid:
            continue
        items.append({
            "id": "bilibili:" + bvid.lower(),
            "url": "https://www.bilibili.com/video/" + bvid,
            "title": html.unescape(str(v.get("title") or "")),
            "author": html.unescape(str(v.get("author") or creator["name"])),
            "cover": _https(v.get("pic")),
            "duration": _dur(v.get("length")),
            "date": _fmt_date(v.get("created")),
            "platform": "bilibili",
            "views": int(v.get("play") or 0),
            "thumb": _https(v.get("pic")),
        })
    has_more = bool(items) and page * limit < total
    return {
        "ok": True, "mode": "videos", "creator": creator,
        "items": items, "total": total, "has_more": has_more,
        "next": str(page + 1) if has_more else "",
        "order": order, "keyword": keyword,
    }


DOUYIN_HINT = ("抖音主页接口有反爬校验：先在「账号」面板刷新抖音 Cookie 再试；"
               "也可以把主页里批量复制的作品链接直接粘到「链接下载」页")
XHS_HINT = ("小红书主页接口需要登录签名：先在「账号」面板刷新小红书 Cookie 再试；"
            "也可以把笔记链接批量粘到「链接下载」页")


def _douyin_user(sec_uid, cfg, cursor="0", limit=20):
    url = ("https://www.iesdouyin.com/web/api/v2/aweme/post/"
           "?sec_uid=%s&count=%d&max_cursor=%s"
           % (urllib.parse.quote(sec_uid), limit, urllib.parse.quote(str(cursor or "0"))))
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Referer": "https://www.douyin.com/user/" + sec_uid,
        "Accept": "application/json, text/plain, */*",
    })
    try:
        with _opener("douyin", cfg).open(req, timeout=10) as r:
            raw = r.read()
        d = json.loads(raw.decode("utf-8", "ignore"))
    except Exception:
        raise RuntimeError(DOUYIN_HINT)
    awemes = d.get("aweme_list") or []
    if not awemes:
        raise RuntimeError(DOUYIN_HINT)
    items = []
    for a in awemes:
        aid = str(a.get("aweme_id") or "")
        if not aid:
            continue
        cover = ""
        try:
            cover = (a.get("video") or {}).get("cover") or {}
            cover = (cover.get("url_list") or [""])[0]
        except Exception:
            pass
        items.append({
            "id": "douyin:" + aid,
            "url": "https://www.douyin.com/video/" + aid,
            "title": str(a.get("desc") or "作品 " + aid),
            "author": str((a.get("author") or {}).get("nickname") or ""),
            "cover": _https(cover),
            "thumb": _https(cover),
            "duration": int((a.get("video") or {}).get("duration") or 0) // 1000,
            "date": _fmt_date(a.get("create_time")),
            "platform": "douyin",
        })
    has_more = bool(d.get("has_more"))
    author0 = awemes[0].get("author") or {}
    av = (author0.get("avatar_larger") or {}).get("url_list") or []
    return {
        "ok": True, "mode": "videos",
        "creator": {
            "id": "douyin:" + sec_uid, "platform": "douyin",
            "platform_name": "抖音",
            "name": str(author0.get("nickname") or "抖音创作者"),
            "url": "https://www.douyin.com/user/" + sec_uid,
            "avatar": _https(av[0] if av else ""),
        },
        "items": items, "total": 0, "has_more": has_more,
        "next": str(d.get("max_cursor") or "") if has_more else "",
    }


def _xhs_user(uid, cfg, cursor="", limit=30):
    url = ("https://www.xiaohongshu.com/api/sns/web/v1/user_posted"
           "?num=%d&cursor=%s&user_id=%s&image_formats=jpg,webp,avif"
           % (limit, urllib.parse.quote(str(cursor or "")), urllib.parse.quote(uid)))
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Referer": "https://www.xiaohongshu.com/user/profile/" + uid,
        "Accept": "application/json, text/plain, */*",
    })
    try:
        with _opener("xiaohongshu", cfg).open(req, timeout=10) as r:
            d = json.loads(r.read().decode("utf-8", "ignore"))
        notes = (d.get("data") or {}).get("notes") or []
        if not notes:
            raise ValueError("empty")
    except Exception:
        raise RuntimeError(XHS_HINT)
    items = []
    for n in notes:
        nid = str(n.get("note_id") or "")
        if not nid:
            continue
        nd = n.get("note_card") or n
        cover = ""
        try:
            cover = (nd.get("cover") or {}).get("url_default") or ""
            if isinstance(cover, dict):
                cover = (cover.get("url_list") or [""])[0]
        except Exception:
            pass
        items.append({
            "id": "xiaohongshu:" + nid,
            "url": "https://www.xiaohongshu.com/explore/" + nid,
            "title": str(nd.get("display_title") or nd.get("title") or "笔记 " + nid),
            "author": str((nd.get("user") or {}).get("nickname") or ""),
            "cover": _https(cover), "thumb": _https(cover),
            "duration": 0, "date": "", "platform": "xiaohongshu",
        })
    has_more = bool((d.get("data") or {}).get("has_more"))
    return {
        "ok": True, "mode": "videos",
        "creator": {"id": "xhs:" + uid, "platform": "xiaohongshu",
                    "platform_name": "小红书",
                    "name": str((notes[0].get("note_card") or {}).get("user", {}).get("nickname") or "小红书创作者"),
                    "url": "https://www.xiaohongshu.com/user/profile/" + uid},
        "items": items, "total": 0, "has_more": has_more,
        "next": str((d.get("data") or {}).get("cursor") or "") if has_more else "",
    }


def _ytdlp_flat(url, cfg, page=1, limit=30):
    """通用频道 / 播放列表 / 合集扁平列举：只取元数据，不下载视频。"""
    try:
        import yt_dlp
    except Exception:
        raise RuntimeError("缺少 yt-dlp 组件，没法列举这个主页")
    pid, pname, _ = core.detect_platform(url)
    proxy = ((cfg or {}).get("proxy") or "").strip()
    if pid in core.OVERSEAS and not proxy:
        proxy = core.resolve_proxy(pid, proxy)
    ck = _cookie_path(pid)
    opts = {
        "quiet": True, "no_warnings": True, "skip_download": True,
        "extract_flat": "in_playlist", "lazy_playlist": False,
        "playliststart": (page - 1) * limit + 1,
        "playlistend": page * limit,
        "ignoreerrors": True, "socket_timeout": 15, "retries": 1,
        "http_headers": {"User-Agent": core.UA_PC},
    }
    if proxy:
        opts["proxy"] = proxy
    if os.path.isfile(ck):
        opts["cookiefile"] = ck
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:
        raise RuntimeError("这个主页没列出来：%s" % str(e)[:140])
    if not info:
        raise RuntimeError("这个主页没解析出作品列表，确认链接能不能在浏览器打开")
    entries = list(info.get("entries") or [])
    if not entries:
        raise RuntimeError("这个主页没有可取的作品，或需要登录 / 代理")
    items = []
    for e in entries:
        if not e:
            continue
        u = str(e.get("url") or "").strip()
        vid = str(e.get("id") or "")
        if not u:
            if "youtube" in (info.get("extractor_key") or "").lower() and vid:
                u = "https://www.youtube.com/watch?v=" + vid
            else:
                continue
        if not u.startswith("http"):
            continue
        ep, epname, _ = core.detect_platform(u)
        cover = str(e.get("thumbnail") or "")
        if not cover and isinstance(e.get("thumbnails"), list) and e["thumbnails"]:
            cover = str(e["thumbnails"][-1].get("url") or "")
        title = str(e.get("title") or "").strip()
        if not title:
            title = "视频 " + (vid or u[-12:])
        items.append({
            "id": ep + ":" + vid.lower() if vid else core.video_key(u),
            "url": u, "title": title,
            "author": str(e.get("uploader") or e.get("channel") or ""),
            "cover": cover, "thumb": cover,
            "duration": int(e.get("duration") or 0),
            "date": _fmt_date(e.get("timestamp")),
            "platform": ep,
        })
    if not items:
        raise RuntimeError("这个主页没有可取的作品，或需要登录 / 代理")
    cname = str(info.get("title") or info.get("uploader") or info.get("channel")
                or pname or "合集")
    return {
        "ok": True, "mode": "videos",
        "creator": {
            "id": (pid or "generic") + ":" + str(info.get("id") or ""),
            "platform": pid, "platform_name": epname or pname or "合集",
            "name": cname, "url": url,
            "avatar": _https(str(info.get("thumbnail") or "")),
            "fans": 0,
        },
        "items": items,
        "total": int(info.get("playlist_count") or 0),
        "has_more": len(items) >= limit,
        "next": str(page + 1) if len(items) >= limit else "",
    }


def is_creator_url(url):
    """是不是创作者主页 / 合集 / 播放列表（用于链接页给跳转提示）。"""
    u = str(url or "")
    if not u.startswith(("http://", "https://")):
        return False
    h = (urllib.parse.urlsplit(u).hostname or "").lower()
    p = urllib.parse.urlsplit(u).path
    if "bilibili.com" in h:
        return bool(re.search(r"^/space/\d+", p) or re.search(r"^/\d+(?:/video)?/?$", p)
                    or re.search(r"/lists/\d+", p)
                    or "/favlist" in p or "/channel/collectiondetail" in p
                    or "/playlist" in p)
    if "douyin.com" in h:
        return bool(re.search(r"^/user/[\w-]+", p) or "/collection/" in p or "/mix/" in p)
    if "xiaohongshu.com" in h:
        return "/user/profile/" in p
    if "kuaishou.com" in h:
        return "/profile/" in p
    if "youtube.com" in h:
        return bool(p.startswith(("/@", "/channel/", "/c/", "/playlist", "/user/")))
    if "weibo.com" in h:
        return bool(re.search(r"^/u/\d+", p))
    if "tiktok.com" in h:
        return bool(re.search(r"^/@[\w.-]+", p))
    if "hongguoduanju.com" in h:
        # 短剧的详情页 / 播放页（带不带集数都算）：整部剧的分集列表
        return bool(re.search(r"^/(?:player|detail)(?:/|$)", p) or "series_id=" in u)
    if "novelquickapp.com" in h:
        # 红果 App 的分享短链，服务端跟一次重定向拿到剧集编号
        return True
    return False


def resolve(query, cfg=None, cursor="", limit=30, order="pubdate", keyword="",
            refresh=False, name_hint=""):
    """入口：URL -> 直接列作品；名字 -> 返回候选创作者。"""
    cfg = cfg or {}
    q = str(query or "").strip()
    if not q:
        return {"ok": False, "error": "先输入创作者名字或主页链接"}
    try:
        limit = max(5, min(60, int(limit)))
    except (TypeError, ValueError):
        limit = 30
    try:
        page = max(1, min(200, int(cursor or 1)))
    except (TypeError, ValueError):
        page = 1

    urls = core.find_urls(q) if "http" in q.lower() else []
    if not urls:
        return search_creators(q, cfg)

    url = urls[0]
    key = (url, page, limit, order, keyword)
    if not refresh:
        with _cache_lock:
            hit = _page_cache.get(key)
        if hit and time.time() - hit[0] < CACHE_TTL:
            return hit[1]

    h = (urllib.parse.urlsplit(url).hostname or "").lower()
    p = urllib.parse.urlsplit(url).path
    try:
        if "bilibili.com" in h:
            m = re.search(r"(?:^|/)space/(\d+)", p) or re.search(r"^/(\d+)(?:/video)?/?$", p)
            if m and not re.search(r"/lists/\d+", p):
                r = _bili_space(m.group(1), cfg, page, limit, order, keyword,
                                name_hint=name_hint)
            else:
                r = _ytdlp_flat(url, cfg, page, limit)
        elif "douyin.com" in h or "iesdouyin.com" in h:
            m = re.search(r"/user/(MS4wLjAB[\w-]+)", url)
            if not m:
                raise RuntimeError("这不是抖音主页链接，请贴 www.douyin.com/user/... 形式的地址")
            r = _douyin_user(m.group(1), cfg, cursor, limit)
        elif "xiaohongshu.com" in h:
            m = re.search(r"/user/profile/([\w-]+)", url)
            if not m:
                raise RuntimeError("这不是小红书主页链接，请贴 .../user/profile/... 形式的地址")
            r = _xhs_user(m.group(1), cfg, cursor, limit)
        elif "kuaishou.com" in h and "/profile/" in p:
            raise RuntimeError("快手主页列作品需要登录态，暂时支持贴具体作品链接批量下载")
        elif "hongguoduanju.com" in h:
            import hongguo
            r = hongguo.resolve_series(url, page, limit)
        else:
            r = _ytdlp_flat(url, cfg, page, limit)
    except RuntimeError as e:
        return {"ok": False, "error": str(e), "mode": "videos", "items": []}
    except Exception as e:
        return {"ok": False, "error": "解析失败：%s" % str(e)[:140],
                "mode": "videos", "items": []}

    if r.get("ok"):
        r["items"] = r["items"][:MAX_ITEMS]
        with _cache_lock:
            if len(_page_cache) > 120:
                _page_cache.clear()
            _page_cache[key] = (time.time(), r)
    return r


def clear_cache():
    with _cache_lock:
        _page_cache.clear()
        _creator_meta_cache.clear()
