# Pitfalls

All of these happened while building this project.

## Serving

| Symptom | Cause | Fix |
|---|---|---|
| vLLM installs a CPU build of torch | The NVIDIA driver was too old for the CUDA version | Update the driver, then install with an explicit `--torch-backend` |
| `Failed to find C compiler` at startup | A fresh WSL has no compiler | `sudo apt install build-essential` |
| HTTP 400 on longer chats | `--max-model-len 2048` is too small for tools plus references | 4096 |
| The model sometimes says nothing | It picks the end token first | `LLM_EXTRA_BODY={"min_tokens": 1}` |
| One reply ran for 37 s and 2,134 tokens | No output limit | `LLM_MAX_TOKENS=512` |

## Latency

**Every request took about 0.25 s too long.** The client stopped reading at `[DONE]`, which dropped the connection, and on Windows `localhost` tries IPv6 first. Reading the response to the end and using `127.0.0.1` cut median API latency from 1167 to 746 ms at 8 streams.

**Everything became twice as slow after an experiment.** It looked like a hot GPU. But time per token was unchanged and only the first token was late, which points at prompt processing. Prefix caching was still off from the previous test.

| First token | Time per token | Look at |
|---|---|---|
| Slow | Normal | Prompt length, prefix cache, queueing, network |
| Slow | Slow | GPU load, temperature, power mode |

**8 streams had lower throughput than 4.** Median latency was fine, so the cause was one request: the runaway reply above. Averages hid it and the per-request log showed it.

## Retrieval

**High similarity does not mean the answer is there.** "How much does installation cost?" retrieves "How long does an upgrade take?" Both are about the lock. Of 20 questions with no answer in the docs, 18 still passed the similarity threshold.

What worked was asking the model whether the references answer the question, letting it produce **one token**, and comparing the probabilities of yes and no.

- Separation (AUC) was 0.96, against 0.75 for similarity.
- A JSON answer was tried first. It was cut off by the token limit and looked like a model failure.
- The threshold belongs to one model. Pick it again after switching.

**Telling the model "nothing was found" is not enough.** The 3B model still made up an answer. The refusal has to come from code.

## Evaluation

**The grader was wrong twice.**

- "Nothing *has been* changed yet" was marked as a false claim of success, because the rule searched for "has been".
- A refusal passed the question "Can a duress code be a face?", because the refusal text contains the Chinese word for "cannot", which was also the expected answer.

Read some of the passes too, not only the failures.
