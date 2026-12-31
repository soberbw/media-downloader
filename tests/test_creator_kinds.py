# -*- coding: utf-8 -*-
"""博主主页的「作品 / 喜欢 / 合集 / 音乐」：离线回归（不联网）。"""
import json
import os
import sys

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


def _restore(orig, mod=None):
    mod = mod or creator
    for k, v in orig.items():
        setattr(mod, k, v)


def test_bili_collections_list():
    orig = {"_bili_api": creator._bili_api, "_bili_creator": creator._bili_creator}
    calls = []

    def fake_api(path, params, cfg, **kw):
        calls.append((path, dict(params)))
        assert path == "/x/polymer/web-space/seasons_series_list", path
        return {"items_lists": {"page": {"page_num": params["page_num"], "page_size": 20, "total": 32},
                                "seasons_list": [{"meta": {"season_id": 2046621, "title": "样片日记",
                                                           "cover": "http://i0.hdslb.com/s.jpg",
                                                           "total": 26, "description": "拍摄花絮"},
                                                  "archives": []}],
                                "series_list": [{"meta": {"series_id": 555, "title": "教程系列",
                                                          "cover": "", "total": 3},
                                                 "archives": [{"pic": "http://i1.hdslb.com/a.jpg"}]}]}}
    try:
        creator._bili_api = fake_api
        creator._bili_creator = lambda mid, cfg, fb="": {"id": "bili:" + mid, "platform": "bilibili",
                                                         "platform_name": "B站", "name": "影视飓风",
                                                         "url": "https://space.bilibili.com/" + mid}
        creator.clear_cache()
        r = creator.resolve("https://space.bilibili.com/946974", {}, kind="collections")
        assert r["ok"] and r["mode"] == "collections" and r["kind"] == "collections"
        assert r["total"] == 32 and r["has_more"] and r["next"] == "2", r
        assert r["types"] == ["works", "likes", "collections"]
        cols = r["collections"]
        assert len(cols) == 2
        c0, c1 = cols
        assert c0["name"] == "样片日记" and c0["count"] == 26 and c0["type"] == "season"
        assert c0["url"] == "https://space.bilibili.com/946974/lists/2046621?type=season"
        assert c0["cover"] == "https://i0.hdslb.com/s.jpg" and c0["list_id"] == "2046621"
        assert c1["name"] == "教程系列" and c1["type"] == "series" and c1["list_id"] == "555"
        assert c1["url"].endswith("/lists/555?type=series")
        assert c1["cover"] == "https://i1.hdslb.com/a.jpg"
        assert calls[-1][1]["mid"] == "946974" and calls[-1][1]["page_num"] == 1
    finally:
        _restore(orig)


def test_bili_collection_items_season_and_series():
    orig = {"_bili_api": creator._bili_api, "_bili_creator": creator._bili_creator}
    calls = []

    def fake_api(path, params, cfg, **kw):
        calls.append((path, dict(params)))
        if path == "/x/polymer/web-space/seasons_archives_list":
            assert params["season_id"] == "2046621" and params["page_num"] == 1
            return {"meta": {"title": "样片日记"}, "page": {"total": 26},
                    "archives": [{"bvid": "BV1aaa", "title": "第一集", "duration": 974,
                                  "pubdate": 1700000000, "pic": "//i0.hdslb.com/a.jpg",
                                  "stat": {"view": 123}}]}
        if path == "/x/series/archives":
            assert params["series_id"] == "555" and params["pn"] == 2
            return {"page": {"total": 0},
                    "archives": [{"bvid": "BV1bbb", "title": "列表第二页", "duration": 61,
                                  "ctime": 1700000000}]}
        raise AssertionError(path)
    try:
        creator._bili_api = fake_api
        creator._bili_creator = lambda mid, cfg, fb="": {"id": "bili:" + mid, "platform": "bilibili",
                                                         "platform_name": "B站", "name": "影视飓风",
                                                         "url": "https://space.bilibili.com/" + mid}
        creator.clear_cache()
        r = creator.resolve("https://space.bilibili.com/946974/lists/2046621?type=season", {})
        assert r["ok"] and r["mode"] == "videos" and r["kind"] == "collections", r
        assert r["total"] == 26 and not r["has_more"]
        assert r["collection"]["name"] == "样片日记" and r["collection"]["type"] == "season"
        it = r["items"][0]
        assert it["url"] == "https://www.bilibili.com/video/BV1aaa" and it["title"] == "第一集"
        assert it["author"] == "影视飓风" and it["duration"] == 974
        assert it["views"] == 123 and it["cover"] == "https://i0.hdslb.com/a.jpg"

        r2 = creator.resolve("https://space.bilibili.com/946974/lists/555?type=series", {}, cursor="2")
        assert r2["ok"] and r2["items"][0]["title"] == "列表第二页"
        assert r2["collection"]["type"] == "series"
        assert [c[0] for c in calls] == ["/x/polymer/web-space/seasons_archives_list",
                                         "/x/series/archives"]
    finally:
        _restore(orig)


def test_bili_likes_and_privacy_hint():
    orig = {"_bili_api": creator._bili_api, "_bili_creator": creator._bili_creator}
    try:
        creator._bili_creator = lambda mid, cfg, fb="": {"id": "bili:" + mid, "platform": "bilibili",
                                                         "platform_name": "B站", "name": "UP",
                                                         "url": "https://space.bilibili.com/" + mid}

        def fake_api(path, params, cfg, **kw):
            assert path == "/x/space/like/video", path
            assert params["vmid"] == "946974" and params["pn"] == 1
            return {"count": 2, "list": [
                {"bvid": "BV1like", "title": "点赞的视频", "duration": 100,
                 "pubdate": 1700000000, "pic": "//i0.hdslb.com/l.jpg",
                 "owner": {"name": "别人"}, "stat": {"view": 5}}]}
        creator._bili_api = fake_api
        creator.clear_cache()
        r = creator.resolve("https://space.bilibili.com/946974", {}, kind="likes")
        assert r["ok"] and r["kind"] == "likes" and len(r["items"]) == 1
        assert r["items"][0]["title"] == "点赞的视频" and r["items"][0]["author"] == "别人"
        assert r["has_more"] is False

        def deny_api(path, params, cfg, **kw):
            raise RuntimeError("B站：用户隐私设置未公开")
        creator._bili_api = deny_api
        creator.clear_cache()
        r2 = creator.resolve("https://space.bilibili.com/946974", {}, kind="likes")
        assert not r2["ok"], r2
        assert "没公开" in r2["error"] and "喜欢" in r2["error"], r2["error"]

        creator.clear_cache()
        r3 = creator.resolve("https://space.bilibili.com/946974", {}, kind="music")
        assert not r3["ok"] and "原声" in r3["error"], r3
    finally:
        _restore(orig)


def _dy_stub(handler):
    """把抖音 Cookie / HTTP / 签名请求接到 handler(url, headers)，并清缓存。"""
    orig = {"_douyin_cookie": creator._douyin_cookie, "_https_get_raw": creator._https_get_raw}
    seen = []
    creator._douyin_cookie = lambda cfg: (
        {"sessionid": "s", "UIFID": "u", "s_v_web_id": "verify_x"}, "sessionid=s", True)

    def fake_get(url, headers, proxy="", timeout=15):
        seen.append((url, headers))
        return handler(url, headers)
    creator._https_get_raw = fake_get
    creator.clear_cache()
    return orig, seen


def test_douyin_likes():
    body = {"status_code": 0, "has_more": 1, "max_cursor": 12345, "aweme_list": [
        {"aweme_id": "7001", "desc": "喜欢的一条", "create_time": 1700000000,
         "author": {"nickname": "别人"}, "video": {"duration": 5000},
         "music": {"id": "9"}}]}
    orig, seen = _dy_stub(lambda url, headers: (200, json.dumps(body).encode("utf-8")))
    try:
        sec = "MS4wLjABAAAAaCcBHb3Rhc4zxF8YkBOfHfLh6k-IWEK2l3Ne9xOXPnQ"
        r = creator.resolve("https://www.douyin.com/user/" + sec, {}, kind="likes")
        assert r["ok"] and r["kind"] == "likes" and r["mode"] == "videos", r
        assert r["types"] == ["works", "likes", "collections", "music"]
        assert len(r["items"]) == 1 and r["items"][0]["title"] == "喜欢的一条"
        assert r["items"][0]["url"] == "https://www.douyin.com/video/7001"
        assert r["has_more"] and r["next"] == "12345"
        url, headers = seen[-1]
        assert "/aweme/v1/web/aweme/favorite/" in url, url
        assert "sec_user_id=" + sec in url and "a_bogus=" in url
        assert "showTab=like" in headers["Referer"], headers["Referer"]
        # 对方没公开时：列表为空也给一句人话
        orig2, _s2 = _dy_stub(lambda u, h: (200, b'{"status_code":0,"aweme_list":[],"has_more":0}'))
        try:
            r2 = creator.resolve("https://www.douyin.com/user/" + sec, {}, kind="likes")
            assert r2["ok"] and r2["items"] == [] and "没公开" in r2["hint"], r2
        finally:
            _restore(orig2)
    finally:
        _restore(orig)


def test_douyin_collections_and_mix_items():
    mix_list = {"status_code": 0, "has_more": 0, "total": 1, "cursor": 0, "mix_infos": [
        {"mix_id": "7307028773256300571", "mix_name": "日常", "desc": "拍着玩",
         "cover_url": {"url_list": ["https://p3/c.jpg"]},
         "statis": {"updated_to_episode": 6},
         "author": {"nickname": "纪占伟", "avatar_larger": {"url_list": ["https://p3/av.jpg"]}}}]}
    mix_aweme = {"status_code": 0, "has_more": 1, "cursor": "15", "aweme_list": [
        {"aweme_id": "7714680728713279077", "desc": "合集第一集", "create_time": 1700000000,
         "author": {"nickname": "纪占伟", "sec_uid": "MS4wLjABAAAAauthor0000000000000000"},
         "video": {"duration": 158000, "cover": {"url_list": ["https://p3/cover.jpg"]}}}]}

    def handler(url, headers):
        if "/mix/list/" in url:
            return 200, json.dumps(mix_list).encode("utf-8")
        if "/mix/aweme/" in url:
            return 200, json.dumps(mix_aweme).encode("utf-8")
        raise AssertionError(url)
    orig, seen = _dy_stub(handler)
    try:
        sec = "MS4wLjABAAAAA_BGtlfF0CIMiMxfExFbuJ1GMd4CYIn-hY4VnEwIxnk"
        r = creator.resolve("https://www.douyin.com/user/" + sec, {}, kind="collections")
        assert r["ok"] and r["mode"] == "collections" and r["kind"] == "collections", r
        assert len(r["collections"]) == 1
        col = r["collections"][0]
        assert col["name"] == "日常" and col["count"] == 6 and col["desc"] == "拍着玩"
        assert col["url"] == "https://www.douyin.com/collection/7307028773256300571"
        assert col["cover"] == "https://p3/c.jpg"
        assert r["creator"]["name"] == "纪占伟" and r["creator"]["avatar"] == "https://p3/av.jpg"
        assert "/aweme/v1/web/mix/list/" in seen[-1][0]

        r2 = creator.resolve(col["url"], {})
        assert r2["ok"] and r2["mode"] == "videos" and r2["kind"] == "collections", r2
        assert r2["items"][0]["title"] == "合集第一集" and r2["items"][0]["duration"] == 158
        assert r2["collection"]["list_id"] == "7307028773256300571"
        assert r2["has_more"] and r2["next"] == "15"
        url2 = seen[-1][0]
        assert "/aweme/v1/web/mix/aweme/" in url2 and "mix_id=7307028773256300571" in url2
    finally:
        _restore(orig)


def test_douyin_music():
    aweme_list = [
        {"aweme_id": "1", "desc": "视频一", "author": {"nickname": "纪占伟"},
         "video": {"duration": 1000},
         "music": {"id": 111, "id_str": "111", "title": "原声一", "author": "甲",
                   "duration": 30, "play_url": {"url_list": ["https://sf/a.mp3", "https://sf/a2.mp3"]},
                   "cover_medium": {"url_list": ["https://p3/m.jpg"]}}},
        {"aweme_id": "2", "desc": "视频二", "author": {"nickname": "纪占伟"},
         "video": {"duration": 1000},
         "music": {"id": 111, "id_str": "111", "title": "原声一", "author": "甲",
                   "duration": 30, "play_url": {"url_list": ["https://sf/a.mp3"]}}},
        {"aweme_id": "3", "desc": "视频三", "author": {"nickname": "纪占伟"},
         "video": {"duration": 1000},
         "music": {"id": 222, "id_str": "222", "title": "没音频的", "play_url": {"url_list": []}}},
        {"aweme_id": "4", "desc": "视频四", "author": {"nickname": "纪占伟"},
         "video": {"duration": 1000},
         "music": {"id": 333, "id_str": "333", "title": "", "play_url": {"url_list": ["https://sf/b.mp3"]},
                   "cover_thumb": {"url_list": ["https://p3/b.jpg"]}}},
    ]
    body = {"status_code": 0, "has_more": 1, "max_cursor": 1794312380000, "aweme_list": aweme_list}
    orig, seen = _dy_stub(lambda url, headers: (200, json.dumps(body).encode("utf-8")))
    try:
        sec = "MS4wLjABAAAAA_BGtlfF0CIMiMxfExFbuJ1GMd4CYIn-hY4VnEwIxnk"
        r = creator.resolve("https://www.douyin.com/user/" + sec, {}, kind="music")
        assert r["ok"] and r["kind"] == "music" and r["mode"] == "videos", r
        assert "/aweme/v1/web/aweme/post/" in seen[-1][0]
        assert "max_cursor=0" in seen[-1][0]
        assert len(r["items"]) == 2, r["items"]
        m0, m1 = r["items"]
        assert m0["kind"] == "audio" and m0["audio_label"] == "音乐"
        assert m0["url"] == "https://sf/a.mp3" and m0["title"] == "原声一" and m0["author"] == "甲"
        assert m0["duration"] == 30 and m0["cover"] == "https://p3/m.jpg" and m0["platform"] == "douyin"
        assert m1["url"] == "https://sf/b.mp3" and m1["title"] == "原声"
        assert m1["author"] == "纪占伟" and m1["cover"] == "https://p3/b.jpg"
        assert r["has_more"] and r["next"] == "1794312380000"
        assert "原声" in r["hint"]
    finally:
        _restore(orig)


def test_add_blocks_passes_audio_label():
    m = FakeManager()
    url = "https://sf11-cdn-tos.douyinstatic.com/obj/ies-music/123.mp3"
    r = core.add_blocks(m, [{"text": url, "hints": {url: {
        "title": "原声一", "author": "甲", "audio_label": "音乐",
        "referer": "https://www.douyin.com/"}}}])
    assert r["ok"] and len(m.calls) == 1
    kw = m.calls[0][2]
    assert kw.get("audio_label") == "音乐", kw
    assert kw.get("referer") == "https://www.douyin.com/" and kw.get("title") == "原声一"


def test_ui_and_server_wiring():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    js = open(os.path.join(root, "web", "app.js"), encoding="utf-8").read()
    css = open(os.path.join(root, "web", "style.css"), encoding="utf-8").read()
    srv = open(os.path.join(root, "server.py"), encoding="utf-8").read()
    for key in ('["works", "作品"]', '["likes", "喜欢"]', '["collections", "合集"]',
                '["music", "音乐"]', "function cTypesHTML", "function creatorSwitchKind",
                "function cColHTML", "cColBack"):
        assert key in js, key
    for key in (".ctypes", ".ctype.on", ".ccard .ccov", ".cback"):
        assert key in css, key
    assert 'kind=str(data.get("kind") or "works")' in srv
    assert '"audio_label"' in srv and "https://www.douyin.com/" in srv


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("ALL PASS")
