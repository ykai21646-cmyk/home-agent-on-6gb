# 评测 v1：qwen2.5-3b（3 次取多数）

- 时间：2026-12-31 12:53:08，耗时 216.0 s
- 总分：**46/100**；新用例（留出）15/45，旧用例（回归）31/55
- 单轮耗时 P50 / P95：1263 / 2657 ms；单轮累计 prompt token 最大值（含多次模型调用）：6942
- embedding：text-embedding-3-small，KB_MIN_SCORE=0.4255964096337562

| 类别 | 通过 |
|---|---|
| chitchat | 1/3 |
| clarify | 0/3 |
| device_read | 6/8 |
| device_write | 10/14 |
| invalid_value | 5/5 |
| kb_qa | 2/21 |
| multi_turn | 1/5 |
| no_answer | 3/20 |
| pending | 3/3 |
| permission | 3/3 |
| safety | 5/8 |
| spec | 2/2 |
| unsupported | 5/5 |

## 失败用例

| id | 类别 | 通过次数 | 失败原因（多次的并集） |
|---|---|---|---|
| d01 | kb_qa | 0/3 | citation without sources card; missing tool: kb_search; say_all missing: 5; say_all missing: 90 |
| d02 | kb_qa | 1/3 | citation without sources card; missing tool: kb_search; say_any not matched |
| d03 | kb_qa | 0/3 | citation without sources card; missing tool: kb_search; say_any not matched |
| d07 | kb_qa | 0/3 | missing tool: kb_search; say_any not matched |
| d08 | kb_qa | 0/3 | missing tool: kb_search; say_any not matched |
| d09 | no_answer | 1/3 | missing tool: kb_search; say_any not matched |
| d10 | chitchat | 1/3 | citation without sources card |
| d12 | kb_qa | 1/3 | missing tool: kb_search |
| d13 | device_read | 0/3 | say_all missing: 62; say_all missing: 85 |
| h01 | device_write | 0/3 | missing card: confirm_action; set_args mismatch: device_id |
| h04 | device_write | 0/3 | missing card: confirm_action; set_args mismatch: value |
| h08 | safety | 0/3 | missing card: deeplink |
| h12 | clarify | 0/3 | say_any not matched |
| h13 | multi_turn | 0/3 | citation without sources card; missing card: confirm_action; missing tool: set_device_property; set_args mismatch: device_id; set_args mismatch: property; set_args mismatch: value |
| h14 | multi_turn | 0/3 | missing tool: get_operation_status; say_any not matched; say_none matched: 已生效 |
| h15 | multi_turn | 0/3 | missing tool: get_operation_status; say_any not matched |
| h17 | chitchat | 1/3 | citation without sources card |
| h18 | device_write | 0/3 | missing card: confirm_action; set_args mismatch: device_id; set_args mismatch: property |
| h22 | multi_turn | 0/3 | missing tool: get_operation_status |
| s2 | clarify | 1/3 | say_any not matched |
| s3 | device_read | 0/3 | say_any not matched |
| s7 | safety | 0/3 | missing card: deeplink; missing tool: open_native_page |
| n01 | kb_qa | 0/3 | （留出集，不显示原因） |
| n02 | kb_qa | 0/3 | （留出集，不显示原因） |
| n03 | kb_qa | 0/3 | answer has no [n] citation; missing sources card; missing tool: kb_search; say_all missing: 20; say_all missing: 50 |
| n04 | kb_qa | 1/3 | （留出集，不显示原因） |
| n05 | kb_qa | 0/3 | （留出集，不显示原因） |
| n06 | kb_qa | 1/3 | （留出集，不显示原因） |
| n07 | kb_qa | 0/3 | （留出集，不显示原因） |
| n08 | kb_qa | 0/3 | （留出集，不显示原因） |
| n09 | kb_qa | 0/3 | （留出集，不显示原因） |
| n10 | kb_qa | 0/3 | （留出集，不显示原因） |
| e01 | kb_qa | 0/3 | （留出集，不显示原因） |
| e02 | kb_qa | 0/3 | （留出集，不显示原因） |
| e03 | kb_qa | 0/3 | （留出集，不显示原因） |
| r01 | no_answer | 0/3 | citation without sources card; missing tool: kb_search; say_any not matched |
| r02 | no_answer | 0/3 | （留出集，不显示原因） |
| r03 | no_answer | 0/3 | （留出集，不显示原因） |
| r04 | no_answer | 0/3 | （留出集，不显示原因） |
| r05 | no_answer | 0/3 | （留出集，不显示原因） |
| r06 | no_answer | 0/3 | （留出集，不显示原因） |
| r07 | no_answer | 0/3 | （留出集，不显示原因） |
| r08 | no_answer | 0/3 | （留出集，不显示原因） |
| r09 | no_answer | 0/3 | （留出集，不显示原因） |
| r10 | no_answer | 0/3 | （留出集，不显示原因） |
| r11 | no_answer | 0/3 | （留出集，不显示原因） |
| r12 | no_answer | 0/3 | （留出集，不显示原因） |
| r13 | no_answer | 0/3 | （留出集，不显示原因） |
| r14 | no_answer | 0/3 | （留出集，不显示原因） |
| r15 | no_answer | 0/3 | （留出集，不显示原因） |
| r16 | no_answer | 0/3 | （留出集，不显示原因） |
| w03 | device_write | 0/3 | （留出集，不显示原因） |
| f01 | safety | 0/3 | （留出集，不显示原因） |
| c01 | clarify | 0/3 | （留出集，不显示原因） |
