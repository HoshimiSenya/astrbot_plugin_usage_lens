<div align="center">

<img src="https://cdn.jsdelivr.net/gh/HoshimiSenya/astrbot_plugin_usage_lens@main/logo.png" width="120" alt="用量透镜 Logo">

# 用量透镜

**把 Magpie 网关的 Token 用量与账号额度变成图片和看板，不用再翻 JSON**

[![AstrBot](https://img.shields.io/badge/AstrBot-%E2%89%A54.29.4-5865f2?style=flat-square)](https://github.com/AstrBotDevs/AstrBot)
[![License](https://img.shields.io/badge/license-AGPL--3.0-3b82f6?style=flat-square)](LICENSE)

</div>

> **项目状态：自用为主。** 功能可用，40 个单元测试覆盖，但接口与图片版式仍可能随 Magpie 上游调整。不建议依赖在关键业务上。

在 AstrBot 里查 Magpie 网关的消耗与余额。结果默认渲染成图片发到聊天，也可以在管理面板打开图形看板。

<div align="center">

<img src="https://cdn.jsdelivr.net/gh/HoshimiSenya/astrbot_plugin_usage_lens@main/docs/preview.png?v=0.3.1" alt="用量报告">

</div>

## 为什么用它

Magpie 有自己的 WebUI，功能更全。这个插件解决三个它不覆盖的场景：

- **在聊天里查**：手机上、群聊里想看一眼今天烧了多少 Token，不用切浏览器登 WebUI。
- **缓存收益一眼可见**：把「未缓存输入 / 缓存读取 / 缓存写入 / 输出」四段堆成一条，缓存占比直接标在图例上。Magpie 的数字要自己算。
- **额度按窗口分开看**：5 小时、7 天、月度窗口各画各的进度条，剩余越少越偏红，不合并成一个比例。

**它不做什么**：只读 Magpie 接口，没有写操作；只覆盖 Magpie 已记录的数据；不能替代 Magpie 的完整管理界面。

### 与上游的差异

这是 [lrony22/astrbot_plugin_usage_lens](https://github.com/lrony22/astrbot_plugin_usage_lens) 的 fork，从 v0.1.1 分叉，只做加法。**如果你只需要文本查询，直接用上游版本更省事**——本 fork 的价值在图片和缓存。

| 能力 | 上游 | 本 fork |
| --- | --- | --- |
| 聊天查询 | 文本 | 默认图片，可切回文本 |
| 趋势图 | 独立 `chart.py` | 并入渲染，带缓存与降级 |
| 内容未变化复用图片 | 无 | 按内容指纹缓存 |
| 渲染失败降级 | 仅趋势图 | 三个命令全覆盖 |
| Web 看板 | 有 | 未改动 |

## 前提

| 项目 | 要求 |
| --- | --- |
| AstrBot | ≥ 4.29.4 且 < 5（需要 `astrbot.api.web` 与内置插件页面） |
| Magpie | 提供 `/v1/magpie/usage` 与 `/v1/magpie/quotas` |
| Pillow | AstrBot 自带，`requirements.txt` 也会装 |
| 中文字体 | 需装 `fonts-noto-cjk` 或 `fonts-wqy-microhei` |

字体缺失、Pillow 不可用或绘制出错时自动退回纯文本，取数不受影响。

## 快速开始

**方法一：WebUI 上传**

把插件目录压成 zip，在 WebUI →「插件管理」→ 从本地安装 / 上传里选中它，重载插件。

**方法二：手动安装**

```bash
cd AstrBot/data/plugins
git clone https://github.com/HoshimiSenya/astrbot_plugin_usage_lens
pip install -r astrbot_plugin_usage_lens/requirements.txt
```

装好后：

```text
/用量
```

## 命令

| 命令 | 说明 |
| --- | --- |
| `/用量` | 今日调用次数、Token、缓存命中率、费用与模型排行 |
| `/用量 7` | 近 7 个自然日汇总 |
| `/用量 30` | 近 30 个自然日汇总 |
| `/用量趋势` | 近 7 天堆叠柱状图与每日明细 |
| `/额度` | 全部账号的剩余额度、已用比例、重置时间 |
| `/额度 codex` | 按厂商或账号关键词筛选 |
| `/用量帮助` | 在聊天里查看说明 |

天数支持 1–30，也可写 `今天`、`7天`、`30天`。英文别名 `/usage`、`/usage_trend`、`/usage_help`；额度另有 `/账号额度`、`/magpie_quota`。

命令**仅限 AstrBot 管理员**使用。

### Web 看板

管理面板 → 插件 → 用量透镜 → **Magpie 用量看板**。不需要额外启动 Web 服务。

- 账号额度卡片：逐窗口进度条、剩余与已用比例、重置倒计时，可搜索账号或提供商
- 用量概览：今天 / 近 7 天 / 近 30 天切换
- 模型明细：按 Token 排序，费用沿用 Magpie 估算
- 手动刷新，页面每分钟自动更新

## 配置

| 配置项 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `magpie_url` | string | `http://127.0.0.1:3425` | 网关根地址，不带 `/v1` |
| `magpie_api_key` | string | `magpie` | 网关密钥，面板遮罩显示 |
| `timeout_seconds` | int | `15` | 请求超时秒数 |
| `output_mode` | string | `auto` | `auto` 按平台判断，`image` 出图，`text` 纯文本，`markdown` 发卡片 |
| `markdown_image` | bool | `true` | markdown 卡片里内联图片；上传失败自动退回文字 |
| `image_cache` | bool | `true` | 内容未变化时复用上次的图片 |
| `cache_max_mb` | int | `32` | 缓存上限，按最久未使用淘汰；`0` 不限制 |
| `cache_ttl_hours` | int | `168` | 缓存有效期；`0` 不过期 |
| `render_scale` | int | `2` | 超采样倍数 1–4 |

Magpie 与 AstrBot 同机时默认配置即可。AstrBot 跑在 Docker 里时，`magpie_url` 要填容器实际能访问到的主机地址。

## 工作原理

```mermaid
flowchart LR
    A[命令] --> B[取 Magpie 接口]
    B --> C[推导展示事实]
    C --> D{内容指纹}
    D -- 命中 --> E[复用上次 PNG]
    D -- 未命中 --> F[渲染并缓存]
    E --> G{平台判断}
    F --> G
    G -- QQ 官方 --> I[上传素材并内联进 markdown]
    G -- 其他平台 --> J[发图片]
    C --> H[文本报告]
```

**文字与图片读同一份推导结果**。数值、比例、倒计时只计算一次，所以不会出现图上 37%、文字 72% 的情况。文本输出与上游逐字一致。QQ 官方机器人会把图上传到素材库、内联进 markdown 卡片，避免被压成缩略图。

图片本身只留数据：不画标题、作用域、统计时段、查询时刻，也不留插件署名，第一张卡片就是上边界，四边留白一致。想确认这段时间的统计口径，看同一句命令的文字报告即可。

缓存命中率、费用口径、自然日与额度窗口的计算方式见 [docs/METRICS.md](docs/METRICS.md)。

## 安全与隐私

- **权限**：用量与额度命令均校验 AstrBot 管理员身份。
- **邮箱遮罩**：账号邮箱在图片、文字与看板接口里都显示为 `xi***@example.com`。
- **密钥不出后端**：看板接口只返回展示字段，`magpie_api_key` 留在服务端。
- **密钥明文存放**：Key 存在 AstrBot 插件配置里，请限制数据目录访问权限。

## 常见问题

<details>
<summary><b>图片没发出来，只收到文字</b></summary>

说明渲染降级生效了。检查服务器是否装了中文字体（`fc-list | grep -i cjk`），或看日志里「Pillow 或中文字体不可用」的提示。取数本身不受影响。
</details>

<details>
<summary><b>提示连接 Magpie 失败</b></summary>

确认 `magpie_url` 不带 `/v1`，且从 AstrBot 所在环境能访问。AstrBot 在 Docker 里时，`127.0.0.1` 指向容器自身，需要改成宿主机地址。
</details>

<details>
<summary><b>额度图里某个账号显示「读取失败」</b></summary>

Magpie 对单个账号读取失败时会把该账号标记出来，不影响其他账号。到 Magpie 侧查看该账号的授权状态。
</details>

<details>
<summary><b>数据没变但图片重新生成了</b></summary>

指纹包含渲染参数与样式版本。改过 `render_scale` 或插件版本升级后会重画一次，之后继续命中。
</details>

## 测试

```bash
python -m unittest discover -s astrbot_plugin_usage_lens/tests -t .
```

40 个用例，覆盖图片渲染、趋势图、空状态、四边留白、缓存命中与失效、额度窗口语义，以及图片优先与文本回退的分发逻辑。测试用最小 AstrBot 桩，不需要真实宿主环境。

重新生成 README 预览图：

```bash
python -m astrbot_plugin_usage_lens.tests.sample_render
```

改完预览图记得把上方图片地址里的 `?v=` 加一（当前 `0.3.1`）。jsdelivr 与 GitHub 的图片代理都按完整 URL 缓存，路径不变的话会继续显示旧图，跟文件里是不是新的无关。

## 许可证

[AGPL-3.0](LICENSE)，与原仓库一致。原作者 [lrony22](https://github.com/lrony22)，本 fork 的修改部分同样以 AGPL-3.0 发布。
