import importlib
import json
import sys
import tempfile
import tomllib
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def config_module(monkeypatch: pytest.MonkeyPatch):
    """为配置迁移测试提供最小 AstrBot 运行时桩。"""
    astrbot = types.ModuleType("astrbot")
    astrbot.__path__ = []
    api = types.ModuleType("astrbot.api")
    api.logger = SimpleNamespace(
        debug=lambda *a, **k: None,
        info=lambda *a, **k: None,
        warning=lambda *a, **k: None,
        error=lambda *a, **k: None,
    )
    core = types.ModuleType("astrbot.core")
    core.__path__ = []
    config_pkg = types.ModuleType("astrbot.core.config")
    config_pkg.__path__ = []
    config_mod = types.ModuleType("astrbot.core.config.astrbot_config")

    class AstrBotConfig(dict):
        def save_config(self):
            self.save_calls = getattr(self, "save_calls", 0) + 1

    config_mod.AstrBotConfig = AstrBotConfig
    star = types.ModuleType("astrbot.core.star")
    star.__path__ = []
    context_mod = types.ModuleType("astrbot.core.star.context")
    context_mod.Context = object
    utils = types.ModuleType("astrbot.core.utils")
    utils.__path__ = []
    path_mod = types.ModuleType("astrbot.core.utils.astrbot_path")
    path_mod.get_astrbot_plugin_data_path = lambda: tempfile.gettempdir()
    path_mod.get_astrbot_plugin_path = lambda: tempfile.gettempdir()

    for name, module in {
        "astrbot": astrbot,
        "astrbot.api": api,
        "astrbot.core": core,
        "astrbot.core.config": config_pkg,
        "astrbot.core.config.astrbot_config": config_mod,
        "astrbot.core.star": star,
        "astrbot.core.star.context": context_mod,
        "astrbot.core.utils": utils,
        "astrbot.core.utils.astrbot_path": path_mod,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.delitem(sys.modules, "core.config", raising=False)
    return importlib.import_module("core.config")


def test_configuration_exposes_parse_when_at_others_disabled_by_default():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))

    field = schema["parse_when_at_others"]
    assert field["description"] == "@他人时解析"
    assert field["type"] == "bool"
    assert field["default"] is False
    assert "其他机器人" in field["hint"]
    assert "群组消息必须 @ 机器人" in field["hint"]


def test_configuration_exposes_single_card_switch_and_template_selector():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))

    assert schema["card_enabled"]["default"] is True
    assert schema["card_enabled"]["description"] == "渲染并发送信息卡片"
    assert "card_render_enabled" not in schema
    assert "card_send_enabled" not in schema
    assert schema["card_template"]["options"] == [
        "default",
        "compact",
        "apple",
        "Guizang_card",
        "custom",
    ]
    assert schema["card_template"]["labels"][3] == "Guizang Social"
    assert schema["card_template"]["default"] == "apple"
    assert schema["card_custom_template"]["default"] == ""
    assert schema["card_custom_font"]["type"] == "file"
    assert schema["card_custom_font"]["file_types"] == ["otf", "ttf", "woff2"]
    assert schema["card_custom_font"]["default"] == []
    assert schema["custom_logo"]["type"] == "file"
    assert schema["custom_logo"]["file_types"] == ["png"]
    assert schema["custom_logo"]["default"] == []
    for field in ("error_media_image", "error_preview_image"):
        assert schema[field]["type"] == "file"
        assert schema[field]["file_types"] == ["png"]
        assert schema[field]["default"] == []
    assert schema["card_dynamic_color"]["default"] is False
    assert schema["card_dynamic_color"]["type"] == "bool"
    assert schema["lyrics_show_release_time"]["default"] is True
    assert schema["lyrics_show_release_time"]["type"] == "bool"
    assert schema["lyrics_card_template"]["options"] == [
        "lyrics_card",
        "Guizangsocial_lyrics_card",
    ]
    assert schema["lyrics_card_template"]["labels"] == [
        "标准歌词卡片",
        "Guizang Social",
    ]
    assert schema["lyrics_card_template"]["default"] == "lyrics_card"
    assert schema["compact_forward_non_audio"]["default"] is False
    assert schema["compact_forward_non_audio"]["type"] == "bool"
    assert "APPLE" in schema["emoji_style"]["options"]
    assert schema["single_heavy_render_card"]["invisible"] is True


@pytest.mark.parametrize(
    ("legacy", "expected"),
    [
        ({}, True),
        (
            {
                "card_enabled": True,
                "card_render_enabled": True,
                "card_send_enabled": True,
            },
            True,
        ),
        ({"card_render_enabled": True, "card_send_enabled": True}, True),
        (
            {
                "card_enabled": True,
                "card_render_enabled": False,
                "card_send_enabled": True,
            },
            False,
        ),
        (
            {
                "card_enabled": False,
                "card_render_enabled": True,
                "card_send_enabled": True,
            },
            False,
        ),
        ({"card_render_enabled": True, "card_send_enabled": False}, False),
        ({"card_enabled": False}, False),
    ],
)
def test_card_switch_migration_preserves_effective_legacy_state(
    config_module, legacy: dict[str, bool], expected: bool
):
    raw = config_module.AstrBotConfig(legacy)

    config_module.PluginConfig._migrate_card_switches(raw)
    assert raw["card_enabled"] is expected
    assert "card_render_enabled" not in raw
    assert "card_send_enabled" not in raw


def test_plugin_config_initialization_migrates_card_switches(
    config_module, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.setattr(
        config_module,
        "get_astrbot_plugin_data_path",
        lambda: str(tmp_path / "plugin-data"),
    )
    monkeypatch.setattr(
        config_module,
        "get_astrbot_plugin_path",
        lambda: str(tmp_path / "plugins"),
    )
    raw = config_module.AstrBotConfig(
        {
            "source_max_size": 90,
            "source_max_minute": 15,
            "parsers_template": [],
            "card_enabled": True,
            "card_render_enabled": False,
            "card_send_enabled": True,
        }
    )
    context = SimpleNamespace(
        get_config=lambda: {"admins_id": [], "timezone": "Asia/Shanghai"}
    )

    config = config_module.PluginConfig(raw, context)

    assert config.card_enabled is False
    assert config.card_template == "apple"
    assert config.lyrics_card_template == "lyrics_card"
    assert config.card_custom_font == []
    assert config.custom_logo == []
    assert config.card_dynamic_color is False
    assert config.lyrics_show_release_time is True
    assert config.compact_forward_non_audio is False
    assert config.parse_when_at_others is False
    assert raw["parse_when_at_others"] is False
    installed_logo = config.plugin_dir / "logo.png"
    installed_logo.parent.mkdir(parents=True, exist_ok=True)
    installed_logo.write_bytes(b"installed logo")
    assert config.logo_path == installed_logo
    custom_logo = config.data_dir / "files" / "custom_logo" / "uploaded.png"
    custom_logo.parent.mkdir(parents=True, exist_ok=True)
    custom_logo.write_bytes(b"uploaded logo")
    config.custom_logo = ["files/custom_logo/uploaded.png"]
    data_logo = config.data_dir / "logo.png"
    assert config.logo_path == data_logo
    assert data_logo.read_bytes() == b"uploaded logo"
    config.custom_logo = []
    assert config.logo_path == installed_logo
    assert raw["compact_forward_non_audio"] is False
    assert "card_render_enabled" not in raw
    assert "card_send_enabled" not in raw
    assert raw.save_calls >= 1


def test_lyrics_card_template_is_migrated_and_selectable_from_bundled_templates(
    config_module, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.setattr(
        config_module,
        "get_astrbot_plugin_data_path",
        lambda: str(tmp_path / "plugin-data"),
    )
    monkeypatch.setattr(
        config_module,
        "get_astrbot_plugin_path",
        lambda: str(tmp_path / "plugins"),
    )
    bundled_template = (
        Path(__file__).resolve().parents[1]
        / "core"
        / "templates"
        / "Guizangsocial_lyrics_card.html"
    )
    assert bundled_template.is_file()
    context = SimpleNamespace(
        get_config=lambda: {"admins_id": [], "timezone": "Asia/Shanghai"}
    )

    default_raw = config_module.AstrBotConfig(
        {"source_max_size": 90, "source_max_minute": 15, "parsers_template": []}
    )
    default_config = config_module.PluginConfig(default_raw, context)
    assert default_config.lyrics_card_template == "lyrics_card"

    selected_raw = config_module.AstrBotConfig(
        {
            "source_max_size": 90,
            "source_max_minute": 15,
            "parsers_template": [],
            "lyrics_card_template": "Guizangsocial_lyrics_card",
        }
    )
    selected_config = config_module.PluginConfig(selected_raw, context)
    assert selected_config.lyrics_card_template == "Guizangsocial_lyrics_card"
    assert "Guizangsocial_lyrics_card" in selected_config.available_lyrics_card_templates()


def test_test_plugin_identity_is_isolated_from_original_plugin(config_module):
    metadata = (ROOT / "metadata.yaml").read_text(encoding="utf-8")
    metadata_name = next(
        line.split(":", 1)[1].strip()
        for line in metadata.splitlines()
        if line.startswith("name:")
    )
    display_name = next(
        line.split(":", 1)[1].strip()
        for line in metadata.splitlines()
        if line.startswith("display_name:")
    )
    plugin_version = next(
        line.split(":", 1)[1].strip()
        for line in metadata.splitlines()
        if line.startswith("version:")
    )
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    assert metadata_name == "astrbot_plugin_parser_test"
    assert project["project"]["name"] == "astrbot_plugin_parser_test"
    assert display_name == "虚质解离器"
    assert plugin_version == "1.5.12"
    assert project["project"]["version"] == "1.5.12"
    assert config_module.PluginConfig._plugin_name == "astrbot_plugin_parser_test"


def test_supported_parser_templates_are_exposed():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    defaults = json.loads((ROOT / "default_template.json").read_text(encoding="utf-8"))
    supported = {
        "bilibili",
        "douyin",
        "xhs",
        "pixiv",
        "qqmusic",
        "netease",
        "kugou",
        "qishui",
        "kuwo",
        "applemusic",
    }

    assert set(schema["parsers_template"]["templates"]) == supported
    assert {item["__template_key"] for item in defaults} == supported


def test_group_parser_settings_have_a_persistent_hidden_list_schema():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    setting = schema["group_parser_settings"]

    assert setting["type"] == "list"
    assert setting["default"] == []
    assert setting["invisible"] is True


def test_group_blacklist_cleanup_setting_is_independent_and_enabled_by_default():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    setting = schema["cleanup_blacklist_on_group_leave"]

    assert setting["type"] == "bool"
    assert setting["default"] is True
    assert "黑名单" in setting["description"]
    assert "确认并保存" in setting["hint"]


@pytest.mark.parametrize("remark", [None, "本地备注"])
def test_legacy_group_parser_map_migrates_to_schema_stable_list(config_module, remark):
    saves = []
    config_module.PluginConfig.save_config = lambda self: saves.append(True)
    raw = {
        "whitelist": [],
        "blacklist": [],
        "arbiter": True,
        "require_at_in_group": True,
        "debounce_interval": 300,
        "source_max_size": 90,
        "source_max_minute": 15,
        "audio_to_file": True,
        "single_heavy_render_card": False,
        "forward_threshold": 2,
        "compact_forward_non_audio": False,
        "card_enabled": True,
        "card_template": "apple",
        "card_custom_template": "",
        "lyrics_card_template": "lyrics_card",
        "card_custom_font": [],
        "custom_logo": [],
        "card_dynamic_color": False,
        "lyrics_show_release_time": True,
        "emoji_style": "APPLE",
        "show_download_fail_tip": True,
        "download_timeout": 280,
        "download_retry_times": 2,
        "common_timeout": 15,
        "proxy": "",
        "clean_cron": "30 2 * * *",
        "parsers_template": [
            {"__template_key": "bilibili", "enable": True},
        ],
        "group_parser_settings": {
            "v1:Napcat_V5:90001": {"disabled_parsers": ["bilibili"]},
        },
    }
    context = SimpleNamespace(
        get_config=lambda: {"timezone": "Asia/Shanghai", "admins_id": []}
    )
    if remark is not None:
        raw["group_parser_settings"]["v1:Napcat_V5:90001"]["remark"] = remark
    config = config_module.PluginConfig(raw, context)

    assert config.group_parser_settings == [
        {
            "platform_id": "Napcat_V5",
            "group_id": "90001",
            "disabled_parsers": ["bilibili"],
            **({"remark": remark} if remark is not None else {}),
        }
    ]
    assert config.cleanup_blacklist_on_group_leave is True
    assert saves


def test_music_parser_titles_and_lyrics_switches_are_clear():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    templates = schema["parsers_template"]["templates"]

    for name in ("qqmusic", "netease"):
        parser = templates[name]
        assert "歌单" not in parser["name"]
        assert parser["items"]["parse_lyrics"]["description"] == "返回歌词解析"
        assert parser["items"]["parse_lyrics"]["type"] == "bool"
        assert parser["items"]["parse_lyrics"]["default"] is False

    for name in ("kugou", "qishui", "kuwo", "applemusic"):
        assert "歌单" not in templates[name]["name"]


def test_apple_music_backend_is_optional_and_not_a_core_dependency():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    defaults = json.loads((ROOT / "default_template.json").read_text(encoding="utf-8"))
    apple = schema["parsers_template"]["templates"]["applemusic"]["items"]
    template = next(item for item in defaults if item["__template_key"] == "applemusic")
    for key in ("backend_enabled", "return_audio"):
        assert apple[key]["default"] is False
        assert template[key] is False
    assert apple["audio_send_format"]["options"] == ["file", "voice"]
    assert apple["audio_send_format"]["default"] == "file"
    assert template["audio_send_format"] == "file"
    assert apple["force_chinese_language"]["type"] == "bool"
    assert apple["force_chinese_language"]["default"] is False
    assert template["force_chinese_language"] is False
    assert apple["file_codec_priority"]["default"] == ["alac", "aac-web"]
    assert template["file_codec_priority"] == ["alac", "aac-web"]
    assert apple["gamdl_python"]["default"] == ""
    assert "password" not in apple
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert not any("gamdl" in dependency.lower() for dependency in project["project"]["dependencies"])
    assert (ROOT / "pages" / "parser_management" / "index.html").is_file()


def test_management_page_is_the_plugin_home_and_keeps_music_and_group_views_separate():
    page = (ROOT / "pages" / "parser_management" / "index.html").read_text(encoding="utf-8")
    translations = json.loads((ROOT / ".astrbot-plugin" / "i18n" / "zh-CN.json").read_text(encoding="utf-8"))
    assert translations["pages"]["parser_management"]["title"] == "虚质解离器"
    assert 'data-view-link="overview"' in page
    assert 'data-view="music"' in page
    assert 'data-view="groups"' in page
    assert "解析器管理" in page and "群聊配置" in page
    assert page.index('id="plugin-configuration"') < page.index('id="wrapper-configuration"') < page.index('id="verify"') < page.index('id="parser-configuration"')
    assert page.index('id="overview"') < page.index('id="cache"') < page.index('id="music"')
    assert 'id="save-group-settings"' in page


def test_qq_music_exposes_file_quality_priority_with_verified_tiers():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    defaults = json.loads((ROOT / "default_template.json").read_text(encoding="utf-8"))
    qq = schema["parsers_template"]["templates"]["qqmusic"]["items"]
    template = next(item for item in defaults if item["__template_key"] == "qqmusic")

    assert qq["file_quality_priority"]["type"] == "list"
    assert qq["file_quality_priority"]["options"] == [
        "lossless", "high", "standard",
    ]
    assert qq["file_quality_priority"]["default"] == [
        "lossless", "high", "standard",
    ]
    assert template["file_quality_priority"] == [
        "lossless", "high", "standard",
    ]
    assert "Hi-Res 暂无独立" in qq["file_quality_priority"]["hint"]


def test_douyin_exposes_dedicated_worker_proxy_settings():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    defaults = json.loads((ROOT / "default_template.json").read_text(encoding="utf-8"))

    templates = schema["parsers_template"]["templates"]
    douyin_items = templates["douyin"]["items"]
    assert douyin_items["worker_proxy_enabled"]["default"] is False
    assert douyin_items["worker_proxy_url"]["default"] == ""
    assert all(
        "worker_proxy_enabled" not in template["items"]
        and "worker_proxy_url" not in template["items"]
        for name, template in templates.items()
        if name != "douyin"
    )

    douyin_defaults = next(
        item for item in defaults if item["__template_key"] == "douyin"
    )
    assert douyin_defaults["worker_proxy_enabled"] is False
    assert douyin_defaults["worker_proxy_url"] == ""


def test_pixiv_exposes_multi_image_forward_setting():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    defaults = json.loads((ROOT / "default_template.json").read_text(encoding="utf-8"))

    templates = schema["parsers_template"]["templates"]
    pixiv_items = templates["pixiv"]["items"]
    assert pixiv_items["multi_image_forward"] == {
        "description": "多图使用合并转发",
        "hint": "仅对普通插画多图作品生效；关闭时在单条消息中发送多张图片",
        "type": "bool",
        "default": False,
    }
    assert all(
        "multi_image_forward" not in template["items"]
        for name, template in templates.items()
        if name != "pixiv"
    )

    pixiv_defaults = next(
        item for item in defaults if item["__template_key"] == "pixiv"
    )
    assert pixiv_defaults["multi_image_forward"] is False


def test_pixiv_exposes_single_image_file_threshold():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    defaults = json.loads((ROOT / "default_template.json").read_text(encoding="utf-8"))

    pixiv_items = schema["parsers_template"]["templates"]["pixiv"]["items"]
    assert pixiv_items["image_file_threshold_mb"] == {
        "description": "单张图片转文件阈值（MB）",
        "hint": "解析 Pixiv 插画时，单张图片文件大于此值将按当前适配器发送为文件；OneBot 使用文件 action，QQ 官方机器人使用富媒体上传；图片消息累计大小仍限制为 20 MiB",
        "type": "int",
        "slider": {"min": 1, "max": 10, "step": 1},
        "default": 10,
    }
    assert all(
        "image_file_threshold_mb" not in template["items"]
        for name, template in schema["parsers_template"]["templates"].items()
        if name != "pixiv"
    )

    pixiv_defaults = next(
        item for item in defaults if item["__template_key"] == "pixiv"
    )
    assert pixiv_defaults["image_file_threshold_mb"] == 10


def test_music_parsers_expose_playlist_cover_setting():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    defaults = json.loads((ROOT / "default_template.json").read_text(encoding="utf-8"))

    expected = {
        "description": "显示歌单封面",
        "hint": "关闭后歌单信息卡片不再显示歌单封面，但仍保留歌曲专辑缩略图",
        "type": "bool",
        "default": True,
    }
    templates = schema["parsers_template"]["templates"]
    music_names = {"qqmusic", "netease", "kugou", "qishui", "kuwo", "applemusic"}
    for name in music_names:
        assert templates[name]["items"]["show_playlist_cover"] == expected
        item = next(item for item in defaults if item["__template_key"] == name)
        assert item["show_playlist_cover"] is True

    for name, template in templates.items():
        if name not in music_names:
            assert "show_playlist_cover" not in template["items"]


def test_music_parsers_expose_playlist_url_setting():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    defaults = json.loads((ROOT / "default_template.json").read_text(encoding="utf-8"))

    templates = schema["parsers_template"]["templates"]
    expected = {
        "description": "显示歌单原始链接",
        "hint": "关闭后信息卡片底部不显示歌单原始链接",
        "type": "bool",
        "default": True,
    }
    apple_expected = {
        **expected,
        "description": "显示歌曲/歌单原始链接",
        "hint": "关闭后信息卡片底部不显示歌曲或歌单原始链接",
    }
    music_names = {"qqmusic", "netease", "kugou", "qishui", "kuwo", "applemusic"}
    for name in music_names:
        assert templates[name]["items"]["show_playlist_url"] == (
            apple_expected if name == "applemusic" else expected
        )
        item = next(item for item in defaults if item["__template_key"] == name)
        assert item["show_playlist_url"] is True

    for name, template in templates.items():
        if name not in music_names:
            assert "show_playlist_url" not in template["items"]


def test_netease_exposes_audio_api_and_optional_cookie_settings():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    defaults = json.loads((ROOT / "default_template.json").read_text(encoding="utf-8"))

    items = schema["parsers_template"]["templates"]["netease"]["items"]
    assert items["audio_api_base"]["default"] == "https://api.qijieya.cn/meting/"
    assert "https://api.ames.cc.cd" in items["audio_api_base"]["options"]
    assert items["cookies"]["default"] == ""
    assert items["cookies"]["secret"] is True
    assert items["parse_lyrics"]["type"] == "bool"
    assert items["parse_lyrics"]["default"] is False

    netease_defaults = next(
        item for item in defaults if item["__template_key"] == "netease"
    )
    assert netease_defaults["audio_api_base"] == "https://api.qijieya.cn/meting/"
    assert netease_defaults["cookies"] == ""
    assert netease_defaults["parse_lyrics"] is False


def test_qqmusic_exposes_single_track_audio_and_cookie_settings():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    defaults = json.loads((ROOT / "default_template.json").read_text(encoding="utf-8"))

    items = schema["parsers_template"]["templates"]["qqmusic"]["items"]
    assert items["return_audio"]["type"] == "bool"
    assert items["return_audio"]["default"] is True
    assert items["return_audio"]["description"]
    assert items["return_audio"]["hint"]
    assert items["cookies"]["default"] == ""
    assert items["cookies"]["secret"] is True
    assert items["parse_lyrics"]["type"] == "bool"
    assert items["parse_lyrics"]["default"] is False

    qq_defaults = next(
        item for item in defaults if item["__template_key"] == "qqmusic"
    )
    assert qq_defaults["return_audio"] is True
    assert qq_defaults["cookies"] == ""
    assert qq_defaults["parse_lyrics"] is False


def test_kugou_exposes_optional_cookie_setting():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    defaults = json.loads((ROOT / "default_template.json").read_text(encoding="utf-8"))

    items = schema["parsers_template"]["templates"]["kugou"]["items"]
    assert items["cookies"]["default"] == ""
    assert items["cookies"]["secret"] is True

    kugou_defaults = next(
        item for item in defaults if item["__template_key"] == "kugou"
    )
    assert kugou_defaults["cookies"] == ""


def test_qishui_ugc_videos_are_always_returned_as_video():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    defaults = json.loads((ROOT / "default_template.json").read_text(encoding="utf-8"))

    items = schema["parsers_template"]["templates"]["qishui"]["items"]
    assert "video_send_mode" not in items
    assert "完整视频" in items["return_audio"]["hint"]

    qishui_defaults = next(
        item for item in defaults if item["__template_key"] == "qishui"
    )
    assert "video_send_mode" not in qishui_defaults


def test_bilibili_exposes_ai_summary_switch():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    defaults = json.loads((ROOT / "default_template.json").read_text(encoding="utf-8"))

    bilibili_items = schema["parsers_template"]["templates"]["bilibili"]["items"]
    assert bilibili_items["show_ai_summary"] == {
        "description": "显示 AI 总结",
        "hint": "关闭后解析 Bilibili 视频时不请求或展示 AI 总结",
        "type": "bool",
        "default": True,
    }
    bilibili_defaults = next(
        item for item in defaults if item["__template_key"] == "bilibili"
    )
    assert bilibili_defaults["show_ai_summary"] is True
    assert all(
        "show_ai_summary" not in template["items"]
        for name, template in schema["parsers_template"]["templates"].items()
        if name != "bilibili"
    )


def test_parser_config_migration_keeps_legacy_bilibili_preference(config_module):
    raw = config_module.AstrBotConfig(
        {
            "parsers_template": [
                {
                    "__template_key": "bilibili",
                    "enable": False,
                    "cookies": "kept-cookie",
                    "video_codecs": "HEV",
                },
                {
                    "__template_key": "netease",
                    "cookies": "netease-vip-cookie",
                },
                {
                    "__template_key": "qqmusic",
                    "cookies": "qq-music-cookie",
                    "return_audio": False,
                },
                {
                    "__template_key": "qishui",
                    "video_send_mode": "audio",
                },
                {"__template_key": "qzone", "enable": True},
            ]
        }
    )
    config = config_module.PluginConfig.__new__(config_module.PluginConfig)
    object.__setattr__(config, "_data", raw)
    object.__setattr__(config, "_children", {})
    object.__setattr__(config, "default_template_file", ROOT / "default_template.json")

    config._migrate_parser_template()

    assert [item["__template_key"] for item in raw["parsers_template"]] == [
        "bilibili",
        "douyin",
        "xhs",
        "pixiv",
        "qqmusic",
        "netease",
        "kugou",
        "qishui",
        "kuwo",
        "applemusic",
    ]
    bilibili = raw["parsers_template"][0]
    assert bilibili["enable"] is False
    assert bilibili["cookies"] == "kept-cookie"
    assert bilibili["video_codec_list"] == ["HEV"]
    assert "video_codecs" not in bilibili
    douyin = raw["parsers_template"][1]
    assert douyin["worker_proxy_enabled"] is False
    assert douyin["worker_proxy_url"] == ""
    pixiv = raw["parsers_template"][3]
    assert pixiv["multi_image_forward"] is False
    assert pixiv["image_file_threshold_mb"] == 10
    assert all(
        raw["parsers_template"][index]["enable"] is True
        for index in range(4, 10)
    )
    assert all(
        raw["parsers_template"][index]["show_playlist_cover"] is True
        for index in range(4, 10)
    )
    assert all(
        raw["parsers_template"][index]["show_playlist_url"] is True
        for index in range(4, 10)
    )
    assert raw["parsers_template"][9]["force_chinese_language"] is False
    netease = raw["parsers_template"][5]
    assert netease["cookies"] == "netease-vip-cookie"
    assert netease["audio_api_base"] == "https://api.qijieya.cn/meting/"
    assert netease["parse_lyrics"] is False
    assert raw["parsers_template"][6]["cookies"] == ""
    qqmusic = raw["parsers_template"][4]
    assert qqmusic["cookies"] == "qq-music-cookie"
    assert qqmusic["return_audio"] is False
    assert qqmusic["parse_lyrics"] is False
    assert qqmusic["file_quality_priority"] == [
        "lossless", "high", "standard",
    ]
    qishui = raw["parsers_template"][7]
    assert "video_send_mode" not in qishui
    assert raw.save_calls == 1
