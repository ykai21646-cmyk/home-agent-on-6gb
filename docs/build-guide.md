# Build it yourself

Six milestones. Hours are rough estimates for someone who knows Python and is new to agents; they are not measured.

| | Milestone | Hours | You are done when |
|---|---|---|---|
| M1 | Streaming chat | 4–6 | Replies stream over SSE and every stream ends with a `done` frame, even on errors |
| M2 | Tools with confirmation | 8–12 | No setting changes without a confirmed card |
| M3 | Reliable operations | 8–12 | Two simultaneous confirmations send one command |
| M4 | Retrieval with citations | 6–10 | Every `[n]` in a reply points to a real source |
| M5 | Evaluation suite | 6–10 | One command gives you a score you trust |
| M6 | Local model | 10–20 | The 3B model passes your suite at a latency you accept |

## M1: Streaming chat

Read `app/llm/base.py`, `app/llm/openai_compat.py`, `app/agent.py`. Business code depends only on the `LLMGateway` interface, so moving from OpenAI to vLLM is a config change.

## M2: Tools with confirmation

Read `app/tools/registry.py`, `app/tools/device_tools.py`. A tool never changes a device. It returns a card, and the change goes out through a separate endpoint after the user confirms. Unlocking, temporary passwords and factory reset are not tools at all.

## M3: Reliable operations

Read `app/operations.py`, `app/store/operations.py`. Every state change is a compare-and-set: `UPDATE ... SET status='dispatched' WHERE operation_id=? AND status='draft'`. Only one caller can win. A repeated idempotency key returns the first result.

Sleeping devices apply changes later, so "sent" and "done" are different states, and the user is notified when the change really happens.

## M4: Retrieval with citations

Read `app/kb/`, `app/kb_context.py`. BM25 catches exact terms and vectors catch paraphrases; reciprocal rank fusion merges the two lists.

## M5: Evaluation suite

Read `seed/eval_v1.jsonl`, `scripts/eval_suite.py`. Do this **before** tuning the model.

- Split the cases. For held-out cases, look only at pass or fail. If you read a raw answer, move that case out of the held-out set.
- Run each case three times. Small models are not stable.
- When a scoring rule changes, rescore every old report (`--rescore`).

## M6: Local model

Read `app/device_context.py`, `app/intent.py`, `app/direct.py`, `app/answerable.py`, `scripts/bench.py`. Repeat this loop:

1. Run the suite and read the raw answers of failed regression cases.
2. Find the most common kind of failure.
3. Ask whether code could do that step instead. Usually it can.
4. Change one thing, rerun, and keep the report.

Put what never changes (system prompt, tool definitions) first in the prompt and what varies by user (device list) after it, so requests share the prefix cache.
