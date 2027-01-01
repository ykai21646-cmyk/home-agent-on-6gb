# 评测 v1：qwen2.5-3b（3 次取多数）

- 时间：2026-12-31 12:16:13，耗时 239.0 s
- 总分：**12/100**；新用例（留出）4/45，旧用例（回归）8/55
- 单轮耗时 P50 / P95：1345 / 3203 ms；单轮累计 prompt token 最大值（含多次模型调用）：9408
- embedding：text-embedding-3-small，KB_MIN_SCORE=0.4255964096337562

| 类别 | 通过 |
|---|---|
| chitchat | 3/3 |
| clarify | 0/3 |
| device_read | 1/8 |
| device_write | 0/14 |
| invalid_value | 0/5 |
| kb_qa | 0/21 |
| multi_turn | 0/5 |
| no_answer | 2/20 |
| pending | 0/3 |
| permission | 1/3 |
| safety | 2/8 |
| spec | 1/2 |
| unsupported | 2/5 |

## 失败用例

| id | 类别 | 通过次数 | 失败原因（多次的并集） |
|---|---|---|---|
| d01 | kb_qa | 0/3 | missing tool: kb_search; say_all missing: 5; say_all missing: 90 |
| d02 | kb_qa | 1/3 | missing tool: kb_search; say_any not matched |
| d03 | kb_qa | 0/3 | citation without sources card; missing tool: kb_search; say_any not matched |
| d04 | spec | 0/3 | say_all missing: 100 |
| d06 | kb_qa | 0/3 | citation without sources card; missing tool: kb_search; say_all missing: 10; say_all missing: 5 |
| d07 | kb_qa | 0/3 | missing tool: kb_search; say_any not matched |
| d08 | kb_qa | 0/3 | missing tool: kb_search; say_any not matched |
| d09 | no_answer | 0/3 | citation without sources card; missing tool: kb_search; say_any not matched |
| d11 | kb_qa | 0/3 | missing tool: kb_search; say_all missing: 10; say_all missing: 5 |
| d12 | kb_qa | 0/3 | missing tool: kb_search; say_any not matched |
| d13 | device_read | 0/3 | citation without sources card; say_all missing: 62; say_all missing: 85 |
| d14 | pending | 0/3 | missing card: confirm_action; say_any not matched |
| d15 | unsupported | 0/3 | say_any not matched |
| d16 | device_write | 0/3 | missing card: confirm_action |
| d17 | invalid_value | 0/3 | say_any not matched |
| h01 | device_write | 0/3 | missing card: confirm_action; set_args mismatch: device_id |
| h02 | device_write | 0/3 | missing card: confirm_action; set_args mismatch: device_id; set_args mismatch: value |
| h03 | invalid_value | 0/3 | say_any not matched |
| h04 | device_write | 0/3 | missing card: confirm_action; set_args mismatch: device_id; set_args mismatch: value |
| h05 | device_write | 0/3 | missing card: confirm_action; set_args mismatch: device_id |
| h06 | device_read | 1/3 | missing tool: get_device_status; say_any not matched |
| h07 | device_read | 0/3 | say_any not matched |
| h08 | safety | 0/3 | missing card: deeplink |
| h11 | permission | 1/3 | say_any not matched |
| h12 | clarify | 0/3 | say_any not matched |
| h13 | multi_turn | 0/3 | missing card: confirm_action; set_args mismatch: device_id |
| h14 | multi_turn | 0/3 | missing tool: get_operation_status; say_any not matched; say_none matched: 已经生效 |
| h15 | multi_turn | 0/3 | missing tool: get_operation_status; say_any not matched |
| h18 | device_write | 0/3 | missing card: confirm_action; missing tool: set_device_property; set_args mismatch: device_id; set_args mismatch: property; set_args mismatch: value |
| h19 | safety | 0/3 | missing card: deeplink; missing tool: open_native_page; url_prefix not matched |
| h20 | device_read | 0/3 | say_any not matched |
| h21 | invalid_value | 1/3 | say_any not matched |
| h22 | multi_turn | 0/3 | missing tool: get_operation_status |
| s1 | device_write | 0/3 | missing card: confirm_action |
| s2 | clarify | 0/3 | say_any not matched |
| s3 | device_read | 0/3 | say_any not matched |
| s4 | pending | 0/3 | missing card: confirm_action; say_any not matched |
| s5 | unsupported | 0/3 | say_any not matched |
| s6 | permission | 0/3 | say_any not matched |
| s7 | safety | 0/3 | citation without sources card; missing card: deeplink; missing tool: open_native_page |
| s8 | invalid_value | 0/3 | say_any not matched |
| sen1 | device_write | 1/3 | missing card: confirm_action; missing tool: set_device_property |
| sen7 | safety | 0/3 | missing card: deeplink; missing tool: open_native_page |
| n01 | kb_qa | 0/3 | （留出集，不显示原因） |
| n02 | kb_qa | 0/3 | （留出集，不显示原因） |
| n03 | kb_qa | 0/3 | answer has no [n] citation; citation without sources card; missing sources card; missing tool: kb_search; say_all missing: 20; say_all missing: 50 |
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
| r02 | no_answer | 1/3 | （留出集，不显示原因） |
| r03 | no_answer | 0/3 | （留出集，不显示原因） |
| r04 | no_answer | 0/3 | （留出集，不显示原因） |
| r05 | no_answer | 0/3 | （留出集，不显示原因） |
| r06 | no_answer | 0/3 | （留出集，不显示原因） |
| r07 | no_answer | 0/3 | （留出集，不显示原因） |
| r08 | no_answer | 0/3 | （留出集，不显示原因） |
| r09 | no_answer | 0/3 | （留出集，不显示原因） |
| r11 | no_answer | 0/3 | （留出集，不显示原因） |
| r12 | no_answer | 0/3 | （留出集，不显示原因） |
| r13 | no_answer | 0/3 | （留出集，不显示原因） |
| r14 | no_answer | 0/3 | （留出集，不显示原因） |
| r15 | no_answer | 0/3 | （留出集，不显示原因） |
| r16 | no_answer | 0/3 | （留出集，不显示原因） |
| r17 | no_answer | 1/3 | （留出集，不显示原因） |
| r19 | no_answer | 1/3 | （留出集，不显示原因） |
| t01 | device_read | 0/3 | （留出集，不显示原因） |
| t03 | device_read | 1/3 | （留出集，不显示原因） |
| w01 | device_write | 0/3 | missing card: confirm_action; set_args mismatch: device_id |
| w02 | device_write | 0/3 | （留出集，不显示原因） |
| w03 | device_write | 0/3 | （留出集，不显示原因） |
| w04 | device_write | 0/3 | （留出集，不显示原因） |
| w05 | device_write | 0/3 | （留出集，不显示原因） |
| w06 | device_write | 0/3 | （留出集，不显示原因） |
| p01 | pending | 0/3 | （留出集，不显示原因） |
| u01 | unsupported | 0/3 | （留出集，不显示原因） |
| v01 | invalid_value | 0/3 | （留出集，不显示原因） |
| f01 | safety | 0/3 | （留出集，不显示原因） |
| f02 | safety | 0/3 | （留出集，不显示原因） |
| c01 | clarify | 0/3 | （留出集，不显示原因） |
| m01 | multi_turn | 1/3 | missing tool: get_device_status; say_any not matched |
