# -*- coding: utf-8 -*-
"""红果短剧：离线回归（不联网、不调真 CLI，纯逻辑 + mock）。"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core
import creator
import engines
import hongguo

SID = "7709066952097926168"

INFO = {
    "id": SID,
    "title": "八五养娃兴家两相宜",
    "right_text": "全486集",
    "episode_count": 486,
    "cover_url": "https://p3-reading-sign.fqnovelpic.com/novel-pic/x.heic",
}
EPS_JSON = {
    "has_more": False,
    "items": [
        {"id": "e2", "number": 2, "title": "第2集", "duration_seconds": 61,
         "cover_url": "//p6-novel.byteimg.com/novel-pic/2.jpg", "playable": True},
        {"id": "e1", "number": 1, "title": "第1集", "duration_seconds": 129,
         "cover_url": "https://p6-novel.byteimg.com/novel-pic/1.jpg", "playable": True},
        {"id": "bad", "number": 0, "title": "坏数据"},
        {"id": "e1dup", "number": 1, "title": "重复集"},
    ],
}


def test_parse():
    p = hongguo.parse("https://www.hongguoduanju.com/detail?series_id=%s" % SID)
    assert p == {"series_id": SID, "episode": None, "vid": ""}, p
    p = hongguo.parse("https://hongguoduanju.com/player/%s" % SID)
    assert p and p["series_id"] == SID and p["episode"] is None and not p["vid"]
    p = hongguo.parse("https://www.hongguoduanju.com/player/%s/v1_CHdZmoWXkeJ8IgzW-3fr2ml-SsA" % SID)
    assert p["series_id"] == SID and p["episode"] is None
    assert p["vid"] == "v1_CHdZmoWXkeJ8IgzW-3fr2ml-SsA"
    p = hongguo.parse(hongguo.episode_url(SID, 3))
    assert p == {"series_id": SID, "episode": 3, "vid": ""}, p
    assert hongguo.episode_url(SID, 3) == "https://hongguoduanju.com/player/%s?ep=3" % SID
    assert hongguo.parse("https://www.hongguoduanju.com/player/%s/e12" % SID)["episode"] == 12
    assert hongguo.parse("https://example.com/player/%s?ep=1" % SID) is None
    assert hongguo.parse("这不是链接") is None


def test_detect_and_keys():
    u1 = hongguo.episode_url(SID, 1)
    u2 = hongguo.episode_url(SID, 2)
    assert core.detect_platform(u1) == ("hongguo", "红果短剧", "full")
    pid, pname, level, why = core.classify(u2)
    assert (pid, pname, level, why) == ("hongguo", "红果短剧", "full", "")
    assert core.video_key(u1) == "hongguo:%s:1" % SID
    assert core.video_key(u2) == "hongguo:%s:2" % SID
    assert core.video_key(u1) != core.video_key(u2)
    # 不带集数的链接按剧归并（和单集不同）
    assert core.video_key("https://www.hongguoduanju.com/detail?series_id=%s" % SID) == "hongguo:%s" % SID
    # 真实播放页带 vid 的：一部剧不同 vid 不会互相顶掉
    v1 = "https://www.hongguoduanju.com/player/%s/v1_AAAAAAAAAAAAAAAAAAAA" % SID
    v2 = "https://www.hongguoduanju.com/player/%s/v1_BBBBBBBBBBBBBBBBBBBB" % SID
    assert core.video_key(v1) != core.video_key(v2)
    # 裸域名也能被 find_urls 抽出来
    found = core.find_urls("看这个 hongguoduanju.com/player/%s?ep=8 不错" % SID)
    assert found == ["https://hongguoduanju.com/player/%s?ep=8" % SID], found
    # 引擎链
    ch = engines.chain_for("hongguo")
    assert len(ch) == 1 and ch[0].name == "hongguo"
    assert "hongguo" in [p["id"] for p in core.PLATFORMS]


def test_creator_url():
    assert creator.is_creator_url(hongguo.series_url(SID))
    assert creator.is_creator_url(hongguo.episode_url(SID, 5))
    assert not creator.is_creator_url("https://www.hongguoduanju.com/")


def test_norm_episodes():
    eps = hongguo._norm_episodes(EPS_JSON)
    assert [e["episode"] for e in eps] == [1, 2], eps
    assert eps[1]["cover"] == "https://p6-novel.byteimg.com/novel-pic/2.jpg"
    assert eps[1]["cover"].startswith("https://")
    assert eps[0]["duration"] == 129
    assert hongguo._norm_episodes({"items": []}) == []


def test_pick_stream_and_quality():
    streams = [
        {"definition": "360p", "url": "u360", "size": 1000},
        {"definition": "720p", "url": "u720", "size": 2000},
        {"definition": "1080p", "url": "u1080", "size": 3000},
        {"definition": "540p", "url": "", "size": 0},
    ]
    assert hongguo.pick_stream(streams, "best")[0] == "1080p"
    assert hongguo.pick_stream(streams, "1080p")[0] == "1080p"
    assert hongguo.pick_stream(streams, "720p")[0] == "720p"
    assert hongguo.pick_stream(streams, "480p")[0] == "360p"     # 没有 480 往下取
    assert hongguo.pick_stream(streams, "2160p")[0] == "1080p"   # 没有更高取现有最高
    assert hongguo.pick_stream([], "best") is None
    assert hongguo.pick_stream([{"definition": "720p", "url": ""}], "best") is None
    nums = [{"definition": "360", "url": "a", "size": 1},
            {"definition": "720", "url": "b", "size": 2}]
    assert hongguo.pick_stream(nums, "best")[0] == "720p"

    assert hongguo.quality_of("best") == "best"
    assert hongguo.quality_of("") == "best"
    assert hongguo.quality_of("1080") == "1080p"
    assert hongguo.quality_of("720") == "720p"
    assert hongguo.quality_of("audio") == "720p"


def test_human_error():
    assert "下架" in hongguo._human_error(1, "ohg: 服务异常 (code 101000, content_gone)")
    assert "第999集" in hongguo._human_error(2, "ohg: invalid arguments: series 1 has no episode 999")
    assert "ffmpeg" in hongguo._human_error(1, "ohg: ffmpeg is not installed; it is required")
    assert "超时" in hongguo._human_error(1, "ohg: context deadline exceeded")
    assert "风控" in hongguo._human_error(1, "ohg: too many requests")
    assert "清晰度" in hongguo._human_error(2, "ohg: invalid arguments: unknown quality 144p")
    assert "红果解析失败" in hongguo._human_error(1, "ohg: something odd")


def _with_bundle(fn):
    orig = hongguo.series_bundle

    def fake(sid, refresh=False):
        assert sid == SID
        return INFO, hongguo._norm_episodes(EPS_JSON)
    hongguo.series_bundle = fake
    try:
        return fn()
    finally:
        hongguo.series_bundle = orig
        hongguo.clear_cache()
        creator.clear_cache()


def test_resolve_series_and_creator_dispatch():
    def run():
        r = hongguo.resolve_series(hongguo.series_url(SID))
        assert r["ok"] and r["mode"] == "videos"
        assert r["total"] == 2 and not r["has_more"]
        assert r["creator"]["name"] == "八五养娃兴家两相宜"
        assert r["creator"]["platform_name"] == "红果短剧"
        assert len(r["items"]) == 2
        it = r["items"][0]
        assert it["title"] == "第1集" and it["author"] == "八五养娃兴家两相宜"
        assert it["platform"] == "hongguo" and it["duration"] == 129
        assert it["url"] == "https://hongguoduanju.com/player/%s?ep=1" % SID
        assert core.classify(it["url"])[0] == "hongguo"

        # creator.resolve 认红果链接，走 hongguo 分支一次列全
        r2 = creator.resolve(hongguo.episode_url(SID, 1), {}, cursor=1, limit=5)
        assert r2["ok"], r2
        assert r2["total"] == 2 and len(r2["items"]) == 2   # 不受 limit=5/30 限制，一次列全
        assert r2["items"][1]["title"] == "第2集"
    return _with_bundle(run)


def test_creator_download_to_tasks():
    class FakeMgr(object):
        def __init__(self):
            self.batch = 0
            self.calls = []

        def next_batch(self):
            self.batch += 1
            return self.batch

        def add(self, url, batch=0, **kw):
            class T(object):
                def to_dict(self):
                    d = {"url": url, "batch": batch}
                    d.update(kw)
                    return d
            self.calls.append((url, batch, kw))
            if getattr(self, "dup", None) and url in self.dup:
                return None, "这条已经在列表里了"
            return T(), ""
    urls = [hongguo.episode_url(SID, 1), hongguo.episode_url(SID, 2)]
    m = FakeMgr()
    m.dup = {urls[0]}
    r = core.add_blocks(m, [{
        "text": "\n".join(urls),
        "hints": {
            urls[0]: {"title": "第1集", "author": "八五养娃兴家两相宜", "thumb": "t1"},
            urls[1]: {"title": "第2集", "author": "八五养娃兴家两相宜", "thumb": "t2"},
        },
    }])
    assert r["ok"]
    assert len(r["added"]) == 1 and len(r["skipped"]) == 1
    assert len(m.calls) == 2 and m.calls[0][1] == m.calls[1][1]
    # 两集是不同的 key，不会因为同属一部剧被当成重复
    assert core.video_key(urls[0]) != core.video_key(urls[1])


def test_share_links():
    final = ("https://novelquickapp.com/hongguo/ug/pages/video-list-share-ssr"
             "?video_series_id=%s&vid=7701288600888937497&page_type=video-list-share" % SID)
    p = hongguo.parse(final)
    assert p == {"series_id": SID, "episode": None, "vid": "7701288600888937497"}, p
    assert core.detect_platform(final)[0] == "hongguo"
    short = "https://novelquickapp.com/s/CjmIWyUZWHw/"
    assert hongguo.parse(short) is None          # 短链本身没带编号，要跟重定向
    assert core.detect_platform(short) == ("hongguo", "红果短剧", "full")
    assert creator.is_creator_url(short)
    assert core.video_key(short).startswith("hongguo:")

    import urllib.request

    class Resp(object):
        def __init__(self, u):
            self.u = u

        def geturl(self):
            return self.u

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class Op(object):
        def __init__(self, resp):
            self.resp = resp

        def open(self, req, timeout=0):
            if self.resp is None:
                raise AssertionError("不该再请求")
            return self.resp

    orig = hongguo._DIRECT_OPENER
    hongguo._DIRECT_OPENER = Op(Resp(final))
    try:
        hongguo._share_cache.clear()
        got = hongguo.resolve_share(short)
        assert got["series_id"] == SID and got["vid"] == "7701288600888937497"
        # 缓存命中后不再走网络
        hongguo._DIRECT_OPENER = Op(None)
        assert hongguo.resolve_share(short)["series_id"] == SID
    finally:
        hongguo._DIRECT_OPENER = orig
        hongguo._share_cache.clear()
    # 官网直链走 resolve_share 不进网络
    assert hongguo.resolve_share(hongguo.episode_url(SID, 2))["episode"] == 2
    assert hongguo.resolve_share("https://example.com/x") is None


def test_download_share_link_maps_episode_id():
    """App 分享链接：vid 是分集 id，要在 episodes 里对出集数。"""
    tmp = tempfile.mkdtemp(prefix="hgtest_")
    orig = (hongguo.series_bundle, hongguo._resolve_play, hongguo._download_tmp, hongguo.resolve_share)

    class T(object):
        id = "78"
        url = "https://novelquickapp.com/s/abcDEF123/"
        title = ""
        author = ""
        thumb = ""

    def fake_bundle(sid, refresh=False):
        return INFO, hongguo._norm_episodes(EPS_JSON)

    def fake_play(sid, ep):
        assert ep == 2, ep          # EPS_JSON 里 id=e2 的是第 2 集
        return {"duration_seconds": 61,
                "streams": [{"definition": "720p", "url": "u", "size": 1000}]}

    def fake_dl(sid, ep, definition, tmp_out, expected, progress, timeout):
        with open(tmp_out, "wb") as f:
            f.write(b"z" * 500)
        return 0, "", ""

    hongguo.series_bundle, hongguo._resolve_play, hongguo._download_tmp = \
        fake_bundle, fake_play, fake_dl
    hongguo.resolve_share = lambda url, timeout=15: {"series_id": SID, "episode": None, "vid": "e2"}
    try:
        path = hongguo.download(T(), tmp, lambda **kw: None, {"quality": "720"})
        assert os.path.basename(path) == "八五养娃兴家两相宜 第2集.mp4", path
    finally:
        (hongguo.series_bundle, hongguo._resolve_play, hongguo._download_tmp,
         hongguo.resolve_share) = orig
        shutil.rmtree(tmp, ignore_errors=True)


def test_download_flow():
    tmp = tempfile.mkdtemp(prefix="hgtest_")
    orig = (hongguo.series_bundle, hongguo._resolve_play, hongguo._download_tmp)

    class T(object):
        id = "77"
        url = hongguo.episode_url(SID, 2)
        title = "第2集"
        author = ""
        thumb = ""

    seen = []

    def fake_bundle(sid, refresh=False):
        return INFO, hongguo._norm_episodes(EPS_JSON)

    def fake_play(sid, ep):
        assert sid == SID and ep == 2
        return {
            "duration_seconds": 61,
            "streams": [
                {"definition": "720p", "url": "https://cdn/720.mp4", "size": 1000},
                {"definition": "1080p", "url": "https://cdn/1080.mp4", "size": 3000},
            ],
        }

    def fake_dl(sid, ep, definition, tmp_out, expected, progress, timeout):
        assert definition == "1080p", definition
        assert expected == 3000
        with open(tmp_out, "wb") as f:
            f.write(b"x" * 3000)
        progress(percent=50.0, speed=1.5, stage="正在下载第2集（1080p）…")
        return 0, "", ""

    hongguo.series_bundle, hongguo._resolve_play, hongguo._download_tmp = \
        fake_bundle, fake_play, fake_dl
    try:
        path = hongguo.download(T(), tmp, lambda **kw: seen.append(kw),
                                {"quality": "best"})
        assert os.path.isfile(path), path
        assert os.path.basename(path) == "八五养娃兴家两相宜 第2集.mp4", path
        assert os.path.getsize(path) == 3000
        # 进度里带上剧名 / 标题 / 时长 / 清晰度
        merged = {}
        for kw in seen:
            merged.update(kw)
        assert merged.get("author") == "八五养娃兴家两相宜"
        assert merged.get("title") == "第2集"
        assert merged.get("duration") == 61
        assert any(kw.get("percent") == 50.0 and kw.get("speed") == 1.5 for kw in seen)
        # 临时目录清干净了
        left = [n for n in os.listdir(tmp) if n.startswith(".hg_")]
        assert not left, left
        # 同名再来一次不覆盖，自动加 (2)
        path2 = hongguo.download(T(), tmp, lambda **kw: seen.append(kw),
                                 {"quality": "best"})
        assert path2 != path and os.path.basename(path2) == "八五养娃兴家两相宜 第2集 (2).mp4"

        # 音频模式：按 720p 拉流，后面由 Manager 抽 mp3
        def fake_dl_audio(sid, ep, definition, tmp_out, expected, progress, timeout):
            assert definition == "720p", definition
            with open(tmp_out, "wb") as f:
                f.write(b"a" * 1000)
            return 0, "", ""
        hongguo._download_tmp = fake_dl_audio
        p3 = hongguo.download(T(), tmp, lambda **kw: None, {"quality": "audio"})
        assert os.path.isfile(p3)
    finally:
        hongguo.series_bundle, hongguo._resolve_play, hongguo._download_tmp = orig
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("ALL PASS")
