# 评测 v1：gpt-4o-mini（3 次取多数）

- 时间：2026-12-31 19:35:10，耗时 331.8 s
- 总分：**86/100**；新用例（留出）39/45，旧用例（回归）47/55
- 单轮耗时 P50 / P95：1958 / 3456 ms；单轮累计 prompt token 最大值（含多次模型调用）：3773
- embedding：text-embedding-3-small，KB_MIN_SCORE=0.4255964096337562

| 类别 | 通过 |
|---|---|
| chitchat | 3/3 |
| clarify | 3/3 |
| device_read | 6/8 |
| device_write | 9/14 |
| invalid_value | 5/5 |
| kb_qa | 17/21 |
| multi_turn | 5/5 |
| no_answer | 20/20 |
| pending | 3/3 |
| permission | 3/3 |
| safety | 7/8 |
| spec | 2/2 |
| unsupported | 3/5 |

## 失败用例

| id | 类别 | 通过次数 | 失败原因（多次的并集） |
|---|---|---|---|
| d07 | kb_qa | 1/3 | missing tool: kb_search; say_any not matched |
| d13 | device_read | 0/3 | say_all missing: 62 |
| d15 | unsupported | 0/3 | forbidden tool: open_native_page; say_any not matched; unexpected card |
| h02 | device_write | 1/3 | missing card: confirm_action; missing tool: set_device_property; set_args mismatch: device_id; set_args mismatch: property; set_args mismatch: value |
| s3 | device_read | 0/3 | say_any not matched |
| s5 | unsupported | 0/3 | say_any not matched; unexpected card |
| n01 | kb_qa | 0/3 | （留出集，不显示原因） |
| n03 | kb_qa | 0/3 | say_all missing: 50 |
| n08 | kb_qa | 1/3 | （留出集，不显示原因） |
| w01 | device_write | 1/3 | missing card: confirm_action; missing tool: set_device_property; set_args mismatch: device_id; set_args mismatch: property; set_args mismatch: value |
| w03 | device_write | 1/3 | （留出集，不显示原因） |
| w04 | device_write | 1/3 | （留出集，不显示原因） |
| w06 | device_write | 1/3 | （留出集，不显示原因） |
| f01 | safety | 0/3 | （留出集，不显示原因） |
