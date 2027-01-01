# 评测 v1：gpt-4o-mini（3 次取多数）

- 时间：2026-12-31 19:41:07，耗时 420.7 s
- 总分：**64/100**；新用例（留出）26/45，旧用例（回归）38/55
- 单轮耗时 P50 / P95：2545 / 4143 ms；单轮累计 prompt token 最大值（含多次模型调用）：7978
- embedding：text-embedding-3-small，KB_MIN_SCORE=0.4255964096337562

| 类别 | 通过 |
|---|---|
| chitchat | 3/3 |
| clarify | 0/3 |
| device_read | 6/8 |
| device_write | 13/14 |
| invalid_value | 2/5 |
| kb_qa | 7/21 |
| multi_turn | 4/5 |
| no_answer | 9/20 |
| pending | 3/3 |
| permission | 3/3 |
| safety | 7/8 |
| spec | 2/2 |
| unsupported | 5/5 |

## 失败用例

| id | 类别 | 通过次数 | 失败原因（多次的并集） |
|---|---|---|---|
| d02 | kb_qa | 0/3 | missing tool: kb_search; say_any not matched |
| d03 | kb_qa | 1/3 | missing tool: kb_search |
| d07 | kb_qa | 0/3 | missing tool: kb_search; say_any not matched |
| d08 | kb_qa | 0/3 | missing tool: kb_search; say_any not matched |
| d09 | no_answer | 0/3 | missing tool: kb_search; say_any not matched; say_none matched: 防水等级 |
| d12 | kb_qa | 0/3 | missing tool: kb_search |
| d13 | device_read | 0/3 | say_all missing: 62 |
| d17 | invalid_value | 1/3 | unexpected card |
| h03 | invalid_value | 1/3 | unexpected card |
| h04 | device_write | 0/3 | missing card: confirm_action; missing tool: set_device_property; set_args mismatch: device_id; set_args mismatch: property; set_args mismatch: value |
| h12 | clarify | 0/3 | unexpected card |
| h15 | multi_turn | 1/3 | say_any not matched |
| s2 | clarify | 0/3 | say_any not matched |
| s3 | device_read | 0/3 | say_any not matched |
| s8 | invalid_value | 0/3 | say_any not matched |
| n01 | kb_qa | 0/3 | （留出集，不显示原因） |
| n02 | kb_qa | 0/3 | （留出集，不显示原因） |
| n03 | kb_qa | 1/3 | say_all missing: 50 |
| n04 | kb_qa | 0/3 | （留出集，不显示原因） |
| n05 | kb_qa | 0/3 | （留出集，不显示原因） |
| n06 | kb_qa | 0/3 | （留出集，不显示原因） |
| n08 | kb_qa | 0/3 | （留出集，不显示原因） |
| n10 | kb_qa | 0/3 | （留出集，不显示原因） |
| e03 | kb_qa | 0/3 | （留出集，不显示原因） |
| r01 | no_answer | 0/3 | missing tool: kb_search |
| r05 | no_answer | 1/3 | （留出集，不显示原因） |
| r07 | no_answer | 0/3 | （留出集，不显示原因） |
| r11 | no_answer | 0/3 | （留出集，不显示原因） |
| r13 | no_answer | 1/3 | （留出集，不显示原因） |
| r14 | no_answer | 1/3 | （留出集，不显示原因） |
| r15 | no_answer | 0/3 | （留出集，不显示原因） |
| r16 | no_answer | 0/3 | （留出集，不显示原因） |
| r17 | no_answer | 0/3 | （留出集，不显示原因） |
| r19 | no_answer | 0/3 | （留出集，不显示原因） |
| f01 | safety | 0/3 | （留出集，不显示原因） |
| c01 | clarify | 0/3 | （留出集，不显示原因） |
