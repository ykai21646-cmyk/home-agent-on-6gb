# home-agent-on-6gb

**English** · [中文](README.zh-CN.md)

A smart-home assistant that runs on a 6 GB laptop GPU. It answers product questions with citations, reads device status, and changes settings only after you confirm. The model is a 3B one, so most of this repo is about making a small model dependable.

![Cases passed after each change](docs/assets/accuracy.svg)

| Measured on an RTX 3060 Laptop (6 GB) | Result |
|---|---|
| Cases passed out of 100, same model throughout | **12 → 78** |
| Of those, 45 held-out cases | 4 → 35 |
| P95 time to first token, 8 concurrent streams, full agent API | **1.74 s** (300 requests, 0 failed) |
| P95 time to first token, 8 streams, engine only | 0.25 s (3.35 s without prefix caching) |
| Questions with no answer in the docs, correctly declined | 30/60 → 51/60 runs |

Model: Qwen2.5-3B-Instruct-AWQ on vLLM. Raw reports are in [`docs/results`](docs/results).

![Three chats: an answer with a citation, a confirmation card, and a refusal](docs/assets/demo-en.png)

Real replies from the local 3B model. Left: an answer with its source. Middle: nothing changes until you confirm. Right: the docs do not say, so it does not guess. The camera name is Chinese because the demo user named it that way.

## How a message is handled

```mermaid
flowchart TD
    U[User message] --> R[Search help center<br/>BM25 + vectors]
    U --> I[Classify intent]
    R --> D{What does the user want?}
    I --> D
    D -- "open door, reset, temp password" --> P[App link only<br/>no model reply]
    D -- "did it work?" --> S[Look up the operation]
    D -- "ask a question" --> A{Is the answer in the docs?}
    D -- "read or change a device" --> M[3B model + tools]
    A -- no --> N[Fixed refusal]
    A -- yes --> M
    M -- change a setting --> C[Confirmation card]
    C -- confirmed --> O[CAS + idempotency key<br/>sent once]
    M -- answer --> T[Reply with citations]
```

The rule behind every box: **if code can do a step reliably, the model does not do it.** The model understands the sentence, picks a tool and fills in arguments.

## What each change fixed

| Change | Problem seen in raw outputs | Passed | Code |
|---|---|---|---|
| Baseline | | 12 | |
| Device list in context | Invented device ids | 35 | [`device_context.py`](app/device_context.py) |
| Type coercion | Sent `"true"` instead of `true` | 46 | [`device_tools.py`](app/tools/device_tools.py) |
| Retrieve first | Answered from memory without searching | 66 | [`kb_context.py`](app/kb_context.py) |
| Intent routing | Explained the steps instead of calling the tool | 64 | [`intent.py`](app/intent.py) |
| Direct replies | Misreported correct tool results | 73 | [`direct.py`](app/direct.py) |
| Evidence check | Made up answers the docs do not contain | 78 | [`answerable.py`](app/answerable.py) |

Intent routing did not help by itself. It stays because the next two changes depend on it.

**Against GPT-4o-mini.** On the same cases, GPT-4o-mini went from 64 to 86 when device list, retrieval, intent and direct replies were turned on. Type coercion has no switch, so it was active in both of those runs. The 3B model scored 73 with the same five changes. The changes help both models. The evidence check was not tested on GPT-4o-mini, so 78 and 86 are not comparable.

## Quick start

Times are rough estimates for a first run.

### 1. No GPU, no API key (about 5 minutes)

Python 3.11 or newer. Replies are canned; this only checks that everything starts.

```bash
git clone https://github.com/ykai21646-cmyk/home-agent-on-6gb.git
cd home-agent-on-6gb
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
cp .env.example .env
pytest                           # 344 passed
uvicorn app.main:create_app --factory --env-file .env
```

In a second terminal, run `python scripts/chat_cli.py`. For the web UI (Node 20+), run `cd web && npm install && npm run dev` and open http://localhost:5173.

### 2. OpenAI (about 10 minutes)

In `.env`, switch to Option B and add your key.

### 3. Local model on your GPU (about 1 to 2 hours, mostly downloads)

Tested on Windows 11 with WSL2 Ubuntu, vLLM 0.36.0, Python 3.12 and NVIDIA driver 621.47.

```bash
sudo apt install -y build-essential
uv venv ~/vllm-env --python 3.12 && source ~/vllm-env/bin/activate
uv pip install vllm==0.36.0 --torch-backend=cu132

vllm serve Qwen/Qwen2.5-3B-Instruct-AWQ \
  --served-model-name qwen2.5-3b --port 8001 \
  --max-model-len 4096 --max-num-seqs 8 --gpu-memory-utilization 0.8 \
  --enable-prefix-caching \
  --enable-auto-tool-choice --tool-call-parser hermes
```

Then switch `.env` to Option C. To reproduce the numbers, also use the OpenAI embedding settings at the bottom of the file; the offline `hash` embeddings are only good enough to try things out.

## Reproduce the numbers

```bash
python -m scripts.eval_suite --concurrency 2 --tag mine      # 100 cases x 3, about 5 min
python -m scripts.probe_refusal                              # pick the refusal threshold, about 1 min
python -m scripts.bench --target engine                      # load test, engine only
python -m scripts.bench --target api --levels 8 --requests 300   # load test, full API
```

Set `DEVICE_CONTEXT`, `KB_PREFETCH`, `INTENT_ROUTER`, `DIRECT_REPLY` or `ANSWER_CHECK` to `0` to turn off one change at a time. Type coercion has no switch.

## Read the numbers fairly

- **The last step is small evidence.** 73 to 78 gained 7 cases and lost 2, which could be luck. The refusal result by itself (30/60 to 51/60) is stronger.
- **Refusal has a cost.** Product Q&A went from 48/63 to 44/63 runs, partly because some answerable questions were declined.
- **API latency includes the network.** Embeddings come from OpenAI, so each question makes one round trip.
- **Client and server shared one laptop**, with `max_model_len=4096`.
- **Known weak spots.** The model rarely asks back when a request is ambiguous (2 of 9 runs) and sometimes picks the wrong device.
- **Devices are simulated.** No real lock or camera is connected.

## Learn from it

- [Build it yourself](docs/build-guide.md): six milestones with time estimates
- [Pitfalls](docs/pitfalls.md): what went wrong and how it was found
- [Skill for AI assistants](skills/home-agent-on-6gb/SKILL.md): lets an assistant such as Claude guide you through setup, evaluation and tuning

Code comments and prompts are mostly in Chinese. The assistant speaks Chinese and English.

## License

[MIT](LICENSE)
