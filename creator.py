# -*- coding: utf-8 -*-
"""创作者主页 / 合集：搜名字找号、贴主页列作品、分页展开、勾选批量下载。

设计原则：
  - B 站走官方 WBI 接口（带用户自己的 Cookie），列表带标题 / 封面 / 时长 / 日期，最快最全；
  - YouTube / 微博 / B站合集 / 其它 yt-dlp 认识的频道或列表走扁平解析，不拉视频本身；
  - 抖音 / 小红书主页有 JS 反爬，列不出来时给明确可执行的提示，不假装「搜不到」。
"""
import html
import http.client
import http.cookiejar
import json
import os
import random
import re
import ssl
import string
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
# 抖音 web 接口的 UA：签名（a_bogus）和请求头必须用同一个，改了就 403
UA_DY = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
         "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")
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


def _bili_pic(u):
    """B站合集封面有的给 archive.biliimg.com：换成 i0.hdslb.com 走图片代理和缩略图。"""
    u = _https(u)
    if "://archive.biliimg.com/" in u:
        u = u.replace("://archive.biliimg.com/", "://i0.hdslb.com/", 1)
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


def _cookie_file(pid, cfg):
    """这个平台 Cookie 文件的绝对路径（配置里指定了别的文件就优先用它）。"""
    cfg = cfg or {}
    ck = str(cfg.get("cookies_file") or "").strip()
    if ck and not os.path.isabs(ck):
        ck = os.path.join(paths_mod.data_dir(), ck)
    if ck and os.path.isfile(ck):
        return ck
    return _cookie_path(pid)


def _opener(pid, cfg):
    """复用带 Cookie 的 opener，避免每翻一页都重读 Cookie 文件。"""
    proxy = core.resolve_proxy(pid, (cfg or {}).get("proxy"))
    ck = _cookie_file(pid, cfg)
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
    else:
        # 国内平台显式直连：不补空代理的话 build_opener 会把系统 / 环境变量代理带进来
        handlers.append(urllib.request.ProxyHandler({}))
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


_BILI_RISK_MSG = ("B站这会儿限流了（列表暂时取不到）：等几秒再点「查找」重试就行；"
                  "在「账号」面板登录 B站 会更稳")
_BILI_RISK_CODES = (-352, -412, -799)   # 风控校验失败 / 拦截 / 请求过于频繁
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


def _bili_api(path, params, cfg, referer=BILI_REFERER, signed=True, retry=True,
              attempts=3):
    """调 B 站网页接口。

    `arc/search` 这类接口会间歇性回 -352（风控校验失败）或 HTTP 412（请求被拦截），
    本质是 IP/会话级的短时风控，几秒后自己就恢复。以前直接把错误抛给用户，界面上只
    剩「风控校验失败」和一片空白；这里补上浏览器头 + 匿名 buvid，被拦了等一会儿刷新
    WBI 密钥重试（最多 attempts 次），仍不行再给出「等几秒再点查找」的人话提示。
    有备用通道的调用方（主页列表）可以传 attempts=1，被拦就立刻换通道，别硬重试。
    """
    params = dict(params or {})
    attempts = max(1, int(attempts or 1))
    for attempt in range(attempts):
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
            if e.code in (412, 429) and attempt < attempts - 1:
                _wbi_cache["at"] = 0.0
                time.sleep(0.8 + attempt * 1.0)
                continue
            if e.code in (412, 429):
                raise RuntimeError(_BILI_RISK_MSG)
            raise RuntimeError("B站接口没连上：%s" % str(e)[:100])
        except Exception as e:
            raise RuntimeError("B站接口没连上：%s" % str(e)[:100])
        code = d.get("code")
        if code in (0, None):
            return d.get("data") or {}
        # -352 风控 / -412 拦截 / -799 频繁：等一会儿、刷新密钥再试；-403 多半是 WBI 密钥过期
        if code in _BILI_RISK_CODES and attempt < attempts - 1:
            _wbi_cache["at"] = 0.0
            time.sleep(0.8 + attempt * 1.0)
            continue
        if code == -403 and signed and retry:
            _wbi_cache["at"] = 0.0
            return _bili_api(path, params, cfg, referer, signed, False)
        if code in _BILI_RISK_CODES:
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


def _search_creators_bili(q, cfg):
    data = _bili_api("/x/web-interface/wbi/search/type",
                     {"search_type": "bili_user", "keyword": q, "page": 1},
                     cfg, referer="https://www.bilibili.com/")
    raw = data.get("result") or []
    cards = [_creator_card_bili(x) for x in raw if str(x.get("mid") or "")]
    return cards, int(data.get("numResults") or len(cards))


def _douyin_search_users(q, cfg, limit=10):
    """抖音网页端按名字搜用户（discover/search）。

    这个接口比主页作品列表校验更严：必须带 webid / msToken 且 a_bogus 要覆盖
    全部参数，verifyFp/fp 放在 a_bogus 之后。拿不到（没登录 / 风控回了空列表）
    时静默返回空，前端会提示贴主页链接，不影响 B站 / YouTube 的结果。
    """
    pairs, raw_cookie, logged = _douyin_cookie(cfg or {})
    if not logged:
        return []
    try:
        import douyin_sign
        sig = douyin_sign.generate_abogus
    except Exception:
        return []
    uifid = pairs.get("UIFID") or pairs.get("UIFID_TEMP") or ""
    fp = pairs.get("s_v_web_id") or ""
    base = "ABCDEFGHIGKLMNOPQRSTUVWXYZabcdefghigklmnopqrstuvwxyz0123456789="
    webid = "".join(random.choice(string.digits) for _ in range(19))
    mstoken = "".join(random.choice(base) for _ in range(107))
    params = [
        ("device_platform", "webapp"), ("aid", "6383"),
        ("channel", "channel_pc_web"), ("search_channel", "aweme_user_web"),
        ("keyword", q), ("search_source", "normal_search"),
        ("query_correct_type", "1"), ("is_filter_search", "0"),
        ("from_group_id", ""), ("disable_rs", "0"), ("offset", "0"),
        ("count", str(limit)), ("need_filter_settings", "1"),
        ("list_type", "single"),
        ("pc_search_top_1_params", '{"enable_ai_search_top_1":1}'),
        ("update_version_code", "170400"), ("pc_client_type", "1"),
        ("pc_libra_divert", "Windows"), ("support_h265", "1"),
        ("support_dash", "0"), ("cpu_core_num", "8"),
        ("version_code", "170400"), ("version_name", "17.4.0"),
        ("cookie_enabled", "true"), ("screen_width", "1920"),
        ("screen_height", "1080"), ("browser_language", "zh-CN"),
        ("browser_platform", "Win32"), ("browser_name", "Chrome"),
        ("browser_version", "130.0.0.0"), ("browser_online", "true"),
        ("engine_name", "Blink"), ("engine_version", "130.0.0.0"),
        ("os_name", "Windows"), ("os_version", "10"),
        ("device_memory", "8"), ("platform", "PC"), ("downlink", "10"),
        ("effective_type", "4g"), ("round_trip_time", "50"),
        ("webid", webid),
    ]
    if uifid:
        params.append(("uifid", uifid))
    params.append(("msToken", mstoken))
    api = "https://www.douyin.com/aweme/v1/web/discover/search/"
    sign_url = api + "?" + urllib.parse.urlencode(params)
    try:
        a_bogus = sig(sign_url, user_agent=UA_DY)
    except Exception:
        return []
    url = sign_url + "&a_bogus=" + urllib.parse.quote(a_bogus, safe="")
    if fp:
        url += ("&verifyFp=" + urllib.parse.quote(fp, safe="")
                + "&fp=" + urllib.parse.quote(fp, safe=""))
    headers = {
        "User-Agent": UA_DY,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Referer": "https://www.douyin.com/search/%s?type=user" % urllib.parse.quote(q),
        "Origin": "https://www.douyin.com",
        "Sec-Fetch-Site": "same-site", "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty", "Cookie": raw_cookie, "x-tt-argus": "1",
    }
    if uifid:
        headers["uifid"] = uifid
    try:
        proxy = core.resolve_proxy("douyin", (cfg or {}).get("proxy"))
        status, raw = _https_get_raw(url, headers, proxy, timeout=12)
        if status != 200:
            return []
        d = json.loads(raw.decode("utf-8", "ignore"))
    except Exception:
        return []
    cards = []
    for it in (d.get("user_list") or []):
        if not isinstance(it, dict):
            continue
        u = it.get("user_info") if isinstance(it.get("user_info"), dict) else it
        sec = str(u.get("sec_uid") or "")
        if not sec.startswith("MS4wLjAB"):
            continue
        avatar = ""
        for key in ("avatar_300x300", "avatar_168x168", "avatar_medium",
                    "avatar_thumb", "avatar_larger"):
            try:
                lst = (u.get(key) or {}).get("url_list") or []
                if lst and lst[0]:
                    avatar = lst[0]
                    break
            except Exception:
                continue
        name = str(u.get("nickname") or "").strip() or "抖音创作者"
        cards.append({
            "id": "douyin:" + sec,
            "platform": "douyin",
            "platform_name": "抖音",
            "name": name,
            "url": "https://www.douyin.com/user/" + sec,
            "avatar": _https(avatar),
            "fans": _fans(u.get("follower_count") or u.get("fans_count")),
            "desc": str(u.get("signature") or "")[:90],
            "verified": bool(it.get("is_verified") or u.get("verification_type")),
        })
        if len(cards) >= 10:
            break
    return cards


_yt_net = {"at": 0.0, "ok": False}


def _yt_search_ready(cfg):
    """YouTube 按名字搜频道：能走代理 / 直连能到境外再试，别让国内用户干等超时。"""
    proxy = core.resolve_proxy("youtube", (cfg or {}).get("proxy"))
    if proxy:
        return proxy, True
    now = time.time()
    with _cache_lock:
        if now - _yt_net["at"] < 300:
            return "", _yt_net["ok"]
    try:
        ok = bool(core.reach_overseas(0.8))
    except Exception:
        ok = False
    with _cache_lock:
        _yt_net.update(at=now, ok=ok)
    return "", ok


def _parse_count(s):
    s = str(s or "").replace(",", "").strip()
    m = re.search(r"([\d.]+)\s*([万亿]|[kKmM])?", s)
    if not m:
        return 0
    try:
        v = float(m.group(1))
    except ValueError:
        return 0
    mult = {"万": 10000, "亿": 100000000, "k": 1000, "K": 1000,
            "m": 1000000, "M": 1000000}.get(m.group(2) or "", 1)
    return int(v * mult)


def _youtube_search_channels(q, cfg, limit=8):
    proxy, ok = _yt_search_ready(cfg)
    if not ok:
        return []
    url = ("https://www.youtube.com/results?search_query="
           + urllib.parse.quote_plus(q) + "&sp=EgIQAg%253D%253D&hl=zh-CN")
    headers = {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    try:
        status, raw = _https_get_raw(url, headers, proxy, timeout=10)
        if status != 200:
            return []
        page = raw.decode("utf-8", "ignore")
        m = (re.search(r"var ytInitialData\s*=\s*(\{.*?\})\s*;\s*</script>", page, re.S)
             or re.search(r'ytInitialData"\]\s*=\s*(\{.*?\});', page, re.S))
        if not m:
            return []
        data = json.loads(m.group(1))
    except Exception:
        return []

    def walk(node):
        if isinstance(node, dict):
            if isinstance(node.get("channelRenderer"), dict):
                yield node["channelRenderer"]
                return
            for v in node.values():
                yield from walk(v)
        elif isinstance(node, list):
            for v in node:
                yield from walk(v)

    cards, seen = [], set()
    for cr in walk(data):
        cid = str(cr.get("channelId") or "")
        if not cid or cid in seen:
            continue
        title = cr.get("title") or {}
        name = str(title.get("simpleText") or "")
        if not name:
            runs = title.get("runs") or []
            name = str(runs[0].get("text") or "") if runs else ""
        if not name:
            continue
        seen.add(cid)
        avatar = ""
        try:
            avatar = (cr.get("thumbnail") or {}).get("thumbnails", [])[-1].get("url") or ""
        except Exception:
            avatar = ""
        if avatar.startswith("//"):
            avatar = "https:" + avatar
        subs, desc = 0, ""
        # 搜索结果里 subscriberCountText 有时放的是 @handle，真正的订阅数在
        # videoCountText（“102万位订阅者”）；两个都看一眼，别把 handle 当人数。
        handle = cr.get("subscriberCountText") or {}
        handle = str(handle.get("simpleText") or "")
        if not handle:
            handle = "".join(str(r.get("text") or "") for r in (handle.get("runs") or []))
        for key in ("videoCountText", "subscriberCountText"):
            t = cr.get(key) or {}
            s = str(t.get("simpleText") or "")
            if not s:
                s = "".join(str(r.get("text") or "") for r in (t.get("runs") or []))
            if not s:
                continue
            if ("订阅" in s or "subscriber" in s.lower()) and not subs:
                subs = _parse_count(s)
            elif not desc and not s.startswith("@"):
                desc = s
        ds = cr.get("descriptionSnippet") or {}
        if ds:
            desc = "".join(str(r.get("text") or "") for r in (ds.get("runs") or []))
        if handle.startswith("@"):
            desc = handle + ((" · " + desc) if desc else "")
        verified = False
        for b in (cr.get("ownerBadges") or []):
            try:
                if (b.get("metadataBadgeRenderer") or {}).get("style") == "BADGE_STYLE_TYPE_VERIFIED":
                    verified = True
                    break
            except Exception:
                continue
        cards.append({
            "id": "youtube:" + cid,
            "platform": "youtube",
            "platform_name": "YouTube",
            "name": name,
            "url": "https://www.youtube.com/channel/" + cid,
            "avatar": _https(avatar),
            "fans": subs,
            "desc": desc[:90],
            "verified": verified,
        })
        if len(cards) >= limit:
            break
    return cards


def search_creators(q, cfg):
    """按名字找创作者：返回各平台的主页卡片，点进主页列全部作品。

    B站按名字搜最稳；YouTube 在能连上时也搜频道；抖音走带签名 + msToken 的
    web 用户搜索（被风控 / 没登录时静默跳过）。小红书 / 快手 等暂时只能贴主页链接。
    """
    q = str(q or "").strip()
    if not q:
        return {"ok": False, "error": "先输入创作者名字"}
    cards, errs, bili_total = [], [], 0
    try:
        bc, bili_total = _search_creators_bili(q, cfg)
        cards.extend(bc)
    except Exception as e:
        errs.append(str(e))
    try:
        cards.extend(_douyin_search_users(q, cfg))
    except Exception:
        pass
    try:
        cards.extend(_youtube_search_channels(q, cfg))
    except Exception:
        pass
    seen, uniq = set(), []
    for c in cards:
        cid = c.get("id") or ""
        if cid and cid in seen:
            continue
        if cid:
            seen.add(cid)
        uniq.append(c)
    rank = {"bilibili": 0, "douyin": 1, "youtube": 2}
    # 完全同名且粉丝多的排最前（影视飓风这种大号一眼就能认出来）
    uniq.sort(key=lambda c: (c["name"].lower() == q.lower(),
                             c.get("fans") or 0,
                             -rank.get(c.get("platform"), 9)), reverse=True)
    if not uniq:
        msg = errs[0] if errs else ""
        if not msg:
            msg = "没搜到这个创作者"
        msg += "。抖音 / 小红书 / 快手 可以贴 TA 的主页链接或整段分享文案，粘上就直接列出作品"
        return {
            "ok": False, "mode": "creators", "q": q, "creators": [],
            "total": 0, "error": msg,
        }
    return {
        "ok": True,
        "mode": "creators",
        "q": q,
        "creators": uniq[:20],
        "total": max(bili_total, len(uniq)),
        "hint": "点账号卡片进入主页，可勾选或一键下载 TA 的全部作品；抖音 / 小红书 / 快手 也能直接贴主页链接",
        "error": "",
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
    if not info.get("name"):
        # acc/info 被风控时用公开的 card 接口补名字 / 头像 / 粉丝（偶尔也会被限，
        # 所以只是兜底，失败不影响下面逻辑）
        try:
            card = _bili_api("/x/web-interface/card", {"mid": mid}, cfg,
                             referer="https://www.bilibili.com/", signed=False).get("card") or {}
            if card.get("name"):
                info = {"name": card.get("name"), "face": card.get("face"),
                        "sign": card.get("sign")}
                if card.get("fans") is not None:
                    stat = {"follower": card.get("fans")}
        except Exception:
            pass
    if not stat.get("follower"):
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
            "ok": True, "mode": "videos", "kind": "works", "creator": creator,
        "types": _BILI_TYPES,
            "items": [], "total": 0, "has_more": False, "next": "",
            "order": order, "keyword": keyword,
            "hint": "B站主通道这会儿限流，搜索兜底也没找到这个号的作品；稍等几秒再点「查找」重试",
        }
    has_more = bool(num_pages and last_page < num_pages)
    return {
        "ok": True, "mode": "videos", "kind": "works", "creator": creator,
        "types": _BILI_TYPES,
        "items": collected, "total": 0, "has_more": has_more,
        "next": str(last_page + 1) if has_more else "",
        "order": order, "keyword": keyword,
        "hint": "B站主通道这会儿限流，先用搜索兜底列出（可能不全；稍等几秒再点「查找」可刷新完整列表）",
    }


def _bili_space_series(mid, cfg, page=1, limit=30, order="pubdate", keyword="",
                       creator=None):
    """主页接口被风控时的主力备胎：`x/series/recArchivesByKeywords`。

    这是 B站空间里「搜索投稿」用的接口，返回和 arc/search 一样的作品列表（bvid、
    标题、封面、播放、发布时间、总条数、分页），风控比 arc/search 松得多，实测同一
    时刻 arc/search 回 -799 时它照常 200。不支持排序（恒按最新发布），所以只在
    主接口被拦时用；支持关键词过滤。
    """
    ps = max(5, min(30, int(limit or 30)))
    pn = max(1, int(page or 1))
    params = {"mid": str(mid), "keywords": keyword or "", "ps": ps, "pn": pn}
    data = _bili_api("/x/series/recArchivesByKeywords", params, cfg,
                     referer="https://space.bilibili.com/%s/video" % mid)
    arcs = data.get("archives") or []
    pg = data.get("page") or {}
    try:
        total = int(pg.get("total") or 0)
    except (TypeError, ValueError):
        total = 0
    if creator is None:
        creator = _bili_creator(mid, cfg,
                                arcs[0].get("author") if arcs else "")
    items = []
    for a in arcs:
        bvid = str(a.get("bvid") or "")
        if not bvid:
            continue
        stat = a.get("stat") or {}
        pic = _https(a.get("pic"))
        items.append({
            "id": "bilibili:" + bvid.lower(),
            "url": "https://www.bilibili.com/video/" + bvid,
            "title": html.unescape(str(a.get("title") or "")),
            "author": creator["name"],
            "cover": pic, "thumb": pic,
            "duration": _dur(a.get("duration")),
            "date": _fmt_date(a.get("pubdate") or a.get("ctime")),
            "platform": "bilibili",
            "views": int(stat.get("view") or 0),
        })
    if total:
        has_more = pn * ps < total and bool(items)
    else:
        has_more = len(items) >= ps
    hint = ""
    if order and order not in ("pubdate", "default"):
        hint = "B站主通道这会儿限流，已自动走备用通道获取（按最新发布排序，暂不支持切换排序）"
    return {
        "ok": True, "mode": "videos", "kind": "works", "creator": creator,
        "types": _BILI_TYPES,
        "items": items, "total": total, "has_more": has_more,
        "next": str(pn + 1) if has_more else "",
        "order": order, "keyword": keyword,
        "hint": hint,
    }


# 网页端请求空间列表时随带的「设备指纹」参数（base64 的 WebGL / 显卡字符串），
# 和浏览器保持一致，能少触发风控校验
_BILI_DM_IMG_STR = "V2ViR0wgMS4wIChPcGVuR0wgRVMgMi4wIENocm9taXVtKQ"
_BILI_DM_COVER_STR = ("QU5HTEUgKEludGVsLCBJbnRlbChSKSBVSEQgR3JhcGhpY3MgNjIwICgweDAw"
                      "MDA5RkE1KSBEaXJlY3QzRDExIHZzXzVfMCBwc181XzAsIEQzRDExKUdvb2ds"
                      "ZSBJbmMuIChJbnRlbC")


def _bili_space(mid, cfg, page=1, limit=30, order="pubdate", keyword="",
                name_hint=""):
    # B站 单页最多认 50 条，ps=60 会直接报「请求错误」
    limit = max(5, min(50, int(limit or 30)))
    # 和网页端请求保持一致：带上 dm_img_* 设备指纹参数和 web_location，少触发 -352
    params = {"mid": mid, "ps": limit, "pn": page, "tid": 0,
              "order": order or "pubdate", "order_avoided": "true",
              "platform": "web", "web_location": "333.1387",
              "dm_img_list": "[]", "dm_img_str": _BILI_DM_IMG_STR,
              "dm_cover_img_str": _BILI_DM_COVER_STR,
              "dm_img_inter": '{"ds":[],"wh":[0,0,0],"of":[0,0,0]}'}
    if keyword:
        params["keyword"] = keyword
    try:
        # 主接口被限流就立刻换备用通道，不在这里反复重试（越刷越容易 -799）
        data = _bili_api("/x/space/wbi/arc/search", params, cfg, attempts=1,
                         referer="https://space.bilibili.com/%s/video" % mid)
    except RuntimeError as e:
        # 主页接口被限流（-352 / -412 / -799）时依次兜底，别让页面空着：
        #   1. 空间「搜索投稿」接口 recArchivesByKeywords：返回同样的作品列表 + 分页，
        #      风控松得多（实测同一时刻 arc/search 回 -799，它照常 200），首选；
        #   2. 搜索接口按 UP 主名字搜视频再按 mid 过滤（更旧一层备胎）。
        # 匿名状态下 acc/info 也可能一起被拦：优先用前端点进来时带的 UP 主名字。
        try:
            fb = _bili_space_series(mid, cfg, page, limit, order, keyword)
            if fb.get("items") or keyword:
                return fb
        except Exception:
            pass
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
        "ok": True, "mode": "videos", "kind": "works", "creator": creator,
        "types": _BILI_TYPES,
        "items": items, "total": total, "has_more": has_more,
        "next": str(page + 1) if has_more else "",
        "order": order, "keyword": keyword,
    }



_BILI_TYPES = ["works", "likes", "collections"]


def _bili_item_from(a, author_default=""):
    """B站各个列表接口里的单条视频 → 前端作品条目（主页 / 点赞 / 合集通用）。"""
    if not isinstance(a, dict):
        return None
    bvid = str(a.get("bvid") or "")
    aid = a.get("aid") or a.get("param")
    if bvid:
        vid, url = bvid, "https://www.bilibili.com/video/" + bvid
    elif aid:
        vid, url = "av%s" % aid, "https://www.bilibili.com/video/av%s" % aid
    else:
        return None
    author = a.get("author")
    if isinstance(author, dict):
        author = author.get("name") or author.get("uname")
    if not author:
        owner = a.get("owner")
        if isinstance(owner, dict):
            author = owner.get("name")
    pic = _https(a.get("pic") or a.get("cover"))
    stat = a.get("stat") or {}
    try:
        views = int(stat.get("view") or a.get("play") or 0)
    except (TypeError, ValueError):
        views = 0
    return {
        "id": "bilibili:" + vid.lower(),
        "url": url,
        "title": html.unescape(re.sub(r"<[^>]+>", "", str(a.get("title") or ""))),
        "author": html.unescape(str(author or author_default or "")),
        "cover": pic, "thumb": pic,
        "duration": _dur(a.get("duration") or a.get("length")),
        "date": _fmt_date(a.get("pubdate") or a.get("created") or a.get("ctime")),
        "platform": "bilibili",
        "views": views,
    }


def _bili_space_likes(mid, cfg, page=1, limit=30, name_hint=""):
    """B站「TA 公开的点赞（喜欢）视频」。隐私设置没公开时给一句人话。"""
    ps = max(5, min(50, int(limit or 30)))
    pn = max(1, int(page or 1))
    try:
        data = _bili_api("/x/space/like/video",
                         {"vmid": str(mid), "pn": pn, "ps": ps}, cfg,
                         signed=False,
                         referer="https://space.bilibili.com/%s/" % mid)
    except RuntimeError as e:
        if "隐私" in str(e) or "未公开" in str(e):
            raise RuntimeError("对方没公开点赞（喜欢）列表，看不了；可以改看 TA 的「作品」或「合集」")
        raise
    raw = data.get("list") or data.get("items") or []
    creator = _bili_creator(mid, cfg, name_hint)
    items = [x for x in (_bili_item_from(v, creator.get("name") or "") for v in raw) if x]
    try:
        total = int(data.get("count") or data.get("total") or 0)
    except (TypeError, ValueError):
        total = 0
    has_more = bool(items) and ((pn * ps < total) if total else len(items) >= ps)
    hint = ""
    if not items and pn == 1:
        hint = "对方没公开点赞（喜欢）列表，或者列表是空的；可以改看 TA 的「作品」或「合集」"
    return {
        "ok": True, "mode": "videos", "kind": "likes", "creator": creator,
        "items": items, "total": total, "has_more": has_more,
        "next": str(pn + 1) if has_more else "",
        "types": _BILI_TYPES, "hint": hint,
    }


def _bili_collections(mid, cfg, page=1, limit=20, name_hint=""):
    """B站 UP 主创建的合集 / 列表（seasons_series_list）。"""
    ps = max(5, min(20, int(limit or 20)))
    pn = max(1, int(page or 1))
    data = _bili_api("/x/polymer/web-space/seasons_series_list",
                     {"mid": str(mid), "page_num": pn, "page_size": ps}, cfg,
                     signed=False,
                     referer="https://space.bilibili.com/%s/lists" % mid)
    il = data.get("items_lists") or {}
    pg = il.get("page") or {}
    try:
        total = int(pg.get("total") or 0)
    except (TypeError, ValueError):
        total = 0
    cols = []
    for kind, key, idkey in (("season", "seasons_list", "season_id"),
                             ("series", "series_list", "series_id")):
        for s in il.get(key) or []:
            meta = s.get("meta") or {}
            sid = meta.get(idkey) or meta.get("id")
            if not sid:
                continue
            arcs = s.get("archives") or []
            cover = _bili_pic(meta.get("cover") or (arcs[0].get("pic") if arcs else ""))
            try:
                cnt = int(meta.get("total") or len(arcs) or 0)
            except (TypeError, ValueError):
                cnt = len(arcs)
            cols.append({
                "id": "bili-%s:%s:%s" % (kind, mid, sid),
                "platform": "bilibili", "platform_name": "B站",
                "type": kind, "list_id": str(sid),
                "name": str(meta.get("title") or meta.get("name") or "合集"),
                "cover": cover, "count": cnt,
                "desc": str(meta.get("description") or "")[:80],
                "url": "https://space.bilibili.com/%s/lists/%s?type=%s" % (mid, sid, kind),
            })
    creator = _bili_creator(mid, cfg, name_hint)
    has_more = bool(cols) and ((pn * ps < total) if total else len(cols) >= ps)
    hint = "" if cols else "TA 还没有创建合集或列表"
    return {
        "ok": True, "mode": "collections", "kind": "collections",
        "creator": creator, "collections": cols,
        "total": total or len(cols), "has_more": has_more,
        "next": str(pn + 1) if has_more else "",
        "types": _BILI_TYPES, "hint": hint,
    }


def _bili_collection_items(mid, list_id, list_type, cfg, page=1, limit=30):
    """B站某个合集 / 列表里的全部作品（按页取）。"""
    ps = max(5, min(30, int(limit or 30)))
    pn = max(1, int(page or 1))
    if list_type == "series":
        data = _bili_api("/x/series/archives",
                         {"mid": str(mid), "series_id": str(list_id),
                          "only_normal": "true", "sort": "desc",
                          "pn": pn, "ps": ps}, cfg, signed=False,
                         referer="https://space.bilibili.com/%s/lists/%s?type=series"
                                 % (mid, list_id))
    else:
        list_type = "season"
        data = _bili_api("/x/polymer/web-space/seasons_archives_list",
                         {"mid": str(mid), "season_id": str(list_id),
                          "sort_reverse": "false", "page_num": pn,
                          "page_size": ps}, cfg, signed=False,
                         referer="https://space.bilibili.com/%s/lists/%s?type=season"
                                 % (mid, list_id))
    arcs = data.get("archives") or []
    pg = data.get("page") or {}
    try:
        total = int(pg.get("total") or 0)
    except (TypeError, ValueError):
        total = 0
    creator = _bili_creator(mid, cfg)
    items = [x for x in (_bili_item_from(a, creator.get("name") or "") for a in arcs) if x]
    has_more = bool(items) and ((pn * ps < total) if total else len(items) >= ps)
    meta = data.get("meta") or {}
    name = str(meta.get("title") or meta.get("name") or "").strip()
    return {
        "ok": True, "mode": "videos", "kind": "collections", "creator": creator,
        "items": items, "total": total, "has_more": has_more,
        "next": str(pn + 1) if has_more else "",
        "types": _BILI_TYPES,
        "collection": {
            "id": "bili-%s:%s:%s" % (list_type, mid, list_id),
            "platform": "bilibili", "platform_name": "B站",
            "type": list_type, "list_id": str(list_id),
            "name": name or ("合集" if list_type == "season" else "列表"),
            "url": "https://space.bilibili.com/%s/lists/%s?type=%s"
                   % (mid, list_id, list_type),
        },
    }

DOUYIN_HINT = ("抖音主页没列出来：可能是风控校验没过，等几秒再点「查找」重试；"
               "还不行就到「账号」面板刷新一下抖音 Cookie。"
               "也可以把主页里批量复制的作品链接直接粘到「链接下载」页")
_DY_NEED_LOGIN = ("抖音主页列作品需要登录：点右上角「设置」→「账号」登录抖音（或刷新抖音 Cookie），"
                  "再点「查找」。也可以把作品链接直接粘到「链接下载」页")
XHS_HINT = ("小红书主页接口需要登录签名：先在「账号」面板刷新小红书 Cookie 再试；"
            "也可以把笔记链接批量粘到「链接下载」页")

# 抖音 web 端「主页作品列表」接口：旧版 iesdouyin v2 接口已经返回 shark_fail，
# 新版要带 a_bogus 签名 + 登录态 Cookie 才能过网关。
# 参数保持最小集：实测多带 publish_video_strategy_type=2 会被静默截断成只回 10 条、
# has_more 变 0（翻不了页）；精简后能正常拿到整页 18 条并继续翻页。
_DY_API = "https://www.douyin.com/aweme/v1/web/aweme/post/"
_DY_FAV_API = "https://www.douyin.com/aweme/v1/web/aweme/favorite/"
_DY_MIX_LIST_API = "https://www.douyin.com/aweme/v1/web/mix/list/"
_DY_MIX_AWEME_API = "https://www.douyin.com/aweme/v1/web/mix/aweme/"
_DY_PARAMS = (
    ("device_platform", "webapp"), ("aid", "6383"), ("channel", "channel_pc_web"),
)
_DY_TYPES = ["works", "likes", "collections", "music"]
_DY_RISK_HINT = ("抖音主页没列出来：登录态可能失效或被风控拦了。先到「设置 → 账号」"
                 "刷新一下抖音 Cookie，等几秒再点「查找」重试；"
                 "也可以把主页里批量复制的作品链接直接粘到「链接下载」页")


def _is_douyin_host(h):
    h = (h or "").lower()
    return (h == "douyin.com" or h.endswith(".douyin.com")
            or h == "iesdouyin.com" or h.endswith(".iesdouyin.com"))


def _douyin_cookie(cfg):
    """读抖音 Cookie 文件 → (name -> value, 原始 Cookie 头, 是否已登录)。"""
    ck = _cookie_file("douyin", cfg)
    pairs, parts = {}, []
    if os.path.isfile(ck):
        cj = None
        try:
            cj = http.cookiejar.MozillaCookieJar(ck)
            cj.load(ignore_discard=True, ignore_expires=True)
        except Exception:
            cj = None
        if cj is not None:
            for c in cj:
                pairs[c.name] = c.value
                parts.append("%s=%s" % (c.name, c.value))
        else:
            # 兜底：按 Netscape 行硬拆（文件头被手改过时 MozillaCookieJar 会整份拒收）
            try:
                with open(ck, encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        line = line.strip()
                        if not line or (line.startswith("#") and "HttpOnly" not in line):
                            continue
                        if line.startswith("#HttpOnly_"):
                            line = line[10:]
                        cols = line.split("\t")
                        if len(cols) >= 7 and cols[5]:
                            pairs[cols[5]] = cols[6]
                            parts.append("%s=%s" % (cols[5], cols[6]))
            except Exception:
                pass
    logged = any(pairs.get(k) for k in ("sessionid", "sessionid_ss", "sid_tt"))
    # 扩展同步过来时同一个名字可能挂在 .douyin.com / www.douyin.com 两个域下；
    # 请求头里去过重，保证和上面 pairs 里 used 的值一致，别把旧值先发出去。
    raw_cookie = "; ".join("%s=%s" % (k, v) for k, v in pairs.items())
    return pairs, raw_cookie, bool(pairs) and logged


def _https_get_raw(url, headers, proxy="", timeout=15):
    """按原样大小写发 GET。

    urllib 会把请求头名字改成 Uifid / X-Tt-Argus / User-Agent→User-agent 这种首字母大写，
    而抖音网关对头名大小写敏感：名字一变就回 403「Signature Not Found」。
    所以这条路直接走 http.client，头名、头顺序都原样发出去。
    """
    u = urllib.parse.urlsplit(url)
    path = u.path + ("?" + u.query if u.query else "")
    ctx = ssl.create_default_context()
    conn = None
    proxy = (proxy or "").strip()
    try:
        if proxy:
            pu = urllib.parse.urlsplit(proxy if "://" in proxy else "http://" + proxy)
            conn = http.client.HTTPSConnection(pu.hostname, pu.port or 80,
                                               timeout=timeout, context=ctx)
            conn.set_tunnel(u.hostname, u.port or 443)
        else:
            conn = http.client.HTTPSConnection(u.hostname, u.port or 443,
                                               timeout=timeout, context=ctx)
        conn.putrequest("GET", path, skip_accept_encoding=True)
        for k, v in (headers or {}).items():
            conn.putheader(k, v)
        conn.putheader("Connection", "close")
        conn.endheaders()
        r = conn.getresponse()
        body = r.read()
        return r.status, body
    finally:
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass


def _first_url(v):
    """从抖音的 {url_list:[...]} / 字符串 / 列表里取第一个可用地址。"""
    if isinstance(v, str):
        return _https(v)
    if isinstance(v, dict):
        for u in (v.get("url_list") or []):
            if isinstance(u, str) and u.strip():
                return _https(u)
        return ""
    if isinstance(v, list):
        for u in v:
            if isinstance(u, str) and u.strip():
                return _https(u)
    return ""


def _douyin_creator_card(sec_uid, author0, fallback_name="抖音创作者"):
    author0 = author0 if isinstance(author0, dict) else {}
    avatar = ""
    for key in ("avatar_larger", "avatar_300x300", "avatar_medium", "avatar_thumb"):
        avatar = _first_url(author0.get(key))
        if avatar:
            break
    return {
        "id": "douyin:" + str(sec_uid or ""),
        "platform": "douyin", "platform_name": "抖音",
        "name": str(author0.get("nickname") or fallback_name or "抖音创作者"),
        "url": "https://www.douyin.com/user/" + str(sec_uid or ""),
        "avatar": avatar,
    }


def _douyin_parse_items(awemes):
    """抖音接口的 aweme_list → 前端作品条目 + 第一条的作者信息。"""
    items = []
    author0 = {}
    for a in (awemes or []):
        if not isinstance(a, dict):
            continue
        aid = str(a.get("aweme_id") or "")
        if not aid:
            continue
        if not author0 and isinstance(a.get("author"), dict) and a.get("author"):
            author0 = a.get("author")
        video = a.get("video") or {}
        cover = ""
        for key in ("cover", "origin_cover", "dynamic_cover"):
            try:
                urls = (video.get(key) or {}).get("url_list") or [""]
                if urls and urls[0]:
                    cover = urls[0]
                    break
            except Exception:
                continue
        if not cover:
            try:
                imgs = a.get("images") or []
                cover = ((imgs[0] or {}).get("url_list") or [""])[0] if imgs else ""
            except Exception:
                cover = ""
        is_note = bool(a.get("images")) or int(a.get("aweme_type") or 0) in (68, 150)
        try:
            duration = int(video.get("duration") or 0) // 1000
        except (TypeError, ValueError):
            duration = 0
        items.append({
            "id": "douyin:" + aid,
            "url": ("https://www.douyin.com/note/" if is_note else "https://www.douyin.com/video/") + aid,
            "title": str(a.get("desc") or "作品 " + aid),
            "author": str((a.get("author") or {}).get("nickname") or ""),
            "cover": _https(cover),
            "thumb": _https(cover),
            "duration": duration,
            "date": _fmt_date(a.get("create_time")),
            "platform": "douyin",
        })
    return items, author0


def _douyin_web_get(api, base, cfg, referer="https://www.douyin.com/"):
    """带登录 Cookie + a_bogus 签名的抖音 web GET（作品 / 喜欢 / 合集 / 原声共用）。"""
    pairs, raw_cookie, logged = _douyin_cookie(cfg)
    if not logged:
        raise RuntimeError(_DY_NEED_LOGIN)
    try:
        import douyin_sign
        sig = douyin_sign.generate_abogus  # 纯 Python a_bogus，见 douyin_sign.py
    except Exception:
        raise RuntimeError(DOUYIN_HINT)
    uifid = pairs.get("UIFID") or pairs.get("UIFID_TEMP") or ""
    fp = pairs.get("s_v_web_id") or ""
    proxy = core.resolve_proxy("douyin", (cfg or {}).get("proxy"))
    params = list(_DY_PARAMS) + [tuple(x) for x in (base or [])]
    if uifid:
        params.append(("uifid", uifid))
    # 签名在追加 verifyFp/fp 之前算；fp 只放 a_bogus 之后，不参与签名
    sign_url = api + "?" + urllib.parse.urlencode(params)
    if fp:
        tail = ("&verifyFp=" + urllib.parse.quote(fp, safe="")
                + "&fp=" + urllib.parse.quote(fp, safe=""))
    else:
        tail = ""
    d, status = None, 0
    for attempt in range(2):
        try:
            a_bogus = sig(sign_url, user_agent=UA_DY)
        except Exception:
            a_bogus = ""
        url = sign_url + (("&a_bogus=" + urllib.parse.quote(a_bogus, safe="")) if a_bogus else "") + tail
        headers = {
            "User-Agent": UA_DY,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Referer": referer,
            "Origin": "https://www.douyin.com",
            "Sec-Fetch-Site": "same-site",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Dest": "empty",
            "Cookie": raw_cookie,
            "x-tt-argus": "1",
        }
        if uifid:
            headers["uifid"] = uifid
        status = 0
        raw = b""
        try:
            status, raw = _https_get_raw(url, headers, proxy)
        except Exception:
            raw = b""
        d = None
        if status == 200:
            try:
                d = json.loads(raw.decode("utf-8", "ignore"))
            except Exception:
                d = None
        if isinstance(d, dict) and (d.get("aweme_list") is not None
                                    or d.get("mix_infos") is not None
                                    or d.get("status_code") in (0, None)):
            break
        d = None
        if attempt == 0:
            time.sleep(0.5)         # 风控 / 抖动：换一个 a_bogus 时间戳重试一次
    if not isinstance(d, dict):
        raise RuntimeError(_DY_RISK_HINT if status in (401, 403) else DOUYIN_HINT)
    return d


def _douyin_user(sec_uid, cfg, cursor="0", limit=18, kind="works"):
    """列抖音主页作品（kind=works）或公开的喜欢列表（kind=likes）。要登录态。"""
    try:
        count = max(10, min(20, int(limit or 18)))
    except (TypeError, ValueError):
        count = 18
    if kind == "likes":
        api = _DY_FAV_API
        referer = "https://www.douyin.com/user/%s?showTab=like" % sec_uid
    else:
        kind = "works"
        api = _DY_API
        referer = "https://www.douyin.com/user/%s" % sec_uid
    d = _douyin_web_get(api, [
        ("sec_user_id", sec_uid), ("max_cursor", str(cursor or "0")),
        ("count", str(count)),
    ], cfg, referer)
    awemes = d.get("aweme_list") or []
    if not awemes and d.get("status_code") not in (0, None):
        raise RuntimeError(DOUYIN_HINT)
    items, author0 = _douyin_parse_items(awemes)
    has_more = bool(d.get("has_more")) and bool(items)
    hint = ""
    if kind == "likes" and not items:
        hint = "对方没公开「喜欢」列表，或者列表是空的；可以改看 TA 的「作品」或「合集」"
    return {
        "ok": True, "mode": "videos", "kind": kind,
        "creator": _douyin_creator_card(sec_uid, author0),
        "items": items, "total": 0, "has_more": has_more,
        "next": str(d.get("max_cursor") or "") if has_more else "",
        "types": _DY_TYPES, "hint": hint,
    }


def _douyin_music(sec_uid, cfg, cursor="0", limit=18):
    """把主页作品里用过的原声整理成「音乐」列表（同一首只留一次，跳过没音频的）。"""
    try:
        count = max(10, min(20, int(limit or 18)))
    except (TypeError, ValueError):
        count = 18
    d = _douyin_web_get(_DY_API, [
        ("sec_user_id", sec_uid), ("max_cursor", str(cursor or "0")),
        ("count", str(count)),
    ], cfg, "https://www.douyin.com/user/%s" % sec_uid)
    awemes = d.get("aweme_list") or []
    if not awemes and d.get("status_code") not in (0, None):
        raise RuntimeError(DOUYIN_HINT)
    _items, author0 = _douyin_parse_items(awemes)
    creator = _douyin_creator_card(sec_uid, author0)
    tracks, seen = [], set()
    for a in awemes:
        if not isinstance(a, dict):
            continue
        m = a.get("music")
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id_str") or m.get("id") or "")
        if not mid or mid in seen:
            continue
        u = _first_url(m.get("play_url"))
        if not u:
            continue
        seen.add(mid)
        cov = (_first_url(m.get("cover_medium")) or _first_url(m.get("cover_large"))
               or _first_url(m.get("cover_thumb")))
        try:
            duration = int(m.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0
        title = str(m.get("title") or "").strip() or "原声"
        author = str(m.get("author") or m.get("owner_nickname") or "").strip() or creator["name"]
        tracks.append({
            "id": "douyin-music:" + mid, "url": u, "title": title,
            "author": author, "cover": cov, "thumb": cov,
            "duration": duration, "date": "", "platform": "douyin",
            "kind": "audio", "audio_label": "音乐",
        })
    has_more = bool(d.get("has_more")) and bool(awemes)
    if tracks:
        hint = "按这条主页的作品整理出用过的原声，同一首只列一次；没有音频地址的原声已跳过"
    else:
        hint = "这条主页的作品里没找到可下载的原声（可能被下架或没有音频地址）"
    return {
        "ok": True, "mode": "videos", "kind": "music", "creator": creator,
        "items": tracks, "total": 0, "has_more": has_more,
        "next": str(d.get("max_cursor") or "") if has_more else "",
        "types": _DY_TYPES, "hint": hint,
    }


def _douyin_mix_list(sec_uid, cfg, cursor="0", limit=18, name_hint=""):
    """列抖音主页创建的合集（mix_infos）；点进某一个再看里面作品。"""
    try:
        count = max(5, min(20, int(limit or 18)))
    except (TypeError, ValueError):
        count = 18
    d = _douyin_web_get(_DY_MIX_LIST_API, [
        ("sec_user_id", sec_uid), ("cursor", str(cursor or "0")),
        ("count", str(count)),
    ], cfg, "https://www.douyin.com/user/%s" % sec_uid)
    infos = d.get("mix_infos") or []
    if not infos and d.get("status_code") not in (0, None):
        raise RuntimeError(DOUYIN_HINT)
    cols, author0 = [], {}
    for m in infos:
        if not isinstance(m, dict):
            continue
        mid = str(m.get("mix_id") or "")
        if not mid:
            continue
        if not author0 and isinstance(m.get("author"), dict) and m.get("author"):
            author0 = m.get("author")
        st = m.get("statis") or {}
        try:
            cnt = int(st.get("updated_to_episode") or st.get("total") or 0)
        except (TypeError, ValueError):
            cnt = 0
        cols.append({
            "id": "douyin-mix:" + mid,
            "platform": "douyin", "platform_name": "抖音",
            "type": "mix", "list_id": mid,
            "name": str(m.get("mix_name") or "合集"),
            "cover": _first_url(m.get("cover_url")),
            "count": cnt,
            "desc": str(m.get("desc") or "")[:80],
            "url": "https://www.douyin.com/collection/" + mid,
        })
    creator = _douyin_creator_card(sec_uid, author0, name_hint or "抖音创作者")
    has_more = bool(d.get("has_more")) and bool(cols)
    return {
        "ok": True, "mode": "collections", "kind": "collections",
        "creator": creator, "collections": cols,
        "total": int(d.get("total") or len(cols)), "has_more": has_more,
        "next": str(d.get("cursor") or "") if has_more else "",
        "types": _DY_TYPES,
        "hint": "" if cols else "TA 还没有创建合集（或者合集没有公开）",
    }


def _douyin_mix_aweme(mix_id, cfg, cursor="0", limit=18):
    """某个抖音合集里的全部作品（按页取）。"""
    try:
        count = max(10, min(20, int(limit or 18)))
    except (TypeError, ValueError):
        count = 18
    d = _douyin_web_get(_DY_MIX_AWEME_API, [
        ("mix_id", str(mix_id)), ("cursor", str(cursor or "0")),
        ("count", str(count)),
    ], cfg, "https://www.douyin.com/collection/%s" % mix_id)
    awemes = d.get("aweme_list") or []
    if not awemes and d.get("status_code") not in (0, None):
        raise RuntimeError(DOUYIN_HINT)
    items, author0 = _douyin_parse_items(awemes)
    sec = str(author0.get("sec_uid") or "")
    creator = _douyin_creator_card(sec, author0, "抖音合集")
    if not sec and not creator.get("avatar"):
        creator["name"] = "抖音合集"
    has_more = bool(d.get("has_more")) and bool(items)
    return {
        "ok": True, "mode": "videos", "kind": "collections", "creator": creator,
        "items": items, "total": 0, "has_more": has_more,
        "next": str(d.get("cursor") or d.get("max_cursor") or "") if has_more else "",
        "types": _DY_TYPES,
        "collection": {
            "id": "douyin-mix:" + str(mix_id),
            "platform": "douyin", "platform_name": "抖音",
            "type": "mix", "list_id": str(mix_id),
            "name": "合集", "url": "https://www.douyin.com/collection/%s" % mix_id,
        },
    }

def _douyin_sec_from_url(url):
    """从主页地址里取 sec_uid（/user/…、/share/user/…、?sec_uid=… 都认）。"""
    try:
        u = urllib.parse.urlsplit(url)
    except Exception:
        return ""
    p, q = u.path or "", u.query or ""
    m = (re.search(r"/(?:share/)?user/(MS4wLjAB[\w-]+)", p)
         or re.search(r"/(?:share/)?user/([\w-]{20,})", p)
         or re.search(r"(?:^|&)sec_uid=([^&]+)", q)
         or re.search(r"(?:^|&)sec_user_id=([^&]+)", q))
    if not m:
        return ""
    val = urllib.parse.unquote(m.group(1))
    return val if val.startswith("MS4wLjAB") else ""


def _douyin_aid_from_url(url):
    """从单条作品地址里取作品 ID（/video/、/note/、/share/video/、modal_id= 都认）。"""
    try:
        u = urllib.parse.urlsplit(url)
    except Exception:
        return ""
    s = (u.path or "") + ("?" + u.query if u.query else "")
    m = (re.search(r"/(?:video|note|slides)/(\d{5,})", s)
         or re.search(r"(?:modal_id|aweme_id|group_id)=(\d{5,})", s))
    return m.group(1) if m else ""


# 各家 App「分享」出来的短链域名：先跟一次重定向才知道到底是主页还是单条作品
_SHORT_PIDS = (
    ("v.douyin.com", "douyin"),
    ("v.kuaishou.com", "kuaishou"),
    ("xhslink.com", "xiaohongshu"),
    ("xhslink.cn", "xiaohongshu"),
    ("b23.tv", "bilibili"),
    ("t.cn", "weibo"),
)


def _short_pid(h):
    h = (h or "").lower()
    for dom, pid in _SHORT_PIDS:
        if h == dom or h.endswith("." + dom):
            return pid
    return ""


def _expand_short(url, cfg):
    """短链跟一次重定向拿真实地址；跟不动就原样返回（别把原链接弄丢）。"""
    h = (urllib.parse.urlsplit(url).hostname or "").lower()
    pid = _short_pid(h)
    if not pid:
        return url
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": core.UA_PC,
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
        })
        with _opener(pid, cfg).open(req, timeout=10) as r:
            final = r.geturl()
            try:
                r.read(2048)        # 让连接正常收尾，别把 body 全拉下来
            except Exception:
                pass
        if final and final.startswith("http") and final != url:
            return final
    except Exception:
        pass
    return url


def _douyin_author_sec_uid(work_url, cfg):
    """单条作品链接 → 作者 sec_uid（走公开分享页 SSR，不需要登录）。"""
    try:
        _aid, item = core._douyin_item(work_url)
    except Exception:
        return ""
    if not isinstance(item, dict):
        return ""
    return str((item.get("author") or {}).get("sec_uid") or "")


def _douyin_creator(url, cfg, cursor="0", limit=18, kind="works"):
    """抖音：主页 / 合集 / 分享短链 / 分享文案 / 单条作品 → 作品、喜欢、合集或原声列表。"""
    kind = kind if kind in ("likes", "collections", "music") else "works"
    p = urllib.parse.urlsplit(url).path or ""
    mm = re.search(r"/collection/(\d{5,})", p) or re.search(r"/mix/(?:detail/)?(\d{5,})", p)
    if mm:
        return _douyin_mix_aweme(mm.group(1), cfg, cursor, limit)
    sec = _douyin_sec_from_url(url)
    if not sec:
        aid = _douyin_aid_from_url(url)
        if aid:
            sec = _douyin_author_sec_uid(url, cfg)
            if not sec:
                raise RuntimeError(
                    "这条抖音作品没查到作者。想按主页批量下载：进 TA 的主页 → 点「分享」→ 复制链接，"
                    "整段分享文案直接粘过来就行；只下这一条就粘到「链接下载」页")
        if not sec:
            raise RuntimeError(
                "这不是抖音主页链接：在抖音里进 TA 的主页 → 点「分享」→ 复制链接，"
                "整段分享文案或 v.douyin.com/… 短链直接粘过来就行")
    if kind == "collections":
        return _douyin_mix_list(sec, cfg, cursor, limit)
    if kind == "music":
        return _douyin_music(sec, cfg, cursor, limit)
    return _douyin_user(sec, cfg, cursor, limit, kind)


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


def _yt_channel_feed_url(url):
    """YouTube 频道根链接 / @handle / channel/ID 直接丢给 yt-dlp，列出来的是
    「Videos / Shorts」两个频道标签，不是真正的视频。补成 /videos 才拿作品列表。"""
    try:
        us = urllib.parse.urlsplit(str(url or "").strip())
    except Exception:
        return url
    h = (us.hostname or "").lower()
    if not (h == "youtube.com" or h.endswith(".youtube.com")):
        return url
    parts = [x for x in (us.path or "").split("/") if x]
    if not parts:
        return url
    if parts[0].startswith("@"):
        if len(parts) == 1:
            parts.append("videos")
        elif len(parts) == 2 and parts[1] in ("featured", "home"):
            parts[1] = "videos"
        else:
            return url
    elif parts[0] in ("channel", "c", "user"):
        if len(parts) == 2:
            parts.append("videos")
        elif len(parts) >= 3 and parts[2] in ("featured", "home"):
            parts[2] = "videos"
        else:
            return url
    else:
        return url
    return urllib.parse.urlunsplit((us.scheme or "https", us.netloc or "www.youtube.com",
                                    "/" + "/".join(parts), us.query, us.fragment))


def _ytdlp_flat(url, cfg, page=1, limit=30):
    """通用频道 / 播放列表 / 合集扁平列举：只取元数据，不下载视频。"""
    try:
        import yt_dlp
    except Exception:
        raise RuntimeError("缺少 yt-dlp 组件，没法列举这个主页")
    url = _yt_channel_feed_url(url)
    pid, pname, _ = core.detect_platform(url)
    proxy = core.resolve_proxy(pid, (cfg or {}).get("proxy"))
    ck = _cookie_path(pid)
    opts = {
        "quiet": True, "no_warnings": True, "skip_download": True,
        "extract_flat": "in_playlist", "lazy_playlist": False,
        "playliststart": (page - 1) * limit + 1,
        "playlistend": page * limit,
        "ignoreerrors": True, "socket_timeout": 15, "retries": 1,
        # 空串 = 显式直连（yt-dlp 会关掉环境 / 系统代理）；国内频道别被梯子带走
        "proxy": proxy or "",
        "http_headers": {"User-Agent": core.UA_PC},
    }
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
        if not cover and vid and ("youtube" in pid or "youtube" in (info.get("extractor_key") or "").lower()):
            # 扁平列举时 yt-dlp 常常不给封面：按视频 id 拼 YouTube 官方缩略图
            cover = "https://i.ytimg.com/vi/%s/mqdefault.jpg" % vid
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
    us = urllib.parse.urlsplit(u)
    h = (us.hostname or "").lower()
    p = us.path or ""
    if "bilibili.com" in h:
        return bool(re.search(r"^/space/\d+", p) or re.search(r"^/\d+(?:/video)?/?$", p)
                    or re.search(r"/lists/\d+", p)
                    or "/favlist" in p or "/channel/collectiondetail" in p
                    or "/playlist" in p)
    if _is_douyin_host(h):
        # v.douyin.com 是 App 分享短链：跟一次重定向才知道是主页还是单条作品，先当候选
        if _short_pid(h) or "/share/user/" in p:
            return True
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


def classify(url, cfg=None):
    """短链 / 任意链接归类：跟一次重定向后告诉前端这是「主页 / 合集」还是「单条作品」。

    主输入框粘贴短链时先问一下这里：是主页就跳「合集 / 主页」，
    是单条作品就照常进下载队列，用户不用自己判断这条短链到底是哪种。
    """
    cfg = cfg or {}
    raw = str(url or "").strip()
    if not raw.startswith(("http://", "https://")):
        return {"ok": False, "kind": "unknown", "error": "链接不完整"}
    final = _expand_short(raw, cfg)
    us = urllib.parse.urlsplit(final)
    h = (us.hostname or "").lower()
    p = us.path or ""
    kind = "unknown"
    if _is_douyin_host(h):
        if _douyin_sec_from_url(final):
            kind = "creator"
        elif _douyin_aid_from_url(final):
            kind = "work"
    elif "bilibili.com" in h:
        if re.search(r"^/space/\d+", p) or re.search(r"/lists/\d+", p) or "/favlist" in p:
            kind = "creator"
        elif re.search(r"/video/BV\w+", p) or re.search(r"^/video/av\d+", p):
            kind = "work"
    elif "xiaohongshu.com" in h:
        if "/user/profile/" in p:
            kind = "creator"
        elif "/explore/" in p or "/discovery/item/" in p:
            kind = "work"
    elif "kuaishou.com" in h:
        if "/profile/" in p:
            kind = "creator"
        elif "/short-video/" in p or "/photo/" in p:
            kind = "work"
    elif "weibo.com" in h or "weibo.cn" in h:
        if re.search(r"^/u/\d+", p):
            kind = "creator"
        elif "/detail/" in p or re.search(r"^/\d+/[A-Za-z0-9]+", p):
            kind = "work"
    if kind == "unknown" and not _short_pid(h) and is_creator_url(final):
        kind = "creator"
    return {"ok": True, "kind": kind, "url": final}


def _looks_like_link(q):
    """像链接但 find_urls 没抽出来（多半是复制断了 / 域名不认识）。"""
    if re.search(r"https?://\S+", q, re.I):
        return True
    return bool(re.search(r"[A-Za-z0-9-]+\.[A-Za-z]{2,}/\S*", q))


def _single_work_msg(final_url, h, p):
    """短链跟完发现是单条作品时，给一句人话而不是一句看不懂的 yt-dlp 报错。"""
    if "bilibili.com" in h and re.search(r"/video/(?:BV|av)\w+", p, re.I):
        return "这是单条视频链接，直接粘到「链接下载」页就能下；想按主页批量下载，贴 UP 主的主页或合集链接"
    if "xiaohongshu.com" in h and ("/explore/" in p or "/discovery/item/" in p):
        return "这是单条笔记链接，直接粘到「链接下载」页就能下；想按主页批量下载，贴博主的主页链接"
    if "kuaishou.com" in h or "chenzhongtech.com" in h:
        return "快手主页列作品暂时不支持，贴单条作品链接到「链接下载」页就能下"
    return ""


def resolve(query, cfg=None, cursor="", limit=30, order="pubdate", keyword="",
            refresh=False, name_hint="", kind="works"):
    """入口：URL -> 直接列作品/喜欢/合集/原声；名字 -> 返回候选创作者。"""
    cfg = cfg or {}
    kind = kind if kind in ("likes", "collections", "music") else "works"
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

    urls = core.find_urls(q) if ("http" in q.lower() or "." in q) else []
    if not urls:
        if _looks_like_link(q):
            return {"ok": False, "mode": "videos", "items": [],
                    "error": ("没认出这个链接：复制的时候可能断了。"
                              "重新复制完整的分享链接（整段分享文案直接粘过来也行）再试")}
        return search_creators(q, cfg)

    url = urls[0]
    key = (url, str(cursor or ""), limit, order, keyword, name_hint, kind)
    if not refresh:
        with _cache_lock:
            hit = _page_cache.get(key)
        if hit and time.time() - hit[0] < CACHE_TTL:
            return hit[1]

    try:
        # 各家 App 的分享短链（v.douyin.com / xhslink / b23.tv …）先跟到真实地址
        url = _expand_short(url, cfg)
        h = (urllib.parse.urlsplit(url).hostname or "").lower()
        p = urllib.parse.urlsplit(url).path
        if _is_douyin_host(h):
            r = _douyin_creator(url, cfg, cursor, limit, kind)
        elif "bilibili.com" in h:
            lm = re.search(r"/(?:space/)?(\d+)/lists/(\d+)", p)
            m = re.search(r"(?:^|/)space/(\d+)", p) or re.search(r"^/(\d+)(?:/video)?/?$", p)
            if lm:
                qs = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
                lt = (qs.get("type") or ["season"])[0]
                if lt not in ("season", "series"):
                    lt = "season"
                r = _bili_collection_items(lm.group(1), lm.group(2), lt, cfg, page, limit)
            elif m and not re.search(r"/lists/\d+", p):
                mid = m.group(1)
                if kind == "likes":
                    r = _bili_space_likes(mid, cfg, page, limit, name_hint=name_hint)
                elif kind == "collections":
                    r = _bili_collections(mid, cfg, page, limit, name_hint=name_hint)
                elif kind == "music":
                    raise RuntimeError("B站 没有原声列表；可以改看 TA 的「作品」「喜欢」或「合集」")
                else:
                    r = _bili_space(mid, cfg, page, limit, order, keyword,
                                    name_hint=name_hint)
            elif re.search(r"/video/(?:BV|av)\w+", p, re.I):
                raise RuntimeError(_single_work_msg(url, h, p))
            else:
                r = _ytdlp_flat(url, cfg, page, limit)
        elif "xiaohongshu.com" in h:
            m = re.search(r"/user/profile/([\w-]+)", p)
            if m:
                r = _xhs_user(m.group(1), cfg, cursor, limit)
            elif "/explore/" in p or "/discovery/item/" in p:
                raise RuntimeError(_single_work_msg(url, h, p))
            else:
                raise RuntimeError("这不是小红书主页链接：在博主主页点右上角「分享」→「复制链接」，"
                                   "把整段分享文案粘过来就行")
        elif "xhslink.com" in h or "xhslink.cn" in h:
            # 短链没跟动（断网 / 被拦）：至少说清楚怎么办
            raise RuntimeError("这条小红书短链没展开成功，检查网络后再试；"
                               "或者在 App 里复制博主的整段主页分享文案粘过来")
        elif "kuaishou.com" in h:
            raise RuntimeError(_single_work_msg(url, h, p) if "/profile/" not in p
                               else "快手主页列作品需要登录态，暂时支持贴具体作品链接批量下载")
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
        if "items" in r:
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
