# 意图具象化引擎 · 系统设计文档

> 版本：v0.2（动态讲法卡 + 数据飞轮）
> 日期：2026-12-15
> 定位：**不做固定种子库，而是让卡片库从冷启动开始生长——由 AI 结合「预设画像 + 简单问题」现场生成候选讲法卡，置信度高的自动采纳、低的展示 top5 让用户选，选中的卡关联画像与问题入库；库丰富后优先检索复用再喂给 AI 回答。**
> 原则：零第三方依赖（Python 标准库 + 原生 HTML/JS），先验证"具象化效果"，不接生产、不上云、不做账号体系。
> 变更（v0.1→v0.2）：讲法卡不再硬编码。冷启动默认空库；新增 `card_store.py`（动态库）与 `card_generator.py`（AI 生成 + 置信度分流）；`/api/ask` 改为"先检索复用、未命中再生成"；新增 `/api/cards`、`/api/cards/confirm`、`/api/cards/reset`。

---

## 0. 与设计底稿的关系

| 已有资产 | 本引擎的复用方式 |
|---|---|
| `讲法卡片_字段结构与种子库模板.md` | 提供**卡片字段结构**（`hook_one_liner` 一句话钩子、`prior_knowledge` 先备认知、`age_band`、`sentence_pattern`、`teaching_beats`）。v0.2 起这些字段由 AI 按画像+问题现场生成，不再内置固定卡片 |
| `AI提示词丰富工具_可行性与竞品分析报告.md` | 决定了三条产品原则：①目标不是"更长"而是"更贴切"；②受众/知识水平是改写的驱动变量；③老年人场景要"零追问" |
| 你的示例（国王→king） | 作为北极星测试用例（F03），验证 AI 生成/用户选用卡后能得到 `The lion is the king of the jungle` |

**核心判断**：主流 prompt optimizer 加"角色/约束/输出格式"是形式化；本项目把"受众认知水平 + 讲法钩子"内化进语义本身。v0.1 用固定种子库保证可控，但无法覆盖无限概念；v0.2 改为"AI 生成候选 + 置信度分流 + 用户确认入库 + 逐步复用"的数据飞轮——既保留可解释（每张卡都有字段与关联），又能随使用生长。用户 2026-12-15 明确要求"卡片不要写死、前期默认没有、由 AI 生成、关联资料与问题、后期库多了再复用"。

---

## 1. 目标与非目标

### 1.1 本阶段目标（Validation Prototype）

1. 跑通完整链路：`预设画像 → 简单提问(文本/语音/拍照) → 意图具象化 → 内置AI生成答案 → 反馈(文本/拍照)`。
2. 让"具象化"过程**可见、可对比**：网页端同时展示原句、具象化后的意图、改动说明、使用的钩子。
3. 提供**测试集 + 结果集**，能量化"具象化做了什么、效果是否符合预期"。
4. 内置 AI 默认用**离线 Mock 生成**（无需 API Key 即可完整体验），同时预留可切换的真实模型接口。

### 1.2 非目标（明确不做）

- 不做账号、不做云端、不做多用户（画像存本地 JSON）。
- 不做真实语音识别 / OCR 模型：语音用浏览器 Web Speech API（可降级为文字输入），拍照作为附件留存（可后续接 OCR），不引入重型依赖。
- 不做视频/图片的真实生成：只输出"可直接拿去生成的 prompt"（讲法卡片的 `gen_prompt`），验证具象化文本本身。
- 不做"结构化加长"式的提示词优化（这是竞品红海，见分析报告）。

---

## 2. 核心概念

### 2.1 三类知识水平（画像输入）

| 角色 | 字段 | 用途 |
|---|---|---|
| **受众**（audience，如孩子） | 出生年月、当前班级/年级、**性别** | **讲法的唯一决定变量**：推断年龄段、学段、知识水平 → 先评估这个水平孩子熟悉的具体事物，再选锚点；性别仅作初始兴趣倾向软参考 |
| **使用者**（speaker，如爷爷） | 出生年月、学历 | 仅用于帮助理解其"简单表达"的可能歧义；**不参与讲法设计**（2026-12-15 修正，见下） |
| **领域**（domain） | 语文 / 英语 / 数学 | 选择对应讲法策略与答案生成策略 |

画像由父母预设（本原型用一个"画像预设"页面保存到本地 JSON）。

> **受众中心原则（2026-12-15 修正）**：早期 `card_generator.build_messages` 把 speaker（爷爷）的身份/学历/表达风格也传给了 AI，导致生成出"就像爷爷是家里的头儿一样"这类以长辈为中心的类比。现已修正——**卡片生成 prompt 只传受众孩子画像，不传使用者信息**，并在 system 里显式禁止以长辈口吻/身份做类比；答案生成也加同款约束。用例 F08 回归保护此原则。使用者只负责"输入简单问题"，讲法说给孩子听，不是替长辈说话。

> **知识水平锚点原则（2026-12-15 二次修正）**：早期 AI 生成出"国王就像玩具城堡里戴金冠的小人儿"这类**按人物形象套出来的空泛类比**，效果不好。现改为两阶段：① `profiles.enrich` 由出生年月/班级算出知识水平（年龄/学段），性别（男/女）经 `interest_hint_from_gender` 转成**软性兴趣倾向**（男孩偏英雄/探险、女孩偏公主/童话，明确"仅供参考、勿刻板化"，未指定则不臆断）；② 卡片生成 prompt 要求 AI **先按知识水平评估孩子熟悉的通用事物**（有出处、可观察：如草原上的狮子、大象、恐龙、去动物园看狮子），写入顶层 `assessment`，再从这些事物里挑 `anchor` 做类比。**严格禁止**"一个小人儿""城堡里的卡通小人"等空泛人物形象（`parse_cards` 对此显式告警）。卡片字段新增 `anchor`/`anchor_reason`，并写进具象化证据与前端展示。用例 F09 回归保护此原则。

> **版权规避 + 受众具体化原则（2026-12-15 三次修正）**：二次修正时为让锚点"有名字有出处"引入了《狮子王》木法沙等**具体 IP，涉及版权**；且具象化文本里写抽象的"受众"不够具体。现修正：① **版权红线**——prompt 明令禁止任何动画/电影/游戏/绘本的具体角色名或作品名（狮子王、木法沙、辛巴、艾莎、蜘蛛侠、奥特曼、小猪佩奇等），一律用通用类别词（说"狮子"不说"木法沙"，说"公主"不说"艾莎"）；`card_generator.sanitize_ip` 作为**兜底净化**，对卡片全字段与 assessment 里的 IP 名自动替换为通用词并告警（不静默放过）。② **受众具体化**——`engine._audience_label` 把"受众"落成具体人物：`6岁的孩子` / 结合性别 `6岁的女孩`/`6岁的男孩`，写进具象化意图；答案 prompt 也要求当作具体的人称呼。用例 F10 回归保护。实际验证：6 岁女孩 → 评估"动物园里的狮子、大象、小兔子" → 锚点"草原上的狮子（百兽之王）" → 答案"The lion is the king of the animals"，IP 与空泛人物形象均零残留。

> **抽象概念可视化原则（2026-12-16 四次修正）**：用户反馈卡片 g624a6f95 讲"狮子是百兽之王"，画面只写"狮子站在高处、小动物围观"，缺少"狮子戴王冠"这类看得见的标志物/动作，多模态视频里孩子依然难理解。根因是【抽象站位暗示】——孩子是具体形象思维，抽象的身份/地位/等级/比较概念（王/国王/king/冠军/最厉害）无法靠旁白或站位传达。现修正：① **提示词源头**——`card_generator.build_messages` 与 `card_lab._GEN_SYSTEM` 均新增【抽象概念可视化铁律】，要求 `story_scene`/`teaching_beats` 必须给出看得见的标志物或动作（戴金王冠+动物行礼、奖杯+高举），禁止只用站位暗示；`story_scene` 字段说明同步强化。② **兜底告警**——`check_visual_marker(card)` 检测抽象称号概念缺标志物时显式告警（不静默放行），补上王冠/奖杯则不误伤；两处生成流程均接入。回归测试 `tests/test_visual_marker.py`（11 条断言，含真实卡片 g624a6f95 识别）。

### 2.2 意图具象化的三个动作

对应分析报告中的"语义翻译"：

1. **抽象 → 具体**：抽象概念（`国王`）替换为受众能理解的具体承载（`the lion is the king of the jungle` / `狮子是丛林之王`）。
2. **模糊 → 明确**：模糊指代（`这个单词`、`它`）绑定到明确对象（`king`）。
3. **受众内化**：把年龄段/知识水平落到措辞与钩子选择上（不是加一行 `Audience: 6 years old`，而是真的选"狮子"这个孩子先备认知里的例子）。

### 2.3 讲法卡片（动态知识源，v0.2 核心变更）

字段沿用《讲法卡片_字段结构与种子库模板.md》，但**来源从固定种子库改为动态生长**：

- **冷启动**：`data/cards.json` 默认为空。用户提问时，AI 结合「预设画像 + 简单问题」生成 `card_top_n`（默认 5）张候选卡，每张带 `confidence`。
- **置信度分流**（`config.json` 的 `card_confidence_threshold`，默认 0.85）：
  - 最高置信度 ≥ 阈值 → `route=ai_auto`，自动采纳该卡；
  - 否则 → `route=select`，网页展示 top5 让用户选，选中后 `route=user_selected`。
- **关联**：每张入库卡都记录 `linked_profile`（受众/使用者画像）与 `linked_question`（原始问题），可追溯。
- **成熟期复用**：库内已有卡时，`card_store.pick_best` 按 `word/domain/age_band` 检索，命中（`route=library`）则直接复用，不再重新生成；未命中再走生成路径。
- `data/seed_cards.json` 仅保留为字段参考/历史示例，**不参与 v0.2 运行时**。

---

## 3. 总体架构

```
┌──────────────────────────────────────────────────────────────┐
│  浏览器网页端 (web/)                                          │
│  ①画像预设  ②提问(文本/语音WebSpeech/拍照)  ③结果对比  ④反馈(文本/拍照) │
└───────────────────────────┬──────────────────────────────────┘
                            │ HTTP JSON (标准库 http.server)
┌───────────────────────────▼──────────────────────────────────┐
│  本地服务 (server/)                                           │
│  app.py      路由 /api/* + 静态文件                            │
│  profiles.py 画像建模：出生年月→年龄，班级→学段，学历→表达风格       │
│  card_generator.py 冷启动AI生成候选卡 + 置信度分流(核心,v0.2)      │
│  card_store.py 动态卡片库：检索/入库/关联/去重/复用(v0.2)          │
│  engine.py   意图具象化引擎（注入卡片 → 具象化文本）               │
│  backends.py 内置AI：DeepSeek(默认) / OpenAI兼容 / Mock(显式)      │
│  storage.py  本地 JSON 持久化：画像/会话/反馈                    │
└───────┬───────────────────┬───────────────────┬───────────────┘
        │                   │                   │
┌───────▼──────┐   ┌────────▼────────┐   ┌──────▼──────────────┐
│ data/        │   │ 动态卡片库        │   │ tests/              │
│ profiles.json│   │ cards.json      │   │ test_set.json(输入)  │
│ sessions/    │   │ (AI生成/用户选用  │   │ results/(结果集)     │
│ uploads/     │   │  关联画像+问题)   │   │ run_tests.py        │
│ config.json  │   │                 │   │ (隔离临时库测试)      │
└──────────────┘   └─────────────────┘   └─────────────────────┘
```

### 3.1 请求链路（/api/ask，v0.2）

```
简单提问 + 画像ID/内联画像
   │
   ▼
[profiles.enrich]       画像 → 年龄段/学段/表达风格
   │
   ▼
[engine.parse]          解析槽位：目标概念、模糊指代、意图类型、领域
   │
   ├─ 非任务(寒暄) ────────────────► route=skip，原样返回，不生成卡
   │
   ▼
[card_store.pick_best]  库内检索（word/domain/age_band）
   │  └─ 命中(成熟期) ─► route=library，复用卡 → 具象化 → 答案
   │
   ▼ (库空/未命中 = 冷启动)
[card_generator]        AI 结合画像+问题生成 top5 候选卡（各带 confidence）
   │
   ├─ 最高置信度 ≥ 阈值 ─► route=ai_auto，自动采纳并入库 → 具象化 → 答案
   │
   └─ 否则 ─────────────► route=select，返回 top5 → 网页展示让用户选
                              │
                              ▼ 用户选卡 /api/cards/confirm
                         关联画像+问题入库(route=user_selected) → 具象化 → 答案
   │
   ▼
[engine.concretize(card)] 产出 ConcretizedIntent（原句/具象句/改动说明/证据/生成参数）
   │
   ▼
[backends.generate]       DeepSeek 生成答案
   │
   ▼
返回 { intent, answer, session_id, route } → 网页展示 → 反馈入库
```

**数据飞轮**：用得越多 → 入库卡越多 → `route=library` 复用率越高 → AI 生成开销与不确定性越低。

---

## 4. 模块设计

### 4.1 profiles.py · 画像建模

- `age_from_birth(birth_ym, now)`：由出生年月算周岁。
- `stage_from_grade(grade)`：班级/年级 → 学段（学龄前/低年级/中年级/高年级）与年龄段 label。
- `style_from_education(edu)`：学历 → 表达风格标签（如"口语化、常用具体名词"）。
- `enrich(profile)`：合并成 `EnrichedProfile`，含 `audience_age_band`（供种子库匹配）。

冲突处理：出生年月算出的年龄与班级不一致时，**以班级为准**并在 `warnings` 里提示（孩子可能留级/跳级，父母填写可能有误）。

### 4.2 card_generator.py + card_store.py · 动态卡片生成与库（v0.2 核心）

**card_generator.py**：
- `build_messages(enriched, question, detected, top_n)`：把**受众孩子画像**（年龄/学段/性别/兴趣倾向）+ 原问题 + 已识别槽位写进 prompt（**刻意不传 speaker 使用者信息**）。system 采用**两阶段指令**：①先按知识水平评估孩子熟悉的通用事物（举草原上的狮子、大象、去动物园等可观察例子）写入 `assessment`；②从评估出的通用事物里挑 `anchor` 做类比，严格禁止空泛人物形象与具体 IP。含【版权红线】明令列出禁用 IP 名单（狮子王/木法沙/艾莎/蜘蛛侠等）。同时强调"讲法完全以孩子认知为准 + 严格禁止长辈口吻类比"，性别仅软参考。v0.3.5 新增【抽象概念可视化铁律】：抽象称号/等级/比较概念必须在 `story_scene`/`teaching_beats` 给出看得见的标志物或动作（如狮子戴金王冠+动物行礼、冠军高举奖杯），禁止站位暗示。要求 AI 输出含 `assessment` 与 `cards` 的严格 JSON，每张卡含 `anchor`/`anchor_reason`/字段/`confidence`，明确"不确定就给低分"。
- `check_visual_marker(card)`：抽象称号概念缺可视化标志物/动作时返回告警文案（否则 None），作为 prompt 铁律的兜底、不改写卡片；`parse_cards` 与 `card_lab.generate_cards_for_item` 均接入并显式告警。
- `sanitize_ip(text)`：版权兜底净化，把具体 IP 角色/作品名替换为通用类别词（含重复括号/空书名号清理），返回命中列表。`parse_cards(raw)` 对卡片全文本字段、`parse_assessment` 对评估文本均调用它并显式告警（不静默放过）。评估文本经 `/api/ask` 与 `/api/cards/confirm` 返回并在前端展示（"先评估再生成"可见可解释）。
- `parse_cards(raw, top_n)`：容错解析（去 markdown 围栏、截取平衡 JSON、字段补全、置信度 clamp 到 [0,1]），失败写入 warnings，**不静默失败**。
- `decide(cards, threshold)`：置信度分流——最高 ≥ 阈值（默认 0.85）→ `mode=auto`；否则 → `mode=select` 返回 top5（默认 5）。
- `AICardGenerator`（真实 DeepSeek，经 `backends.chat_completion`）/ `MockCardGenerator`（确定性测试夹具，控制高低置信度）。
- `get_generator(cfg, force_mock)`：`force_mock` 或 `backend=mock` 时用 Mock。

**card_store.py**：
- `add_card(card, profile, question, source, confirmed, confidence)`：入库并写入 `linked_profile` + `linked_question`；按 `(word, domain, hook)` 去重（重复则 `used_count+1`）。
- `pick_best(word, domain, age_band, min_score)`：成熟期检索复用，只返回 `confirmed` 卡，打分 ≥ `min_score` 才命中，附 `match_reason`。
- `confirm_card` / `mark_used` / `brief` / `stats`：确认、记录复用、前端摘要、库状态（count/domains/stage）。
- 存储于 `data/cards.json`，原子写入。测试时 `run_tests.py` 把 `LIB_PATH` 指向隔离临时文件，绝不污染真实库。
- `delete_card(card_id)`（v0.3.7）：按 id 删除单张卡，原子写入；`card_id` 用白名单正则 `[A-Za-z0-9_-]{1,64}` 校验防路径越界，不存在或非法返回 None。与 `reset`（清空全库）区分：删除是单条、不可恢复，前端二次确认。回归测试 `tests/test_card_delete.py`。
- `update_card(card_id, fields)`（v0.3.8）：编辑入库卡字段，仅接受 `EDITABLE_FIELDS` 白名单（教学字段 + gen_params），元数据/关联信息不可改；列表字段（teaching_beats/prior_knowledge/age_band）支持换行或逗号字符串规范化为 list，confidence 钳制到 [0,1]；原子写入并写 `updated_at`。`card_lab` 对应提供 `get_staged_card` / `update_staged_card` / `delete_staged_card` 处理暂存卡（额外支持 audience_fit 规范化）。前端点击卡片进统一详情弹窗，保存/删除走 `POST /api/card/update|delete` 按 source 分流。回归测试 `tests/test_card_edit.py`（24 条）。

### 4.3 engine.py · 意图具象化引擎（核心）

关键：**确定性、可测试**。默认不依赖 LLM 做具象化（LLM 只负责最后生成答案）。

- `parse(question, enriched)`：正则 + 词典抽取
  - 目标概念：引号内内容 / "有关X" / 词典命中（国王→king 等）；
  - 模糊指代：`这个单词/它/这个东西` → 待绑定；
  - 意图类型：视频/图/讲解/翻译/出题；
  - 领域覆盖：画像 domain 与问题中"英文/语文"的一致性检查。
- `concretize(...)` → `ConcretizedIntent`，字段：

| 字段 | 说明 |
|---|---|
| `original` | 用户原句 |
| `detected` | 解析出的槽位（目标概念、指代、意图类型、领域） |
| `concretized` | 具象化后的自然语言意图（交给 AI 的 prompt） |
| `changes` | 改动列表：`{from, to, reason, source}` |
| `evidence` | 使用了哪张种子卡、匹配理由、先备认知 |
| `gen_params` | 可直接生成的参数（asset_type/style/duration 等，来自卡片） |
| `warnings` | 冲突/低置信度提示（不静默失败） |

- **零追问**：不反问用户；缺信息用画像默认值 + 卡片先备认知补齐，低置信度写进 `warnings`。
- **标志物特写**（v0.3.12）：**所有有画面的概念**在"画面"后追加"镜头重点"分句（不再限定抽象称号，杠杆/支点等原理概念同样覆盖），帮执行型视频模型把承载概念的物件/动作顶成焦点。concretized 只给**泛化引导**（"画面要有一个能体现这个概念的标志物的特写镜头，让它成为视觉焦点"），**不派生/不写死任何具体物件**——具体"拍什么的特写"交给 AI 在生成交付提示词时从 brief 画面里自行识别并写出（见 §4.4 规则 4/5）。

### 4.4 backends.py · 内置 AI

| 后端 | 说明 | 依赖 |
|---|---|---|
| `DeepSeekBackend`（默认） | 真实 AI。标准库 `urllib` 调 DeepSeek OpenAI 兼容 chat 接口（`https://api.deepseek.com/v1`，模型 `deepseek-chat`）。答案由 DeepSeek 生成 | 网络 + token |
| `OpenAIBackend`（可选） | 同上，改 base_url/model 走其它 OpenAI 兼容接口 | 网络 + token |
| `MockLLMBackend`（显式降级） | 用关联卡片字段拼教学答案。**仅在 `backend=mock` 或 `force_mock` 时启用** | 无 |

- **两类用途统一走 `_http_chat`**：`generate()` 生成答案；`chat_completion()` 供 `card_generator` 冷启动生成卡片。二者共用 token / 错误处理。
- **token 配置（不硬编码）**：`data/config.json` 的 `api_key`，或环境变量 `DEEPSEEK_API_KEY`；优先级 config > env。
- **不静默失败**：未配 token 时抛 `RuntimeError`，`/api/ask` 返回 `kind=unreachable`，页面显示"未配置 token"。
- **token 安全**：`GET /api/config` 返回脱敏值（`sk****xxxx`）；保存时掩码不覆盖真实 token。
- **卡片参数**：`card_confidence_threshold`（默认 0.85）、`card_top_n`（默认 5）、`card_gen_temperature`（默认 0.3），可在 config 调整。
- **答案讲解语言模式**（v0.3.1）：`build_answer_system(enriched)` / `build_answer_messages(intent, question, enriched)` 按画像 `answer_language` 生成两套 system prompt——`bilingual`（默认，中英结合，便于使用者理解）与 `english`（全英语，只用简单英语，利于孩子提高英语）。`profiles.normalize_answer_language` 做归一化（`en/english/全英语/全英文/英文`→`english`，空/非法→`bilingual`）。只影响答案生成，不影响卡片生成（`card_generator.build_messages` 不含语言模式）。`/api/ask` 各分支返回 `answer_language` 供前端展示。
- **学科门控**（v0.3.3）：`profiles.is_english_task(question, enriched, detected)` 判定问题是否英语类——优先问题文本（英语学习信号命中 / 非英语学科关键词命中），无明确信号回退画像 domain；`profiles.effective_answer_language(enriched, question, detected)` 据此决定**生效语言**：画像 english 但非英语学科 → 回落 bilingual（`downgraded=true` 且给出 `reason`）。`/api/ask` 与 `/api/cards/confirm` 用 `runtime_enriched={**enriched,"answer_language":生效语言}` 驱动 `backend.generate` 与 `_apply_delivery_language`，故回落学科不会触发生成英文答案/英文交付提示词。响应新增 `language_decision{configured,language,english_applied,downgraded,domain,reason}`，结果区显式展示回落原因。`lang` flow 断言门控后生效语言/判定学科/是否回落；`delivery` flow 断言 `english_delivery` 是否生成。设计动机："按钮不应无差别作用于所有学科，否则孩子知识没懂、语言也不懂"。
- **特写镜头交给 AI 识别**（v0.3.11）：`_DELIVERY_EN_SYSTEM` 规则 5 要求 AI 改写时，从 brief 的 Visual scene 里识别"能看得见地表示地位"的具体物件/动作，把它作为显式 `CLOSE-UP SHOT` + `FOCAL POINT` **写进输出的 Visual scene**（"WRITE IT INTO your Visual scene as an explicit CLOSE-UP SHOT"），从 brief 自己的画面里挑、不照抄固定词表（"do not copy any fixed word list"），不规定机距/发光/主导程度，给视频模型留自由度。兜底 `english_delivery_fallback` 无 AI 可用，改用泛化特写要求（"a clear marker of {word} as the FOCAL POINT"），不再用正则/词表挖具体物件（已删除 `derive_visual_marker`/`_MARKER_ZH_EN`/`_fallback_marker_en`）。
- **全英文交付提示词**（v0.3.2）：`english` 模式下，`app._apply_delivery_language(intent, question, enriched)` 在 `engine.concretize` 之后调用：`backends.build_delivery_messages` 构造改写 prompt（system 带 `LANGUAGE RULE` 英文语言锁、结构字段、版权/禁长辈/通用词红线），`backends.build_english_delivery_prompt` 调 AI 改写 → `contains_cjk` 汉字检测 → 命中则纠错重试 1 次 → 仍不合格或 AI 不可用则 `english_delivery_fallback` 确定性全英文模板兜底（不抛错、写 warning 不静默失败）。改写后 `intent.concretized` = 纯英文交付提示词（含 `Language rule / Audience / Goal / Anchor / Key sentence / Visual scene / Narration script / On-screen captions / Hard constraints`），`intent.concretized_zh` 保留原中文意图，`intent.delivery_language`、`intent.delivery_meta{method,has_cjk,attempts}` 供前端展示。`bilingual` 模式不触发改写。

### 4.5 storage.py · 本地持久化

- `profiles.json`：预设画像（父母填的）。
- `sessions/<id>.json`：每次提问的原句、具象化结果、答案、时间；v0.3.4 起额外保存 `domain` / `answer_language` / `language_decision`（门控决策），供历史回看。
- `feedback/<id>.json`：反馈（评分/文字/图片文件名），与 session 关联。
- 图片上传保存到 `data/uploads/`，文件名用时间戳+随机串，防覆盖。
- **历史查询 API**（v0.3.4）：`list_sessions(limit)` 按 `created_at` 倒序返回摘要（截断长意图/答案、带卡片 id、生效语言、是否回落），`get_session(sid)` 详情，`delete_session(sid)` / `clear_sessions()` 删除与清空。`_session_path(sid)` 用白名单正则 `^[A-Za-z0-9_-]{1,64}$` 做文件名安全校验，防路径越界；`session_id` 本身为时间戳+随机串。`tests/test_history.py` 用隔离目录回归以上能力，不污染真实会话。

### 4.6 card_lab.py · 卡片实验台（v0.3 核心）

对应网页「⑥ 卡片实验台」。设计动机：冷启动 / 数据飞轮依赖稳定的卡片来源，但不能让 AI 直接写入正式库——把**生成权**与**入库权**解耦，AI 只生成与审核，人工把关入库。

**四阶段流水线：**

1. **训练集**（`build_training_set`，23 条确定性模板）：每条 = 受众（年龄段 3-4~13-15 / 性别 / 兴趣）+ 一个简单问题，覆盖 9 学科。零 token、可重复生成。存 `data/lab_training_set.json`。
2. **AI 生成**（`generate_cards_for_item` / `generate_batch`）：真实 DeepSeek，为每条训练数据生成 2 张卡，刻意做成 **1 通用卡 + 1 受众专属卡**，各带 `audience_fit = {is_universal, age_bands, genders, interests, reason}`。年龄/兴趣取值来自 AI 生成的适配标签（`lab_labels.json`）作为取值域，避免自造标签。复用 `sanitize_ip` 做版权兜底。结果写 `data/lab_staging.json`（`status=staged`），**与正式库物理隔离**。单条失败显式记 `errors`，不静默失败。
3. **AI 统一审核**（`review_batch`）：AI 针对每张卡的「标注受众 + 关联问题」复核是否过难/过易/恰好，输出 `ai_review = {verdict: fit|too_hard|too_easy, difficulty_fit, issues, reason, suggestion}`，`status` 改为 `reviewed`。只写审核结论，不改卡片内容。
4. **人工确认**（`confirm_cards`）：**唯一入库通道**。只有明确传入的 `card_ids` 才经 `card_store.add_card` 写入正式库（`source=lab_confirmed`, `confirmed=True`），携带 `audience_fit` + `ai_review` + 关联问题/受众，可追溯。未确认卡绝不入库。

**隔离保证**：暂存区 `lab_staging.json` 与正式库 `cards.json` 分离；`confirm` 是二者间唯一桥梁；`reset` 只清暂存区。验证后需清理演示数据（移除 `source=lab_confirmed` 的卡）以恢复干净状态。

---

## 5. API 设计（HTTP JSON）

| 方法 | 路径 | 入参 | 返回 |
|---|---|---|---|
| GET | `/api/health` | — | 服务状态、当前后端、token 配置状态 |
| GET | `/api/profiles` | — | 画像列表 |
| POST | `/api/profiles` | profile 对象（含 `answer_language`） | 保存后的 profile（含 enrich 结果，回显 `answer_language`） |
| GET | `/api/seed-cards` | — | 旧种子卡摘要（仅参考，不参与运行时） |
| GET | `/api/cards` | — | 动态卡片库状态 + 全部卡片（含关联信息） |
| GET | `/api/card/detail` | `?source=library\|staging&id=` | 统一卡片详情（入库库 / 实验台暂存区） |
| POST | `/api/card/update` | `{source, card_id, fields}` | 编辑卡片可编辑字段（白名单）→ `{ok, card}` |
| POST | `/api/card/delete` | `{source, card_id}` | 统一删除（入库 / 暂存）→ `{ok, deleted, ...}` |
| POST | `/api/cards/confirm` | `{card, pending_id?, question?, profile_id?}` | 选卡入库 → `{intent, answer, route, cards_count}` |
| POST | `/api/cards/delete` | `{card_id}` | 删除单卡 → `{ok, deleted, word, stats}`；不存在 404、缺参 400 |
| POST | `/api/cards/reset` | — | 清空卡片库，回到冷启动 |
| POST | `/api/ask` | `{profile_id?, profile?, question, image?, force_mock?}` | 依置信度分流返回：`{route: library/ai_auto/fallback → intent+answer}` 或 `{route: select → need_selection, candidates, pending_id}`；各分支含 `answer_language` 与 `language_decision`，并将完整会话（含语言决策）写入历史 |
| POST | `/api/feedback` | `{session_id, rating, text, image?}` | `{ok}` |
| GET | `/api/sessions` | `?limit?` | 具象化意图历史列表（倒序摘要）：`{count, sessions[]}` |
| GET | `/api/sessions/{sid}` | — | 单条会话详情 `{session}`（含 intent/answer/language_decision） |
| POST | `/api/sessions/delete` | `{session_id}` | 删除单条历史 `{ok, deleted}` |
| POST | `/api/sessions/clear` | — | 清空全部历史 `{ok, cleared}` |
| GET/POST | `/api/config` | — / config 对象 | 当前配置（脱敏）/ 更新后配置 |
| POST | `/api/run-tests` | `{}` | 运行测试集，写结果集，返回 summary + cases |
| GET | `/api/lab/training-set` | — | 实验台训练集（受众+简单问题） |
| GET | `/api/lab/labels` | — | 实验台适配标签（AI 生成的年龄/兴趣取值域） |
| GET | `/api/lab/staging` | — | 暂存区卡片 + overview（不入库） |
| POST | `/api/labels/generate` | `{}` | AI 生成适配标签并缓存 |
| POST | `/api/lab/generate` | `{limit?}` | AI 为训练数据生成卡片（1 通用 + 1 专属），写入暂存区；返回 generated / warnings / errors |
| POST | `/api/lab/review` | `{card_ids?}` | AI 统一审核暂存卡，写 `ai_review`；返回 verdict_count / errors |
| POST | `/api/lab/confirm` | `{card_ids}` | **人工确认**后把勾选卡写入正式库；返回 confirmed / library_stats |
| POST | `/api/lab/reset` | `{}` | 清空暂存区（不影响正式库） |
| GET | `/` `/web/*` | — | 静态网页 |

错误处理统一为 `{"ok": false, "error": "...", "stage": "...", "kind": "not_found|invalid|unreachable|unknown"}`，**不静默失败**。

错误处理统一为 `{"ok": false, "error": "...", "stage": "...", "kind": "not_found|invalid|unknown"}`，**不静默失败**（延续 buganalyzer 的异常分类原则）。

---

## 6. 测试方案

### 6.1 测试集（`tests/test_set.json`，v2 流程驱动）

每条用例：`id / group / flow / profile / question / expect`。生成环节用确定性 `MockCardGenerator`（不消耗 token），卡片库用隔离临时文件（不污染 `data/cards.json`）。覆盖 10 种 flow：

1. `select`：冷启动低置信度 → 返回 top5、need_selection
2. `auto`：高置信度 → 自动采纳、置信度 ≥ 阈值
3. `concretize`：注入北极星卡（king）→ 断言具象化文本含 `The lion is the king of the jungle`、消解"这个单词"
4. `confirm`：选卡入库 → 断言关联画像 + 原始问题、confirmed、source
5. `reuse`：库内已有卡 → 断言命中并复用该卡
6. `fallback`：无卡（量子纠缠）→ 断言有 warnings、仍产出具象化文本
7. `parse`：非任务（你好）→ 断言 is_task=false、skipped
8. `prompt`：受众中心原则回归 → 断言 user prompt 不含使用者（爷爷）信息、system 禁止长辈类比、user 含孩子画像
9. `anchor`：知识水平锚点原则回归 → 断言 prompt 含"两步知识水平评估"、禁止空泛人物形象、性别软倾向进 system、性别进 user、含通用事物示例（草原上的狮子/去动物园看狮子）、system 列出版权禁用 IP、user 不含使用者
10. `copyright`：版权规避 + 受众具体化回归 → 断言 prompt 含版权红线与禁用 IP、`sanitize_ip` 替换掉木法沙/艾莎、具象化文本用具体人物（6岁的女孩）、不含抽象"受众"

### 6.2 结果集（`tests/results/result_latest.json`）

`run_tests.py` 逐条执行并断言，生成每条用例的 `flow / route / detected / concretized / changes / evidence / linked_profile / linked_question / warnings / 是否通过` + 汇总（通过数、flow 覆盖、失败项）。可命令行运行，也可由 `/api/run-tests` 触发。

**结果集是自动生成的产物**，用于直观对比"各条路径做了什么"，可作为演示与回归基线。

---

## 7. 验证指标（本阶段）

| 指标 | 目标 | 说明 |
|---|---|---|
| 链路可用 | 画像→提问→生成/复用卡→具象化→答案→反馈 全通 | 本地一键启动 |
| 冷启动分流正确 | 低置信度→select(top5)、高置信度→ai_auto | F01/F02 断言 |
| 关联可追溯 | 每张入库卡都有 linked_profile + linked_question | F04 断言 |
| 数据飞轮生效 | 库内已有相关卡时走 library 复用，不再生成 | F05 断言 |
| 具象化正确 | 北极星用例得到与示例一致的具体表达 | F03 断言 |
| 受众中心 | 卡片/答案以孩子认知为准，不含长辈口吻 | F08 断言 + 真实调用验证 |
| 知识水平锚点 | 先评估孩子熟悉的通用事物、锚点可观察、无空泛人物形象、性别软参考 | F09 断言 + 真实调用验证 |
| 版权规避 | 无具体 IP 角色/作品名（prompt 禁 + 兜底净化），受众写成具体人物 | F10 断言 + 真实调用验证（IP 零残留） |
| 不静默失败 | 无卡/冲突/无效输入都有 warnings 或明确错误 | F06/F07 + 异常分类 |
| 无 token 明确报错 | 未配 token 时返回 kind=unreachable，不静默降级 | 真实 DeepSeek 路径 |

---

## 8. 局限与后续

- 语音识别依赖浏览器 Web Speech API，部分环境/浏览器不可用 → 提供文字输入降级，不阻塞。
- 拍照暂不 OCR，作为附件留存供反馈（孩子作业照片）→ 后续可接轻量 OCR。
- Mock 生成器/答案是确定性夹具，仅用于测试与无 token 演示（`/api/ask` 传 `force_mock` 或 `backend=mock`）；真实效果需配 DeepSeek token，由 AI 现场生成卡片。
- **冷启动强依赖 token**：未配 token 时 AI 无法生成卡片，`/api/ask` 明确报 `unreachable`（不静默降级）。此时可用 `force_mock` 走演示流程。
- 置信度由 AI 自评，存在偏高风险；阈值（默认 0.85）需按真实数据校准。库中卡片目前靠用户选用逐步积累，冷早期 `select` 比例会偏高，这是数据飞轮的必经阶段。
- 视频/图片的真实生成未接入；本阶段只验证具象化文本 + 卡片结构（见分析报告 §6.4 实验设计）。

### 8.1 下个版本待办（v0.4）：按模型画像分层供给提示词
- **问题**：同一问题给下游视频 AI 的提示词，"一份提示词打天下"无法同时满足两类生成范式——实测：豆包（语义联想驱动）对简短提示词表现更好（自动把王冠渲染成高光焦点），SeeDance（指令执行驱动）对结构化具体提示词才达标（简版会漏掉王冠）。
- **方向（v0.4 实现，本版不改架构）**：引入"目标视频模型"画像维度，同一个具象化意图按模型分层产出两版提示词——`doubao` 类出留白创意型简版（受众+概念+强意象金句+一次"闪光金王冠"，不写分镜节拍），`seedance` 类出显式执行型结构版（视觉标志物前置、close-up/focal point、镜头+节拍结构化）；并把教学元指令（类比锚点/具象钩子/讲解节拍/迁移到人）从"画面描述"里剥离，视频模型只吃视觉块。配套做固定锚点措辞的单变量 A/B 评分矩阵。
- **本版先做的小优化（已交付）**：给 concretized 与英文交付提示词的抽象称号概念补上"标志物近距离特写 + 视觉焦点"字面约束（见 §4.3 / §4.4），让执行型模型也能把王冠顶成焦点，豆包类模型则继续自由发挥。

### 8.2 标志物特写：从称号专属到全量覆盖（v0.3.12，已交付）
- 用户反馈链：①给 SeeDance 的具体提示词写了"头戴金王冠"却按字面平铺、王冠不突出，豆包用简版反而自行渲染发光 → 补"特写 + 焦点"。②指出"镜头重点"是硬编码（写死"王冠/近距离/闪闪发光"）→ 改为从卡片派生 + 去强效果词。③指出正则派生有问题（只认预定义词表、二手挖词）→ 改为**由 AI 在交付提示词改写环节从 brief 画面自行识别并写出特写**，engine 正则派生完全移除。④换"杠杆原理"问题发现**没有特写** → 根因是三处 `称号/状态门控`（engine 的 `_is_title_card`、改写规则 5 的 `status/rank/superlative`、兜底的 `is_title` 正则）把非称号概念全挡在门外 → **彻底去掉门控，改为全量覆盖**。
- `engine.concretize`：删除 `_is_title_card`，**所有有画面的概念**无条件追加泛化"镜头重点"分句；仍**不派生/不写死任何具体物件**，拍什么交给 AI。
- `backends._DELIVERY_EN_SYSTEM` 规则 4/5 + Hard constraints：去掉 `status/rank/superlative`、`king/leader/champion` 限定，改为通用"画面必须给出承载概念的具体物件/动作（王冠、奖杯、跷跷板支点…），AI 改写时从 brief 画面识别并作为显式 `CLOSE-UP SHOT` + `FOCAL POINT` 写进 Visual scene"，保留"do not copy any fixed word list"、不规定机距/发光/主导程度。`english_delivery_fallback`：去掉 `is_title` 正则门控，所有概念统一给泛化特写"a clear marker of {word} as the FOCAL POINT"，仍零中文。
- 测试 `tests/test_visual_marker.py` 扩到 45 条：苹果由"不误加特写"改为"同样带镜头重点/兜底含 CLOSE-UP"，新增杠杆卡回归（concretized 带特写、交付 system 含 CLOSE-UP、兜底泛化特写纯英文）及"改写规则不再限定 status/rank"断言，ALL PASS；主测试 249/249；history/card_delete/card_edit 三套回归 ALL PASS。
- **设计取舍**：特写镜头的具体对象交给 AI（语义理解、能识别任意标志物），避开正则词表维护成本与漏召回；全量覆盖意味着连苹果等简单概念也会带一条"镜头重点"泛化引导（无副作用，只是镜头语言）；代价是兜底路径（无 token/AI 失败）只能给泛化特写要求，无法点名具体物件。

### 8.3 特写镜头字段化：由上游 AI 点名（v0.3.13，已交付）
- 用户反馈：`"镜头重点：画面要有一个能体现这个概念的标志物的特写镜头…"` 是 engine 里写死的笼统措辞，只判断 `story_scene` 是否存在；应让**上游 AI 生成卡片时**就提供一个"特写镜头"字段，描述重点事物的特写。
- 新增卡片字段 `close_up_shot`（特写镜头）：只写画面里最能一眼体现概念的那件标志物/关键动作的特写细节，不重复整幅画面、不写背景和陪衬角色；所有概念（不只称号类）必填。
  - `card_generator.CARD_FIELDS_NOTE` / `build_messages`（冷启动生成）与 `card_lab._GEN_SYSTEM`（实验台生成）：字段说明 + 【特写镜头字段·非常重要】+ 示例；实验台 AI 审核新增第 6 条审核项并把该字段带入审核输入。
  - `parse_cards` / `generate_cards_for_item`：`close_up_shot` 默认空串、纳入 `sanitize_ip` 版权净化；缺失时**显式告警**（不静默）。`MockCardGenerator`、`seed_cards.json` 同步补齐该字段。
  - 可编辑字段白名单：`card_store.EDITABLE_FIELDS`、`card_lab._STAGING_EDITABLE`、`card_store.brief`、前端 `CARD_EDIT_FIELDS`（详情弹窗可编辑）。
- `engine.concretize`：有 `close_up_shot` 时组装为 `镜头重点（特写镜头）：{close_up_shot}，把它作为视觉焦点，其余角色与背景作陪衬`（点名具体物件，不再出现"能体现这个概念的标志物"笼统措辞），`evidence.close_up_shot` 记录该字段；旧卡/漏字段才回退原泛化句并追加 warning。
- `backends` 英文交付提示词：`build_delivery_messages` 增加 `Close-up shot field` 行（原样带入 `close_up_shot`）；`_DELIVERY_EN_SYSTEM` 规则 5 改为**优先翻译并采用 brief 给出的特写描述**，仅在 brief 完全没有特写描述时才自行从画面识别；`english_delivery_fallback` 在 `close_up_shot` 本身已是英文时直接点名，否则维持泛化 CLOSE-UP。
- 测试 `tests/test_visual_marker.py` 新增第 8 节 22 条断言（提示词字段、parse 保留/净化/缺字段告警、Mock 产出、engine 点名/兜底/告警/evidence、交付 user/system/兜底），63 PASS / 1 FAIL（唯一 FAIL 为预存数据问题：`data/cards.json` 当前为空，找不到 g624a6f95，与本次改动无关）；card_edit / card_delete / history 回归 ALL PASS。
