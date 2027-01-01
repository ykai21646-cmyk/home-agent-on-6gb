# 小乐 Agent 种子数据

| 文件 | 用途 | 谁来用 |
|---|---|---|
| capability_matrix.json | 19 款智能锁能力集 | 工具层校验能力、知识问答 |
| capability_ipc.json | IPC/门铃/NVR/Hub 能力集 | 同上 |
| thing_model_lock.json / thing_model_ipc.json | 物模型 ref 对照（属性/服务/事件 + 风险等级） | Mock 设备云、工具适配层 |
| alarm_catalog.json | 18 类报警：推送文案、录像时长、默认值、可配置项 | 事件解析、每日报告、知识问答 |
| diagnosis_trees.yaml | 12 棵诊断树（锁 10 + IPC 2） | run_diagnosis 工具 |
| eval_v1.jsonl | 100 条评测用例：55 条回归、45 条留出（`split=new`） | `scripts/eval_suite.py` |
| eval_kb.jsonl | 检索评测问句 | `scripts/eval_kb.py` |
| refusal_dev.jsonl | 46 条拒答开发题，只用来选阈值 | `scripts/probe_refusal.py` |

约定：risk = read / write / high / forbidden_for_agent。write 需要确认卡片，high 需要二次确认，forbidden 只给原生页面入口。
