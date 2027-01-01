---
name: home-agent-on-6gb
description: Guide someone through running, evaluating, tuning or learning from the home-agent-on-6gb repo, a smart-home agent on a 3B model and a 6 GB GPU. Use for setup, vLLM problems, eval or load-test questions, or adapting it to another model or domain.
---

# home-agent-on-6gb

Help the user get results from this repo. Reply in their language. They may be new to LLM serving, so explain each term the first time and give one step at a time.

## Start here

Find out what they want, then use the matching section. Ask at most one question.

- Run it → **Setup**
- Something is broken or slow → **Diagnose**
- Improve accuracy, change the model or domain → **Tune**
- Learn how it works → walk through `docs/build-guide.md` one milestone at a time

## Setup

Follow the three levels in `README.md` in order: fake model, OpenAI, local vLLM. Do not skip level 1; it separates install problems from model problems.

- Confirm `pytest` passes before touching a model.
- Never read, print or commit `.env`. Ask the user to paste keys into it themselves.
- Switching between OpenAI and vLLM changes provider, URL, model and `LLM_EXTRA_BODY` together.
- With vLLM plus OpenAI embeddings, `EMBED_BASE_URL` and `EMBED_API_KEY` must be set, or embedding calls go to vLLM.
- On Windows, use `127.0.0.1`, not `localhost`.

## Diagnose

Get evidence before naming a cause. Check `docs/pitfalls.md` first.

1. Is vLLM up? `curl http://127.0.0.1:8001/v1/models`
2. Run `python -m scripts.bench --target engine --levels 1`. On an RTX 3060 Laptop, expect a median first token near 100 ms, about 10 ms per token and about 95% prefix-cache hits.
3. First token slow but time per token normal: prompt processing. Check the prefix cache. A `-` in the hit column means it is off.
4. Both slow: GPU. Check `nvidia-smi`, power mode and temperature.
5. Engine fast but API slow: compare with `--target api`. The rest is embedding network time, intent and evidence checks, and second model calls.

## Tune

1. Run `python -m scripts.eval_suite --concurrency 2 --tag before`.
2. Read raw answers of failed **regression** cases in the JSON report. Group them and pick the largest group.
3. Prefer moving that step into code over editing the prompt.
4. Change one thing and rerun with a new tag. Report gains and losses, not just the total.

Rules that keep the score honest:

- For `split=new` cases, report only pass counts. Do not open their answers.
- Do not tune the refusal threshold on `eval_v1.jsonl`. Use `seed/refusal_dev.jsonl`.
- After changing the model, rerun `python -m scripts.probe_refusal` and set `ANSWER_MIN_SCORE` to the value it prints.
- After changing a scoring rule, rescore old reports with `--rescore`.
- A difference of a few cases out of 100 can be luck. Say so.

## Adapt to another domain

Replace these together, then write new eval cases before tuning:

| What | Where |
|---|---|
| Knowledge | `kb/*.md` |
| Devices and properties | `app/devices/`, `seed/capability_*.json` |
| Tools | `app/tools/` |
| Names and prompts | `app/brand.py`, `prompts/` |
| High-risk actions | `app/direct.py` |
| Eval cases | `seed/eval_v1.jsonl`, `seed/refusal_dev.jsonl` |

## Do not weaken

- A device change needs a confirmed card.
- Unlocking, temporary passwords and factory reset are never executable tools.
- State changes use compare-and-set in the database.
- Do not claim a change is done until the device reports it.

Devices here are simulated. Tell the user that connecting real locks needs its own security review.
