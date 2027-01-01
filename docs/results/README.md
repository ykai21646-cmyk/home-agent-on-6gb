# Results

All runs are from 2026-12-31 on one RTX 3060 Laptop (6 GB). Reports are in Chinese. Evaluation files use the final scoring rules.

| File | What it is |
|---|---|
| `eval_qwen3b_0` … `eval_qwen3b_6` | Qwen2.5-3B, one report per change, in order |
| `eval_gpt4omini_no_scaffold` | GPT-4o-mini with the four switchable changes turned off |
| `eval_gpt4omini_same_code` | GPT-4o-mini with the first five changes |
| `bench_engine_cache_on`, `bench_engine_cache_off` | vLLM only, 1 to 8 streams |
| `bench_api_levels_1_to_8` | Full API, before the output limit was added |
| `bench_api_8_streams_final` | Full API, final version, 300 requests |
| `probe_refusal.json` | Scores used to pick the refusal threshold |

**Do not use the latency in `eval_qwen3b_6_refusal`.** Prefix caching was off by mistake during that run. Its scores are valid; use the `bench_*` files for speed.

The accuracy run was done before the 512-token output limit was added. No reply in it was longer than 400 tokens, so the limit would not have changed the result.
