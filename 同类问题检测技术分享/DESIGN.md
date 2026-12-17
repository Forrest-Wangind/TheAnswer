# DESIGN.md — 同类问题检测技术分享

## 全局视觉约定

### ① 画布与安全区
- 画布 1280×720，padding 60（上下左右）。内容区 1160×600（y 60–660）
- 四区：页眉 y 60–104 / 标题 y 104–160 / 正文 y 168–648 / 页脚 y 670

### ② 配色（科技互联网 · 色板锁定全篇）
| 槽位 | 色值 | 用途 |
| --- | --- | --- |
| 主色 accent | `#175EEC` | 编号/焦点/结论条底/锚点 |
| 辅色 | `#8FBDF5` | 图表第二系列、辅助色块 |
| 强调色 | `#0036D8` | 差异标记，一页 ≤1 处 |
| 底色 bg | `#FFFFFF` | 主背景 |
| 正文色 | `#12377F` | 标题/正文 |
| muted | `#5B6B8F` | 辅助字 |
| 浅色 light | `#E0ECFA` | 卡片底 |
| 分隔色 line | `#C9DCF5` | 分区线 |
| deep_bg | `#0B2359` | 封面/金句/提问/结尾深底 |
| on_deep | `#FFFFFF` | 深底上的字 |

- 色彩节奏：Hero 页主色+渐变 15–20%，内容页主色 ≤5%、辅色 ≤20%；强调色一页 ≤1
- 深底只用封面/金句/灵魂提问/结尾；内容页白底

### ③ 字体系统
- 中文标题：思源黑体 Bold（fontFamily: `'Source Han Sans SC', sans-serif`）
- 正文：思源黑体（同字体 Regular）
- 西文/数字/术语：Barlow Condensed（`'Barlow Condensed', sans-serif`），仅标题与大号英文术语
- 字号阶梯：封面主标 84 / 金句·提问 56–68 / 锚点数字 88 / 页面主标 34 / 卡片小标 24 / 正文 18–20 / 标签 16 / 脚注 14

### ④ 视觉母题
- 内容页主标题下 1px 贯通细线（`#C9DCF5`），仅落标题一处
- 页脚左下统一眉标「同类问题检测 · 技术分享」，右页码

### ⑤ 配图清单
- 全篇结构化图形（SVG / Box / FAIcon），无摄影生图，技术原理图风格统一
- 关键图：平台问题散落示意(P3)、归一化漏斗(P4-P6)、答案可互换判定(P7)、token 流程(P10)、Bi/Cross 对比(P12)、RAG 召回+重排流程(P13)、灵魂提问对比(P14-P15)、平台落地路径(P16-P17)

## 逐页规划

| 页 | title | type | role | rhythm | layout | anti_pattern |
| --- | --- | --- | --- | --- | --- | --- |
| 01 | 封面：从问答平台到语义匹配 | cover | hero | peak | 大字报+深底渐变 | 禁三等分卡片；禁加页脚 |
| 02 | 目录 | catalog | supporting | valley | 经典纵排 | 禁章节简述；禁卡片 |
| 03 | 起点：平台越做越大，同类问题散落各处 | content | supporting | valley | 左标题色块+右场景 | 禁等宽卡片横排 |
| 04 | 第一次实验：用相似度归类，结果不准 | content | supporting | valley | 流程链+结论 | 禁大段文字 |
| 05 | 归类不准的两类典型问题 | content | supporting | valley | 对比式 | 禁50:50平铺无重点 |
| 06 | 纠正：同义归一 + 跨语言意图实体对齐 | content | supporting | valley | 卡片组+结论条 | 禁均分三卡 |
| 07 | 金句：答案是判定标准 | content | hero | peak | 一句独白+深底 | 禁卡片；禁加页脚 |
| 08 | 3B 千问对比实验：小模型也会犯简单错 | content | supporting | valley | 左图右文+读数条 | 禁编造精确数字 |
| 09 | LLM 如何解析文本、理解意图 | content | supporting | valley | 流程链 | 禁公式堆砌 |
| 10 | tokenizer：从文字到语义的第一道门 | content | supporting | valley | 左标题色块+右流程 | 禁术语墙 |
| 11 | bert-base 与 bge-reranker-base 的区别 | content | supporting | valley | 对比式表格 | 禁裸行列 |
| 12 | Bi-Encoder 与 Cross-Encoder | content | supporting | valley | 对比式 | 禁50:50无结论 |
| 13 | RAG 中二者如何配合 | content | supporting | valley | 流程链+漏斗 | 禁卡片堆叠 |
| 14 | 灵魂提问：为何一个能预计算，一个不能 | content | hero | peak | 大字提问+深底 | 禁正常文章排版；禁加页脚 |
| 15 | 答案：与 query 无关 vs 与 query 强相关 | content | supporting | valley | 对比式+结论 | 禁无收口 |
| 16 | 回到平台：最快找到最满意的答案 | content | supporting | valley | 流程链 | 禁卡片堆叠 |
| 17 | 等待 AI 时不空白：边等边看推荐答案 | content | supporting | valley | 左标题色块+右界面示意 | 禁等宽双栏 |
| 18 | 结尾：Q&A | ending | hero | peak | 收束金句+深底 | 禁只写谢谢 |
