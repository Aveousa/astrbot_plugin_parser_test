from __future__ import annotations

import asyncio
import importlib
import sys
import tempfile
import threading
import types
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from core.data import (
    DynamicContent,
    GraphicsContent,
    ImageContent,
    ParseResult,
    Platform,
    VideoContent,
)
from core.exception import DownloadException


@pytest.fixture
def renderer_module(monkeypatch: pytest.MonkeyPatch):
    """Provide the smallest AstrBot import surface needed by ``core.render``."""
    astrbot = types.ModuleType("astrbot")
    astrbot.__path__ = []
    api = types.ModuleType("astrbot.api")
    api.logger = SimpleNamespace(
        debug=lambda *a, **k: None,
        info=lambda *a, **k: None,
        warning=lambda *a, **k: None,
        error=lambda *a, **k: None,
        exception=lambda *a, **k: None,
    )
    core = types.ModuleType("astrbot.core")
    core.__path__ = []
    config_pkg = types.ModuleType("astrbot.core.config")
    config_pkg.__path__ = []
    config_mod = types.ModuleType("astrbot.core.config.astrbot_config")
    config_mod.AstrBotConfig = dict
    star = types.ModuleType("astrbot.core.star")
    star.__path__ = []
    context_mod = types.ModuleType("astrbot.core.star.context")
    context_mod.Context = object
    utils = types.ModuleType("astrbot.core.utils")
    utils.__path__ = []
    path_mod = types.ModuleType("astrbot.core.utils.astrbot_path")
    path_mod.get_astrbot_plugin_data_path = lambda: tempfile.gettempdir()
    path_mod.get_astrbot_plugin_path = lambda: tempfile.gettempdir()

    modules = {
        "astrbot": astrbot,
        "astrbot.api": api,
        "astrbot.core": core,
        "astrbot.core.config": config_pkg,
        "astrbot.core.config.astrbot_config": config_mod,
        "astrbot.core.star": star,
        "astrbot.core.star.context": context_mod,
        "astrbot.core.utils": utils,
        "astrbot.core.utils.astrbot_path": path_mod,
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.delitem(sys.modules, "core.render", raising=False)
    return importlib.import_module("core.render")


class _Config:
    card_enabled = True
    card_template = "custom"
    card_custom_template = "custom"
    card_dynamic_color = False
    emoji_style = "APPLE"

    def __init__(self, root: Path):
        self.cache_dir = root / "cache"
        self.template_dir = root / "templates"
        self.plugin_dir = root / "plugin"
        self.cache_dir.mkdir()
        self.template_dir.mkdir()
        self.plugin_dir.mkdir()
        self.data_dir = root / "data"
        self.custom_logo = []
        (self.plugin_dir / "logo.png").write_bytes(b"installed logo")

    @property
    def logo_path(self):
        for value in reversed(self.custom_logo):
            source = self.data_dir / value
            if source.is_file():
                target = self.data_dir / "logo.png"
                target.write_bytes(source.read_bytes())
                return target
        return self.plugin_dir / "logo.png"


@pytest.mark.parametrize("template", ["default", "compact", "apple", "Guizang_card"])
def test_apple_music_track_uses_existing_song_card_templates(
    renderer_module, tmp_path: Path, template: str
):
    from core.parsers.music import AppleMusicParser

    config = _Config(tmp_path)
    config.card_template = template
    config.parser = SimpleNamespace(applemusic=SimpleNamespace(use_proxy=False))
    cover = tmp_path / "cover.png"
    Image.new("RGB", (32, 32), (188, 223, 226)).save(cover)

    class _CoverDownloader:
        def download_img(self, _url, **_kwargs):
            async def complete():
                return cover

            return asyncio.create_task(complete())

    async def build_card():
        parser = AppleMusicParser.__new__(AppleMusicParser)
        parser.cfg = config
        parser.headers = {}
        parser.downloader = _CoverDownloader()
        result = parser._single_track_result(
            title="落日",
            artist_name="大都会乐团",
            album_name="晴朗日 - Single",
            cover="https://example.com/cover.png",
            duration=306.667,
            url="https://music.apple.com/cn/album/1514034441?i=1514034916",
            identifier="1514034916",
        )
        renderer = renderer_module.Renderer(config)
        renderer._emoji_source = None
        context = await renderer._result_context(result)
        return result, context, renderer.render_html(result, context)

    result, context, html = asyncio.run(build_card())

    assert context["card"]["title"] == "落日"
    assert context["card"]["author"]["name"] == "大都会乐团"
    assert context["card"]["playlist_tracks"] == []
    assert context["card"]["extra_info"] == "专辑: 晴朗日 - Single\n时长: 5:06"
    assert result.audio_contents == []
    assert result.extra["card_preview_only"] is True
    for value in ("Apple Music", "落日", "大都会乐团"):
        assert value in html
    if template != "compact":
        assert "晴朗日 - Single" in html
        assert "5:06" in html
    assert cover.resolve().as_uri() in html
    logo = renderer_module.Renderer._RESOURCES_DIR / "logos" / "applemusic.png"
    assert logo.resolve().as_uri() in html


def test_topic_split_handles_adjacent_xhs_topics_and_preserves_punctuation(
    renderer_module, tmp_path: Path
):
    config = _Config(tmp_path)
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    result = ParseResult(
        platform=Platform("xhs", "小红书"),
        title="HDR测试，亮了吗？",
        text=(
            "说明文字。#HDR[话题]# #AI修图[话题]##小红书HDR测试[话题]# "
            "#富士直出[话题]##无限暖暖[话题]##HDRfy[话题]#"
        ),
    )

    card = asyncio.run(renderer._result_context(result))["card"]

    assert card["title"] == "HDR测试，亮了吗？"
    assert card["text"] == "说明文字。"
    assert card["topic_tags"] == [
        "# HDR",
        "# AI修图",
        "# 小红书HDR测试",
        "# 富士直出",
        "# 无限暖暖",
        "# HDRfy",
    ]


@pytest.mark.parametrize("template", ["default", "compact", "apple", "Guizang_card"])
def test_builtin_templates_use_bundled_douyin_sans(
    renderer_module, tmp_path: Path, template: str
):
    config = _Config(tmp_path)
    config.card_template = template
    renderer = renderer_module.Renderer(config)
    result = ParseResult(
        platform=Platform("test", "Test"),
        title="字体测试",
        like_count=1234,
        comment_count=56,
        favorite_count=78,
        share_count=90,
    )

    font_path = renderer_module.Renderer._CARD_FONT_PATH
    assert font_path.name == "douyin_sans.otf"
    assert font_path.read_bytes()[:4] == b"OTTO"

    html = renderer.render_html(result, asyncio.run(renderer._result_context(result)))
    assert f'url("{font_path.resolve().as_uri()}")' in html
    assert 'font-family: "Douyin Sans"' in html
    assert "HYSongYunLangHeiW-1" not in html
    assert 'data-card-root' in html
    for icon_name in ("like.png", "comment.png", "favorites.png", "share.png"):
        assert (font_path.parent / icon_name).resolve().as_uri() in html


def test_custom_card_font_is_used_for_html_and_format(
    renderer_module, tmp_path: Path
):
    config = _Config(tmp_path)
    config.card_template = "apple"
    config.data_dir = tmp_path / "data"
    custom_font = config.data_dir / "files" / "card_custom_font" / "custom.ttf"
    custom_font.parent.mkdir(parents=True)
    custom_font.write_bytes(b"fake-font")
    config.card_custom_font = ["files/card_custom_font/custom.ttf"]

    renderer = renderer_module.Renderer(config)
    path, font_format = renderer._card_font()

    assert path == custom_font.resolve()
    assert font_format == "truetype"
    result = ParseResult(platform=Platform("test", "Test"), title="custom font")
    html = renderer.render_html(result, asyncio.run(renderer._result_context(result)))
    assert f'url("{custom_font.resolve().as_uri()}")' in html
    assert 'format("truetype")' in html


@pytest.mark.parametrize(
    "configured",
    ["../outside.ttf", "C:/outside.ttf", "files/../outside.ttf", "files/font.txt"],
)
def test_invalid_custom_card_font_falls_back_to_bundled_font(
    renderer_module, tmp_path: Path, configured: str
):
    config = _Config(tmp_path)
    config.data_dir = tmp_path / "data"
    config.data_dir.mkdir()
    config.card_custom_font = [configured]
    renderer = renderer_module.Renderer(config)

    path, font_format = renderer._card_font()

    assert path == renderer_module.Renderer._CARD_FONT_PATH
    assert font_format == "opentype"


def test_apple_dynamic_color_is_disabled_by_default(renderer_module, tmp_path: Path):
    config = _Config(tmp_path)
    config.card_template = "apple"
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    preview = tmp_path / "preview.png"
    Image.new("RGB", (32, 32), (220, 40, 30)).save(preview)
    result = ParseResult(
        platform=Platform("douyin", "抖音"),
        title="dynamic color disabled",
        contents=[ImageContent(preview)],
    )

    context = asyncio.run(renderer._result_context(result))
    html = renderer.render_html(result, context)

    assert context["card"]["theme"] is None
    assert "--card-bg: #fff;" in html


def test_apple_dynamic_color_uses_first_preview_image(renderer_module, tmp_path: Path):
    config = _Config(tmp_path)
    config.card_template = "apple"
    config.card_dynamic_color = True
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    preview = tmp_path / "preview.png"
    Image.new("RGB", (32, 32), (220, 40, 30)).save(preview)
    result = ParseResult(
        platform=Platform("douyin", "抖音"),
        title="dynamic color enabled",
        contents=[ImageContent(preview)],
    )

    context = asyncio.run(renderer._result_context(result))
    html = renderer.render_html(result, context)
    theme = context["card"]["theme"]

    assert theme is not None
    assert theme["base_color"] != "#ffffff"
    assert theme["source_path"] == str(preview)
    assert theme["page_bg"] != "#f5f5f7"
    assert theme["card_bg"].startswith("linear-gradient(")
    assert theme["glow"].startswith("radial-gradient(")
    assert f"--card-page-bg: {theme['page_bg']};" in html
    assert f"--card-bg: {theme['card_bg']};" in html
    assert f"--card-glow: {theme['glow']};" in html


def test_apple_dynamic_color_processing_uses_to_thread(
    renderer_module, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = _Config(tmp_path)
    config.card_template = "apple"
    config.card_dynamic_color = True
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    preview = tmp_path / "large-preview.png"
    Image.new("RGB", (256, 256), (30, 90, 200)).save(preview)
    result = ParseResult(
        platform=Platform("douyin", "抖音"),
        contents=[ImageContent(preview)],
    )
    calls = []

    async def run_in_thread(func, *args, **kwargs):
        calls.append(getattr(func, "__name__", ""))
        return func(*args, **kwargs)

    monkeypatch.setattr(renderer_module.asyncio, "to_thread", run_in_thread)

    context = asyncio.run(renderer._result_context(result))

    assert context["card"]["theme"] is not None
    assert "_dynamic_theme_from_contents" in calls


def test_image_processing_leaves_event_loop_responsive(
    renderer_module, tmp_path: Path, monkeypatch
):
    config = _Config(tmp_path)
    config.card_dynamic_color = True
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    result = ParseResult(platform=Platform("douyin", "抖音"), contents=[])
    started = threading.Event()
    release = threading.Event()
    loop_thread = threading.get_ident()

    def slow_image_processing(_contents):
        assert threading.get_ident() != loop_thread
        started.set()
        assert release.wait(timeout=2)
        return None

    monkeypatch.setattr(renderer, "_dynamic_theme_from_contents", slow_image_processing)

    async def run():
        task = asyncio.create_task(renderer._result_context(result))
        try:
            async def wait_for_worker():
                while not started.is_set():
                    await asyncio.sleep(0.001)

            await asyncio.wait_for(wait_for_worker(), timeout=1)
            # This coroutine can run while the image worker is still busy.
            assert not task.done()
        finally:
            release.set()
            await task

    asyncio.run(run())


def test_apple_dynamic_color_skips_error_preview_placeholder(
    renderer_module, tmp_path: Path, monkeypatch
):
    config = _Config(tmp_path)
    config.card_template = "apple"
    config.card_dynamic_color = True
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    error_cover = tmp_path / "error_preview.png"
    Image.new("RGB", (32, 32), (220, 40, 30)).save(error_cover)
    monkeypatch.setattr(renderer_module.Renderer, "_RESOURCES_DIR", tmp_path)

    async def make_context():
        async def failed_cover_download():
            raise DownloadException("HTTP 403 Forbidden")

        result = ParseResult(
            platform=Platform("douyin", "抖音"),
            title="cover failure",
            contents=[VideoContent(tmp_path / "video.mp4", cover=failed_cover_download())],
        )
        return await renderer._result_context(result)

    context = asyncio.run(make_context())

    assert context["card"]["contents"][0]["uri"] == error_cover.resolve().as_uri()
    assert context["card"]["theme"] is None


@pytest.mark.parametrize("template", ["default", "compact", "apple", "Guizang_card"])
def test_builtin_templates_clamp_title_to_two_lines(
    renderer_module, tmp_path: Path, template: str
):
    config = _Config(tmp_path)
    config.card_template = template
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    result = ParseResult(
        platform=Platform("douyin", "抖音"),
        title="很长很长的标题" * 20,
    )

    html = renderer.render_html(result, asyncio.run(renderer._result_context(result)))

    expected_title_clamp = (
        "-webkit-line-clamp: 3" if template == "Guizang_card" else "-webkit-line-clamp: 2"
    )
    assert expected_title_clamp in html
    assert "text-overflow: ellipsis" in html


@pytest.mark.parametrize("template", ["default", "compact", "apple", "Guizang_card"])
def test_builtin_templates_split_topic_tags_from_title_before_preview(
    renderer_module, tmp_path: Path, template: str
):
    config = _Config(tmp_path)
    config.card_template = template
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    video = tmp_path / "video.mp4"
    cover = tmp_path / "cover.png"
    video.write_bytes(b"video")
    Image.new("RGB", (32, 32), (64, 96, 160)).save(cover)
    result = ParseResult(
        platform=Platform("douyin", "抖音"),
        title="这是谁的修仙梦 # 鸣潮 # 鸣潮蜃云灯影凡尘剑心 # 鸣潮清宵",
        contents=[VideoContent(video, cover=cover)],
    )

    context = asyncio.run(renderer._result_context(result))
    html = renderer.render_html(result, context)

    assert context["card"]["title"] == "这是谁的修仙梦"
    assert context["card"]["topic_tags"] == [
        "# 鸣潮",
        "# 鸣潮蜃云灯影凡尘剑心",
        "# 鸣潮清宵",
    ]
    assert "这是谁的修仙梦 # 鸣潮" not in html
    assert "# 鸣潮" in html
    assert "# 鸣潮蜃云灯影凡尘剑心" in html
    assert "# 鸣潮清宵" in html

    preview_marker = {
        "default": 'class="media-grid',
        "compact": 'class="grid"',
        "apple": 'class="cover ',
        "Guizang_card": 'class="cover ',
    }[template]
    if template == "Guizang_card":
        assert html.index(preview_marker) < html.index('class="topics"')
    else:
        assert html.index('class="topics"') < html.index(preview_marker)


def test_result_context_splits_topic_tags_from_description(renderer_module, tmp_path: Path):
    config = _Config(tmp_path)
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    result = ParseResult(
        platform=Platform("douyin", "抖音"),
        title="正片标题",
        text="这是一段简介 # 鸣潮 # 鸣潮 # 清宵",
    )

    card = asyncio.run(renderer._result_context(result))["card"]

    assert card["title"] == "正片标题"
    assert card["text"] == "这是一段简介"
    assert card["topic_tags"] == ["# 鸣潮", "# 清宵"]


def test_pixiv_labeled_tags_split_on_commas_and_preserve_spaces(
    renderer_module, tmp_path: Path
):
    config = _Config(tmp_path)
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    result = ParseResult(
        platform=Platform("pixiv", "Pixiv"),
        title="Denia（Wuthering Waves）11",
        text=(
            "简介: create by anima-base\n"
            "标签: #AI, #Denia, #WutheringWaves, #达妮娅, "
            "#鸣潮(Wuthering Waves), #女の子(女孩子), #kawaii"
        ),
    )

    card = asyncio.run(renderer._result_context(result))["card"]

    assert card["text"] == "简介: create by anima-base"
    assert card["topic_tags"] == [
        "# AI",
        "# Denia",
        "# WutheringWaves",
        "# 达妮娅",
        "# 鸣潮(Wuthering Waves)",
        "# 女の子(女孩子)",
        "# kawaii",
    ]


def test_topic_split_supports_attached_tags_without_splitting_csharp(
    renderer_module, tmp_path: Path
):
    config = _Config(tmp_path)
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    result = ParseResult(
        platform=Platform("douyin", "抖音"),
        title="这是谁的修仙梦#鸣潮#清宵",
        text="C# 教程 # 编程",
    )

    card = asyncio.run(renderer._result_context(result))["card"]

    assert card["title"] == "这是谁的修仙梦"
    assert card["text"] == "C# 教程"
    assert card["topic_tags"] == ["# 鸣潮", "# 清宵", "# 编程"]


@pytest.mark.parametrize("template", ["default", "compact", "apple", "Guizang_card"])
@pytest.mark.parametrize(
    ("platform_name", "logo_name"),
    [
        ("bilibili", "bilibili.png"),
        ("douyin", "douyin.png"),
        ("xhs", "xhs.png"),
        ("pixiv", "pixiv.png"),
        ("qqmusic", "qqmusic.png"),
        ("netease", "cloudmusic.png"),
        ("kugou", "kugou.png"),
        ("qishui", "qishui.png"),
        ("kuwo", "kuwo.png"),
        ("applemusic", "applemusic.png"),
    ],
)
def test_builtin_templates_render_supported_platform_logo(
    renderer_module, tmp_path: Path, template: str, platform_name: str, logo_name: str
):
    config = _Config(tmp_path)
    config.card_template = template
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    result = ParseResult(
        platform=Platform(platform_name, platform_name),
        title="platform logo",
    )

    context = asyncio.run(renderer._result_context(result))
    logo_uri = (
        renderer_module.Renderer._RESOURCES_DIR / "logos" / logo_name
    ).resolve().as_uri()
    assert context["card"]["platform"]["logo_uri"] == logo_uri

    html = renderer.render_html(result, context)
    assert logo_uri in html
    assert 'class="card-badges"' in html
    assert 'card-badge__platform' in html


@pytest.mark.parametrize("template", ["apple", "Guizang_card"])
def test_playlist_song_count_uses_shared_stat_style_and_icon(renderer_module, tmp_path: Path, template: str):
    config = _Config(tmp_path)
    config.card_template = template
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    result = ParseResult(
        platform=Platform("qishui", "汽水音乐"),
        title="playlist",
        extra={"playlist_track_count": 40},
    )

    context = asyncio.run(renderer._result_context(result))
    song_count = context["card"]["stat_items"][0]
    icon_uri = (renderer_module.Renderer._RESOURCES_DIR / "song_count.png").resolve().as_uri()

    assert song_count["key"] == "playlist_track_count"
    assert song_count["label"] == "歌曲数"
    assert song_count["value"] == 40
    assert song_count["icon_uri"] == icon_uri
    html = renderer.render_html(result, context)
    assert icon_uri in html
    assert "歌曲数" in html


@pytest.mark.parametrize("template", ["default", "compact", "apple", "Guizang_card"])
def test_music_playlist_can_hide_source_url(
    renderer_module, tmp_path: Path, template: str
):
    config = _Config(tmp_path)
    config.card_template = template
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    source_url = "https://t1.kugou.com/zQfV86G6V3"
    result = ParseResult(
        platform=Platform("kugou", "Kugou"),
        title="playlist",
        url=source_url,
        extra={"show_playlist_url": False},
    )

    context = asyncio.run(renderer._result_context(result))
    assert result.url == source_url
    assert context["card"]["url"] is None
    html = renderer.render_html(result, context)
    assert source_url not in html


def test_music_playlist_shows_source_url_by_default(renderer_module, tmp_path: Path):
    config = _Config(tmp_path)
    config.card_template = "apple"
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    source_url = "https://t1.kugou.com/zQfV86G6V3"
    result = ParseResult(
        platform=Platform("kugou", "Kugou"), title="playlist", url=source_url
    )

    context = asyncio.run(renderer._result_context(result))
    assert context["card"]["url"] == source_url
    html = renderer.render_html(result, context)
    assert source_url in html


@pytest.mark.parametrize("template", ["default", "compact", "apple", "Guizang_card"])
def test_douyin_motion_photo_renders_badge_and_save_hint(
    renderer_module, tmp_path: Path, template: str
):
    config = _Config(tmp_path)
    config.card_template = template
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    result = ParseResult(
        platform=Platform("douyin", "抖音"),
        title="motion photo",
        extra={"has_motion_photo": True},
    )

    context = asyncio.run(renderer._result_context(result))
    card = context["card"]
    livep_uri = (renderer_module.Renderer._RESOURCES_DIR / "livep.png").resolve().as_uri()
    assert card["has_live_photo"] is True
    assert card["live_photo_uri"] == livep_uri
    assert card["live_photo_hint"] == renderer_module.Renderer._LIVE_PHOTO_HINT

    html = renderer.render_html(result, context)
    assert livep_uri in html
    assert 'class="card-badge__live"' in html
    assert renderer_module.Renderer._LIVE_PHOTO_HINT in html


@pytest.mark.parametrize("template", ["default", "compact", "apple", "Guizang_card"])
def test_douyin_hdr_badge_next_to_logo(renderer_module, tmp_path: Path, template: str):
    config = _Config(tmp_path)
    config.card_template = template
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    logos = renderer._RESOURCES_DIR / "logos"
    for platform, hdr_type, visible in [
        ("douyin", "PQ", True),
        ("douyin", "HLG", True),
        ("douyin", "", False),
        ("xhs", "PQ", False),
    ]:
        result = ParseResult(
            platform=Platform(platform, platform),
            title="HDR 测试",
            extra={"hdr_type": hdr_type} if hdr_type else {},
        )
        context = asyncio.run(renderer._result_context(result))
        html = renderer.render_html(result, context)
        hdr_uri = (logos / "hdr.png").resolve().as_uri()
        assert (hdr_uri in html) is visible
        assert html.count('class="card-badge__hdr"') == int(visible)
        if visible:
            badge_row = "masthead" if template == "Guizang_card" else "card-badges"
            assert html.index(f'class="{badge_row}"') < html.index(hdr_uri)
            platform_uri = (logos / "douyin.png").resolve().as_uri()
            assert html.index(hdr_uri) < html.index(platform_uri)


def test_live_photo_badge_supports_xhs(renderer_module, tmp_path: Path):
    config = _Config(tmp_path)
    config.card_template = "default"
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    result = ParseResult(
        platform=Platform("xhs", "小红书"),
        extra={"has_motion_photo": True},
    )

    context = asyncio.run(renderer._result_context(result))
    card = context["card"]
    assert card["has_live_photo"] is True
    livep_uri = (renderer_module.Renderer._RESOURCES_DIR / "livep.png").resolve().as_uri()
    assert card["live_photo_uri"] == livep_uri
    assert card["live_photo_hint"] == renderer_module.Renderer._LIVE_PHOTO_HINT

    html = renderer.render_html(result, context)
    assert livep_uri in html
    assert 'class="card-badge__live"' in html
    assert renderer_module.Renderer._LIVE_PHOTO_HINT in html


def test_douyin_live_stream_badge_renders_next_to_platform_logo(
    renderer_module, tmp_path: Path
):
    config = _Config(tmp_path)
    config.card_template = "default"
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    result = ParseResult(
        platform=Platform("douyin", "抖音"),
        title="直播标题",
        extra={"is_live_stream": True},
    )

    context = asyncio.run(renderer._result_context(result))
    card = context["card"]
    live_uri = (renderer_module.Renderer._RESOURCES_DIR / "live.png").resolve().as_uri()
    assert card["has_live_stream"] is True
    assert card["live_stream_uri"] == live_uri

    html = renderer.render_html(result, context)
    assert live_uri in html
    assert 'class="card-badge__stream"' in html
    platform_uri = (
        renderer_module.Renderer._RESOURCES_DIR / "logos" / "douyin.png"
    ).resolve().as_uri()
    assert html.index(live_uri) < html.index(platform_uri)


def test_bilibili_live_stream_badge_renders_next_to_platform_logo(
    renderer_module, tmp_path: Path
):
    config = _Config(tmp_path)
    config.card_template = "default"
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    result = ParseResult(
        platform=Platform("bilibili", "Bilibili"),
        title="直播标题",
        extra={"is_live_stream": True},
    )

    context = asyncio.run(renderer._result_context(result))
    card = context["card"]
    live_uri = (renderer_module.Renderer._RESOURCES_DIR / "live.png").resolve().as_uri()
    platform_uri = (
        renderer_module.Renderer._RESOURCES_DIR / "logos" / "bilibili.png"
    ).resolve().as_uri()
    assert card["has_live_stream"] is True
    assert card["live_stream_uri"] == live_uri

    html = renderer.render_html(result, context)
    assert html.index(live_uri) < html.index(platform_uri)


class _FakePage:
    def __init__(self):
        self.goto_calls: list[tuple[str, dict]] = []
        self.wait_calls: list[tuple[str, dict]] = []
        self.screenshot_calls: list[dict] = []
        self.closed = False

    async def goto(self, url: str, **kwargs):
        self.goto_calls.append((url, kwargs))

    async def wait_for_function(self, expression: str, **kwargs):
        self.wait_calls.append((expression, kwargs))

    async def screenshot(self, **kwargs):
        self.screenshot_calls.append(kwargs)
        Path(kwargs["path"]).write_bytes(b"png")

    async def close(self):
        self.closed = True


class _FakeElement:
    def __init__(self, page: "_FakeCardPage"):
        self.page = page
        self.first = self

    async def count(self):
        return 1

    async def evaluate(self, expression: str):
        return self.page.border_radius

    async def screenshot(self, **kwargs):
        self.page.element_screenshot_calls.append(kwargs)
        image = Image.new("RGBA", (120, 72), (42, 82, 123, 255))
        image.save(kwargs["path"])


class _FakeCardPage(_FakePage):
    def __init__(self):
        super().__init__()
        self.element_screenshot_calls: list[dict] = []
        self.locator_calls: list[str] = []
        self.border_radius = "30px"

    def locator(self, selector: str):
        self.locator_calls.append(selector)
        return _FakeElement(self)


class _FakeContext:
    def __init__(self):
        self.page = _FakePage()
        self.closed = False

    async def new_page(self):
        return self.page

    async def close(self):
        self.closed = True


class _FakeBrowser:
    def __init__(self):
        self.context = _FakeContext()
        self.new_context_calls: list[dict] = []
        self.closed = False

    def is_connected(self):
        return not self.closed

    async def new_context(self, **kwargs):
        self.new_context_calls.append(kwargs)
        return self.context

    async def close(self):
        self.closed = True


class _FakeChromium:
    def __init__(self, browser: _FakeBrowser):
        self.browser = browser
        self.launch_calls: list[dict] = []

    async def launch(self, **kwargs):
        self.launch_calls.append(kwargs)
        return self.browser


class _FakePlaywright:
    def __init__(self):
        self.browser = _FakeBrowser()
        self.chromium = _FakeChromium(self.browser)
        self.stopped = False

    async def stop(self):
        self.stopped = True


class _FakePlaywrightManager:
    def __init__(self, playwright: _FakePlaywright):
        self.playwright = playwright
        self.start_calls = 0

    def __call__(self):
        return self

    async def start(self):
        self.start_calls += 1
        return self.playwright


def test_total_card_switch_blocks_renderer(renderer_module, tmp_path: Path):
    config = _Config(tmp_path)
    config.card_enabled = False
    renderer = renderer_module.Renderer(config)
    result = ParseResult(platform=Platform("xhs", "\u5c0f\u7ea2\u4e66"), title="skip")

    assert asyncio.run(renderer.render_card(result)) is None


def test_video_without_cover_uses_error_placeholder(renderer_module, tmp_path: Path, monkeypatch):
    config = _Config(tmp_path)
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    error_cover = tmp_path / "error_preview.png"
    error_cover.write_bytes(b"error")
    monkeypatch.setattr(renderer_module.Renderer, "_RESOURCES_DIR", tmp_path)

    video = tmp_path / "video.mp4"
    video.write_bytes(b"video")
    result = ParseResult(
        platform=Platform("bilibili", "Bilibili"),
        title="无封面视频",
        contents=[VideoContent(video, cover=None)],
    )

    context = asyncio.run(renderer._result_context(result))
    assert context["card"]["contents"][0]["uri"] == error_cover.resolve().as_uri()


def test_custom_error_preview_is_used(renderer_module, tmp_path: Path, monkeypatch):
    config = _Config(tmp_path)
    error_cover = tmp_path / "custom-error-preview.png"
    error_cover.write_bytes(b"error")
    config.error_preview_path = error_cover
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    monkeypatch.setattr(renderer_module.Renderer, "_RESOURCES_DIR", tmp_path)

    video = tmp_path / "video.mp4"
    video.write_bytes(b"video")
    result = ParseResult(
        platform=Platform("bilibili", "Bilibili"),
        title="custom placeholder",
        contents=[VideoContent(video, cover=None)],
    )

    context = asyncio.run(renderer._result_context(result))
    assert context["card"]["contents"][0]["uri"] == error_cover.resolve().as_uri()


def test_video_with_failed_cover_uses_error_placeholder(
    renderer_module, tmp_path: Path, monkeypatch
):
    config = _Config(tmp_path)
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    error_cover = tmp_path / "error_preview.png"
    error_cover.write_bytes(b"error")
    monkeypatch.setattr(renderer_module.Renderer, "_RESOURCES_DIR", tmp_path)

    video = tmp_path / "video.mp4"
    video.write_bytes(b"video")

    async def make_context():
        async def failed_cover_download():
            raise DownloadException("HTTP 403 Forbidden")

        result = ParseResult(
            platform=Platform("douyin", "抖音"),
            title="封面下载失败的视频",
            contents=[VideoContent(video, cover=asyncio.create_task(failed_cover_download()))],
        )
        return await renderer._result_context(result)

    context = asyncio.run(make_context())
    assert context["card"]["contents"][0]["uri"] == error_cover.resolve().as_uri()


def test_motion_photo_with_failed_static_cover_uses_error_placeholder(
    renderer_module, tmp_path: Path, monkeypatch
):
    config = _Config(tmp_path)
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    error_cover = tmp_path / "error_preview.png"
    error_cover.write_bytes(b"error")
    monkeypatch.setattr(renderer_module.Renderer, "_RESOURCES_DIR", tmp_path)

    async def make_context():
        async def failed_cover_download():
            raise DownloadException("HTTP 403 Forbidden")

        result = ParseResult(
            platform=Platform("douyin", "Douyin"),
            title="motion photo static cover failure",
            contents=[
                ImageContent(
                    asyncio.create_task(failed_cover_download()),
                    card_error_placeholder=True,
                )
            ],
        )
        return await renderer._result_context(result)

    context = asyncio.run(make_context())
    content = context["card"]["contents"][0]
    assert content["kind"] == "image"
    assert content["uri"] == error_cover.resolve().as_uri()


@pytest.mark.parametrize("template", ["default", "apple", "Guizang_card"])
def test_placeholder_description_does_not_render_an_intro_box(
    renderer_module, tmp_path: Path, template: str
):
    config = _Config(tmp_path)
    config.card_template = template
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None

    video = tmp_path / "video.mp4"
    cover = tmp_path / "cover.jpg"
    video.write_bytes(b"video")
    cover.write_bytes(b"cover")
    result = ParseResult(
        platform=Platform("bilibili", "Bilibili"),
        title="无简介视频",
        text="简介：-",
        contents=[VideoContent(video, cover=cover)],
    )

    context = asyncio.run(renderer._result_context(result))
    html = renderer.render_html(result, context)
    assert context["card"]["text"] is None
    assert 'class="video-description"' not in html
    assert "简介：-" not in html


def test_image_gallery_uses_error_placeholder_for_failed_items_and_keeps_completed_image(
    renderer_module, tmp_path: Path
):
    config = _Config(tmp_path)
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    completed = tmp_path / "completed.png"
    completed.write_bytes(b"image")
    result = ParseResult(
        platform=Platform("xhs", "小红书"),
        title="图集",
        contents=[ImageContent(tmp_path / "missing.png"), ImageContent(completed)],
    )

    context = asyncio.run(renderer._result_context(result))
    contents = context["card"]["contents"]
    error_preview = renderer_module.Renderer._RESOURCES_DIR / "error_preview.png"
    assert contents[0]["uri"] == error_preview.resolve().as_uri()
    assert contents[1]["uri"] == completed.resolve().as_uri()


def test_graphics_and_dynamic_media_without_preview_use_error_placeholder(
    renderer_module, tmp_path: Path
):
    config = _Config(tmp_path)
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    source_video = tmp_path / "dynamic.mp4"
    source_video.write_bytes(b"video")
    result = ParseResult(
        platform=Platform("xhs", "小红书"),
        contents=[
            GraphicsContent(tmp_path / "missing-graphics.png", text="图文内容"),
            DynamicContent(source_video),
        ],
    )

    contents = asyncio.run(renderer._result_context(result))["card"]["contents"]
    error_preview = (
        renderer_module.Renderer._RESOURCES_DIR / "error_preview.png"
    ).resolve().as_uri()

    assert [content["uri"] for content in contents] == [
        error_preview,
        error_preview,
    ]


def test_builtin_template_only_renders_available_statistics(renderer_module, tmp_path: Path):
    config = _Config(tmp_path)
    config.card_template = "default"
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None

    empty = ParseResult(platform=Platform("pixiv", "Pixiv"), title="empty")
    empty_html = renderer.render_html(empty, asyncio.run(renderer._result_context(empty)))
    assert 'class="stats"' not in empty_html

    counted = ParseResult(
        platform=Platform("pixiv", "Pixiv"), title="counted", favorite_count=0
    )
    counted_html = renderer.render_html(
        counted, asyncio.run(renderer._result_context(counted))
    )
    assert 'class="stats"' in counted_html
    assert "\u6536\u85cf" in counted_html


def test_default_template_places_video_description_below_preview_and_truncates(
    renderer_module, tmp_path: Path
):
    config = _Config(tmp_path)
    config.card_template = "default"
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None

    video_file = tmp_path / "video.mp4"
    video_cover = tmp_path / "video-cover.jpg"
    video_file.write_bytes(b"video")
    video_cover.write_bytes(b"cover")
    description = "视频简介" + "甲" * 116 + "此段超出上限，不能展示"
    result = ParseResult(
        platform=Platform("bilibili", "Bilibili"),
        title="视频",
        text=description,
        contents=[VideoContent(video_file, cover=video_cover, duration=80)],
    )

    html = renderer.render_html(result, asyncio.run(renderer._result_context(result)))

    assert 'class="media-grid single"' in html
    assert 'class="video-description"' in html
    assert html.index('class="media-grid single"') < html.index(
        'class="video-description"'
    )
    assert description[:120] in html
    assert "此段超出上限，不能展示" not in html
    assert description[:120] not in html[: html.index('class="media-grid single"')]


def test_playwright_failure_skips_card_without_fallback(
    renderer_module, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = _Config(tmp_path)
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None

    async def fails(html: str, target: Path, *, base_url: str | None = None) -> bool:
        return False

    monkeypatch.setattr(renderer, "_render_playwright_png", fails)
    result = ParseResult(platform=Platform("xhs", "\u5c0f\u7ea2\u4e66"), title="failure")

    assert asyncio.run(renderer.render_card(result)) is None
    assert result.render_image is None
    assert not list(config.cache_dir.glob("card_*.png"))


def test_custom_jinja_template_uses_playwright_png(
    renderer_module, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = _Config(tmp_path)
    (tmp_path / "templates" / "custom.html").write_text(
        "<html><body><h1>{{ card.title|emoji }}</h1>"
        "<p>{{ card.stats.likes|format_count }}</p></body></html>",
        encoding="utf-8",
    )
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    assert renderer.template_dirs[0] == config.template_dir
    assert renderer._template_base_dir() == config.template_dir
    assert renderer_module.Renderer._TEMPLATES_DIR in renderer.template_dirs
    assert {"default", "compact", "apple", "Guizang_card", "custom"} <= set(renderer.available_templates())
    assert "qr_login_card" not in renderer.available_templates()
    result = ParseResult(
        platform=Platform("xhs", "\u5c0f\u7ea2\u4e66"),
        title="Apple \U0001f44b\U0001f3fd 1\ufe0f\u20e3 \u260e\ufe0f",
        like_count=12_000,
    )

    context = asyncio.run(renderer._result_context(result))
    html = renderer.render_html(result, context)
    assert "1.2\u4e07" in html
    assert "emoji--apple" in html

    calls: list[tuple[str, Path, str | None]] = []

    async def screenshot(html: str, target: Path, *, base_url: str | None = None) -> bool:
        calls.append((html, target, base_url))
        target.write_bytes(b"\x89PNG\r\n\x1a\n")
        return True

    monkeypatch.setattr(renderer, "_render_playwright_png", screenshot)
    output = asyncio.run(renderer.render_card(result))
    assert output is not None and output.read_bytes().startswith(b"\x89PNG")
    assert calls and calls[0][2] == str(config.template_dir)


def test_qqmusic_login_card_embeds_plugin_logo_in_apple_style_header(
    renderer_module, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = _Config(tmp_path)
    renderer = renderer_module.Renderer(config)
    captured_html: list[str] = []

    async def screenshot(html: str, target: Path, *, base_url: str | None = None) -> bool:
        captured_html.append(html)
        target.write_bytes(b"\x89PNG\r\n\x1a\n")
        return True

    monkeypatch.setattr(renderer, "_render_playwright_png", screenshot)

    output = asyncio.run(renderer.render_qqmusic_login_card(b"qr-image"))

    assert output is not None
    assert captured_html
    plugin_logo_uri = (config.plugin_dir / "logo.png").as_uri()
    assert plugin_logo_uri in captured_html[0]
    assert 'class="brand-avatar"' in captured_html[0]


def test_custom_logo_is_used_in_parse_and_login_cards(
    renderer_module, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = _Config(tmp_path)
    custom_logo = config.data_dir / "files" / "custom_logo" / "brand.png"
    custom_logo.parent.mkdir(parents=True)
    custom_logo.write_bytes(b"custom logo")
    config.custom_logo = ["files/custom_logo/brand.png"]
    config.card_template = "apple"
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    result = ParseResult(platform=Platform("douyin", "Douyin"), title="custom logo")
    context = asyncio.run(renderer._result_context(result))
    html = renderer.render_html(result, context)
    data_logo_uri = (config.data_dir / "logo.png").resolve().as_uri()
    assert data_logo_uri in html

    captured_html: list[str] = []

    async def screenshot(html: str, target: Path, *, base_url: str | None = None) -> bool:
        captured_html.append(html)
        target.write_bytes(b"png")
        return True

    monkeypatch.setattr(renderer, "_render_playwright_png", screenshot)
    output = asyncio.run(renderer.render_qqmusic_login_card(b"qr-image"))
    assert output is not None
    assert data_logo_uri in captured_html[0]

    lyrics_output = asyncio.run(
        renderer.render_lyrics_card(
            "[00:01.00]Line",
            platform_key="netease",
            platform_display_name="Netease",
            song_title="Song",
        )
    )
    assert lyrics_output is not None
    assert data_logo_uri in captured_html[1]


def test_lyrics_card_renders_song_metadata_and_normalized_lrc(
    renderer_module, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = _Config(tmp_path)
    renderer = renderer_module.Renderer(config)
    captured_html: list[str] = []

    async def screenshot(html: str, target: Path, *, base_url: str | None = None) -> bool:
        captured_html.append(html)
        target.write_bytes(b"\x89PNG\r\n\x1a\n")
        return True

    monkeypatch.setattr(renderer, "_render_playwright_png", screenshot)
    output = asyncio.run(
        renderer.render_lyrics_card(
            "[00:00.000]作词：测试\n[00:07.120]第一句\n[00:10.250]第二句",
            platform_key="netease",
            platform_display_name="网易云音乐",
            song_title="测试歌曲",
            artists="测试歌手",
            album="测试专辑",
            duration_seconds=217,
            source_label="歌词来源：网易云音乐 · 歌曲 ID 1",
        )
    )

    assert output is not None
    assert captured_html
    html = captured_html[0]
    assert "测试歌曲" in html
    assert "测试歌手" in html
    assert "3:37" in html
    assert "00:07" in html
    assert "第一句" in html
    assert "--page-bg: #F6F6F6" in html
    assert "linear-gradient(145deg, #FFE2E2 0%, #F6F6F6 76%)" in html
    assert "background: #FFE2E2" in html
    assert (
        "radial-gradient(circle at 96% 0%, "
        "color-mix(in srgb, var(--accent) 13%, transparent), transparent 35%)"
    ) in html
    assert "lyrics_card" not in renderer.available_templates()


def test_guizang_lyrics_template_is_selected_and_renders_all_fields(
    renderer_module, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = _Config(tmp_path)
    config.lyrics_card_template = "Guizangsocial_lyrics_card"
    template_path = renderer_module.Renderer._TEMPLATES_DIR / "Guizangsocial_lyrics_card.html"
    cover_path = tmp_path / "lyrics-cover.png"
    Image.new("RGB", (180, 180), (34, 66, 104)).save(cover_path)
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    captured: list[tuple[str, Path, str | None]] = []

    async def screenshot(html: str, target: Path, *, base_url: str | None = None) -> bool:
        captured.append((html, target, base_url))
        target.write_bytes(b"\x89PNG\r\n\x1a\n")
        return True

    monkeypatch.setattr(renderer, "_render_playwright_png", screenshot)
    output = asyncio.run(
        renderer.render_lyrics_card(
            "[00:00.00]作词：沈知遥\n[00:07.12]第一句，沿着潮汐慢慢回到岸边\n"
            "[00:10.25]第二句\n\n[Verse 2]\n[00:20.00]第三句",
            platform_key="netease",
            platform_display_name="网易云音乐",
            song_title="潮汐之间",
            artists="林朝 / City Echo",
            album="海边的房间",
            duration_seconds=217,
            release_text="2024-04-24",
            show_release_time=True,
            cover_path=cover_path,
            source_label="歌词来源：网易云音乐 · 歌曲 ID 1",
        )
    )

    assert output is not None and captured
    html, _, base_url = captured[0]
    assert base_url == str(template_path.parent)
    for fragment in (
        'data-card-root',
        "Guizang Social",
        "网易云音乐",
        "潮汐之间",
        "林朝 / City Echo",
        "海边的房间",
        "3:37",
        "2024-04-24",
        "00:07",
        "第一句，沿着潮汐慢慢回到岸边",
        "歌词来源：网易云音乐 · 歌曲 ID 1",
        "歌词已解析",
        "lyric-line--credit",
        "lyric-line--stanza",
        "--accent: #23695b",
        'data-platform-accent="#e93345"',
    ):
        assert fragment in html
    assert cover_path.resolve().as_uri() in html
    assert "cloudmusic.png" in html


@pytest.mark.parametrize("configured", ["unknown", "../outside", "lyrics_card.html"])
def test_invalid_lyrics_template_selection_falls_back_to_builtin(
    renderer_module,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    configured: str,
):
    config = _Config(tmp_path)
    config.lyrics_card_template = configured
    renderer = renderer_module.Renderer(config)
    captured: list[str] = []

    async def screenshot(html: str, target: Path, *, base_url: str | None = None) -> bool:
        captured.append(html)
        target.write_bytes(b"png")
        return True

    monkeypatch.setattr(renderer, "_render_playwright_png", screenshot)
    output = asyncio.run(
        renderer.render_lyrics_card(
            "[00:01.00]Line",
            platform_key="netease",
            platform_display_name="Netease",
            song_title="Song",
        )
    )

    assert output is not None
    assert captured
    assert "color-mix(in srgb, var(--accent) 13%, transparent)" in captured[0]


def test_guizang_lyrics_template_hides_optional_fields_and_handles_missing_cover(
    renderer_module, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = _Config(tmp_path)
    config.lyrics_card_template = "Guizangsocial_lyrics_card"
    template_path = renderer_module.Renderer._TEMPLATES_DIR / "Guizangsocial_lyrics_card.html"
    renderer = renderer_module.Renderer(config)
    captured: list[str] = []

    async def screenshot(html: str, target: Path, *, base_url: str | None = None) -> bool:
        captured.append(html)
        target.write_bytes(b"png")
        return True

    monkeypatch.setattr(renderer, "_render_playwright_png", screenshot)
    output = asyncio.run(
        renderer.render_lyrics_card(
            "[00:01.00]Line",
            platform_key="unsupported-platform",
            platform_display_name="未知平台",
            song_title="仅有标题",
            release_text="2024-04-24",
            show_release_time=False,
            cover_path=tmp_path / "not-present.png",
        )
    )

    assert output is not None
    html = captured[0]
    assert "仅有标题" in html
    assert "未知平台" in html
    assert "2024-04-24" not in html
    assert "class=\"cover\"" not in html
    assert "song-summary--no-cover" in html
    assert '<div class="source-note">' not in html
    assert "cloudmusic.png" not in html
    assert "歌词来源：未知平台" in html
    assert "--accent: #23695b" in html


def test_guizang_lyrics_template_clamps_extreme_title_and_keeps_long_lyrics_readable(
    renderer_module, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = _Config(tmp_path)
    config.lyrics_card_template = "Guizangsocial_lyrics_card"
    template_path = renderer_module.Renderer._TEMPLATES_DIR / "Guizangsocial_lyrics_card.html"
    renderer = renderer_module.Renderer(config)
    captured: list[str] = []

    async def screenshot(html: str, target: Path, *, base_url: str | None = None) -> bool:
        captured.append(html)
        target.write_bytes(b"png")
        return True

    monkeypatch.setattr(renderer, "_render_playwright_png", screenshot)
    long_title = "这是一段非常长的歌曲标题测试字段" * 20
    long_line = "无数次经过海岸仍然记得那晚的风和灯火"
    lyric_lines = [f"[{index // 60:02d}:{index % 60:02d}.00]{long_line}，继续向前" for index in range(0, 720, 4)]
    long_lyrics = "\n".join(lyric_lines)
    output = asyncio.run(
        renderer.render_lyrics_card(
            long_lyrics,
            platform_key="netease",
            platform_display_name="网易云音乐",
            song_title=long_title,
            artists="林朝",
        )
    )

    assert output is not None and captured
    html = captured[0]
    assert long_title in html
    assert "-webkit-line-clamp: 2" in html
    assert "text-overflow: ellipsis" in html
    assert "00:04" in html
    assert "11:56" in html
    assert long_line in html


def test_lyrics_card_hides_release_time_and_status_note_when_disabled(
    renderer_module, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = _Config(tmp_path)
    renderer = renderer_module.Renderer(config)
    captured_html: list[str] = []

    async def screenshot(html: str, target: Path, *, base_url: str | None = None) -> bool:
        captured_html.append(html)
        target.write_bytes(b"\x89PNG\r\n\x1a\n")
        return True

    monkeypatch.setattr(renderer, "_render_playwright_png", screenshot)
    output = asyncio.run(
        renderer.render_lyrics_card(
            "[00:01.00]Line",
            platform_key="netease",
            platform_display_name="Netease",
            song_title="Song",
            release_text="2024-04-24",
            show_release_time=False,
        )
    )

    assert output is not None
    assert captured_html
    html = captured_html[0]
    assert "2024-04-24" not in html
    assert '<div class="source-note">' not in html


def test_lyrics_stanza_breaks_use_explicit_pauses_and_continuity(
    renderer_module,
):
    credit = f"{renderer_module._LYRIC_CREDIT_PREFIXES[0]} credit"
    lines = renderer_module.Renderer._lyrics_lines(
        "\n".join(
            [
                "[00:00.00]A,",
                "[00:07.00]continuation of the phrase",
                "[00:08.00]next line",
                "",
                "[00:09.00]new stanza",
                "[00:09.50]still close",
                "[Verse 2]",
                "[00:09.60]section marker",
                "[00:21.00]hard pause,",
                "[00:33.00]after hard pause",
                f"[00:34.00]{credit}",
                f"[00:35.00]{credit} 2",
            ]
        )
    )

    assert [line["stanza_break"] for line in lines] == [
        False,
        False,
        False,
        True,
        False,
        True,
        True,
        True,
        True,
        False,
    ]
    assert lines[-1]["is_credit"] is True


def test_lyrics_stanza_breaks_use_eight_second_pause_threshold(renderer_module):
    lines = renderer_module.Renderer._lyrics_lines(
        "[00:00.00]first\n[00:07.99]still same stanza\n[00:15.99]new stanza"
    )

    assert [line["stanza_break"] for line in lines] == [False, False, True]


def test_kugou_login_card_uses_kugou_branding(
    renderer_module, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = _Config(tmp_path)
    renderer = renderer_module.Renderer(config)
    captured_html: list[str] = []

    async def screenshot(html: str, target: Path, *, base_url: str | None = None) -> bool:
        captured_html.append(html)
        target.write_bytes(b"\x89PNG\r\n\x1a\n")
        return True

    monkeypatch.setattr(renderer, "_render_playwright_png", screenshot)

    output = asyncio.run(renderer.render_kugou_login_card(b"qr-image"))

    assert output is not None
    assert captured_html
    assert "酷狗音乐扫码登录" in captured_html[0]
    assert "使用 酷狗音乐 App 扫描二维码" in captured_html[0]
    assert "kugou.png" in captured_html[0]
    assert "QQ 音乐" not in captured_html[0]


def test_bilibili_login_card_uses_bilibili_branding_and_accent(
    renderer_module, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = _Config(tmp_path)
    renderer = renderer_module.Renderer(config)
    captured_html: list[str] = []

    async def screenshot(html: str, target: Path, *, base_url: str | None = None) -> bool:
        captured_html.append(html)
        target.write_bytes(b"\x89PNG\r\n\x1a\n")
        return True

    monkeypatch.setattr(renderer, "_render_playwright_png", screenshot)

    output = asyncio.run(renderer.render_bilibili_login_card(b"qr-image"))

    assert output is not None
    assert renderer_module.Renderer._QR_LOGIN_TEMPLATE_NAME == "qr_login_card.html"
    assert "Bilibili扫码登录" in captured_html[0]
    assert "使用 哔哩哔哩 App 扫描二维码" in captured_html[0]
    assert "bilibili.png" in captured_html[0]
    assert "--accent: #00a1d6" in captured_html[0]
    assert "color-mix(in srgb, var(--accent) 13%, transparent)" in captured_html[0]
    assert "rgba(19, 168, 102" not in captured_html[0]
    assert "酷狗音乐" not in captured_html[0]


def test_render_card_uses_parse_result_cache_directory(
    renderer_module, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = _Config(tmp_path)
    config.card_template = "apple"
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    parse_dir = tmp_path / "cache" / "parse_20261007_demo"
    parse_dir.mkdir(parents=True)

    async def screenshot(html: str, target: Path, *, base_url: str | None = None) -> bool:
        target.write_bytes(b"\x89PNG\r\n\x1a\n")
        return True

    monkeypatch.setattr(renderer, "_render_playwright_png", screenshot)
    result = ParseResult(
        platform=Platform("qishui", "汽水音乐"),
        title="单曲",
        cache_dir=parse_dir,
    )

    output = asyncio.run(renderer.render_card(result))

    assert output is not None
    assert output.parent == parse_dir
    assert output.name.startswith("card_")


def test_playwright_screenshot_uses_headless_shell_and_removes_temp_html(
    renderer_module, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = _Config(tmp_path)
    renderer = renderer_module.Renderer(config)
    fake = _FakePlaywright()
    manager = _FakePlaywrightManager(fake)
    monkeypatch.setattr(renderer_module, "_PLAYWRIGHT_AVAILABLE", True)
    monkeypatch.setattr(renderer_module, "async_playwright", manager)

    target = config.cache_dir / "card.png"
    assert asyncio.run(
        renderer._render_playwright_png(
            "<html><head></head><body>card</body></html>",
            target,
            base_url=str(config.template_dir),
        )
    )
    assert target.read_bytes() == b"png"
    assert not list(config.cache_dir.glob("*.html"))
    assert fake.chromium.launch_calls[0]["headless"] is True
    assert fake.browser.new_context_calls[0]["viewport"]["width"] == 760
    assert fake.browser.context.page.goto_calls[0][0].startswith("file:///")
    assert fake.browser.context.page.screenshot_calls[0]["full_page"] is True
    assert fake.browser.context.page.closed is True

    # The browser is retained until plugin shutdown, so subsequent cards avoid
    # another shell launch.
    assert asyncio.run(renderer.start())
    assert len(fake.chromium.launch_calls) == 1
    asyncio.run(renderer.close())
    assert fake.browser.context.closed is True
    assert fake.browser.closed is True
    assert fake.stopped is True


def test_playwright_screenshot_crops_marked_card_root(
    renderer_module, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    config = _Config(tmp_path)
    renderer = renderer_module.Renderer(config)
    fake = _FakePlaywright()
    fake.browser.context.page = _FakeCardPage()
    manager = _FakePlaywrightManager(fake)
    monkeypatch.setattr(renderer_module, "_PLAYWRIGHT_AVAILABLE", True)
    monkeypatch.setattr(renderer_module, "async_playwright", manager)
    thread_calls = []

    async def run_in_thread(func, *args, **kwargs):
        thread_calls.append(getattr(func, "__name__", ""))
        return func(*args, **kwargs)

    monkeypatch.setattr(renderer_module.asyncio, "to_thread", run_in_thread)

    target = config.cache_dir / "card-root.png"
    assert asyncio.run(
        renderer._render_playwright_png(
            '<main data-card-root>card</main>', target,
            base_url=str(config.template_dir),
        )
    )
    page = fake.browser.context.page
    assert page.locator_calls == ["[data-card-root]"]
    assert page.element_screenshot_calls[0]["type"] == "png"
    with Image.open(target) as image:
        rgba = image.convert("RGBA")
        assert rgba.getpixel((0, 0))[3] == 0
        assert rgba.getpixel((rgba.width - 1, 0))[3] == 0
        assert rgba.getpixel((0, rgba.height - 1))[3] == 0
        assert rgba.getpixel((rgba.width - 1, rgba.height - 1))[3] == 0
        assert rgba.getpixel((rgba.width // 2, rgba.height // 2))[3] == 255
    assert "full_page" not in page.element_screenshot_calls[0]
    assert "_round_png_corners" in thread_calls


def test_base_url_injection_preserves_existing_base(renderer_module, tmp_path: Path):
    base = str(tmp_path / "assets")
    injected = renderer_module.Renderer._inject_base_url(
        "<html><head><title>x</title></head><body></body></html>", base
    )
    assert "<base href=\"file:///" in injected
    assert "assets/\"" in injected

    existing = "<html><head><base href=\"https://example.test/\"></head></html>"
    assert renderer_module.Renderer._inject_base_url(existing, base) == existing


def test_apple_emoji_sequences_are_kept_together(renderer_module):
    tokens = renderer_module.Renderer._emoji_tokens(
        "\U0001f44b\U0001f3fd 1\ufe0f\u20e3 \u260e\ufe0f \U0001f1e8\U0001f1f3 \U0001f468\u200d\U0001f469\u200d\U0001f467\u200d\U0001f466"
    )
    assert {
        "\U0001f44b\U0001f3fd",
        "1\ufe0f\u20e3",
        "\u260e\ufe0f",
        "\U0001f1e8\U0001f1f3",
        "\U0001f468\u200d\U0001f469\u200d\U0001f467\u200d\U0001f466",
    } <= tokens


@pytest.mark.parametrize("template", ["apple", "Guizang_card"])
def test_apple_template_uses_first_visual_as_the_only_cover(
    renderer_module, tmp_path: Path, template: str
):
    config = _Config(tmp_path)
    config.card_template = template
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None

    first = tmp_path / "first.png"
    second = tmp_path / "second.png"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    gallery = ParseResult(
        platform=Platform("douyin", "抖音"),
        title="多图集",
        contents=[ImageContent(first), ImageContent(second)],
    )
    gallery_html = renderer.render_html(
        gallery, asyncio.run(renderer._result_context(gallery))
    )

    assert first.resolve().as_uri() in gallery_html
    assert second.resolve().as_uri() not in gallery_html
    assert 'data-cover-kind="image"' in gallery_html
    assert 'data-media-count="2"' in gallery_html

    single = ParseResult(
        platform=Platform("xhs", "小红书"),
        title="单图",
        contents=[ImageContent(first)],
    )
    single_html = renderer.render_html(single, asyncio.run(renderer._result_context(single)))

    assert first.resolve().as_uri() in single_html
    assert 'data-media-count="1"' in single_html

    video_file = tmp_path / "video.mp4"
    video_cover = tmp_path / "video-cover.jpg"
    video_file.write_bytes(b"video")
    video_cover.write_bytes(b"cover")
    video = ParseResult(
        platform=Platform("bilibili", "Bilibili"),
        title="视频",
        text="视频简介" + "甲" * 116 + "此段超出上限，不能展示",
        contents=[VideoContent(video_file, cover=video_cover, duration=80)],
    )
    video_html = renderer.render_html(video, asyncio.run(renderer._result_context(video)))

    assert video_cover.resolve().as_uri() in video_html
    assert video_file.resolve().as_uri() not in video_html
    assert 'data-cover-kind="video"' in video_html
    assert 'class="cover__play"' not in video_html
    assert 'class="cover__duration"' not in video_html
    assert 'class="video-description"' in video_html
    assert video_html.index('class="cover cover--video"') < video_html.index(
        'class="video-description"'
    )
    assert "视频简介" + "甲" * 116 in video_html
    assert "此段超出上限，不能展示" not in video_html
    assert "视频简介" not in video_html[: video_html.index('class="cover cover--video"')]
    assert "aspect-ratio: 1.72 / 1" not in video_html
    assert "height: auto;" in video_html
    if template == "Guizang_card":
        assert ".cover--video .cover__image { max-height: none; }" in video_html

    source_video = tmp_path / "motion.mp4"
    dynamic_cover = tmp_path / "motion.gif"
    second_dynamic_cover = tmp_path / "motion-second.gif"
    source_video.write_bytes(b"motion")
    dynamic_cover.write_bytes(b"gif")
    second_dynamic_cover.write_bytes(b"second gif")
    dynamic = ParseResult(
        platform=Platform("pixiv", "Pixiv"),
        title="动态图片",
        contents=[
            DynamicContent(source_video, gif_path=dynamic_cover),
            DynamicContent(source_video, gif_path=second_dynamic_cover),
        ],
    )
    dynamic_html = renderer.render_html(
        dynamic, asyncio.run(renderer._result_context(dynamic))
    )

    assert dynamic_cover.resolve().as_uri() in dynamic_html
    assert second_dynamic_cover.resolve().as_uri() not in dynamic_html
    assert 'data-cover-kind="dynamic"' in dynamic_html
    assert 'data-media-count="2"' in dynamic_html


@pytest.mark.parametrize("template", ["default", "compact", "apple", "Guizang_card"])
def test_repost_is_rendered_after_body_before_stats_and_source_link(
    renderer_module, tmp_path: Path, template: str
):
    from core.data import Author

    config = _Config(tmp_path)
    config.card_template = template
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    original_image = tmp_path / "original.png"
    Image.new("RGB", (96, 128), (88, 132, 188)).save(original_image)
    repost = ParseResult(
        platform=Platform("bilibili", "B站"),
        author=Author("原作者"),
        url="https://t.bilibili.com/1260004273493639190",
        text="原动态正文",
        contents=[ImageContent(original_image)],
    )
    result = ParseResult(
        platform=Platform("bilibili", "B站"),
        author=Author("转发作者"),
        url="https://t.bilibili.com/1262370036001013827",
        text="转发动态正文",
        repost=repost,
        like_count=1375,
    )

    context = asyncio.run(renderer._result_context(result))
    html = renderer.render_html(result, context)

    body_index = html.index("转发动态正文")
    repost_index = html.index("class=\"repost\"")
    stats_index = html.index("class=\"stat")
    source_index = html.index("1262370036001013827")
    assert body_index < repost_index < stats_index < source_index
    assert "原作者" in html
    assert "原动态正文" in html
    assert original_image.resolve().as_uri() in html
    if template in {"apple", "Guizang_card"}:
        assert "class=\"repost__media\"" in html
    else:
        assert "class=\"repost\"" in html


def test_guizang_card_retains_complete_template_context_and_conditional_branches(
    renderer_module, tmp_path: Path
):
    from core.data import Author, GraphicsContent

    config = _Config(tmp_path)
    config.card_template = "Guizang_card"
    renderer = renderer_module.Renderer(config)
    renderer._emoji_source = None
    preview = tmp_path / "graphics.png"
    Image.new("RGB", (96, 128), (190, 164, 122)).save(preview)
    repost = ParseResult(
        platform=Platform("bilibili", "Bilibili"),
        title="原始标题",
        text="原始正文",
    )
    result = ParseResult(
        platform=Platform("douyin", "抖音"),
        author=Author("视觉作者"),
        title="图文标题",
        text="图文正文",
        contents=[GraphicsContent(preview, text="图片前文字", alt="图片说明")],
        extra={"has_motion_photo": True, "is_live_stream": True},
        repost=repost,
        like_count=12_000,
    )

    context = asyncio.run(renderer._result_context(result))
    html = renderer.render_html(result, context)

    assert "虚质解离器" in html
    assert "LINK / NOTES" not in html
    for color in ("#F6F6F6", "#8785A2", "#FFE2E2", "#FFC7C7"):
        assert color in html
    for fragment in (
        'data-card-root',
        'data-cover-kind="graphics"',
        'data-media-count="1"',
        "图文标题",
        "图文正文",
        "图片前文字",
        "图片说明",
        "视觉作者",
        "抖音",
        "原始标题",
        "原始正文",
        "1.2万",
    ):
        assert fragment in html
    assert 'class="card-badge__live"' in html
    assert 'class="card-badge__stream"' in html
    assert 'class="repost"' in html
    assert 'class="visual-note"' in html
    assert renderer_module.Renderer._LIVE_PHOTO_HINT in html
    logo_uri = (renderer_module.Renderer._RESOURCES_DIR / "logos" / "douyin.png").resolve().as_uri()
    assert logo_uri in html
