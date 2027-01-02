# 虚质解离器

AstrBot 链接解析插件。当前支持 Bilibili、抖音、小红书和 Pixiv，解析结果会统一映射为 `ParseResult`，再按配置发送媒体和可选信息卡片。

测试版的插件安装标识为 `astrbot_plugin_parser_test`，可与原版
`astrbot_plugin_parser` 同时安装。两者的配置、Cookie、缓存和自定义卡片模板目录相互隔离。


## 支持范围

| 平台 | 入口 | 主要内容 |
| --- | --- | --- |
| Bilibili | BV/av、短链、视频、动态、专栏、直播、收藏夹 | 视频、图文、音频 |
| 抖音 | 分享短链、视频/图文链接、作品 ID | 视频、图文、实况图 |
| 小红书 | 分享短链、`explore` / `discovery` 链接 | 视频、图文 |
| Pixiv | 作品链接、`pid`、小说链接 | 插画、漫画、动图、小说 |
| Apple Music | `album/...?i=歌曲ID`、`song/.../歌曲ID`、歌单链接 | 默认歌曲/歌单信息卡片；可选账号管理与单曲音频（实验性） |
| QQ 官方机器人（WebSocket） | QQ 群消息中的文本、链接和卡片 | 自动匹配链接；支持群聊解析器开关、图片、视频及文件/语音富媒体发送 |

Apple Music 单曲复用现有歌曲信息卡片，展示歌名、歌手、专辑、时长和封面，
无需 Cookie。发送信息卡片需要开启“渲染并发送信息卡片”和 Apple Music 解析器。

支持 Plugin Pages 的 AstrBot 可从插件详情打开 **虚质解离器**总管理页；音乐账号和解析器配置位于“音乐管理”，逐群开关位于“群聊配置”。音乐账号可通过
独立 wrapper-v2 完成登录和双重认证，不必手动提取 Cookie。音频使用独立的
gamdl 环境，默认关闭，不增加核心必装依赖；开启后可在 Apple Music 配置中选择以
“文件”或“语音”发送；文件模式支持配置 gamdl 音质优先级。发送器会自动识别当前事件：
OneBot 使用 action 上传，QQ 官方机器人 WebSocket 使用 AstrBot 原生文件/语音消息段。
部署、配置和安全限制见
[音乐管理页说明](docs/APPLE_MUSIC.md)。

在管理页面右上角的「风格」中可切换经典版、柔粉薰衣草和 **Glisse · 琉璃蓝**，外观仍可选浅色、深色或跟随 AstrBot。切换无需重载，偏好仅保存于当前浏览器。Glisse 的导航和外观控件按需加载，已随插件打包，部署无需 Node.js。仅开发时修改 `tools/glisse.jsx` 后需在仓库根目录运行 `npm ci` 和 `npm run build:glisse` 更新 `pages/parser_management/glisse.js`。

管理页「总览」展示今日群聊解析总数和各群明细，每 30 秒刷新，按 AstrBot 时区每天 00:00 归零。通过链接和资源防抖后，每次成功解析计 1 条，不按媒体文件数量计数，不统计私聊。统计从功能启用时开始，插件重启后保留当天计数；统计库不保存链接、消息正文或发送者信息。

群聊配置页会列出各 OneBot 实例当前已加入的群聊，以及 QQ 官方机器人（WebSocket）已经收到过消息的群聊，并显示各解析器参与状态。QQ 官方 API 不提供机器人已加入群聊的完整列表，因此官方群聊需先发送一条消息才会出现在管理页。页面开关先作为草稿，点击“确认并保存”后生效；AstrBot Bot 管理员也可在群内发送“/关闭bilibili解析”“/开启bilibili解析”或“/关闭网易云解析”等指令快速切换。指令会立即持久化，管理页会自动同步群状态；群级关闭项会在链接匹配和多 Bot 仲裁之前过滤。总开关仍以插件配置为准，关闭全局解析器后群聊不能单独启用。

QQ 音乐文件模式支持按 FLAC 无损、高音质（320 kbps）、标准音质（128 kbps）
配置首选与回退顺序；语音模式保留固定的高音质优先策略并回退标准音质。QQ 音乐接口
暂无独立 Hi-Res 档位；该音质优先级目前仅应用于 QQ 音乐文件模式。

QQ 音乐支持纯 Python 的尽力自动续期，不需要额外后端或常驻浏览器；仅当扫码响应
包含必要刷新材料时启用。旧 Cookie 仍可照常播放，续期失败不会主动清空 Cookie，
现有会员取链与音质策略不变。酷狗文件模式新增 H5 `/v5/url` 自定义音质尝试，
失败时仍回退原网页取链。详见[音乐登录态与音质说明](docs/MUSIC_SESSIONS.md)。

抖音普通视频默认开启 `优先下载 HDR 视频`。安装 FFmpeg 并确保 `ffprobe` 在 PATH 中后，
插件会检查候选视频的片头，优先下载 PQ / HLG 原流，不会把 SDR 转成 HDR。未安装
`ffprobe`、片头无法识别或没有 HDR 时，仍按原策略选流。关闭此选项可减少探测流量。
最终播放效果还取决于消息平台是否转码及播放设备是否支持 HDR。

抖音分享页未返回完整实况字段时，插件会使用抖音解析器中配置的登录
Cookie 补全媒体信息；建议填写有效 Cookie，以保证实况图识别和下载成功率。

抖音解析器还提供独立的 `启用抖音专用代理` 和 `抖音专用代理地址`。
地址应填写已部署 `cloudflare_worker_v2.js` 的 Worker 根 URL。仅当开关开启且
地址非空、格式有效时，`www.douyin.com` 详情 API 会通过 `/douyin/*` 请求，抖音
分享页、幻灯片 API 与媒体下载会通过 `/download` 请求；其他平台不受影响。登录
Cookie 可能随请求转发，因此只应填写自己部署或确认可信的 Worker 地址。



## 卡片配置

在 AstrBot 插件配置页可使用以下选项：

- `渲染并发送信息卡片`：开启时生成并发送卡片；关闭后不生成卡片，原媒体发送逻辑不受影响。
- `卡片模板`：默认使用 `Apple 风格卡片`（`apple`）；也可选择 `标准卡片`（`default`）、`紧凑卡片`（`compact`）或 `自定义模板`。
- `自定义卡片模板文件名`：选择自定义模板后填写文件名（不含 `.html`）。
- `表情样式`：默认 `Apple`。iOS Unicode 组合表情、肤色和 ZWJ 表情会以完整序列传递给模板，并优先使用 Apple Emoji 字体回退链。

卡片模板采用 Jinja2，布局由 Playwright 驱动的 Chrome Headless Shell 渲染。可将自定义 `*.html` 放到 AstrBot 插件数据目录的 `astrbot_plugin_parser_test/templates/` 中，在插件页选择“自定义模板”并填写文件名。用户模板会覆盖同名内置模板。

完整的数据上下文、模板扩展方式和回归项目见 [卡片渲染与回归说明](docs/CARD_RENDERING.md)。

## 互动统计

`ParseResult` 新增以下跨平台字段：

- `like_count`：点赞数
- `comment_count`：评论数
- `favorite_count`：收藏数
- `share_count`：转发/分享数

模板还可使用 `result.engagement` 或简写的 `result.likes`、`result.comments`、`result.favorites`、`result.shares`。没有公开数据的平台字段保持为 `None`，不会被错误显示为 0。

## 安装与依赖

通过 AstrBot 插件市场安装即可。独立开发环境需安装 `requirements.txt`，其中卡片渲染新增：

> 使用 AstrBot 的 Git 安装方式时，仓库 URL 的最后一段也必须是
> `astrbot_plugin_parser_test`（例如将仓库重命名为该名称后再安装）。部分 AstrBot
> 版本会在读取 `metadata.yaml` 之前按 URL 名称创建插件目录；如果继续使用
> `.../astrbot_plugin_parser.git`，即使元数据已改名，仍可能因原版目录已存在而拒绝安装。

```bash
python -m pip install -r requirements.txt
python -m pip install astrbot
```

建议先安装插件依赖，再安装 AstrBot 主程序；插件运行时通过 AstrBot 提供的消息组件和配置 API 接入。

`playwright` 负责驱动 Chrome Headless Shell 将渲染后的 HTML 裁剪为卡片 PNG。安装 Python 依赖后还需安装浏览器二进制：

```bash
python -m playwright install chromium-headless-shell
```

渲染器在插件初始化时启动并复用一个 Headless Shell 进程，避免每张卡片重复启动浏览器。若浏览器未安装、初始化或截图失败，插件会记录错误并跳过卡片发送，但原媒体解析与发送流程不会中断，也不会切换到其他卡片渲染器。

卡片 PNG、下载的图片/视频和 Emoji 资源均保留在原有插件缓存目录，继续由 `clean_cron` 对应的 `CacheCleaner` 统一执行“删除整个缓存目录后重建”的清理策略；截图期间生成的临时 HTML 会在该次渲染结束后立即删除。

## 指令

| 指令 | 权限 | 说明 |
| --- | --- | --- |
| `开启解析` | ADMIN | 开启当前私聊或整个群聊的解析 |
| `关闭解析` | ADMIN | 关闭当前私聊或整个群聊的解析 |
| `blogin` | ADMIN | Bilibili 扫码登录 |
| `qqlogin` | ADMIN | QQ 音乐扫码登录（发送 Apple 风格登录卡片） |
| `kugoulogin` | ADMIN | 酷狗音乐接口扫码；候选 Cookie 校验成功后安全保存 |
| `kugouweblogin` | ADMIN | 使用独立临时浏览器完成酷狗官网扫码，二维码仍显示在登录卡片中 |

## 流程

1. 从当前消息的文本或 JSON 卡片提取链接。
2. 完成会话过滤、仲裁和防抖。
3. 由四个保留解析器之一生成 `ParseResult`。
4. `MessageSender` 根据媒体类型、合并阈值和全局卡片开关构建发送计划。
5. 需要卡片时，`Renderer` 用 Jinja2 生成 HTML，交由 Playwright 的 Chrome Headless Shell 裁剪卡片根节点为 PNG；失败则记录日志并跳过卡片，随后仍按原有策略发送媒体。

## 致谢

本项目核心代码来自 [nonebot-plugin-parser](https://github.com/fllesser/nonebot-plugin-parser)与[astrbot_plugin_parser](https://github.com/Zhalslar/astrbot_plugin_parser)。
感谢[karin-plugin-kkk](https://github.com/ikenxuan/karin-plugin-kkk)项目提供的抖音实况图（组）的实现方式。
感谢[gamdl](https://github.com/glomatico/gamdl)项目提供的Apple music的下载提供支持。
