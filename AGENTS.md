# AGENTS.md — 给 AI 编码助手（Codex 等）的项目规则

本文件会被 Codex 自动读取。人类同学也请先读一遍。

## 项目是什么
小乐 Agent 后端。同一套服务同时服务两个 App：
- 国内 **乐橙 App**，助手名“小乐”（app_id = `lechange`）
- 海外 **Imou Life App**，助手名 “yeemo”（app_id = `imou_life`）

客户端通过 `POST /v1/agent/chat` 发消息，服务端用 SSE 流式返回帧：
`status → (delta | card | status(calling_tool))* → [error] → done`。
确认卡片的按钮回调走 `POST /v1/agent/action`，返回 JSON。
写操作在设备联网后生效时，服务端写通知收件箱：`GET /v1/agent/notifications?after=<seq>` 补拉，
`GET /v1/agent/notifications/stream` 实时接收（SSE）。

## 常用命令
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest                                                 # 全部测试
pytest tests/test_d3_registry.py -x                    # 单个文件，遇错即停
ruff check . && ruff format .
uvicorn app.main:create_app --factory --reload --env-file .env   # .env 里 DB_PATH=data/xiaole.db 才能扛重启
python scripts/chat_cli.py --app lechange
```

## 目录与职责
| 路径 | 职责 | 能否随意修改 |
|---|---|---|
| `app/schemas.py` | 前后端契约（请求体、SSE 帧、卡片、action） | **不能**。改动需先和前端确认 |
| `app/llm/base.py` | LLM 网关接口（含 ToolCall / ToolSpec） | **不能**改接口签名 |
| `app/llm/openai_compat.py` | OpenAI / vLLM 统一实现 | 可以 |
| `app/llm/fake.py`、`app/llm/scripted.py` | 测试用假模型 | 可以扩展 |
| `app/devices/` | 模拟设备云和属性目录，代表外部设备平台 | **只读**。平台行为不由我们决定 |
| `app/tools/` | 工具注册表、能力闸门、设备工具 | 可以 |
| `app/operations.py` | 写操作状态机 | 可以（不能改 Operation 已有字段名，测试会用） |
| `app/store/db.py` | 表结构与连接 | **表结构不能改**。要加列先开 issue 讨论 |
| `app/store/sessions.py`、`app/store/operations.py` | 会话 / 操作的 SQLite 实现 | 可以 |
| `app/notify.py`、`app/watcher.py` | 通知收件箱、上报订阅 | 可以 |
| `app/history.py`、`app/timefmt.py` | 历史压缩、时间格式化 | 可以 |
| `kb/*.md` | 帮助中心知识库原文 | **只读**。改动内容后要重跑检索评测 |
| `app/kb/` | 切块、BM25、embedding、混合检索 | 可以（`text.py` 的分词规则改了要重跑检索评测） |
| `app/tools/kb_tools.py` | kb_search、get_model_capabilities | 可以 |
| `app/brand.py` + `prompts/` | 品牌与系统提示词 | 可以；品牌字符串只能出现在这里 |
| `app/session.py` / `app/agent.py` / `app/main.py` | 会话、编排、HTTP 入口 | 可以 |
| `tests/` | 验收测试 | **不能为了让测试通过而修改已有测试**；可以新增测试 |
| `seed/` | 种子数据（能力表、诊断树、评测集） | 只读。`eval_v1.jsonl` 里 `split=new` 是留出集，只看通过数，不许对着单条用例调 prompt |

## 硬性规则
1. 业务代码只依赖 `app/llm/base.py` 的 `LLMGateway`，**不要引入 openai SDK 或任何厂商 SDK**。
2. 只使用 Chat Completions 的通用能力（messages、stream、function calling、JSON Schema）。
3. 不提交任何密钥。密钥只放 `.env`。代码里不要出现 `sk-` 开头的字符串。
4. 开发期调用 OpenAI 时只能发送 Mock 数据。不要把真实用户信息、设备序列号、录像截图写进测试或 prompt。
5. SSE 流**必须以 done 帧结束**，任何异常都要转成 `error` + `done(finish_reason="error")`。
6. 失败的轮次不写入会话历史。
7. 会话按 `user_id + app_id` 隔离；卡片和操作只能由创建它的用户确认、查询。
8. **工具永远不直接改设备**。写操作只生成确认卡片，用户确认后由 `/v1/agent/action` 下发。
9. 远程开门、临时密码、恢复出厂**不实现成可执行工具**，只能用 `open_native_page` 给入口。安全靠代码，不靠 prompt。
10. 工具执行不抛异常给编排层，错误以 `{"error": code, "message": ...}` 交回模型；不要把内部异常文本交给模型。
11. 新增依赖前先说明理由。
12. 操作状态的每一次变化都用数据库 CAS（`repo.transition`）。不要用“先查再改”，也不要靠进程内锁保证正确性，线上是多实例。
13. 落库的时间一律用 `time.time()`；`time.monotonic()` 重启后从头计，存进去没有意义。
14. 通知和幂等的去重靠唯一索引，不靠调用方“小心别调两次”。上报回调是至少一次投递。
15. 相对时间（“3 分钟前”）只给用户看，不进会话历史、不落库。
16. 知识类回答只能来自 kb_search 的结果并标注来源；没查到就说没查到，不让模型凭印象补。
17. 能从结构化数据（能力表、设备状态）查到的，不走检索。
18. 用户问题会被发去做 embedding：prod 不允许 EMBED_PROVIDER=openai。开发期同样只用 Mock 数据。
19. 状态变化和它的通知记录必须在同一个数据库事务里；推送在事务提交之后做。

## 代码风格
- Python 3.11+，全部函数写类型注解；`from __future__ import annotations`。
- 异步优先：网络 IO 一律 async。
- 注释和 docstring 用中文，写“为什么”而不是“做了什么”。
- 日志用 `logging`，不要 print（scripts/ 除外）。日志里不打印密钥和用户原文全文。

## 完成的定义
一个任务完成 = `pytest` 全绿 + `ruff check .` 无报错 + 手动用 `scripts/chat_cli.py` 跑通 + diff 自己读过一遍。
