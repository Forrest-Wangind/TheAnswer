# 意图具象化引擎 · 本地验证原型 v0.2

把"简单表达"翻译成"受众适配的、具体可执行的意图"，再交给内置 AI 生成答案。

**v0.2 核心变更：讲法卡片不再写死。** 冷启动时卡片库为空，由 AI 结合「预设画像 + 简单问题」现场生成候选卡；置信度高的自动采纳，低的展示 top5 让用户选；选中的卡**关联画像与原始问题入库**。库积累后，新问题优先检索复用已有卡，形成数据飞轮。

> 零第三方依赖：Python 3 标准库 + 原生 HTML/CSS/JS。无需 pip install。
> **内置 AI 默认真实 DeepSeek**（需配置 token）；未配置时明确报错（可用 `force_mock` 走演示），不静默降级。

---

## 1. 一键启动

```bash
cd intention_engine
python3 run.py            # 默认 http://127.0.0.1:8849
# 或指定端口：python3 run.py --port 8850
```

浏览器打开 <http://127.0.0.1:8849>。

### 配置 DeepSeek token（真实生成卡片与答案需要）

```bash
export DEEPSEEK_API_KEY="sk-你的token"     # 方式 A：环境变量（推荐，不落盘）
```
或方式 B：编辑 `data/config.json`，填 `"api_key": "sk-你的token"`。

页面顶部显示"✓ token 已配置"即就绪。可选模型 `deepseek-chat` / `deepseek-reasoner`。
**没有 token 也能演示**：在网页"提问"页无 token 时会报 unreachable；可在 API 请求里加 `force_mock:true`，或用命令行单元验证（见 §3）。

## 2. 七步使用流程（含卡片库、实验台与历史）

1. **画像预设**：填受众（孩子：出生年月+班级+**性别**）、使用者（爷爷：出生年月+学历）、领域、**答案讲解语言**（中英结合 / 全英语），保存。显示具象化画像、兴趣倾向（性别软参考）与冲突告警。已保存画像列表每项支持 **选用 / 编辑 / 删除**（编辑会回填表单并更新原画像，删除需二次确认）。
   - **答案讲解语言**（v0.3.1，画像里可切换）：`中英结合`（默认，讲解以中文为主+英文对照，父母/长辈更容易看懂和辅导）；`全英语`（整段答案只用简单英语，贴合孩子水平，利于孩子提高英语）。该设置存于画像 `answer_language`，内置 AI 据此切换答案 system prompt（`bilingual` → 中英结合规则，`english` → 全英语规则）；**全英语模式下还会把「具象化意图」改写成纯英文交付提示词（带语言锁、零中文校验、失败回退英文模板），供外部视频/图片 AI 直接使用**；卡片生成不受其影响。兼容写法归一：`en/english/全英语/全英文/英文` → `english`，其余/空 → `bilingual`。
   - **学科门控**（v0.3.3）：全英语**只对英语类问题生效**。判定优先看问题文本（含"英语/英文/english/单词"等学习信号，或命中的非英语学科关键词如分数/成语/杠杆），无明确信号时回退画像领域。数学、语文、物理等非英语问题即便画像选了全英语，也会自动回落为 `bilingual`，避免孩子"知识没懂、语言也不懂"。决策结果（`configured/language/downgraded/domain/reason`）写入响应的 `language_decision`，结果区显式展示回落原因；`lang`/`delivery` 两条 flow 均按门控后的**生效语言**断言。
2. **提问 & 具象化**：选画像，文字 / 🎤语音 / 📷拍照输入简单需求，点生成。引擎先查卡片库；库空则调 AI 生成候选卡并按置信度分流：
   - **高置信度** → 自动采纳，直接出结果（结果区标 `AI生成·自动采纳`）；
   - **低置信度** → 弹出 top5 候选卡，父母挑一张（结果区标 `用户选用入库`）；
   - **库内已有相关卡** → 直接复用（结果区标 `库内复用`）。
3. **结果对比**：并排显示原始表达 vs 具象化意图，下方改动说明、置信度、来源、AI 答案。
4. **反馈**：评分 + 作业照片 + 文字，关联会话入库。
5. **卡片库**：查看所有入库卡及其**关联画像与原始问题**；可刷新、**单卡删除**（v0.3.7，二次确认，不可恢复）或清空回到冷启动。**点击任意卡片进入详情弹窗**（v0.3.8，入库库与实验台暂存区通用）：全部字段可见，核心教学字段（词/钩子/锚点/短句/画面/节拍/年龄段/置信度/生成参数）可编辑保存；暂存卡额外可改受众适配度；元数据与关联信息只读，保存走白名单、二次确认删除。
6. **卡片实验台**：一条安全的批量扩卡流水线——训练集（受众=年龄段/性别/兴趣 + 简单问题）→ 真实 AI 生成（每张标注受众适配度，含通用卡 + 受众专属卡，**只进暂存区不入库**）→ AI 统一审核（过难/过易/恰好 + 问题 + 建议）→ **人工勾选确认后才入库**。详见 §3.1。
7. **具象化意图历史**（v0.3.4）：每次生成答案后自动把完整会话写入本地 `data/sessions/*.json`（原问题、具象化意图、改动说明、命中卡片、证据、答案、语言决策）。历史页按时间倒序列出，支持按问题/意图文本搜索、查看详情（含全英文模式的英文交付提示词与原始中文意图）、复制意图/答案、单条删除与清空全部（均二次确认）。API：`GET /api/sessions`（列表摘要）、`GET /api/sessions/{sid}`（详情）、`POST /api/sessions/delete`、`POST /api/sessions/clear`。`session_id` 做文件名安全校验，防路径越界。存储层回归测试 `tests/test_history.py`。

> 另有 **测试集 & 结果** 页可运行测试生成结果集（见 §3）。

### 北极星示例（需求里的例子）

- 画像：孩子 2020-06 / 幼儿园大班；爷爷小学；英语
- 输入：`生成一段有关"国王"的英文视频介绍，让6岁的孩子理解这个单词的意思`
- 具象化：`...用这句具体的话：'The lion is the king of the jungle.'...具象钩子：狮子是丛林之王...`
- 改动：`国王 → The lion is the king of the jungle`（抽象→具体，类比映射）；`这个单词 → king`（指代消解）

## 3. 测试集与结果集

```bash
python3 tests/run_tests.py
# 249/249 PASS，结果写入 tests/results/result_latest.json
# 历史功能回归：python3 tests/test_history.py（隔离目录，ALL PASS）
# 单卡删除回归：python3 tests/test_card_delete.py（隔离库，ALL PASS）
# 卡片详情/编辑回归：python3 tests/test_card_edit.py（隔离库，ALL PASS）
# 可视化标志物 + 特写重点回归：python3 tests/test_visual_marker.py（63 PASS + 1 预存数据 FAIL，含 close_up_shot 字段链路回归）
```

- **测试集** `tests/test_set.json`（v7，249 条 = v6 的 246 条 + 学科门控 3 条，12 种 flow）：`select`（冷启动低置信度→top5）、`auto`（高置信度自动采纳）、`concretize`（指定卡具象化质量）、`confirm`（选卡入库验证关联）、`reuse`（库内复用）、`fallback`（无卡兜底）、`parse`（非任务跳过）、`prompt`（受众中心原则）、`anchor`（知识水平锚点原则）、`copyright`（版权规避 + 受众具体化）、`lang`（v5 新增，v7 增强：答案讲解语言按学科门控后的**生效语言**断言——英语问题 english 生效、非英语问题回落 bilingual，并断言判定学科/是否回落）、`delivery`（v6 新增，v7 增强：仅英语类问题生成全英文交付提示词——英文语言锁/旁白结构/零中文兜底模板/汉字检测）。
- **覆盖维度**：
  - 年龄段 7 档：3-4 / 4-5 / 5-6 / 7-8 / 9-10 / 11-12 / 13-15，学段覆盖学龄前/小学/中学。
  - 性别：男 / 女 / 未指定（画像含 gender 时断言 `expect_gender`）。
  - 学科 10 类：英语、语文、数学、物理、化学、生物、地理、历史、科学、生活常识（用例 `subject` 标签独立于引擎 `domain`）。
  - 知识点：不局限单词，含成语/古诗/修辞/公式定理/科学概念/自然现象/生活常识。
  - **场景化英语**（v4 新增，114 条）：参考不同年级英语教学，40 个交际场景——问候、天气、自我介绍、礼貌用语、告别、年龄、颜色、数字、动物、食物、购物、问路、方位、时间、星期、喜好、身体、情感、家庭、能力、请求、存在、季节、日常等；覆盖幼儿园大班~初一。用例 `group` 标注场景+年级，结果集 `scene_category` 可统计。
  - 通用画像断言 `expect_age_band` / `expect_stage` / `expect_gender`，让覆盖可被结果集自证。
- **隔离性**：生成/答案用确定性 MockCardGenerator（不消耗 token），卡片库指向隔离临时文件（**不污染 `data/cards.json`**）。
- **结果集** `tests/results/result_latest.json`：每条含 flow / flow_desc / id_desc / subject / scene_category / route / detected / concretized / evidence / assertions（逐条断言的期望/实际/是否通过）/ assert_count / used_card / 关联信息 / warnings / pass；汇总含 flow / 学科 / 年龄段 / 性别 / 场景类别覆盖统计，以及 `card_match_rate` + `card_match_def`（讲法卡命中率及口径）、`pass_def`、`id_prefix_def`、`flow_desc`。可由网页"测试"页或 `/api/run-tests` 触发生成。
- **结果可读性**（v4.1）：测试页顶部有「先看这里」说明，解释 PASS 依据、编号规则、命中率口径；逐条结果可展开看断言明细，支持按流程/结果/关键词筛选，不再出现 undefined。

最新结果：**246/246 通过**，覆盖全部 12 种 flow；讲法卡命中率 57.8%（108/187，其余 79 条为规则兜底）。

> 修复记录：新增用例暴露了 `profiles.stage_from_grade` 的子串匹配 bug——`初中一年级` 先命中 `一年级` 被误判为 6-7 学段。已调整 `_GRADE_BANDS` 顺序（中学/高学段优先）修复，13-15 覆盖现已正确。

## 3.1 卡片实验台（v0.3 · 批量生成 → 审核 → 人工确认）

对应网页「⑥ 卡片实验台」，核心是**把 AI 的生成能力与入库权限解耦**：AI 负责生成与审核，人工握有最终入库权。

- **训练集** `data/lab_training_set.json`（23 条）：每条 = 受众（年龄段 3-4~13-15 / 性别 男·女·未指定 / 兴趣）+ 一个简单问题，覆盖 9 学科。确定性生成，零 token。
- **适配标签** `data/lab_labels.json`：AI 生成一组通用年龄段/兴趣标签，作为卡片 `audience_fit` 的取值域（避免 AI 自造标签）。
- **AI 生成** `POST /api/lab/generate`：调用真实 DeepSeek，为每条训练数据生成 2 张卡——刻意做成 **1 张通用卡 + 1 张受众专属卡**，各带 `audience_fit`（`is_universal` / `age_bands` / `genders` / `interests` / `reason`）。结果写入**独立暂存区** `data/lab_staging.json`，**绝不进正式库 `data/cards.json`**。单条失败显式记入 `errors`，不静默失败。
- **AI 统一审核** `POST /api/lab/review`：AI 对每张卡针对「它标注的受众 + 问题」复核，输出 `verdict`（`fit` 恰好 / `too_hard` 偏难 / `too_easy` 过易）、`difficulty_fit`、`issues`、`reason`、`suggestion`；只写卡片的 `ai_review` 字段，不改内容。
- **人工确认入库** `POST /api/lab/confirm {"card_ids":[...]}`：**只有被明确勾选的卡**才经 `card_store.add_card` 写入正式库（`source=lab_confirmed`），携带适配度与审核结论，可追溯。默认一张都不勾选。
- **隔离保证**：暂存区 `lab_staging.json` 与正式库 `cards.json` 物理隔离；`confirm` 是唯一入库通道。`POST /api/lab/reset` 只清暂存区，不影响正式库。
- 只读接口：`GET /api/lab/training-set`、`GET /api/lab/labels`、`GET /api/lab/staging`。

> 端到端验证（真实 DeepSeek，limit=2）：生成 4 张（2 通用 + 2 专属），审核 3 恰好 / 1 偏难（AI 准确指出通用卡锚点与"汽车兴趣男孩"不匹配），人工确认 3 张入库后正式库 4→7、偏难卡未入。验证后已清理演示数据，交付时正式库恢复 4 张、暂存区为空。

## 4. 后端说明

- **默认真实 AI**：`backend=deepseek`。卡片生成（`chat_completion`）与答案生成（`generate`）都走 DeepSeek；具象化文本由本地引擎基于选中卡片确定性拼装（设计核心，避免 LLM 自由发挥导致不可控）。
- **未配 token**：`/api/ask` 返回 `kind=unreachable`，页面提示，**不静默降级**。此时可 `force_mock` 演示。
- **卡片参数**（`data/config.json` 可调）：`card_confidence_threshold`（默认 0.85）、`card_top_n`（默认 5）、`card_gen_temperature`（默认 0.3）。
- **切换 OpenAI 兼容接口**：`{"backend":"openai","openai_base_url":"https://...","openai_model":"..."}` + `OPENAI_API_KEY`。
- **离线降级（显式）**：`{"backend":"mock"}` 或请求带 `force_mock:true`，用确定性模板演示。
- **token 安全**：`/api/config` 返回脱敏 token（`sk****xxxx`）；代码不硬编码。

REST 端点：`GET /api/cards`、`GET /api/card/detail?source=library|staging&id=`（统一详情）、`POST /api/card/update`、`POST /api/card/delete`（统一编辑/删除，按 source 分流）、`POST /api/cards/confirm`、`POST /api/cards/delete`（单卡删除）、`POST /api/cards/reset`、`POST /api/ask`（分流）、`GET|POST /api/config`、`POST /api/run-tests`；卡片实验台 `GET /api/lab/{training-set,labels,staging}`、`POST /api/labels/generate`、`POST /api/lab/{generate,review,confirm,reset}`。详见 `DESIGN.md` §5。

## 5. 目录结构

```
intention_engine/
├── DESIGN.md                 系统设计文档（v0.2）
├── README.md                 本文件
├── run.py                    启动入口
├── server/
│   ├── app.py                HTTP 路由 + 静态文件（ask 分流 / cards 端点）
│   ├── profiles.py           画像建模
│   ├── card_generator.py     ★ 冷启动 AI 生成候选卡 + 置信度分流（v0.2）
│   ├── card_store.py         ★ 动态卡片库：检索/入库/关联/去重/复用/单卡删除（v0.2/v0.3.7）
│   ├── engine.py             ★ 具象化引擎（parse / concretize(card)）
│   ├── seed_library.py       领域识别/年龄段工具（旧种子卡仅参考）
│   ├── backends.py           DeepSeek / OpenAI 兼容 / Mock（统一 _http_chat）
│   ├── card_lab.py           ★ 卡片实验台：训练集→AI生成→暂存→AI审核→人工入库（v0.3）
│   └── storage.py            本地 JSON 持久化（画像/会话/反馈/图片；★ 历史 list/delete/clear v0.3.4）
├── web/                      网页端：画像/提问+卡片选择/反馈/卡片库/测试/卡片实验台/具象化意图历史
├── data/
│   ├── cards.json            ★ 动态卡片库（冷启动默认为空，v0.2）
│   ├── lab_training_set.json ★ 实验台训练集（23 条，v0.3）
│   ├── lab_labels.json       ★ 实验台适配标签（AI 生成，v0.3）
│   ├── lab_staging.json      ★ 实验台暂存区（与正式库隔离，v0.3）
│   ├── seed_cards.json       旧种子卡（仅字段参考，不参与运行时）
│   ├── profiles.json         运行时：预设画像
│   ├── sessions/ feedback/ uploads/   运行时数据
│   └── config.json           后端 + 卡片生成配置
└── tests/
    ├── test_set.json         v7 流程驱动测试集（249 条，含学科/年龄/性别/场景化英语/学科门控覆盖）
    ├── run_tests.py          测试运行器（隔离临时库）
    ├── test_history.py       ★ 具象化意图历史回归（隔离 sessions 目录）
    ├── test_visual_marker.py ★ 抽象概念可视化告警回归（提示词+检测+g624a6f95 识别）
    ├── test_card_delete.py   ★ 单卡删除回归（隔离库：存在/不存在/非法id/原子性）
    ├── test_card_edit.py     ★ 卡片详情/编辑回归（入库+暂存：白名单/数组规范化/适配度）
    └── results/result_latest.json  结果集（自动生成）
```

## 6. 设计原则与边界

- **不静默失败**：无卡/冲突/无效输入有 warnings，未配 token 返回 unreachable（kind: not_found/unreachable/invalid/unknown）。
- **受众中心**：讲法完全以受众孩子（非使用者长辈）的认知为准；卡片生成 prompt 不传使用者信息，禁止长辈口吻类比（见 DESIGN.md §2.1）。
- **知识水平锚点**：AI 先按知识水平评估孩子熟悉的通用事物（草原上的狮子、大象、恐龙、去动物园看狮子等可观察事物），再挑一个做类比锚点；禁止"玩具城堡里的小人儿"这类空泛人物形象。性别仅作初始兴趣倾向软参考（男偏英雄/女偏公主），未指定则不臆断（见 DESIGN.md §2.1、F09）。
- **抽象概念可视化**（v0.3.5 / v0.3.6）：针对卡片 g624a6f95"狮子是百兽之王却只写站在高处、小动物围观"导致孩子难理解的问题，卡片生成 prompt（`card_generator.build_messages` 与 `card_lab._GEN_SYSTEM`）新增【抽象概念可视化铁律】——凡抽象身份/地位/等级/比较概念（王/国王/king/冠军/最厉害），`story_scene` 与 `teaching_beats` 必须给出**看得见的标志物或动作**（如狮子戴金王冠+小动物行礼、冠军高举奖杯），禁止只用站位暗示或空话；`story_scene` 字段说明同步强化。`check_visual_marker` 作兜底告警：命中抽象称号但缺标志物时显式告警（不静默放行），补上王冠/奖杯等标志物则不告警。**v0.3.6 修复"重新生成仍无王冠"**：根因是 library 命中的是**存量旧卡 g624a6f95** 本身画面没王冠（生成提示词只影响新卡）——已直接把该卡 anchor/story_scene/teaching_beats 修正为"戴金王冠+围拢行礼"；并在交付提示词改写规则（`backends._DELIVERY_EN_SYSTEM` 与 `english_delivery_fallback` 兜底模板）加双保险：称号概念的 Visual scene/captions 必须含 crown/bowing/trophy，禁止站位暗示。回归测试 `tests/test_visual_marker.py`（13 条断言，含 g624a6f95 修复后防倒退）。
- **版权规避**：一律用通用类别词，禁用任何具体 IP 角色/作品名（狮子王、木法沙、艾莎、蜘蛛侠、小猪佩奇等）；即使 AI 违规输出，`sanitize_ip` 兜底替换为通用词并告警。说"狮子"不说"木法沙"，说"公主"不说"艾莎"（见 DESIGN.md §2.1、F10）。
- **受众具体化**：具象化意图写具体人物（"6岁的孩子" / 结合性别"6岁的女孩"），不写抽象的"受众"（见 F10）。
- **答案讲解语言可配置**（v0.3.1）：画像的 `answer_language` 决定内置 AI 答案的讲解语言——`bilingual`（默认，中英结合，便于使用者理解）或 `english`（全英语，利于孩子提高英语）。
- **全英文交付提示词**（v0.3.2）：`english` 模式下「具象化意图」会被改写为纯英文交付提示词（Language rule 语言锁 + Audience/Goal/Anchor/Key sentence/Visual scene/Narration script/On-screen captions + 结尾硬约束），可直接复制给外部视频/图片 AI；改写结果做汉字检测，命中则纠错重试 1 次，仍不合格回退确定性全英文模板（结果区显示 method / 尝试次数 / 汉字检查，并可展开原始中文意图）；`bilingual` 模式保持原中文意图。不影响讲法卡生成/卡片库（见 DESIGN.md §4.4、lang flow、delivery flow）。
- **学科门控**（v0.3.3）：全英语仅在英语类问题生效；非英语学科（数学/语文/物理等）自动回落中英结合，回落原因写入 `language_decision.reason` 并在结果区显示。此为对"按钮是否应仅限英语"的落地答复。
- **零追问**：缺信息用画像 + 卡片先备认知补齐，不反问用户（面向老年人硬约束）；低置信度用"给选项"代替"追问"。
- **关联可追溯**：每张卡记录生成时的画像与原始问题。
- **数据飞轮**：库越大 → 复用越多 → 生成开销与不确定性越低。
- **不具象化闲聊**："你好""谢谢"原样返回，避免噪音。
- **语音/拍照为轻量输入**：语音用浏览器 Web Speech API（可降级文字）；拍照作附件留存，暂不 OCR。
- 本阶段只验证文本具象化与卡片结构，不接视频/图片真实生成、账号与云端。

详见 `DESIGN.md`。
