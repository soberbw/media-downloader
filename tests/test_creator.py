# -*- coding: utf-8 -*-
"""合集 / 主页：离线回归（不联网）。"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core
import creator


class FakeManager(object):
    def __init__(self):
        self.batch = 0
        self.calls = []

    def next_batch(self):
        self.batch += 1
        return self.batch

    def add(self, url, batch=0, **kw):
        class T(object):
            def to_dict(self):
                return dict(url=url, batch=batch, **kw)
        self.calls.append((url, batch, kw))
        return T(), ""


def test_is_creator_url():
    yes = [
        "https://space.bilibili.com/946974",
        "https://space.bilibili.com/946974/video",
        "https://www.bilibili.com/space/946974",
        "https://space.bilibili.com/946974/lists/1234",
        "https://www.douyin.com/user/MS4wLjABAAAAaCcBHb3Rhc4zxF8YkBOfHfLh6k-IWEK2l3Ne9xOXPnQ",
        "https://www.iesdouyin.com/share/user/MS4wLjABAAAAaCcBHb3Rhc4zxF8YkBOfHfLh6k-IWEK2l3Ne9xOXPnQ?u_code=1",
        "https://v.douyin.com/NGbgfya/",
        "https://www.xiaohongshu.com/user/profile/5f1234567890",
        "https://www.youtube.com/@MediaStorm",
        "https://www.youtube.com/playlist?list=PL123",
        "https://weibo.com/u/123456",
    ]
    no = [
        "https://www.bilibili.com/video/BV1DG2NzaECJ",
        "https://www.douyin.com/video/7564677361501850923",
        "https://www.xiaohongshu.com/explore/abc123",
        "https://pan.baidu.com/s/1abcd?pwd=1234",
        "not a url",
    ]
    for u in yes:
        assert creator.is_creator_url(u), u
    for u in no:
        assert not creator.is_creator_url(u), u


def test_bili_space_items():
    orig = creator._bili_api
    orig_meta = creator._bili_creator
    try:
        creator._bili_creator = lambda mid, cfg, fallback="": {
            "name": fallback, "id": "bili:" + mid, "fans": 19397460,
        }
        creator._bili_api = lambda path, params, cfg, **kw: {
            "page": {"count": 65},
            "list": {"vlist": [{
                "bvid": "BV1DG2NzaECJ",
                "title": "影视飓风 &quot;2026&quot; 相机颁奖！",
                "author": "影视飓风",
                "length": "22:33",
                "pic": "http://i1.hdslb.com/bfs/archive/a.jpg",
                "created": 1798534800,
                "play": 159094,
            }]},
        }
        r = creator.resolve("https://space.bilibili.com/946974", {}, cursor=1, limit=30)
        assert r["ok"] and r["mode"] == "videos"
        assert r["total"] == 65
        assert r["has_more"] and r["next"] == "2"
        it = r["items"][0]
        assert it["url"] == "https://www.bilibili.com/video/BV1DG2NzaECJ"
        assert it["title"] == '影视飓风 "2026" 相机颁奖！'
        assert it["duration"] == 22 * 60 + 33
        assert it["cover"].startswith("https://i1.hdslb.com/")
        assert it["date"]
        assert r["creator"]["name"] == "影视飓风"

        r2 = creator.resolve("https://space.bilibili.com/946974", {}, cursor=3, limit=30)
        assert not r2["has_more"] and r2["next"] == ""
    finally:
        creator._bili_api = orig
        creator._bili_creator = orig_meta


def test_bili_space_clamps_ps():
    seen = []
    orig = creator._bili_api
    orig_meta = creator._bili_creator
    try:
        creator._bili_creator = lambda *a, **kw: {"name": "UP"}
        creator._bili_api = lambda path, params, cfg, **kw: (
            seen.append(params["ps"]) or {"page": {"count": 0}, "list": {"vlist": []}}
        )
        creator._bili_space("946974", {}, page=1, limit=60)
        assert seen == [50], seen
    finally:
        creator._bili_api = orig
        creator._bili_creator = orig_meta


def test_bili_space_falls_back_to_search():
    """主页接口被风控时，改用搜索接口按名字兜底并只留该 UP 主的作品。"""
    calls = []
    orig_api = creator._bili_api
    orig_meta = creator._bili_creator
    try:
        creator._bili_creator = lambda *a, **kw: {"name": "UP主A", "id": "bili:1"}

        def fake_api(path, params, cfg, **kw):
            calls.append((path, dict(params)))
            if path.endswith("/arc/search"):
                raise RuntimeError("B站风控拦了一下（列表暂时取不到）")
            if int(params.get("page") or 1) != 1:
                return {"numPages": 10, "result": []}
            return {"numPages": 10, "result": [
                {"mid": 1, "bvid": "BV1aaaa", "title": "<em>标题</em>A",
                 "author": "UP主A", "duration": "1:02", "pubdate": 1700000000,
                 "play": 12, "pic": "//i0.hdslb.com/a.jpg"},
                {"mid": 2, "bvid": "BV1bbbb", "title": "别人的", "author": "别人"},
                {"mid": "1", "bvid": "BV1cccc", "title": "标题C", "author": "UP主A",
                 "duration": "3:04"},
            ]}

        creator._bili_api = fake_api
        r = creator._bili_space("1", {}, page=1, limit=30)
        assert r["ok"] and len(r["items"]) == 2, r
        assert r["items"][0]["title"] == "标题A", r["items"][0]
        assert r["items"][0]["cover"] == "https://i0.hdslb.com/a.jpg"
        assert r["items"][1]["duration"] == 184
        assert any(c[0] == "/x/web-interface/wbi/search/type" for c in calls), calls
        assert r["has_more"] and r["next"] == "3", r
        assert "兜底" in r["hint"], r["hint"]

        # acc/info 也被风控（拿不到名字）时，用前端点进来带的 name_hint 照样能兜底
        creator._bili_creator = lambda *a, **kw: {"name": "B站 UP 主", "id": "bili:1"}
        r2 = creator._bili_space("1", {}, page=1, limit=30, name_hint="UP主A")
        assert r2["ok"] and len(r2["items"]) == 2, r2
    finally:
        creator._bili_api = orig_api
        creator._bili_creator = orig_meta


def test_bili_risk_retry():
    """风控 412 / -352 要自动等一下重试，不能直接把空白甩给用户。"""
    import io
    import json as _json
    import urllib.error

    calls = {"n": 0}

    class Resp(object):
        def __init__(self, obj):
            self.obj = obj

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return _json.dumps(self.obj).encode("utf-8")

    class Op(object):
        vdl_jar = None

        def open(self, req, timeout=0):
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.HTTPError(
                    req.full_url, 412, "Precondition Failed", {}, io.BytesIO(b""))
            if calls["n"] == 2:
                return Resp({"code": -352, "message": "风控校验失败", "data": {}})
            return Resp({"code": 0, "data": {"ok": True}})

    orig = (creator._opener, creator._ensure_buvid, creator._wbi_mixin,
            creator.time.sleep, creator._wbi_cache.get("mix", ""))
    creator._wbi_cache["mix"] = "0123456789abcdef0123456789abcdef"
    creator._opener = lambda pid, cfg: Op()
    creator._ensure_buvid = lambda op: None
    creator._wbi_mixin = lambda cfg, fresh=False: creator._wbi_cache["mix"]
    creator.time.sleep = lambda s: None
    try:
        d = creator._bili_api("/x/space/wbi/arc/search", {"mid": "1"}, {"proxy": ""})
        assert d == {"ok": True}, d
        assert calls["n"] == 3, calls
    finally:
        creator._opener, creator._ensure_buvid, creator._wbi_mixin, creator.time.sleep = orig[:4]
        creator._wbi_cache["mix"] = orig[4]
        creator._opener_cache.clear()


def test_search_creators_sort_and_route():
    orig = creator._bili_api
    try:
        creator._bili_api = lambda path, params, cfg, **kw: {
            "numResults": 3,
            "result": [
                {"mid": 1, "uname": "影视飓风录屏组", "fans": 98366, "face": "//i0.hdslb.com/a.jpg"},
                {"mid": 946974, "uname": "影视飓风", "fans": 19397460,
                 "face": "http://i1.hdslb.com/b.jpg", "usign": "无限进步",
                 "official_verify": {"type": 1, "desc": "知名UP主"}},
            ],
        }
        r = creator.resolve("影视飓风", {})
        assert r["ok"] and r["mode"] == "creators"
        assert r["creators"][0]["id"] == "bili:946974"
        assert r["creators"][0]["name"] == "影视飓风"
        assert r["creators"][0]["fans"] == 19397460
        assert r["creators"][0]["avatar"].startswith("https://")
        assert r["creators"][0]["desc"] == "知名UP主"
    finally:
        creator._bili_api = orig


def test_douyin_antibot_hint():
    orig_cookie, orig_get = creator._douyin_cookie, creator._https_get_raw
    try:
        # 有登录 Cookie 但接口被风控：给「等几秒重试 / 刷新 Cookie / 粘到链接下载页」的人话提示
        creator._douyin_cookie = lambda cfg: ({"sessionid": "x", "UIFID": "u"}, "sessionid=x", True)

        def bad_get(url, headers, proxy="", timeout=15):
            raise OSError("blocked")
        creator._https_get_raw = bad_get
        r = creator.resolve(
            "https://www.douyin.com/user/MS4wLjABAAAAaCcBHb3Rhc4zxF8YkBOfHfLh6k-IWEK2l3Ne9xOXPnQ",
            {})
        assert not r["ok"]
        assert "Cookie" in r["error"] and "链接下载" in r["error"]
    finally:
        creator._douyin_cookie, creator._https_get_raw = orig_cookie, orig_get


def test_douyin_need_login_hint():
    orig_cookie = creator._douyin_cookie
    try:
        creator._douyin_cookie = lambda cfg: ({}, "", False)
        r = creator.resolve("https://v.douyin.com/abc123/", {})
        # 短链跟不到（断网/被拦）也应该是人话，不是一堆英文异常
        assert not r["ok"] and r["error"]
    finally:
        creator._douyin_cookie = orig_cookie
    # 真正走到 _douyin_user 时：没登录 → 明确说「要登录抖音」，前端据此挂「去登录」按钮
    orig_expand = creator._expand_short
    try:
        creator._expand_short = lambda u, cfg: (
            "https://www.douyin.com/user/MS4wLjABAAAAaCcBHb3Rhc4zxF8YkBOfHfLh6k-IWEK2l3Ne9xOXPnQ")
        creator._douyin_cookie = lambda cfg: ({}, "", False)
        r = creator.resolve("https://v.douyin.com/abc123/", {})
        assert not r["ok"]
        assert "登录" in r["error"] and "抖音" in r["error"] and "链接下载" in r["error"]
    finally:
        creator._douyin_cookie = orig_cookie
        creator._expand_short = orig_expand


def test_douyin_share_text_and_short_link():
    """App「分享主页」整段文案 + v.douyin.com 短链：跟到 /share/user/<sec_uid> 后列作品。"""
    import json as _json
    orig = (creator._expand_short, creator._douyin_cookie, creator._https_get_raw)
    sample = {
        "status_code": 0, "has_more": 1, "max_cursor": 1745891415000,
        "aweme_list": [
            {"aweme_id": "6937877501389589794", "desc": "第一条视频", "create_time": 1615305600,
             "aweme_type": 0, "author": {"nickname": "小号",
                                          "avatar_larger": {"url_list": ["https://p3/a.jpg"]}},
             "video": {"duration": 33123, "cover": {"url_list": ["https://p3/c1.jpg"]}}},
            {"aweme_id": "7000000000000000001", "desc": "一条图文", "create_time": 1615392000,
             "aweme_type": 68, "author": {"nickname": "小号"},
             "images": [{"url_list": ["https://p3/c2.jpg"]}],
             "video": {"duration": 0, "cover": {"url_list": ["https://p3/c2v.jpg"]}}},
        ],
    }
    seen = {}

    def fake_get(url, headers, proxy="", timeout=15):
        seen["url"] = url
        seen["headers"] = headers
        return 200, _json.dumps(sample).encode("utf-8")

    try:
        creator._expand_short = lambda u, cfg: (
            "https://www.iesdouyin.com/share/user/MS4wLjABAAAAaCcBHb3Rhc4zxF8YkBOfHfLh6k-IWEK2l3Ne9xOXPnQ"
            "?u_code=1&sec_uid=MS4wLjABAAAAaCcBHb3Rhc4zxF8YkBOfHfLh6k-IWEK2l3Ne9xOXPnQ")
        creator._douyin_cookie = lambda cfg: (
            {"sessionid": "s", "sid_tt": "t", "UIFID": "uf1", "s_v_web_id": "verify_x"},
            "sessionid=s; sid_tt=t; UIFID=uf1; s_v_web_id=verify_x", True)
        creator._https_get_raw = fake_get
        creator.clear_cache()
        text = "9- 长按复制此条消息,打开抖音搜索,查看TA的更多作品。 https://v.douyin.com/NGbgfya/"
        r = creator.resolve(text, {})
        assert r["ok"] and r["mode"] == "videos", r
        assert r["creator"]["name"] == "小号"
        assert r["creator"]["id"].endswith("MS4wLjABAAAAaCcBHb3Rhc4zxF8YkBOfHfLh6k-IWEK2l3Ne9xOXPnQ")
        assert r["has_more"] and r["next"] == "1745891415000"
        it0, it1 = r["items"][0], r["items"][1]
        assert it0["url"] == "https://www.douyin.com/video/6937877501389589794"
        assert it0["duration"] == 33 and it0["title"] == "第一条视频"
        assert it0["cover"] == "https://p3/c1.jpg" and it0["date"]
        # 图文作品走 /note/ 地址，封面退回第一张图
        assert it1["url"] == "https://www.douyin.com/note/7000000000000000001"
        assert it1["cover"] == "https://p3/c2v.jpg"
        # 签名请求：带 a_bogus + uifid/verifyFp/fp + 原样大小写的头
        assert "a_bogus=" in seen["url"] and "uifid=uf1" in seen["url"]
        assert "verifyFp=verify_x" in seen["url"] and "sec_user_id=MS4wLjAB" in seen["url"]
        assert seen["headers"].get("uifid") == "uf1"
        assert seen["headers"].get("x-tt-argus") == "1"
        assert "Cookie" in seen["headers"] and "sessionid=s" in seen["headers"]["Cookie"]
    finally:
        creator._expand_short, creator._douyin_cookie, creator._https_get_raw = orig
        creator.clear_cache()


def test_douyin_video_link_lists_author():
    """主页之外：单条作品链接也能落到作者，再列 TA 的全部作品。"""
    orig = (creator._douyin_cookie, creator._https_get_raw, creator._douyin_author_sec_uid)
    try:
        creator._douyin_cookie = lambda cfg: ({"sessionid": "s"}, "sessionid=s", True)

        def fake_get(url, headers, proxy="", timeout=15):
            return 200, b'{"status_code":0,"has_more":0,"aweme_list":[]}'
        creator._https_get_raw = fake_get
        creator._douyin_author_sec_uid = lambda u, cfg: "MS4wLjABAAAAauthor000000000000000000000000000000000"
        creator.clear_cache()
        r = creator.resolve("https://www.douyin.com/video/7083281450014887200", {})
        assert r["ok"], r
        assert r["creator"]["id"] == "douyin:MS4wLjABAAAAauthor000000000000000000000000000000000"
        assert r["items"] == []
        # 拿不到作者时给一句人话，而不是「这不是抖音主页链接」式的死路
        creator._douyin_author_sec_uid = lambda u, cfg: ""
        creator.clear_cache()
        r = creator.resolve("https://www.douyin.com/video/7083281450014887200", {})
        assert not r["ok"] and "主页" in r["error"] and "链接下载" in r["error"]
    finally:
        (creator._douyin_cookie, creator._https_get_raw,
         creator._douyin_author_sec_uid) = orig
        creator.clear_cache()


def test_classify_short_links():
    orig = creator._expand_short
    try:
        cases = {
            "https://v.douyin.com/NGbgfya/": (
                "https://www.iesdouyin.com/share/user/MS4wLjABAAAAaCcBHb3Rhc4zxF8YkBOfHfLh6k-IWEK2l3Ne9xOXPnQ?sec_uid=x",
                "creator"),
            "https://v.douyin.com/NGbwJVU/": (
                "https://www.douyin.com/video/7083281450014887200?previous_page=app_code_link",
                "work"),
            "https://v.douyin.com/xx/": ("https://www.douyin.com/note/7083281450014887200", "work"),
            "https://b23.tv/abc": ("https://www.bilibili.com/video/BV1DG2NzaECJ", "work"),
            "https://b23.tv/abc": ("https://space.bilibili.com/946974", "creator"),
            "https://xhslink.com/a/xyz": (
                "https://www.xiaohongshu.com/user/profile/5f1234567890", "creator"),
            "https://xhslink.com/a/xyz": (
                "https://www.xiaohongshu.com/explore/abc123", "work"),
            "https://v.kuaishou.com/abc": ("https://www.kuaishou.com/short-video/3xabc", "work"),
        }
        for short, (final, kind) in cases.items():
            creator._expand_short = lambda u, cfg, _f=final: _f
            r = creator.classify(short, {})
            assert r["ok"] and r["kind"] == kind, (short, final, r)
        # 完全不认识的短链：跟不动就老实说 unknown，前端照常进下载队列
        creator._expand_short = lambda u, cfg: u
        r = creator.classify("https://v.douyin.com/zz/", {})
        assert r["ok"] and r["kind"] == "unknown", r
    finally:
        creator._expand_short = orig


def test_resolve_no_url_messages():
    # 像链接但没被抽出来 → 提示重新复制，而不是拿去 B 站搜名字（不联网）
    r = creator.resolve("https://中文", {})
    assert not r["ok"] and "没认出这个链接" in r["error"]
    assert creator._looks_like_link("v.douyin.com/NGbgfya/")
    assert not creator._looks_like_link("影视飓风")
    assert not creator._looks_like_link("Mr.Beast")


def test_add_blocks_per_url_hints():
    m = FakeManager()
    urls = ["https://www.bilibili.com/video/BV1DG2NzaECJ",
            "https://www.bilibili.com/video/BV148SEzuEBj"]
    r = core.add_blocks(m, [{
        "text": "\n".join(urls),
        "hints": {
            urls[0]: {"title": "第一条", "thumb": "https://i1.hdslb.com/1.jpg", "author": "影视飓风"},
            urls[1]: {"title": "第二条", "thumb": "https://i1.hdslb.com/2.jpg", "author": "影视飓风"},
        },
    }])
    assert r["ok"] and len(r["added"]) == 2
    assert m.calls[0][1] == m.calls[1][1]        # 同一个批次
    assert m.calls[0][2]["title"] == "第一条"
    assert m.calls[0][2]["thumb"] == "https://i1.hdslb.com/1.jpg"
    assert m.calls[0][2]["author"] == "影视飓风"
    assert m.calls[1][2]["title"] == "第二条"
    assert m.calls[1][2]["thumb"] == "https://i1.hdslb.com/2.jpg"
    # 没带 hints 的旧调用照旧工作
    m2 = FakeManager()
    r2 = core.add_blocks(m2, [{"text": urls[0], "title": "电影正片"}])
    assert r2["ok"] and m2.calls[0][2]["title"] == "电影正片"


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("ALL PASS")
