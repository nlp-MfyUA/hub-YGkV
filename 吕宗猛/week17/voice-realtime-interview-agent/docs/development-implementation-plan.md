# voice-realtime-interview-agent 全量优化与功能升级开发实施计划

> 编制日期：2026-12-10  
> 目标仓库：`e:\Projects\AI\八斗学院\hub-YGkV\吕宗猛\week17\voice-realtime-interview-agent`  
> 状态：主人已确认全量实施。Phase 0–5 的实际改动按阶段记录在项目根 `AGENTS.md`。本文保留设计和验收目标，厂商链路时延以真实账号联调为准。

---

## 一、目标、约束与风险总览

### 1.1 实施目标
本次升级将全部已识别的**缺陷修复、安全加固、底层可靠性升级**与**产品功能闭环**统一纳入，分 6 个可独立验收、可独立回滚的 Phase 落地：

1. **安全与故障止血**：修复前端未定义函数崩溃与麦克风死锁；收口 `ACCESS_SIGN` 全链路鉴权；消除请求体绕过与异常泄露。
2. **后端底座与传输稳固**：SSE 异步化防线程池饿死；会话关闭强制唤醒阻塞读线程；用 `websockets` 库替换手写残缺 RFC6455 客户端；补齐豆包 `usage` 采集。
3. **数据与评估链路补齐**：打通图片简历/岗位截图向语音面试与 JEV 的文本传递；修复 JEV 失败锁死缓存、加退避重试与并发分批；增加 ASR 术语容错与极短通话保护；统一五档标尺。
4. **音频与面试前/中体验升级**：修复 `MediaSourcePlayer` 并发竞态与 URL 泄漏、迁至 `AudioWorklet` + 分数相位重采样；开放方案预览/编辑/盲测/风格选择与复用；增加进度/倒计时、真正暂停/恢复与文字代码辅助框。
5. **盘中异步打分 + 盘后岗位建议闭环**：面试中旁路异步 JEV 进度与暂定分（配沉浸模式开关 + 终局校准）；面试后两段式报告（JEV 秒出分 + LLM 锚定分数生成针对性岗位备战建议）。
6. **复练与成长体系**：薄弱题一键定向二刷、历史记录筛选/删除/重评/同岗位五维趋势对比、可选录音回放。

### 1.2 核心架构约束（保持不破）
- **分层边界**：严格沿用 `router → service → agent (+ api/doubao, agent/base) → storage` 与 `models/` 统一契约；`agent/` 目录名不可改为 `agents/`（与 OpenAI Agents SDK 冲突）。
- **信息隔离红线**：`expected_points`（私密回答要点）绝不注入实时语音面试官的系统提示词；简历/JD 不落 `localStorage`；API Key 永不落归档文件。
- **评分权威性红线**：所有结构化分数与回答状态仅由阿里云 JEV `decision-model` 给出；LLM 仅做**出题、图片文本抽取、基于 JEV 锚定结果的定性建议**，绝不替代 JEV 打分、绝不输出录用/淘汰结论、绝不依据敏感个人属性评价。
- **兼容性**：兼容 `/` 与 `/voice-interview/` 双前缀挂载；兼容读取 `data/` 中既有的 7 份旧归档文件（缺少新字段时优雅降级）。

### 1.3 主要风险与缓解策略
| 风险项 | 影响 | 缓解与回滚策略 |
|---|---|---|
| 替换 `MinimalWebSocketClient` 为 `websockets` 可能影响豆包握手 Header 或事件循环交互 | 无法建连或音频卡顿 | 保留协议适配测试；Phase 1 单独提交，出问题可单 commit 回滚至原客户端 |
| 盘中异步 JEV 调用过于频繁增加成本或触发 DashScope 429 | 盘中评价失败甚至影响盘后 | 短应答过滤（<15 字跳过）+ 单会话单并发槽 + 防抖合并最新快照 + 仅对未定型题目发请求 |
| `AudioWorklet` 在非 HTTPS 非 localhost 环境下不可用 | 部分局域网 HTTP 访问无法录音 | 自动检测 `audioWorklet` 可用性，不可用时透明回退至 `ScriptProcessor` |
| 盘后 LLM 建议生成耗时长（5–15s）或失败 | 拖慢报告页打开 | 两段式异步加载：`/api/extract` 1–2s 先出 JEV 报告，`/api/advice` 异步补充建议，失败不影响分数展示 |
| 新增历史删除与方案编辑接口引入越权或误删 | 误删本地面试档案 | 删除前前端二次确认；后端复用 `SessionArchive` ID 校验 + `exclusive()` 锁，并支持软删除/移入 `.trash` 或确认后物理删除 |

---

## 二、实施前的 5 项确认记录

以下为原计划列出的选项。主人已确认按推荐方案全量实施。

1. **放开 `CLAUDE.md` 的「盘后不调文本模型」约定**：确认允许在 JEV 打分之后调用一次结构化 LLM 生成「岗位针对性建议」（严禁改分、严禁给录用结论），并同步更新 `CLAUDE.md`？（推荐：**同意**）
2. **盘中异步打分的默认视图**：默认开启「沉浸模式（仅展示题目覆盖进度与状态，隐藏具体分数，可手动切开看暂定分）」，还是默认直接实时展示每题暂定分？（推荐：**默认沉浸模式 + 一键展开分数**）
3. **同一份方案的重复练习归档方式**：从已有方案再次开练时，采用「克隆准备资料到新的 `session_id` 归档目录（保留历次完整记录）」，还是覆盖原目录？（推荐：**克隆新归档目录**）
4. **本地录音回放存储策略**（默认关闭）：若用户主动开启录音回放，选择「仅存浏览器本地（不落服务端磁盘）」，还是「写入 `data/<session_id>/candidate_audio.webm` 以便历史记录跨刷新回听」？（推荐：**写入本地归档目录，默认关闭开关并在 UI 明示**）
5. **执行范围与验收节奏**：按 Phase 0 → Phase 5 顺序逐阶段实施、每阶段交付验证报告后再进下一阶段，还是先只做其中部分 Phase？（推荐：**全量纳入，按 Phase 逐段验收**）

---

## 三、分阶段实施路线图

```mermaid
flowchart LR
  P0["Phase 0: 基线与测试脚手架"] --> P1["Phase 1: P0 止血与后端底座"]
  P1 --> P2["Phase 2: 数据链路与 JEV 引擎"]
  P2 --> P3["Phase 3: 音频升级与面试前/中体验"]
  P3 --> P4["Phase 4: 盘中异步打分与盘后岗位建议"]
  P4 --> P5["Phase 5: 定向二刷与跨场成长"]
```

---

### Phase 0：基线保护与测试脚手架

**目标**：在不改动业务行为的前提下建立自动化回归测试网与备份基线，保证后续 5 个 Phase 改完即可验证。

- **改动清单**：
  1. 新建 `requirements-dev.txt`（`pytest`、`httpx`、`pytest-asyncio`），确认当前虚拟环境可运行 `pytest`。
  2. 新建 `tests/` 目录与基础单测：
     - `tests/test_documents.py`：TXT/MD/DOCX/PDF 解析与 8 MB / 非法格式校验。
     - `tests/test_archive.py`：原子写、路径穿越拒绝、旧归档兼容读取。
     - `tests/test_prompt_isolation.py`：断言 `build_instructions()` 输出中绝不包含 `expected_points`。
     - `tests/test_jev_scoring.py`：五档归一化、分批切分（≤16 项/批）、缺维重归一逻辑。
  3. 对当前 `git status` 做基线核对（建议单独切开发分支如 `feat/v2-upgrade`，随时可 `git checkout` 回滚）。
- **验收标准**：`pytest` 全绿，且不影响 `python3 main_server.py` 启动与现有页面加载。

---

### Phase 1：P0 止血、安全收口与后端并发底座

**目标**：消除线上崩溃风险、补齐鉴权漏洞、修复长连接线程耗尽与协议缺陷。

#### 1.1 前端 P0 修复
- 文件：[static/js/app.js](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/static/js/app.js)
  - 新增 `micError(err)`：按 `err.name`（`NotAllowedError`、`NotFoundError`、`NotReadableError`、非安全上下文）返回明确中文提示。
  - 修复 `els.recordBtn` 点击逻辑：当 `!audio.isRecording()` 且 `sessionId` 有效时，重新尝试 `audio.startRecording()` 并在成功后自动解除上行静音，打破死锁。

#### 1.2 全链路鉴权与请求边界加固
- 文件：[config.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/config.py)、[router/app.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/router/app.py)、[router/session.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/router/session.py)
  - `config.py`：抽出 `access_sign()` 统一走 `_setting("ACCESS_SIGN")`；新增 `_int_setting(name, default, min_value)` 避免空字符串触发 `int("")` 异常；增加 `validate_runtime_config()` 在启动时输出缺失关键配置告警（不阻断只看历史记录）。
  - `router/app.py`：
    - 重写 `enforce_access_sign`：当配置了 `ACCESS_SIGN` 时，覆盖 **全部 HTTP 方法（GET/POST/DELETE）及 `/api/events`**（仅放行 `/`、`/voice-interview` 重定向及带有效 `?sign=` 的首次跳转种 cookie）；API 未授权返回 `403 JSON` 而非 HTML。
    - `router/session.py` `/api/audio/ws` 握手前校验 `_sign` cookie，不合法直接 `close(code=4403)`。
    - 加固 `enforce_body_limit`：对无 `content-length` 的 `chunked` 请求按流式累加字节数超 32 MB 直接拒绝 `413`。
    - `unexpected_error` 500 处理器脱敏：服务端用 `logging` 记录完整堆栈，响应仅返回通用错误文案 + `error_id`。

#### 1.3 异步 SSE、会话安全回收与存储内存防泄漏
- 文件：[router/session.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/router/session.py)、[agent/realtime_interviewer.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/agent/realtime_interviewer.py)、[storage/archive.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/storage/archive.py)
  - `RealtimeInterviewerAgent`：
    - 事件队列加容量上限（如 `maxsize=512`），满载时优先丢弃过旧的 `local.ping` 或记录丢帧告警，防止慢消费者 OOM。
    - `router/session.py` 的 `/api/events` 改为 `async def` + 异步事件队列/非阻塞等待，不再占用 AnyIO 40 线程池。
    - `close()` 发送 `session.close` 后启动短暂宽限（1.5s），若 `_run()` 尚未退出则主动 `close()` 底层 transport 强制唤醒阻塞读。
    - `response.done` 用量提取同时兼容 `msg.get("usage")` 与 `(msg.get("response") or {}).get("usage")`。
  - `storage/archive.py`：`_LOCKS` 改用 `weakref.WeakValueDictionary()`（由 `SessionArchive` 实例持有引用），归档对象回收后自动释放锁条目。

#### 1.4 豆包客户端替换为标准 `websockets` 库
- 文件：[api/doubao.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/api/doubao.py)、[requirements.txt](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/requirements.txt)
  - 使用 `websockets.sync.client.connect`（`websockets>=12`）替换手写 `MinimalWebSocketClient`，自动获得完整 RFC6455 支持（随机 Key/Mask、分片帧重组、101 粘包安全、Ping/Pong、系统代理支持、超时控制），保持 `DoubaoSeeduplexClient` 对外方法签名不变。

- **Phase 1 验收**：
  - 新增鉴权单测（验证开启 `ACCESS_SIGN` 后 POST/SSE/WS 未带 cookie 均 403/4403）。
  - 模拟拒绝麦克风权限验证前端不再报 `ReferenceError` 且可重新开麦。
  - 实测一次完整豆包语音通话，验证建连、断连、强制关闭回收与 `usage` 记录正常。

---

### Phase 2：图片简历链路打通与 JEV 评估引擎增强

**目标**：解决图片简历「失明」、JEV 失败锁死缓存、ASR 错词误伤与极短通话误评分。

#### 2.1 图片简历 / 岗位截图文本提取与领域术语表落盘
- 文件：[models/interview.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/models/interview.py)、[agent/interview_preparation.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/agent/interview_preparation.py)、[service/preparation.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/service/preparation.py)
  - `InterviewPlan` 新增可选字段（兼容旧归档）：
    - `extracted_job_description: str = ""`（传了岗位截图时，由准备阶段多模态 LLM 忠实转写/合并岗位职责与要求）
    - `extracted_resume_text: str = ""`（传了简历图片时，忠实提取教育、经历、项目与技能原文，禁止编造）
    - `domain_terms: list[str] = Field(default_factory=list)`（提取 10–30 个岗位/简历关键英文与专业术语，如 `LangGraph`、`RAG`、`RRF`、`RedisSaver`、`FastAPI`）
  - `service/preparation.py`：若上传了图片且对应文本为空，将抽取结果落盘到 `resume.txt` / `job_description.txt`，并将 `domain_terms` 写入 `plan.json` 与 `session_config.json`，让阶段二（豆包）与阶段三（JEV + 建议）彻底看见简历和 JD 内容。
  - 修正 `service/session_creation.py` L49：前端未提供完整 `topic` 时不覆盖准备阶段已落盘的 `job_description.txt`。

#### 2.2 JEV 传输韧性、并发分批与防失败锁死
- 文件：[agent/base/jev_client.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/agent/base/jev_client.py)、[agent/post_interview_status.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/agent/post_interview_status.py)、[agent/post_interview_scoring.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/agent/post_interview_scoring.py)、[service/evaluation.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/service/evaluation.py)、[models/http.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/models/http.py)
  - `JEVClient.request()` 增加可配置重试（默认对 `HTTP 429/500/502/503/504` 与超时做最多 2 次指数退避重试：0.5s / 1.5s）。
  - `judge_answer_statuses()` 与 `score_interview()` 同一阶段内多个 batch 使用 `ThreadPoolExecutor(max_workers=2)` 并发执行（20 题评估从 4 次串行缩为 2 轮并发）。
  - `EvaluateInterviewRequest` 新增 `force: bool = False`：
    - 当 `result.available == False` 时，不标记 `report_available=True`（或写为临时失败结果但允许下次直接重算），支持前端「重新评估」传 `force=True` 重跑并覆盖缓存。

#### 2.3 评估质量校准（ASR 容错 + 无效面试保护 + 标尺对齐）
- 文件：[agent/post_interview_scoring.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/agent/post_interview_scoring.py)、[agent/post_interview_status.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/agent/post_interview_status.py)、[models/report.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/models/report.py)、[service/report.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/service/report.py)
  - **ASR 容错指令**：在 `JEVInterviewState` 增加 `domain_terms: list[str]`，并在状态与评分指令中明确声明「转写来自语音识别，可能存在英文/专业术语同音误写（参考 `domain_terms`），请结合上下文语义判断技术含义，不因明显 ASR 拼写偏差扣分」。
  - **无效/极短面试保护**：在 `service/evaluation.py` 与 `service/report.py` 增加判定——若候选人有效发言总字数 < 30 字，或第一阶段全部题目均为 `not_asked` / `unanswered`，在报告中标记 `insufficient_interview: true` 与提示语「有效作答不足，本次不产出正式能力分」，避免对 45 秒中断会话打出 2.4 分误导。
  - **五档标尺对齐**：将 `SCORE_BANDS` 文案统一为与线性映射 `0 / 25 / 50 / 75 / 100` 一致的等级描述（如 `0 分档（严重缺失）/ 25 分档（明显不足）/ 50 分档（基本及格）/ 75 分档（良好达标）/ 100 分档（优秀突出）`），消除区间边界与锚点错位。

- **Phase 2 验收**：
  - 上传一张真实图片简历跑 `/api/prepare`，核实 `resume.txt` 完整落盘且 `domain_terms` 非空。
  - 单测验证 JEV 429 自动重试、失败不锁死、`force=true` 重评、极短会话标记 `insufficient_interview=true`。

---

### Phase 3：前端音频重构 & 面试前/中交互升级

**目标**：解决前端播放竞态与采样失真；补齐面试前「方案可控/可复用」与面试中「进度/暂停/白板」体验。

#### 3.1 前端音频层加固
- 文件：[static/js/audio.js](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/static/js/audio.js)、新建 `static/js/pcm-worklet.js`
  - `MediaSourcePlayer`：用 `this._ensurePromise` 防重入竞态；保存 `this.objectUrl` 并在 `stop()` 中 `URL.revokeObjectURL()` 防止内存泄漏。
  - 新增 `AudioWorkletProcessor`（`pcm-worklet.js`）在音频线程执行采集与**带分数相位余数的线性重采样**（16 kHz PCM16），解决 44.1 kHz 设备周期性相位抖动；不支持 `AudioWorklet` 时自动回退到修复了相位余数的 `ScriptProcessor`。
  - 音频 WebSocket 增加短暂断线宽限（服务端 [router/session.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/router/session.py) 收到 WS 断开不立刻 kill 会话，给 5–8 秒窗口允许同 `session_id` 重连；前端支持 1 次自动重连）。

#### 3.2 面试前：两步式流程、方案编辑/盲测、面试风格与方案复用
- 文件：[static/index.html](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/static/index.html)、[static/js/app.js](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/static/js/app.js)、[models/http.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/models/http.py)、[agent/interview_preparation.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/agent/interview_preparation.py)、[agent/realtime_interviewer_prompt.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/agent/realtime_interviewer_prompt.py)、[service/session_creation.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/service/session_creation.py)
  - **两步按钮**：拆分「1. 生成面试方案」与「2. 开始语音面试」（也保留「一键准备并开始」快捷入口或清晰状态引导）。
  - **解除隐藏并支持盲测**：放开 `.plan-section` 与评价标准展示；增加「盲测模式（隐藏题干，仅显示题量与考察方向）」开关，兼顾「提前看题编辑」与「真实盲测」两类用户；支持手动增删单道题。
  - **面试风格/轮次选择**：新增 `interview_style: Literal["standard", "tech_deep", "system_design", "hr_behavioral", "stress"]`，分别影响出题侧重点与 `build_instructions()` 中的面试官追问节奏/风格。
  - **方案复用**：`service/session_creation.py` 当 `archive_id` 对应方案已使用过时，不再报错拦截，而是**自动克隆准备产物（`job_description.txt`/`resume.txt`/`plan.json`/原文件与 `source_plan_id`）到新的 `session_id` 归档目录**开启新场次；对于 `starting`/`failed` 且 `turn_count == 0` 的原目录允许直接重试。

#### 3.3 面试中：进度与倒计时、暂停/恢复、文字/代码辅助框
- 文件：[static/index.html](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/static/index.html)、[static/js/app.js](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/static/js/app.js)、[static/js/call-state.js](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/static/js/call-state.js)、[router/session.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/router/session.py)、[agent/realtime_interviewer.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/agent/realtime_interviewer.py)
  - **进度与倒计时**：通话顶部显示 `已覆盖 X / N 题`（Phase 4 接入实时更新）与 `剩余 MM:SS`（距 20 分钟上限剩 3 分钟时温和视觉提醒）。
  - **暂停 / 恢复**：新增 `POST /api/pause`（或复用 WS 控制消息 `pause: bool`），暂停时自动静音上行、挂起服务端 `AUDIO_IDLE_SECONDS` 与前端静默催促/时长计时，恢复后无缝继续（注：需在 UI 提示豆包上游会话仍有最长空闲限制，建议暂停不超过数分钟）。
  - **文字 / 代码辅助框（白板）**：通话页底部增加可折叠的「补充文字 / 代码」输入区，调用已存在的 `POST /api/text`；同步修复 [realtime_interviewer.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/agent/realtime_interviewer.py#L231-L235) 的 `send_text()`，将用户发送的文字/代码也写入 `transcript` 并在前端对话区渲染，确保 JEV 评分与建议都能看到候选人贴出的代码/术语。

- **Phase 3 验收**：
  - 浏览器实测两步准备、增删题目、盲测切换、同一方案连练 2 次生成独立归档。
  - 实测通话中暂停 20 秒不触发静默催促和 `audio_idle` 挂断；实测发送一段 SQL/英文术语代码，面试官正确回应且落入 `transcript.json`。

---

### Phase 4：盘中异步打分 + 盘后岗位针对性建议闭环（核心功能）

**目标**：落地主人重点关注的两大核心能力——盘中不阻塞主流程的异步题评，以及盘后「JEV 分数 + 岗位备战建议」两段式完整报告。

#### 4.1 盘中按题异步打分（旁路架构）
- 新增文件：`agent/live_evaluator.py`
- 改动文件：[agent/realtime_interviewer.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/agent/realtime_interviewer.py)、[models/archive.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/models/archive.py)、[static/js/app.js](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/static/js/app.js)、[static/index.html](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/static/index.html)
- **后端机制设计**：
  1. **完全旁路**：`RealtimeInterviewerAgent` 持有独立后台 `LiveEvaluationWorker`（单工作线程 + 最新快照槽位，绝不阻塞上游 WebSocket 接收和音频发送）。
  2. **触发条件**：每次 `conversation.item.input_audio_transcription.completed` 或 `send_text()` 落盘后触发检查：
     - 过滤短应答（用户本轮发言去标点后 < 15 字，跳过）；
     - 最小间隔防抖（距上次盘中 JEV 调用 ≥ 4 秒，若在忙则合并等待最新快照）。
  3. **增量 JEV 策略**：
     - 第一步：对尚未标记为 `answered` 的题目（≤16 题/批）发一次 JEV `choice` 判断覆盖状态。
     - 第二步：仅对本次状态发生更新且处于 `answered` / `partial` / `insufficient_evidence` 的题目（通常 1–2 题）发一次 JEV `score` 获取**暂定单题分**。
     - 推送 SSE 事件 `local.live_eval`（含 `covered_count`、`total_count`、`question_statuses`、`provisional_scores`、`updated_keys`），并追加写入 `live_evaluations.jsonl`。
  4. **优雅停止**：通话结束时立即取消排队中的盘中任务，防止与盘后 `/api/extract` 竞争；终局仍由 `/api/extract` 对完整转写执行全量校准与五维汇总。
- **前端展示设计**：
  - 右侧栏在通话期间显示**「实时面试进度卡」**：进度条（已覆盖 X / N 题）+ 逐题状态胶囊（未提问 / 部分回答 / 已回答 / 证据不足）。
  - 顶部提供**「沉浸模式（隐藏实时分数）」开关**（按主人确认结果设默认态）：隐藏时只看进度和状态，开启分数时显示各题暂定分并标注「暂定·结束后终局校准」。

#### 4.2 面试后「岗位针对性建议」（两段式报告）
- 新增文件：`agent/post_interview_advisor.py`、`service/advice.py`
- 改动文件：[models/report.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/models/report.py)、[router/interview.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/router/interview.py)、[service/summary.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/service/summary.py)、[storage/archive.py](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/storage/archive.py)、[static/js/report.js](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/static/js/report.js)、[static/js/app.js](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/static/js/app.js)、[static/js/history.js](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/static/js/history.js)
- **数据模型（`InterviewAdviceReport`）**：
  ```python
  class RoleGapItem(BaseModel):
      jd_requirement: str        # 对应的 JD 原文职责/要求
      current_gap: str           # 基于本次转写与 JEV 低分维度的具体差距
      priority: Literal["high", "medium", "low"]

  class QuestionCoachingItem(BaseModel):
      question_index: int
      evidence_quote: str        # 候选人原话证据（无则注明未提及）
      strengths: list[str]
      missing_points: list[str]
      better_answer_framework: str  # 口语化高分作答骨架（严禁编造经历）

  class ActionPlanItem(BaseModel):
      horizon: Literal["short_term_1_3d", "mid_term", "resume_warning"]
      title: str
      action: str

  class InterviewAdviceReport(BaseModel):
      executive_summary: str                 # 结合综合分与岗位要求的总体复盘（非录用结论）
      role_gaps: list[RoleGapItem]           # 岗位匹配缺口 Top 3
      strengths: list[str]                   # 表现亮点
      improvements: list[str]                # 关键改进方向
      question_coaching: list[QuestionCoachingItem]  # 逐题诊断与话术示范
      action_plan: list[ActionPlanItem]      # 1-3天速补 / 中长期补课 / 简历防深挖预警
      communication_habits: list[str]        # 表达节奏与结构建议
      caveat: str                            # 练习复盘声明
  ```
- **API 与落盘**：
  - 新增 `POST /api/advice`（入参 `session_id`、`force: bool = False`），在 `archive.exclusive()` 锁内读取已生成的 `report.json` + `plan.json` + `job_description.txt` + `resume.txt` + `transcript.json`，调用 `PostInterviewAdvisor`（复用 `LLMClient.run_structured`），结果写入 `advice.json`，并自动重渲染 `summary.md`（把岗位建议、缺口分析、话术示范合并进可下载的 Markdown 复盘文档）。
  - `GET /api/history/{session_id}` 返回 `advice` 字段，历史详情页同步可看。
  - 若本次面试触发 `insufficient_interview=true`（有效作答不足），直接返回轻量提示而不浪费 LLM 生成长建议。
- **前端两段式渲染**：
  1. 通话结束后先调 `/api/extract`（1–2s），立刻渲染 JEV 总分、五维条形图、逐题得分/状态，并在每道题下提供可展开的**「参考要点对照（`focus` + `expected_points`）」**。
  2. 同时在页面底部展示「正在结合你的分数与目标岗位生成针对性建议…」骨架屏，异步请求 `/api/advice`，返回后无刷新填充「岗位差距 Top 3」「分周期备战清单」「逐题原话证据与高分改写骨架」；支持「重新生成建议」与「一键下载/复制完整复盘」。

- **Phase 4 验收**：
  - 模拟一场 5 题对话，验证每答完一道题约 1–2 秒内右侧进度更新且语音无任何卡顿；核实 `live_evaluations.jsonl` 有记录。
  - 通话结束 2 秒内先看到 JEV 分数，随后自动渲染岗位建议与话术示范；核实 `advice.json` 与 `summary.md` 均包含完整建议，且 `advice` 未篡改任何 JEV 分数。

---

### Phase 5：复练闭环、历史管理与跨场成长

**目标**：让系统从「单次模拟」进化为「可二刷、可追踪进步」的长期备战工具。

1. **薄弱题一键「定向二刷」**
   - 后端新增 `POST /api/prepare/drill`（入参 `source_session_id`、`question_indices: list[int]`）：从原归档提取 JD、简历、术语表以及指定的薄弱题（默认自动勾选 `partial`/`insufficient_evidence`/`unanswered` 或低于 60 分的题目），生成新 `preparation_id`（记录 `parent_session_id`）。
   - 前端报告页新增「针对薄弱题定向加练（X 题）」按钮，一键加载并进入面试。
2. **历史记录管理与同岗位趋势对比**
   - 后端新增 `DELETE /api/history/{session_id}`（默认移至 `DATA_DIR/.trash/<session_id>` 软删除以防误操作，返回可恢复提示；或确认彻底删除）。
   - 前端 [static/js/history.js](file:///e:/Projects/AI/八斗学院/hub-YGkV/吕宗猛/week17/voice-realtime-interview-agent/static/js/history.js) 升级：
     - 顶部增加按岗位/状态筛选框；
     - 详情页支持「删除记录」「重新评估 JEV」「重新生成建议」「以此方案再练一次」「薄弱题加练」；
     - 当同一 `title`（或同源 `source_plan_id`）存在 ≥ 2 场有分记录时，展示原生 SVG 五维对比/综合分折线趋势图。
3. **可选本地录音回放**
   - 前端准备页/通话页提供「录制本地复盘音频」开关（**默认关闭**）。
   - 开启后使用 `MediaRecorder`（`audio/webm;codecs=opus`）录制候选人发言片段，按主人拍板的存储策略保存在本地归档（`POST /api/history/{session_id}/audio`）或浏览器 IndexedDB，并在历史详情页支持点击播放复盘语速与口头禅。

- **Phase 5 验收**：
  - 实测从报告页点击「定向加练」，确认仅加载薄弱题且保留原 JD/简历。
  - 实测历史筛选、软删除、手动重评与同岗位两场次趋势图展示。
  - 实测录音开关默认关闭时不产生音频文件；开启后可正常回放。

---

## 四、总体验证矩阵与交付清单

| 验证维度 | 验证方式 | 通过判据 |
|---|---|---|
| 自动化单测 | `pytest tests/` | 文档解析、归档并发锁、Prompt 隔离、鉴权全方法、JEV 重试/分批/归一化/无效会话拦截、advice schema 全部通过 |
| 端到端语音主流程 | 本地启动 `main_server.py` 实测完整 1 场（图片简历 + 文字/代码补充 + 暂停恢复 + 盘中异步打分 + 盘后两段报告） | 语音通话零卡顿、图片简历内容出现在 `resume.txt`、盘中进度实时点亮、盘后 2s 出分 + 异步出建议、`summary.md` 可下载 |
| 旧归档兼容性 | 打开 `data/` 下既有 7 份历史记录 | 历史列表与详情均正常渲染，无字段缺失报错 |
| 文档同步 | 更新 `CLAUDE.md`、`.env.example`、`requirements.txt` | 文档与实际接口、配置、模型角色完全一致 |
