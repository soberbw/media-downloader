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
    orig = creator._opener
    try:
        class Bad(object):
            def open(self, req, timeout=10):
                raise OSError("blocked")
        creator._opener = lambda *a, **kw: Bad()
        r = creator.resolve(
            "https://www.douyin.com/user/MS4wLjABAAAAaCcBHb3Rhc4zxF8YkBOfHfLh6k-IWEK2l3Ne9xOXPnQ",
            {})
        assert not r["ok"]
        assert "Cookie" in r["error"] and "链接下载" in r["error"]
    finally:
        creator._opener = orig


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
