# 数字口径

用量透镜展示的每个数字如何计算，以及与 Magpie 原始字段的对应关系。

## 缓存命中率

```
缓存读取 ÷（未缓存输入 + 缓存读取 + 缓存写入 − 缓存状态未知的输入）
```

分母为 0 时显示 `—`。

## 输入口径

Magpie 的 `input` 字段**不含缓存读写**。报告同时给出「不含缓存」和「含缓存」两种口径，趋势图用含缓存总量。

## 费用

直接用 Magpie 返回的 `cost`，不重新定价。存在未定价调用时标注「部分」。

## 自然日

今天 / 7 天 / 30 天按 Magpie 服务器本地自然日统计，并显示接口时区。

## 额度窗口

按 Magpie 原样逐窗展示，不合并。不限额、纯文字额度、钱包余额分别呈现。

## 图片指纹

由展示数据、图片种类、渲染参数和样式版本算出，任一项变化就重画。缓存放在 `plugin_data/astrbot_plugin_usage_lens/image_cache`，升级插件不会丢。

图片里不放标题、作用域、统计时段、查询时刻与插件署名，四边留白都是 `MARGIN_X`。底部只保留数据本身的口径说明（未定价次数、本时段无记录），「缓存状态未知的输入已从命中率分母中排除」这类推导旁注只在文字报告里出现。

## 接口依据

- [Magpie 用量接口](https://github.com/yetone/magpie/blob/main/internal/gateway/usage_api.go)
- [用量字段与费用定义](https://github.com/yetone/magpie/blob/main/internal/usage/usage.go)
