"""XHS SSR regression tests, isolated from AstrBot and other platform SDKs."""

import asyncio
import importlib
import json
import logging
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def xhs_module(monkeypatch):
    root = Path(__file__).resolve().parents[1] / "core"
    # Use the real XHS parser, BaseParser and media models; only host/config
    # services are stubs. Avoid importing unrelated platform SDKs in __init__.
    for name, directory in (("_xhs_test", root), ("_xhs_test.parsers", root / "parsers")):
        package = types.ModuleType(name)
        package.__path__ = [str(directory)]
        monkeypatch.setitem(sys.modules, name, package)
    api = types.ModuleType("astrbot.api")
    api.logger = logging.getLogger("xhs-tests")
    monkeypatch.setitem(sys.modules, "astrbot.api", api)
    for name, attributes in (
        ("config", ("PluginConfig", "ParserItem")),
        ("cookie", ("CookieJar",)),
        ("download", ("Downloader",)),
    ):
        module = types.ModuleType(f"_xhs_test.{name}")
        for attribute in attributes:
            setattr(module, attribute, object)
        monkeypatch.setitem(sys.modules, module.__name__, module)
    module = importlib.import_module("_xhs_test.parsers.xhs")
    yield module
    for name in list(sys.modules):
        if name.startswith("_xhs_test."):
            monkeypatch.delitem(sys.modules, name, raising=False)


def extract(module, source):
    parser = object.__new__(module.XHSParser)
    return parser._extract_initial_state_json(f"<script>{source}</script>")


def test_multiline_js_state_preserves_text_and_urls(xhs_module):
    text = 'undefined new Map([]) new Set([]) "quoted" \\path'
    literal = json.dumps(text)
    state = extract(
        xhs_module,
        'window.__INITIAL_STATE__ = {\n'
        f'"desc": {literal}, "url": "https://example.com/undefined",\n'
        '"missing": undefined, "map": new Map([]), "set": new Set ( [] )\n};\n',
    )
    assert state == {
        "desc": text,
        "url": "https://example.com/undefined",
        "missing": None,
        "map": {},
        "set": [],
    }


def test_legacy_compact_state(xhs_module):
    assert extract(xhs_module, 'window.__INITIAL_STATE__={"noteData":{"ok":true}}') == {
        "noteData": {"ok": True}
    }


@pytest.mark.parametrize(
    "source",
    [
        'window.__INITIAL_STATE__={"x": alert("do not execute")}',
        'window.__INITIAL_STATE__={"x": new Map([["key", 1]])}',
        'window.__INITIAL_STATE__={"x": new Set([1])}',
        'window.__INITIAL_STATE__={"x": undefinedSuffix}',
        'window.__INITIAL_STATE__=[]',
    ],
)
def test_unsupported_js_fails_explicitly(xhs_module, source):
    with pytest.raises(xhs_module.ParseException, match="初始化数据"):
        extract(xhs_module, source)


def test_missing_state_does_not_claim_deleted(xhs_module):
    with pytest.raises(xhs_module.ParseException, match="缺少作品初始化数据"):
        extract(xhs_module, "<h1>login</h1>")


def test_share_landing_url_preserves_credentials_and_removes_app_tracking(xhs_module):
    parser = object.__new__(xhs_module.XHSParser)
    requested = []

    async def parse_explore(url, note_id):
        requested.append((url, note_id))
        return "parsed"

    parser.parse_explore = parse_explore
    pattern = next(
        pattern for keyword, pattern in xhs_module.XHSParser._key_patterns
        if keyword == "xiaohongshu.com"
    )
    match = pattern.search(
        "https://www.xiaohongshu.com/discovery/item/abc123?app_platform=android"
        "&xsec_source=app_share&xsec_token=example-_value%3D&share_channel=qq"
    )
    assert asyncio.run(parser._parse_common(match)) == "parsed"
    assert requested == [
        ("https://www.xiaohongshu.com/explore/abc123?xsec_token=example-_value%3D&xsec_source=app_share", "abc123")
    ]


def test_canonical_share_fallback_keeps_token(xhs_module):
    parser = object.__new__(xhs_module.XHSParser)
    requested = []

    async def parse_explore(url, note_id):
        requested.append(url)
        raise xhs_module.ParseException("登录页面")

    async def parse_discovery(url):
        requested.append(url)
        return "parsed"

    parser.parse_explore = parse_explore
    parser.parse_discovery = parse_discovery
    pattern = next(
        pattern for keyword, pattern in xhs_module.XHSParser._key_patterns
        if keyword == "xiaohongshu.com"
    )
    match = pattern.search(
        "https://www.xiaohongshu.com/discovery/item/abc?app_platform=android"
        "&xsec_token=example%3D&xsec_source=app_share"
    )
    assert asyncio.run(parser._parse_common(match)) == "parsed"
    assert requested == [
        "https://www.xiaohongshu.com/explore/abc?xsec_token=example%3D&xsec_source=app_share",
        "https://www.xiaohongshu.com/discovery/item/abc?xsec_token=example%3D&xsec_source=app_share",
    ]


class Response:
    def __init__(self, html, url, status=200):
        self.html, self.url, self.status = html, url, status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def text(self):
        return self.html


@pytest.mark.parametrize(
    ("path", "status", "message"),
    [
        ("/login", 200, "登录"),
        ("/website-login/captcha", 200, "验证"),
        ("/404/sec_example", 200, "不可访问"),
        ("/explore/test", 403, "HTTP 403"),
    ],
)
def test_fetch_identifies_error_documents(xhs_module, path, status, message):
    parser = object.__new__(xhs_module.XHSParser)
    parser._session = SimpleNamespace(
        closed=False,
        get=lambda *_a, **_k: Response("<html/>", "https://www.xiaohongshu.com" + path, status),
    )
    with pytest.raises(xhs_module.ParseException, match=message):
        asyncio.run(parser._fetch_note_html("https://www.xiaohongshu.com/explore/test", {}))


@pytest.mark.parametrize("route", ["explore", "discovery"])
def test_full_parse_returns_every_gallery_image_in_order(xhs_module, route):
    note = {
        "type": "normal",
        "title": "Gallery",
        "desc": "Keep undefined and new Map([]) in user text",
        "user": {"nickname": "Author", "nickName": "Author", "avatar": ""},
        "time": 1797304398000,
        "lastUpdateTime": 1797304399000,
        "imageList": [
            {"urlDefault": f"https://example.com/{i}.webp", "livePhoto": False}
            for i in range(4)
        ],
        "interactInfo": {"likedCount": "82", "commentCount": "10", "shareCount": "5"},
    }
    state = (
        {"note": {"noteDetailMap": {"test": {"note": note}}}}
        if route == "explore"
        else {"noteData": {"data": {"noteData": note}}}
    )
    serialized = json.dumps(state, indent=2)
    serialized = serialized[:-1] + ', "AiNoteDetailStore":{"map":new Map([])}, "pending":new Set([])}'
    html = f"<script>window.__INITIAL_STATE__ = {serialized};</script>"
    downloads = []

    def download_img(url, **_kwargs):
        downloads.append(url)
        return Path(f"{len(downloads)}.webp")

    parser = object.__new__(xhs_module.XHSParser)
    parser.cfg = SimpleNamespace(parser=SimpleNamespace(xhs=SimpleNamespace(use_proxy=False)))
    parser.headers, parser.ios_headers = {}, {}
    parser.downloader = SimpleNamespace(download_img=download_img)
    parser._session = SimpleNamespace(
        closed=False,
        get=lambda *_a, **_k: Response(html, "https://www.xiaohongshu.com/explore/test"),
    )
    result = asyncio.run(
        parser.parse_explore("https://www.xiaohongshu.com/explore/test", "test")
        if route == "explore"
        else parser.parse_discovery("https://www.xiaohongshu.com/discovery/item/test")
    )
    assert result.title == note["title"]
    assert result.text == note["desc"]
    assert result.author.name == "Author"
    assert len(result.contents) == 4
    assert all(isinstance(item, xhs_module.ImageContent) for item in result.contents)
    assert downloads == [image["urlDefault"] for image in note["imageList"]]
    assert (result.like_count, result.comment_count, result.share_count) == (82, 10, 5)
