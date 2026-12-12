# CLAUDE.md

This file provides guidance for coding agents working in this repository. Treat product/design documents as reference material; follow the current user request when it changes the product direction.

## Repository purpose

This project is a Chinese voice mock-interview assistant. A candidate supplies a job description and résumé, receives a tailored interview plan with private answer points, completes a spoken interview with the Doubao Seeduplex realtime model, and gets one evidence-based report after the call.

准备阶段通过 OpenAI Agents SDK 生成题目、私密参考要点，并转写图片中的岗位与简历资料。豆包 Seeduplex 负责实时语音。阿里云 JEV 独立产生所有结构化状态与分数，盘中结果是暂定值，结束后依据完整转写重新校准。五档期望值从 0–4 映射到 0–100；综合分为可用维度的等权平均，JEV 独立综合判断用于交叉验证。盘后允许文本模型根据 JEV 终评生成有原文依据的岗位建议。有效作答不足时省略正式能力分及长建议。

Use the configured JEV endpoint/model and API keys from process environment variables or the root `.env`. Never print, commit, or expose API keys. The candidate résumé and job description are not persisted in browser local storage.

The older `docs/语音Agent产品设计.md` and `docs/语音Agent调研.md` describe the prior interview/research product and remain background references; they are not the current product specification.

## Code layout

- `main_server.py` — starts the FastAPI/ASGI application.
- `router/app.py` — FastAPI app assembly, middleware, exception handling, and static mounting. `router/interview.py`, `router/session.py`, and `router/history.py` define inbound routes by product area.
- `service/` — application workflows for preparation, document parsing, session lifecycle, evaluation, and report assembly. `service/session.py` owns the live-session registry.
- `agent/` — flat business-role modules: `interview_preparation.py` exposes `InterviewQuestionAgent.generate_plan()`, `realtime_interviewer.py` runs a `RealtimeInterviewerAgent` session, and `post_interview_evaluator.py` exposes `PostInterviewEvaluator.evaluate()` for final JEV evaluation. `post_interview_status.py` and `post_interview_scoring.py` contain stateless stage functions used by the evaluator.
- `agent/base/` — reusable model-provider clients. `llm_client.py` runs structured Agents SDK tasks; `jev_client.py` handles JEV HTTP requests and response validation.
- `api/doubao.py` — outbound Doubao Seeduplex WebSocket transport and protocol adapter. This package is for the Doubao integration; OpenAI and JEV clients belong under `agent/base/`.
- `storage/archive.py` — per-interview local archive under `DATA_DIR/<session-id>/`; validates IDs and filenames and writes metadata, text, JSON, and JSONL records.
- `service/documents.py` — dispatches TXT/Markdown, DOCX, and optional `pypdf` parsing.
- `utils/time.py` — shared UTC timestamp formatting.
- `models/` — project-wide Pydantic models, split into interview, session/protocol, HTTP, archive/report, and JEV modules. Import shared models from `models` and define cross-package data structures in the relevant submodule.
- `agent/realtime_interviewer_prompt.py` — builds the live mock-interviewer prompt and silence nudges. Do not include `expected_points` in the live prompt; those are private coaching/evaluation hints.
- `static/index.html`, `static/style.css`, `static/js/` — preparation, live call, history, and evaluation UI; JavaScript is split into audio utilities, call state, history, report rendering, and page orchestration.
- `docs/web_duplex_demo/` — vendor demo for protocol reference. Read `docs/豆包实时语音模型API.md` before changing upstream event handling.

The request flow is `router → service → agent`; services also use `storage/` for persistence, and the realtime interviewer uses `api/doubao.py` for Seeduplex transport. Role agents own interview behavior and evaluation policy; `agent/base/` owns reusable model clients. Keep JEV request transport separate from post-interview status and scoring policy.

## Configuration

The root `.env` contains credentials and non-secret runtime settings. Keep it out of version control and do not print its contents. `.env.example` lists the supported names.

- `DOUBAO_API_KEY` — Seeduplex speech session.
- `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL` — 出题、图片文字抽取和盘后岗位建议。
- `DASHSCOPE_API_KEY` — Alibaba Cloud JEV scores.
- `JEV_URL`, `JEV_MODEL` — JEV endpoint and model.
- `UPSTREAM_HOST`, `UPSTREAM_PATH`, `UPSTREAM_MODEL`, `DEFAULT_VOICE` — Seeduplex endpoint/model/voice.
- `JEV_RETRIES` — JEV 临时错误的额外重试次数，默认 2。
- `ACCESS_SIGN` — 可选签名，保护 HTTP、SSE 与音频 WebSocket。
- `DATA_DIR` — local per-interview archive root; defaults to `./data`.

`config.py` reads process environment variables first, then `.env`. Host, path, model, voice, and JEV endpoint settings are configured there; do not hard-code these values in application code.

Install Python dependencies with `python3 -m pip install -r requirements.txt`. DOCX and text-file extraction use the standard library; `pypdf` enables PDF text extraction.

## Run

```bash
python3 main_server.py --host 127.0.0.1 --port 8790
```

Open `http://127.0.0.1:8790`. 安装 `requirements-dev.txt` 后运行 `python -m pytest -q`；音频回归使用 `node --test tests/pcm.test.cjs`。浏览器验收使用 Playwright Chromium（`python -m playwright install chromium`），也可用环境变量 `VOICE_BROWSER_EXECUTABLE` 指向本机 Chrome 或 Edge。该用例使用合成资料、本地语音协议替身和临时归档。

## Main API flow

- `POST /api/document` — parse an uploaded résumé TXT/MD/DOCX/PDF file to text.
- `POST /api/prepare` — use job description text or up to four job screenshots, résumé text/document or up to four résumé images, technical/non-technical question counts, and difficulty to generate the interview plan. Image uploads are capped at 8 MB each and 10 MB total per group.
- `POST /api/session` — create a voice session. Questions include category, focus, and private answer points; the live interviewer receives the category, question, and focus but not answer points.
- `WebSocket /api/audio/ws?session_id=...` — persistent browser audio uplink. 发送 640 字节 PCM 帧；控制消息支持 `flush`、`audio_commit`、`mute` 和 `pause`。
- `POST /api/audio`, `/api/audio_commit`, `/api/mute` — compatibility endpoints for older clients; the browser uses the WebSocket uplink.
- `POST /api/text`、`POST /api/prompt`、`POST /api/close` — 补充文字、语音提示和结束控制。
- `POST /api/extract` — run and cache the final JEV status-and-score stage from the complete transcript.
- `POST /api/advice` — 终评后的岗位建议，与 `/api/extract` 均支持 `force` 重算。建议单独缓存在 `advice.json`，同时写入可下载的 `summary.md`。
- `POST /api/prepare/drill` — 按原题号创建定向加练方案。复练保留来源标识并写入独立归档。
- `GET /api/events?session_id=...` — 上游事件及 `local.live_eval` 暂定进度。
- `GET /api/history` and `GET /api/history/<session-id>` — browse locally archived interviews and their details. `GET /api/history/<session-id>/file?name=...` downloads an archived source or result file.

## Important implementation details

- The browser resamples microphone input to 16 kHz mono PCM and sends uniform 20 ms binary frames (640 bytes) over the persistent `/api/audio/ws` WebSocket. Audio commit and mute controls use the same connection to preserve frame ordering. Preserve this cadence unless muted.
- Every interview gets a folder at `DATA_DIR/<session-id>/` (default `./data/<session-id>/`). Keep the résumé/job text and uploaded source files, preparation request, generated `plan.json`, session configuration, timestamped `transcript.json`/`transcript.txt`, and final `report.json` together. The default `data/` directory is ignored by Git because it contains personal interview data.
- `RealtimeInterviewerAgent.transcript` is the in-memory working copy and `transcript.json`/`transcript.txt` are the durable transcript. Keep final JEV evaluation idempotent and save its structured report in the same interview archive.
- 录音默认关闭。候选人在开练前主动勾选后，浏览器可将本场麦克风录音保存至归档的 `candidate_audio.webm`；静音与暂停期间暂停录制。历史页通过 `GET/POST /api/history/{session_id}/audio` 回放／保存，通过 `/trend` 对比场次。删除操作将整场移入 `DATA_DIR/.trash`。
- JEV status judgments use `choice` over the complete transcript. The next JEV phase uses `score` with five ordered criteria levels; its expected score can be fractional and is normalized from 0–4 to 0–100. If JEV is unavailable, leave statuses and scores unavailable; do not call a language model as a fallback.
- The JEV API supports at most 16 typed questions per request. The UI allows up to 20 interview questions; status judgment takes up to two calls, followed by up to two score calls for the overall result, five dimensions, and every question. Keep JEV failures visible and show scores/statuses as unavailable rather than substituting language-model judgments.
- The interview should assess only job-related evidence. Do not infer or score protected or sensitive personal traits. Do not present a practice score as a hiring decision.
- Silence timing depends on browser audio playback completion (`output_audio.done` arrives before playback ends). Keep automatic call close behavior aligned with the existing playback watcher.
- `agent/` must not be renamed to `agents/`; that name conflicts with the OpenAI Agents SDK package.
