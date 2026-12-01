<div align="center">

<img src="https://cdn.jsdelivr.net/gh/HoshimiSenya/astrbot_plugin_usage_lens@main/logo.png" width="120" alt="用量透镜 Logo">

# 用量透镜 · Usage Lens

**把 Magpie 的用量与账号额度渲染成图片，内容未变化时复用缓存图片**

[![AstrBot](https://img.shields.io/badge/AstrBot-%E2%89%A54.29.4-5865f2?style=flat-square)](https://github.com/AstrBotDevs/AstrBot)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-AGPL--3.0-3b82f6?style=flat-square)](LICENSE)

</div>

![用量报告](https://cdn.jsdelivr.net/gh/HoshimiSenya/astrbot_plugin_usage_lens@main/docs/preview.png)

## ✨ 特性

- 🖼 **图文双模**：`/用量`、`/用量趋势`、`/额度` 默认返回图片，可切换纯文本
- 🧩 **渲染降级**：Pillow 或中文字体缺失、绘制异常时自动回退文本，不影响取数
- ⚡ **指纹缓存**：数据与上次完全一致时直接复用已渲染的 PNG，不重复绘制
- 📊 **构成拆解**：未缓存输入、缓存读取、缓存写入、输出四段堆叠，占比一眼可见
- 📈 **趋势图像**：近 7 个自然日堆叠柱状图，每日标注缓存命中率
- 🎨 **额度分色**：剩余比例越低进度条越偏红，5 小时 / 7 天 / 月度窗口分别展示
- 🔒 **口径一致**：图文读取同一份推导结果，不出现「图上 37%、文字 72%」

## 🚀 安装

### 方式一：插件市场（推荐）

在 AstrBot 管理面板 → **插件** → **插件市场**，搜索 **“用量透镜”** 并安装。

### 方式二：手动安装

```bash
cd AstrBot/data/plugins
git clone https://github.com/HoshimiSenya/astrbot_plugin_usage_lens
pip install -r astrbot_plugin_usage_lens/requirements.txt
```

重启 AstrBot，然后在管理面板启用插件。

> 插件要求 **AstrBot ≥ 4.29.4 且 < 5**，需要宿主提供内置插件页面与 `astrbot.api.web`。  
> 图片渲染依赖 Pillow（AstrBot 自带）；服务器需安装中文字体（如 `fonts-noto-cjk`），否则自动以文字输出。  
> Magpie 须提供 `/v1/magpie/usage` 与 `/v1/magpie/quotas`。

## 💬 使用

| 命令 | 功能 |
| --- | --- |
| `/用量` | 今日调用次数、Token、缓存命中率、费用与模型排行 |
| `/用量 7` | 近 7 个自然日汇总 |
| `/用量趋势` | 近 7 天堆叠柱状图与每日明细 |
| `/额度` | 全部账号的剩余额度、已用比例、重置时间 |
| `/额度 codex` | 按厂商或账号关键词筛选 |
| `/用量帮助` | 查看说明 |

英文别名为 `/usage`、`/usage_trend`、`/usage_help`；额度另有 `/账号额度`、`/magpie_quota` 别名。天数支持 1–30，也可填写 `今天`、`7天`、`30天`。

用量与额度命令均仅限 AstrBot 管理员。账号邮箱在图片与文字中均遮罩显示。

## ⚙️ 配置

| 配置项 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `magpie_url` | string | `http://127.0.0.1:3425` | 网关根地址，不带 `/v1` |
| `magpie_api_key` | string | `magpie` | 网关密钥，配置面板遮罩显示 |
| `timeout_seconds` | int | `15` | 请求超时秒数 |
| `output_mode` | string | `image` | 聊天输出模式：image / text |
| `image_cache` | bool | `true` | 内容未变化时复用上次渲染的图片 |
| `cache_max_mb` | int | `32` | 图片缓存上限，按最久未使用淘汰；0 为不限制 |
| `cache_ttl_hours` | int | `168` | 图片缓存有效期；0 为不过期 |
| `render_scale` | int | `2` | 图片超采样倍数，1–4 |

## 📝 说明

- **缓存指纹**由推导后的展示事实、图片种类、渲染参数与样式版本共同决定；指纹相同直接复用已渲染的 PNG，数据或配置任一变化即重新绘制。
- **缓存目录**位于 AstrBot 的 `plugin_data/astrbot_plugin_usage_lens/image_cache`，升级插件不会丢失；插件停用时清理一次过期图片。
- **图文一致**由结构保证：文字与图片都从同一份事实推导结果取值，不存在两套独立的计算。
- **统计口径**：预设的今天 / 7 天 / 30 天按 Magpie 服务器本地自然日统计并展示接口时区；Magpie 的 `input` 不含缓存读写，报告同时给出两种口径。
- **缓存命中率** = 缓存读取 ÷（未缓存输入 + 缓存读取 + 缓存写入 − 缓存状态未知的输入），分母为零显示 `—`。
- **费用**直接使用 Magpie 返回的 `cost`，不二次定价；未定价调用标注「部分」。
- **额度窗口**按 Magpie 原样逐窗展示，不合并成一个比例；不限额、纯文字额度、钱包余额分别呈现。
- 图片内不放插件署名与生成时间，底部只保留数据口径说明。

接口及字段依据：[Magpie 网关用量接口](https://github.com/yetone/magpie/blob/main/internal/gateway/usage_api.go)、[用量字段和费用定义](https://github.com/yetone/magpie/blob/main/internal/usage/usage.go)。

## 🧪 测试

```bash
python -m unittest discover -s astrbot_plugin_usage_lens/tests -t .
```

覆盖图片渲染、趋势图、空状态、缓存命中与失效、额度窗口语义，以及图片优先与文本回退的分发逻辑（使用最小 AstrBot 桩，无需宿主运行环境）。

## 📄 许可证

[AGPL-3.0](LICENSE)
