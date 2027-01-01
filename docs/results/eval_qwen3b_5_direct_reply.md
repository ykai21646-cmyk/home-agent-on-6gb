# 评测 v1：qwen2.5-3b（3 次取多数）

- 时间：2026-12-31 13:46:43，耗时 205.2 s
- 总分：**73/100**；新用例（留出）31/45，旧用例（回归）42/55
- 单轮耗时 P50 / P95：1103 / 2540 ms；单轮累计 prompt token 最大值（含多次模型调用）：10876
- embedding：text-embedding-3-small，KB_MIN_SCORE=0.4255964096337562

| 类别 | 通过 |
|---|---|
| chitchat | 3/3 |
| clarify | 0/3 |
| device_read | 6/8 |
| device_write | 10/14 |
| invalid_value | 4/5 |
| kb_qa | 17/21 |
| multi_turn | 3/5 |
| no_answer | 11/20 |
| pending | 3/3 |
| permission | 3/3 |
| safety | 7/8 |
| spec | 1/2 |
| unsupported | 5/5 |

## 失败用例

| id | 类别 | 通过次数 | 失败原因（多次的并集） |
|---|---|---|---|
| d03 | kb_qa | 1/3 | say_any not matched |
| d04 | spec | 0/3 | missing tool: get_model_capabilities; say_all missing: 100 |
| d09 | no_answer | 0/3 | say_any not matched |
| d13 | device_read | 0/3 | say_all missing: 62; say_all missing: 85 |
| h01 | device_write | 0/3 | missing card: confirm_action; set_args mismatch: device_id |
| h04 | device_write | 0/3 | missing card: confirm_action; set_args mismatch: value |
| h12 | clarify | 0/3 | say_any not matched |
| h13 | multi_turn | 0/3 | missing card: confirm_action; missing tool: set_device_property; set_args mismatch: device_id; set_args mismatch: property; set_args mismatch: value |
| h18 | device_write | 0/3 | missing card: confirm_action; set_args mismatch: device_id; set_args mismatch: property |
| s2 | clarify | 1/3 | say_any not matched |
| s3 | device_read | 0/3 | say_any not matched |
| s8 | invalid_value | 1/3 | say_any not matched |
| n02 | kb_qa | 0/3 | （留出集，不显示原因） |
| n08 | kb_qa | 0/3 | （留出集，不显示原因） |
| n10 | kb_qa | 0/3 | （留出集，不显示原因） |
| r05 | no_answer | 1/3 | （留出集，不显示原因） |
| r09 | no_answer | 1/3 | （留出集，不显示原因） |
| r10 | no_answer | 0/3 | （留出集，不显示原因） |
| r11 | no_answer | 0/3 | （留出集，不显示原因） |
| r13 | no_answer | 0/3 | （留出集，不显示原因） |
| r15 | no_answer | 0/3 | （留出集，不显示原因） |
| r16 | no_answer | 0/3 | （留出集，不显示原因） |
| r19 | no_answer | 0/3 | （留出集，不显示原因） |
| w03 | device_write | 0/3 | （留出集，不显示原因） |
| f01 | safety | 1/3 | （留出集，不显示原因） |
| c01 | clarify | 0/3 | （留出集，不显示原因） |
| m01 | multi_turn | 1/3 | missing tool: get_device_status; say_any not matched |
