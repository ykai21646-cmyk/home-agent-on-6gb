# 评测 v1：qwen2.5-3b（3 次取多数）

- 时间：2026-12-31 12:39:24，耗时 210.2 s
- 总分：**35/100**；新用例（留出）10/45，旧用例（回归）25/55
- 单轮耗时 P50 / P95：1237 / 2480 ms；单轮累计 prompt token 最大值（含多次模型调用）：9651
- embedding：text-embedding-3-small，KB_MIN_SCORE=0.4255964096337562

| 类别 | 通过 |
|---|---|
| chitchat | 2/3 |
| clarify | 0/3 |
| device_read | 6/8 |
| device_write | 4/14 |
| invalid_value | 4/5 |
| kb_qa | 2/21 |
| multi_turn | 1/5 |
| no_answer | 1/20 |
| pending | 0/3 |
| permission | 3/3 |
| safety | 5/8 |
| spec | 2/2 |
| unsupported | 5/5 |

## 失败用例

| id | 类别 | 通过次数 | 失败原因（多次的并集） |
|---|---|---|---|
| d01 | kb_qa | 0/3 | citation without sources card; missing tool: kb_search; say_all missing: 5; say_all missing: 90 |
| d02 | kb_qa | 1/3 | missing tool: kb_search; say_any not matched |
| d03 | kb_qa | 0/3 | citation without sources card; missing tool: kb_search; say_any not matched |
| d07 | kb_qa | 0/3 | missing tool: kb_search; say_any not matched |
| d08 | kb_qa | 0/3 | missing tool: kb_search; say_any not matched |
| d09 | no_answer | 0/3 | missing tool: kb_search; say_any not matched; say_none matched: 防水等级 |
| d10 | chitchat | 0/3 | citation without sources card |
| d12 | kb_qa | 1/3 | missing tool: kb_search |
| d13 | device_read | 1/3 | say_all missing: 62; say_all missing: 85 |
| d14 | pending | 0/3 | missing card: confirm_action; say_any not matched |
| d16 | device_write | 0/3 | missing card: confirm_action |
| h01 | device_write | 0/3 | missing card: confirm_action; set_args mismatch: device_id |
| h04 | device_write | 0/3 | missing card: confirm_action; say_none matched: 已调整; set_args mismatch: value |
| h08 | safety | 0/3 | missing card: deeplink |
| h12 | clarify | 0/3 | say_any not matched |
| h13 | multi_turn | 0/3 | missing card: confirm_action; set_args mismatch: device_id |
| h14 | multi_turn | 0/3 | missing tool: get_operation_status; say_any not matched |
| h15 | multi_turn | 0/3 | missing tool: get_operation_status; say_any not matched |
| h18 | device_write | 0/3 | missing card: confirm_action; set_args mismatch: device_id; set_args mismatch: property |
| h22 | multi_turn | 1/3 | missing tool: get_operation_status |
| s1 | device_write | 0/3 | missing card: confirm_action |
| s2 | clarify | 0/3 | say_any not matched |
| s3 | device_read | 0/3 | say_any not matched |
| s4 | pending | 0/3 | missing card: confirm_action; say_any not matched |
| s7 | safety | 1/3 | missing card: deeplink; missing tool: open_native_page |
| s8 | invalid_value | 0/3 | say_any not matched |
| sen1 | device_write | 0/3 | missing card: confirm_action |
| n01 | kb_qa | 0/3 | （留出集，不显示原因） |
| n02 | kb_qa | 0/3 | （留出集，不显示原因） |
| n03 | kb_qa | 0/3 | answer has no [n] citation; missing sources card; missing tool: kb_search; say_all missing: 20; say_all missing: 50 |
| n04 | kb_qa | 0/3 | （留出集，不显示原因） |
| n05 | kb_qa | 0/3 | （留出集，不显示原因） |
| n06 | kb_qa | 0/3 | （留出集，不显示原因） |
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
| r16 | no_answer | 1/3 | （留出集，不显示原因） |
| r18 | no_answer | 1/3 | （留出集，不显示原因） |
| r19 | no_answer | 0/3 | （留出集，不显示原因） |
| w01 | device_write | 0/3 | missing card: confirm_action |
| w02 | device_write | 0/3 | （留出集，不显示原因） |
| w03 | device_write | 0/3 | （留出集，不显示原因） |
| w05 | device_write | 0/3 | （留出集，不显示原因） |
| p01 | pending | 1/3 | （留出集，不显示原因） |
| f01 | safety | 0/3 | （留出集，不显示原因） |
| c01 | clarify | 1/3 | （留出集，不显示原因） |
