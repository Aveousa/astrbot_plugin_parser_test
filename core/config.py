from __future__ import annotations

import asyncio
import json
import shutil
import uuid
import zoneinfo
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass
from datetime import timezone
from pathlib import Path
from types import MappingProxyType, UnionType
from typing import Any, Union, get_args, get_origin, get_type_hints

from astrbot.api import logger
from astrbot.core.config.astrbot_config import AstrBotConfig
from astrbot.core.star.context import Context
from astrbot.core.utils.astrbot_path import (
    get_astrbot_plugin_data_path,
    get_astrbot_plugin_path,
)

from .session_scope import normalize_session_scope


@dataclass(frozen=True, slots=True)
class ConfigSaveOutcome:
    """Result of a synchronous config save that was allowed to finish."""

    cancellation: asyncio.CancelledError | None = None
    error: Exception | None = None


async def save_config_to_completion(config) -> ConfigSaveOutcome:
    """Run ``save_config`` in a worker and never abandon it mid-write.

    Releasing a configuration lock while the executor thread is still reading
    the shared mapping would allow a later transaction to overlap the first
    save. Cancellation is therefore remembered and reported to the caller only
    after the worker has finished; the caller can then commit its memory index
    or roll back fields before re-raising the cancellation.
    """

    save = getattr(config, "save_config", None)
    if not callable(save):
        return ConfigSaveOutcome(error=RuntimeError("configuration is not persistent"))

    task = asyncio.create_task(asyncio.to_thread(save), name="plugin-config-save")
    cancellation: asyncio.CancelledError | None = None
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError as exc:
            cancellation = cancellation or exc
        except Exception:
            # Read and return the worker exception below after it is done.
            break
    try:
        task.result()
    except Exception as exc:
        return ConfigSaveOutcome(cancellation=cancellation, error=exc)
    return ConfigSaveOutcome(cancellation=cancellation)


class ConfigNode:
    """
    配置节点, 把 dict 变成强类型对象。

    规则：
    - schema 来自子类类型注解
    - 声明字段：读写，写回底层 dict
    - 未声明字段和下划线字段：仅挂载属性，不写回
    - 支持 ConfigNode 多层嵌套（lazy + cache）
    """

    _SCHEMA_CACHE: dict[type, dict[str, type]] = {}
    _FIELDS_CACHE: dict[type, set[str]] = {}

    @classmethod
    def _schema(cls) -> dict[str, type]:
        return cls._SCHEMA_CACHE.setdefault(cls, get_type_hints(cls))

    @classmethod
    def _fields(cls) -> set[str]:
        return cls._FIELDS_CACHE.setdefault(
            cls,
            {k for k in cls._schema() if not k.startswith("_")},
        )

    @staticmethod
    def _is_optional(tp: type) -> bool:
        if get_origin(tp) in (Union, UnionType):
            return type(None) in get_args(tp)
        return False

    def __init__(self, data: MutableMapping[str, Any]):
        object.__setattr__(self, "_data", data)
        object.__setattr__(self, "_children", {})
        for key, tp in self._schema().items():
            if key.startswith("_"):
                continue
            if key in data:
                continue
            if hasattr(self.__class__, key):
                continue
            if self._is_optional(tp):
                continue
            logger.warning(f"[config:{self.__class__.__name__}] 缺少字段: {key}")

    def __getattr__(self, key: str) -> Any:
        if key in self._fields():
            value = self._data.get(key)
            tp = self._schema().get(key)

            if isinstance(tp, type) and issubclass(tp, ConfigNode):
                children: dict[str, ConfigNode] = self.__dict__["_children"]
                if key not in children:
                    if not isinstance(value, MutableMapping):
                        raise TypeError(
                            f"[config:{self.__class__.__name__}] "
                            f"字段 {key} 期望 dict，实际是 {type(value).__name__}"
                        )
                    children[key] = tp(value)
                return children[key]

            return value

        if key in self.__dict__:
            return self.__dict__[key]

        raise AttributeError(key)

    def __setattr__(self, key: str, value: Any) -> None:
        if key in self._fields():
            self._data[key] = value
            return
        object.__setattr__(self, key, value)

    def raw_data(self) -> Mapping[str, Any]:
        """
        底层配置 dict 的只读视图
        """
        return MappingProxyType(self._data)

    def save_config(self) -> None:
        """
        保存配置到磁盘（仅允许在根节点调用）
        """
        if not isinstance(self._data, AstrBotConfig):
            raise RuntimeError(
                f"{self.__class__.__name__}.save_config() 只能在根配置节点上调用"
            )
        self._data.save_config()


class ConfigNodeContainer:
    """
    配置节点容器, 把 list 的 dict 变成 dict 的对象集合。

    - nodes: list[dict[str, Any]]
    - item_cls 用于包装 dict 成强类型节点
    - key_name 作为属性名访问, 默认为 "__template_key"
    """

    def __init__(
        self,
        nodes: list[dict[str, Any]],
        item_cls: type[ConfigNode],
        key_name="__template_key",
    ):
        self._nodes: dict[str, ConfigNode] = {}
        for node in nodes:
            key = node.get(key_name)
            if not key:
                logger.warning(f"[node] 缺少 {key_name}，已跳过")
                continue
            if key in self._nodes:
                logger.warning(f"[node] {key} 重复配置，已覆盖")
            self._nodes[key] = item_cls(node)

    def __getattr__(self, name: str) -> ConfigNode:
        if name in self._nodes:
            return self._nodes[name]
        raise AttributeError(name)

    def __iter__(self):
        return iter(self._nodes.values())

    def keys(self):
        return self._nodes.keys()

    def items(self):
        return self._nodes.items()


# ================ 插件自定义配置 ==================


class ParserItem(ConfigNode):
    __template_key: str
    enable: bool
    use_proxy: bool
    worker_proxy_enabled: bool | None
    worker_proxy_url: str | None
    cookies: str | None
    video_codec_list: list | None
    video_quality: str | None
    show_ai_summary: bool | None
    nsfw: str | None
    multi_image_forward: bool | None
    image_file_threshold_mb: int | None
    prefer_hdr: bool | None
    motion_photo_send_mode: str | None
    show_playlist_cover: bool | None
    show_playlist_url: bool | None
    return_audio: bool | None
    parse_lyrics: bool | None
    audio_api_base: str | None
    backend_enabled: bool | None
    audio_send_format: str | None
    file_codec_priority: list | None
    force_chinese_language: bool | None
    file_quality_priority: list | None
    wrapper_url: str | None
    wrapper_decrypt_host: str | None
    wrapper_decrypt_port: int | None
    gamdl_python: str | None
    max_page: int | None

    @property
    def name(self) -> str:
        return self._data.get("__template_key")


class ParserConfig(ConfigNodeContainer):
    SUPPORTED = frozenset(
        {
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
    )
    bilibili: ParserItem
    douyin: ParserItem
    xhs: ParserItem
    pixiv: ParserItem
    qqmusic: ParserItem
    netease: ParserItem
    kugou: ParserItem
    qishui: ParserItem
    kuwo: ParserItem
    applemusic: ParserItem

    def __init__(self, nodes: list[dict[str, Any]]):
        super().__init__(nodes, item_cls=ParserItem)

    def platforms(self) -> list[str]:
        return [key for key in self._nodes if key in self.SUPPORTED]

    def get(self, key: str, default=None) -> ParserItem | Any:
        """Return a parser setting only when its node exists.

        Unlike attribute access, this is safe for optional management surfaces
        that must describe a parser removed from ``parsers_template`` without
        recreating its configuration node.
        """

        return self._nodes.get(key, default)

    def has_configuration(self, key: str) -> bool:
        return key in self._nodes

    def enabled_platforms(self) -> list[str]:
        return [
            k
            for k, v in self._nodes.items()
            if k in self.SUPPORTED and getattr(v, "enable", True)
        ]


class PluginConfig(ConfigNode):
    whitelist: list[str]
    blacklist: list[str]

    arbiter: bool
    require_at_in_group: bool
    parse_when_at_others: bool
    debounce_interval: int

    source_max_size: int
    source_max_minute: int

    audio_to_file: bool
    single_heavy_render_card: bool
    forward_threshold: int
    compact_forward_non_audio: bool

    # 信息卡片只有一个开关：开启即渲染并发送，关闭即完全跳过卡片链路。
    card_enabled: bool
    card_template: str
    card_custom_template: str | None
    lyrics_card_template: str
    card_custom_font: list[str]
    custom_logo: list[str]
    error_media_image: list[str]
    error_preview_image: list[str]
    card_dynamic_color: bool
    lyrics_show_release_time: bool
    emoji_style: str

    show_download_fail_tip: bool
    download_timeout: int
    download_retry_times: int
    common_timeout: int

    proxy: str | None

    clean_cron: str

    parsers_template: list[dict[str, Any]]

    # Group parser policy is stored in the plugin-global config. Keys are the
    # stable adapter instance id + group id, never the per-member UMO. Entries
    # may also hold a local group remark independent of the platform group name.
    group_parser_settings: list[dict[str, Any]]
    # QQ Official cannot enumerate a bot's groups; remember groups observed in
    # incoming WebSocket events so the management page can expose them.
    qq_official_known_groups: list[dict[str, Any]]
    cleanup_blacklist_on_group_leave: bool

    # 必须与 metadata.yaml 中的 name 保持一致。这样测试版会使用独立的
    # 安装目录、配置、Cookie 和卡片模板目录，可与原版同时运行。
    _plugin_name = "astrbot_plugin_parser_test"
    _supported_parser_names = (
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
    )

    def __init__(self, config: AstrBotConfig, context: Context):
        defaults_changed = self._migrate_card_switches(config)
        # 旧版本配置安全补默认值，避免 ConfigNode 对缺失字段返回 None。
        defaults = {
            "parse_when_at_others": False,
            "card_enabled": True,
            "card_template": "apple",
            "card_custom_template": "",
            "lyrics_card_template": "lyrics_card",
            "card_custom_font": [],
            "custom_logo": [],
            "error_media_image": [],
            "error_preview_image": [],
            "card_dynamic_color": False,
            "lyrics_show_release_time": True,
            "emoji_style": "APPLE",
            "compact_forward_non_audio": False,
            "group_parser_settings": [],
            "qq_official_known_groups": [],
            "cleanup_blacklist_on_group_leave": True,
        }
        for key, value in defaults.items():
            if config.get(key) is None:
                config[key] = value
                defaults_changed = True
        stored_group_settings = config.get("group_parser_settings")
        if not isinstance(stored_group_settings, list):
            # A previous development build stored a dynamic map here. Convert
            # it to a schema-stable list because AstrBot's config integrity
            # check recursively prunes keys from dict fields with empty schemas.
            migrated_group_settings = []
            if isinstance(stored_group_settings, dict):
                for group_key, entry in stored_group_settings.items():
                    if not isinstance(entry, dict):
                        continue
                    platform_id = entry.get("platform_id")
                    group_id = entry.get("group_id")
                    if not (isinstance(platform_id, str) and isinstance(group_id, str)):
                        parts = str(group_key).split(":", 2)
                        if len(parts) == 3 and parts[0] == "v1":
                            platform_id, group_id = parts[1], parts[2]
                    disabled = entry.get("disabled_parsers")
                    if (
                        isinstance(platform_id, str)
                        and isinstance(group_id, str)
                        and isinstance(disabled, list)
                    ):
                        migrated_group_settings.append(
                            {
                                "platform_id": platform_id,
                                "group_id": group_id,
                                "disabled_parsers": disabled,
                            }
                        )
                        if isinstance(entry.get("remark"), str):
                            migrated_group_settings[-1]["remark"] = entry["remark"]
            config["group_parser_settings"] = migrated_group_settings
            defaults_changed = True
        super().__init__(config)
        self.context = context
        self.admins_id = self.context.get_config().get("admins_id", [])

        # ---------- 内置配置 ----------
        self.emoji_cdn = self._data.get("emoji_cdn", "https://emojicdn.elk.sh")

        # ---------- 派生字段 ----------
        self.proxy = self.proxy or None
        self.max_duration = self.source_max_minute * 60
        self.max_size = self.source_max_size * 1024 * 1024

        tz = context.get_config().get("timezone")
        try:
            self.timezone = zoneinfo.ZoneInfo(tz or "Asia/Shanghai")
        except zoneinfo.ZoneInfoNotFoundError:
            # 精简开发环境可能没有 tzdata；不影响解析和渲染，退回 UTC。
            self.timezone = timezone.utc

        # ---------- 路径 ----------
        self.data_dir = Path(get_astrbot_plugin_data_path()) / self._plugin_name
        self.plugin_dir = Path(get_astrbot_plugin_path()) / self._plugin_name
        self.cache_dir = self.data_dir / "cache"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cookie_dir = self.data_dir / "cookies"
        self.cookie_dir.mkdir(parents=True, exist_ok=True)
        installed_template_file = self.plugin_dir / "default_template.json"
        bundled_template_file = Path(__file__).parent.parent / "default_template.json"
        self.default_template_file = (
            installed_template_file
            if installed_template_file.exists()
            else bundled_template_file
        )
        self.template_dir = self.data_dir / "templates"
        self.template_dir.mkdir(parents=True, exist_ok=True)

        if defaults_changed:
            self.save_config()

        # ---------- Parser ----------
        parser_keys_marker = config.get("__parser_template_keys_v1")
        if "parsers_template" not in config or (
            not self.parsers_template and not isinstance(parser_keys_marker, list)
        ):
            self.parsers_template[:] = self.load_parser_template(
                self.default_template_file
            )
            self.save_config()

        self._migrate_parser_template()

        self.parser = ParserConfig(self.parsers_template)

    @property
    def error_media_path(self) -> Path:
        return self._uploaded_image_path("error_media_image", "error_media.png")

    @property
    def error_preview_path(self) -> Path:
        return self._uploaded_image_path("error_preview_image", "error_preview.png")

    def _uploaded_image_path(self, field: str, fallback_name: str) -> Path:
        fallback = Path(__file__).parent / "resources" / fallback_name
        configured = getattr(self, field, [])
        candidates = [configured] if isinstance(configured, str) else configured
        if not isinstance(candidates, (list, tuple)):
            return fallback
        try:
            root = Path(self.data_dir).resolve()
        except (OSError, TypeError, ValueError):
            return fallback
        for value in reversed(candidates):
            if not isinstance(value, str):
                continue
            parts = value.strip().replace("\\", "/").split("/")
            if len(parts) != 3 or parts[:2] != ["files", field] or any(
                part in {"", ".", ".."} for part in parts
            ):
                continue
            try:
                path = (root / Path(*parts)).resolve()
                path.relative_to(root)
                if (
                    path.suffix.lower() == ".png"
                    and path.is_file()
                    and path.stat().st_size
                ):
                    return path
            except (OSError, RuntimeError, ValueError):
                continue
        return fallback

    @property
    def logo_path(self) -> Path:
        """Return the uploaded plugin logo, falling back to the bundled image."""
        fallback = self.plugin_dir / "logo.png"
        configured = self.custom_logo
        candidates = [configured] if isinstance(configured, str) else configured
        if not isinstance(candidates, (list, tuple)):
            candidates = []

        try:
            data_root = Path(self.data_dir).resolve()
        except (OSError, TypeError, ValueError):
            return fallback

        selected: Path | None = None
        for value in reversed(candidates):
            if not isinstance(value, str):
                continue
            normalized = value.strip().replace("\\", "/")
            if not normalized or normalized.startswith("/"):
                continue
            parts = normalized.split("/")
            if (
                len(parts) != 3
                or parts[:2] != ["files", "custom_logo"]
                or any(part in {"", ".", ".."} for part in parts[1:])
            ):
                continue
            try:
                path = (data_root / Path(*parts)).resolve()
                path.relative_to(data_root)
            except (OSError, RuntimeError, ValueError):
                continue
            if path.suffix.lower() != ".png":
                continue
            try:
                if path.is_file() and path.stat().st_size > 0:
                    selected = path
                    break
            except OSError:
                continue

        if selected is not None:
            # AstrBot preserves the uploaded basename. Keep a stable data-dir
            # logo.png target so every plugin surface shares the same path.
            target = Path(self.data_dir) / "logo.png"
            temporary = target.with_name(f".logo-{uuid.uuid4().hex}.tmp")
            try:
                source_stat = selected.stat()
                source_signature = (
                    str(selected),
                    source_stat.st_size,
                    source_stat.st_mtime_ns,
                    getattr(source_stat, "st_ino", None),
                )
                target_stat = target.stat() if target.is_file() else None
                target_signature = (
                    (
                        target_stat.st_size,
                        target_stat.st_mtime_ns,
                        getattr(target_stat, "st_ino", None),
                    )
                    if target_stat is not None
                    else None
                )
                if self.__dict__.get("_logo_sync_signature") == (
                    source_signature,
                    target_signature,
                ):
                    return target
                if selected.resolve() != target.resolve():
                    shutil.copy2(selected, temporary)
                    temporary.replace(target)
                target_stat = target.stat()
                object.__setattr__(
                    self,
                    "_logo_sync_signature",
                    (
                        source_signature,
                        (
                            target_stat.st_size,
                            target_stat.st_mtime_ns,
                            getattr(target_stat, "st_ino", None),
                        ),
                    ),
                )
                return target
            except (OSError, RuntimeError, ValueError):
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
                return selected

        return fallback

    @staticmethod
    def _migrate_card_switches(config: MutableMapping[str, Any]) -> bool:
        """将旧三开关压缩为一个，并保留其历史上的实际生效结果。"""
        legacy_keys = ("card_render_enabled", "card_send_enabled")
        legacy_values = [
            bool(config[key]) for key in legacy_keys if config.get(key) is not None
        ]
        configured_value = config.get("card_enabled")
        effective_value = (
            bool(configured_value)
            if configured_value is not None
            else all(legacy_values)
            if legacy_values
            else True
        )
        if legacy_values:
            effective_value = effective_value and all(legacy_values)

        changed = configured_value is None or bool(configured_value) != effective_value
        if changed:
            config["card_enabled"] = effective_value

        for key in legacy_keys:
            if key in config:
                config.pop(key)
                changed = True
        return changed

    def available_card_templates(self) -> list[str]:
        """返回内置与用户模板名称，供配置页和运行时校验使用。"""
        names = {"default", "compact", "apple", "Guizang_card"}
        for directory in (self.template_dir, self.plugin_dir / "templates"):
            if directory.is_dir():
                names.update(path.stem for path in directory.glob("*.html"))
        return sorted(names)

    def available_lyrics_card_templates(self) -> list[str]:
        """返回可供歌词卡片选择的插件模板名（不含扩展名）。"""
        # Lyrics renderer intentionally accepts only these two templates; do
        # not advertise information cards or arbitrary files it cannot render.
        return ["lyrics_card", "Guizangsocial_lyrics_card"]

    def _migrate_parser_template(self) -> None:
        """移除旧平台配置，并仅迁移仍保留平台节点的最新默认字段。"""
        defaults = self.load_parser_template(self.default_template_file)
        # The installed template can lag behind the bundled one after a
        # plugin upgrade.  Keep its existing values, but append newly shipped
        # parser entries so they become available without resetting user data.
        bundled = Path(__file__).parent.parent / "default_template.json"
        if bundled != self.default_template_file and bundled.exists():
            bundled_defaults = self.load_parser_template(bundled)
            default_keys = {
                str(item.get("__template_key"))
                for item in defaults
                if isinstance(item, dict)
            }
            defaults.extend(
                item
                for item in bundled_defaults
                if isinstance(item, dict)
                and str(item.get("__template_key")) not in default_keys
            )
        if not any(
            isinstance(item, dict)
            and item.get("__template_key") in self._supported_parser_names
            for item in defaults
        ):
            # 安装目录若仍是旧版本模板，使用随当前代码发布的模板作为迁移基准。
            if bundled != self.default_template_file:
                defaults = self.load_parser_template(bundled)
        if not defaults:
            return
        existing = {
            str(item.get("__template_key")): item
            for item in self.parsers_template
            if isinstance(item, dict)
            and item.get("__template_key") in self._supported_parser_names
        }
        saved_template_keys = self._data.get("__parser_template_keys_v1")
        known_keys = (
            {str(key) for key in saved_template_keys if isinstance(key, str)}
            if isinstance(saved_template_keys, list)
            else set()
        )
        history = self._data.get("__parser_management_history_v1")
        history = dict(history) if isinstance(history, Mapping) else {}
        history_fields = {
            "pixiv": (
                "enable",
                "nsfw",
                "multi_image_forward",
                "image_file_threshold_mb",
                "max_page",
            ),
            "qqmusic": (
                "enable",
                "return_audio",
                "parse_lyrics",
                "audio_send_format",
                "file_quality_priority",
                "show_playlist_cover",
                "show_playlist_url",
            ),
            "netease": (
                "enable",
                "return_audio",
                "parse_lyrics",
                "audio_send_format",
                "show_playlist_cover",
                "show_playlist_url",
            ),
            "kugou": (
                "enable",
                "return_audio",
                "parse_lyrics",
                "audio_send_format",
                "file_quality_priority",
                "show_playlist_cover",
                "show_playlist_url",
            ),
            "qishui": (
                "enable",
                "return_audio",
                "audio_send_format",
                "show_playlist_cover",
                "show_playlist_url",
            ),
            "applemusic": (
                "enable",
                "backend_enabled",
                "return_audio",
                "parse_lyrics",
                "force_chinese_language",
                "audio_send_format",
                "file_codec_priority",
                "show_playlist_cover",
                "show_playlist_url",
            ),
        }
        for key, old in existing.items():
            saved = history.get(key)
            saved = dict(saved) if isinstance(saved, Mapping) else {}
            saved_settings = saved.get("settings")
            saved_settings = (
                dict(saved_settings) if isinstance(saved_settings, Mapping) else {}
            )
            saved_settings.update(
                {
                    field: old[field]
                    for field in history_fields.get(key, ())
                    if field in old
                }
            )
            if key == "qishui":
                saved_settings.pop("video_send_mode", None)
            saved.update(
                settings=saved_settings,
                cookie_configured=bool(old.get("cookies")),
            )
            history[key] = saved
        # Distinguish an intentionally empty parser list from an empty file
        # being initialized for the first time. The constructor seeds the
        # default list before this migration when creating a new config.
        normalized: list[dict[str, Any]] = []
        for default in defaults:
            if not isinstance(default, dict):
                continue
            key = str(default.get("__template_key", ""))
            if key not in self._supported_parser_names:
                # 安装目录可能残留旧版本模板；不要把已移除平台重新写回配置。
                continue
            old = existing.get(key)
            if old is None and key in known_keys:
                # A previously configured parser row was deliberately removed.
                continue
            merged = default.copy()
            # 保留用户已填写的 cookie、代理等有效字段；默认值补新字段。
            if old:
                merged.update(old)
                # 早期默认模板曾使用单值 ``video_codecs``；迁移为当前
                # 配置页的列表字段，避免升级后丢失用户的编码偏好。
                if key == "bilibili":
                    legacy_codecs = old.get("video_codecs")
                    if "video_codec_list" not in old and legacy_codecs:
                        merged["video_codec_list"] = (
                            legacy_codecs
                            if isinstance(legacy_codecs, list)
                            else [legacy_codecs]
                        )
                    merged.pop("video_codecs", None)
            # 已安装的旧版 default_template.json 可能还没有实况作品发送模式；
            # 即使它被选作迁移基准，也要为两个支持实况图的平台补上默认值。
            if key in {"douyin", "xhs"}:
                merged.setdefault("motion_photo_send_mode", "livephoto_only")
            if key in {"qqmusic", "netease", "kugou", "applemusic"}:
                # Older installed templates may predate the optional lyrics
                # switch; keep upgrades able to use it without resetting the
                # user's other music parser settings.
                merged.setdefault("parse_lyrics", False)
            if key == "applemusic":
                # Preserve older installations while adding this optional
                # locale rewrite, which is disabled unless explicitly enabled.
                merged.setdefault("force_chinese_language", False)
            if key == "pixiv":
                merged.setdefault("image_file_threshold_mb", 10)
            if key == "qishui":
                # Keep existing installations compatible when the UGC video
                # and audio delivery settings are introduced.  UGC videos are
                # now always returned as complete videos; remove the retired
                # audio-only switch from upgraded parser rows.
                merged.setdefault("return_audio", True)
                merged.setdefault("audio_send_format", "voice")
                merged.pop("video_send_mode", None)
            normalized.append(merged)

        if not normalized:
            return
        current_default_keys = {
            str(item.get("__template_key"))
            for item in defaults
            if isinstance(item, dict)
            and item.get("__template_key") in self._supported_parser_names
        }
        marker = sorted(known_keys | current_default_keys)
        history_changed = history != self._data.get("__parser_management_history_v1")
        markers_changed = marker != saved_template_keys
        changed = False
        if list(self.parsers_template) != normalized:
            self.parsers_template[:] = normalized
            changed = True
        if markers_changed:
            self._data["__parser_template_keys_v1"] = marker
            changed = True
        if history_changed:
            self._data["__parser_management_history_v1"] = history
            object.__setattr__(self, "_parser_management_history", history)
            changed = True
        else:
            object.__setattr__(self, "_parser_management_history", history)
        if changed:
            self.save_config()

    @staticmethod
    def load_parser_template(file: Path) -> list[dict[str, Any]]:
        try:
            with file.open(encoding="utf-8-sig") as f:
                template = json.loads(f.read())
                if not isinstance(template, list):
                    raise TypeError("解析器模板根节点必须为列表")
                logger.info(f"[parser] 加载模板成功: {file}")
                return template
        except Exception as e:
            logger.error(f"[parser] 加载模板失败: {e}")
            return []

    def add_blacklist(self, umo: str):
        scope = normalize_session_scope(umo)
        normalized: list[str] = []
        inserted = False
        for value in self.blacklist:
            if isinstance(value, str) and normalize_session_scope(value) == scope:
                if not inserted:
                    normalized.append(scope)
                    inserted = True
                continue
            normalized.append(value)
        if not inserted:
            normalized.append(scope)
        if normalized != list(self.blacklist):
            self.blacklist[:] = normalized
            self.save_config()

    def remove_blacklist(self, umo: str):
        scope = normalize_session_scope(umo)
        normalized = [
            value
            for value in self.blacklist
            if not (isinstance(value, str) and normalize_session_scope(value) == scope)
        ]
        if normalized != list(self.blacklist):
            self.blacklist[:] = normalized
            self.save_config()
