import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import msgspec
import pytest

from core.exception import DownloadException
from core.parsers import douyin
from core.parsers.douyin import DouyinParser, ProbedVideo
from core.parsers.douyin.video import Author, PlayAddr, Video, VideoData


def make_parser():
    parser = DouyinParser.__new__(DouyinParser)
    parser.mycfg = SimpleNamespace(prefer_hdr=True)
    parser.headers = {}
    parser.ios_headers = {"Cookie": "test=private"}
    parser.PLAY_RATIOS = ("1080p", "720p")
    return parser


def make_video():
    return VideoData(
        create_time=1,
        author=Author("test"),
        desc="",
        video=Video(play_addr=PlayAddr(uri="test", url_list=["https://test/fallback"])),
    )


@pytest.mark.parametrize(
    ("transfer", "expected"),
    [("smpte2084", "PQ"), ("arib-std-b67", "HLG"), ("bt709", ""), ("unknown", "")],
)
def test_transfer_not_hevc_or_bit_depth(monkeypatch, transfer, expected):
    stream = {
        "width": 1080,
        "height": 1920,
        "codec_name": "hevc",
        "pix_fmt": "yuv420p10le",
        "color_transfer": transfer,
    }

    def probe(args, **kwargs):
        assert args[-1] == "pipe:0" and kwargs["input"] == b"prefix"
        return SimpleNamespace(stdout=json.dumps({"streams": [stream]}))

    monkeypatch.setattr(douyin.subprocess, "run", probe)
    assert douyin._probe_hdr("ffprobe", b"prefix")[0] == expected


@pytest.mark.parametrize("hdr_size", [50, 100])
def test_hdr_beats_larger_or_equal_sdr(monkeypatch, hdr_size):
    parser = make_parser()
    monkeypatch.setattr(douyin.shutil, "which", lambda _: "ffprobe")
    monkeypatch.setattr(
        douyin, "_probe_hdr", lambda _, b: ("PQ", 720 * 1280) if b == b"pq" else ("", 0)
    )
    parser._probe_stream = AsyncMock(
        side_effect=[
            (ProbedVideo("sdr", 100, {}), b"sdr"),
            (ProbedVideo("hdr", hdr_size, {}), b"pq"),
            None,
        ]
    )
    selected = asyncio.run(parser._video_candidates(make_video(), "page"))
    assert [c.url for c in selected] == ["hdr", "sdr"]


def test_bitrate_hdr_by_pixels_and_cdn(monkeypatch):
    data = make_video()
    data.video = msgspec.json.decode(
        b"""{
        "play_addr":{"uri":"test"},
        "bit_rate":[null, {"play_addr":{"url_list":["https://test/aweme/v1/play/", "https://cdn.test/hlg"]}}]
    }""",
        type=Video,
    )
    parser = make_parser()
    monkeypatch.setattr(douyin.shutil, "which", lambda _: "ffprobe")
    monkeypatch.setattr(douyin, "_probe_hdr", lambda _, b: ("HLG", int(b)))
    parser._probe_stream = AsyncMock(
        side_effect=[
            (ProbedVideo("small", 100, {}), b"300"),
            None,
            (ProbedVideo("large", 80, {}), b"400"),
        ]
    )
    selected = asyncio.run(parser._video_candidates(data, "page"))
    assert parser._probe_stream.call_args.args[0] == "https://cdn.test/hlg"
    assert selected[0].url == "large"


@pytest.mark.parametrize("enabled, binary", [(True, None), (False, "ffprobe")])
def test_disabled_or_missing_ffprobe_uses_old_strategy(monkeypatch, enabled, binary):
    parser = make_parser()
    parser.mycfg.prefer_hdr = enabled
    monkeypatch.setattr(douyin.shutil, "which", lambda _: binary)
    parser._probe_stream = AsyncMock(
        side_effect=[
            (ProbedVideo("small", 80, {}), b""),
            (ProbedVideo("big", 100, {}), b""),
        ]
    )
    selected = asyncio.run(parser._video_candidates(make_video(), "page"))
    assert [c.url for c in selected] == ["big"]
    assert all(not call.args[2] for call in parser._probe_stream.call_args_list)


def test_worker_ignoring_range_is_bounded_and_drops_cookies():
    parser = make_parser()

    class Response:
        status = 200

        def __init__(self):
            self.headers = {"Content-Length": "10000000"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def iter_chunked(self, n):
            for _ in range(douyin._PROBE_BYTES // n):
                yield b"x" * n
            pytest.fail("read past the probe limit")

    def request(url, headers):
        assert headers["Range"] == f"bytes=0-{douyin._PROBE_BYTES - 1}"
        assert "Cookie" not in headers
        resp = Response()
        resp.content = resp
        return resp, True

    parser._worker_download_request = request
    candidate, prefix = asyncio.run(parser._probe_stream("source", "page", True))
    assert len(prefix) == douyin._PROBE_BYTES
    assert candidate.url == "source" and "Range" not in candidate.headers


def test_duplicate_hdr_uses_another_node_as_backup(monkeypatch):
    parser = make_parser()
    monkeypatch.setattr(douyin.shutil, "which", lambda _: "ffprobe")
    probes = []

    def inspect(_, prefix):
        probes.append(prefix)
        return "PQ", 1080 * 1920

    monkeypatch.setattr(douyin, "_probe_hdr", inspect)
    parser._probe_stream = AsyncMock(
        side_effect=[
            (ProbedVideo("first", 100, {}), b"same"),
            (ProbedVideo("backup", 100, {}), b"same"),
            None,
        ]
    )
    selected = asyncio.run(parser._video_candidates(make_video(), "page"))
    assert [c.url for c in selected] == ["first", "backup"]
    assert probes == [b"same"]


def test_no_hdr_keeps_original_size_order(monkeypatch):
    parser = make_parser()
    monkeypatch.setattr(douyin.shutil, "which", lambda _: "ffprobe")
    monkeypatch.setattr(douyin, "_probe_hdr", lambda *_: ("", 0))
    parser._probe_stream = AsyncMock(
        side_effect=[
            (ProbedVideo("small", 80, {}), b"sdr"),
            (ProbedVideo("big", 100, {}), b"unknown"),
            (ProbedVideo("fallback", 200, {}), b"sdr"),
        ]
    )
    selected = asyncio.run(parser._video_candidates(make_video(), "page"))
    assert [c.url for c in selected] == ["big"]


@pytest.mark.parametrize("hdr_type", ["PQ", "HLG", ""])
def test_parse_video_sets_badge_and_logs_once(monkeypatch, hdr_type):
    parser = make_parser()
    data = make_video()
    data.video.cover.url_list = ["cover"]
    page = {"videoInfoRes": {"item_list": [msgspec.to_builtins(data)]}}
    state = json.dumps({"loaderData": {"video_(id)/page": page}})
    response = SimpleNamespace(
        status=200,
        text=AsyncMock(return_value=f"window._ROUTER_DATA = {state}</script>"),
    )
    request = AsyncMock()
    request.__aenter__.return_value = response
    parser.ensure_ttwid = AsyncMock()
    parser._sync_headers_for_url = lambda _: {}
    parser._worker_download_request = lambda *a, **kw: (request, True)
    parser._video_candidates = AsyncMock(
        return_value=[ProbedVideo("media", 12345, {}, hdr_type)]
    )
    parser.downloader = SimpleNamespace(
        download_video=lambda *a, **kw: Path("video.mp4"),
        download_img=lambda *a, **kw: Path("cover.jpg"),
    )
    messages = []
    monkeypatch.setattr(douyin.logger, "info", messages.append)
    result = asyncio.run(
        parser.parse_video("https://www.iesdouyin.com/share/video/7723919158684994867/")
    )
    assert result.extra.get("hdr_type", "") == hdr_type
    logs = [msg for msg in messages if "HDR" in msg]
    assert len(logs) == int(bool(hdr_type))
    if hdr_type:
        assert "7723919158684994867" in logs[0] and hdr_type in logs[0]


def test_download_failure_uses_original_stream():
    parser = make_parser()
    parser.downloader = SimpleNamespace(
        download_video=AsyncMock(side_effect=[DownloadException(), Path("video.mp4")])
    )
    selected = [ProbedVideo("hdr", 50, {}), ProbedVideo("sdr", 100, {})]
    assert asyncio.run(parser._download_with_fallback(selected)) == Path("video.mp4")
    assert [c.args[0] for c in parser.downloader.download_video.call_args_list] == [
        "hdr",
        "sdr",
    ]
