# home-agent-on-6gb

[English](README.md) · **中文**

在 6GB 显存的笔记本上运行的智能家居助手。它能带引用回答产品问题、查设备状态，改设置前一定先让你确认。模型只有 3B，所以这个项目主要在解决一件事：**怎么让小模型靠得住**。

![每一步改动后答对的题数](docs/assets/accuracy.svg)

| RTX 3060 笔记本（6GB）实测 | 结果 |
|---|---|
| 100 道评测题，模型始终没换 | **12 → 78** |
| 其中 45 道留出题 | 4 → 35 |
| 8 路并发，完整接口的 P95 首字延迟 | **1.74 秒**（300 个请求，无失败） |
| 8 路并发，只测推理引擎 | 0.25 秒（关掉前缀缓存是 3.35 秒） |
| 资料里没有答案时，正确拒答 | 30/60 → 51/60 次 |

模型是 Qwen2.5-3B-Instruct-AWQ，用 vLLM 部署。原始报告在 [`docs/results`](docs/results)。

![三段对话：带引用的回答、确认卡片、拒答](docs/assets/demo-zh.png)

都是本地 3B 模型的真实回答。左：回答带出处。中：确认之前什么都不会改。右：资料里没写，就不乱猜。

## 一句话是怎么处理的

```mermaid
flowchart TD
    U[用户说一句话] --> R[检索帮助中心<br/>BM25 + 向量]
    U --> I[判断意图]
    R --> D{用户想做什么？}
    I --> D
    D -- "开门、恢复出厂、临时密码" --> P[只给 App 入口<br/>不让模型回答]
    D -- "刚才生效了吗" --> S[直接查操作记录]
    D -- "问问题" --> A{资料里有答案吗？}
    D -- "查看或修改设备" --> M[3B 模型 + 工具]
    A -- 没有 --> N[固定说法拒答]
    A -- 有 --> M
    M -- 改设置 --> C[确认卡片]
    C -- 用户确认 --> O[CAS + 幂等键<br/>只下发一次]
    M -- 回答 --> T[带引用的回复]
```

所有设计都来自一条原则：**代码能可靠完成的步骤，就不交给模型。** 模型只负责听懂、选工具、填参数。

## 每一步解决了什么

| 改动 | 从原始回答里看到的问题 | 答对 | 代码 |
|---|---|---|---|
| 基线 | | 12 | |
| 直接给设备清单 | 编造设备编号 | 35 | [`device_context.py`](app/device_context.py) |
| 修正参数类型 | 把 `true` 写成 `"true"` | 46 | [`device_tools.py`](app/tools/device_tools.py) |
| 每轮先检索 | 不查资料，凭印象回答 | 66 | [`kb_context.py`](app/kb_context.py) |
| 判断意图 | 只教步骤，不调工具 | 64 | [`intent.py`](app/intent.py) |
| 代码直接回复 | 工具结果对了，转述时说错 | 73 | [`direct.py`](app/direct.py) |
| 判断有没有答案 | 资料里没写，模型硬编 | 78 | [`answerable.py`](app/answerable.py) |

“判断意图”单独看没有提升，保留它是因为后面两步都要用。

**和 GPT-4o-mini 比：** 同样的题目，打开设备清单、先检索、判断意图、代码直接回复这四项后，GPT-4o-mini 从 64 到 86。修正参数类型没有开关，所以那两次都带着它。3B 带全前五项是 73。这些改动对两个模型都有用。最后一项没有在 GPT-4o-mini 上测过，所以 78 和 86 不能直接比。

## 快速开始

时间是第一次做的粗略估计。

### 1. 没有显卡，也没有 API key（约 5 分钟）

需要 Python 3.11 以上。回复是写死的，只用来确认能跑起来。

```powershell
git clone https://github.com/ykai21646-cmyk/home-agent-on-6gb.git
cd home-agent-on-6gb
python -m venv .venv
.venv\Scripts\Activate.ps1       # mac / Linux：source .venv/bin/activate
pip install -e ".[dev]"
copy .env.example .env           # mac / Linux：cp
pytest                           # 344 passed
uvicorn app.main:create_app --factory --env-file .env
```

另开一个终端运行 `python scripts/chat_cli.py` 就能对话。想看网页版（需要 Node 20 以上）：`cd web`，`npm install`，`npm run dev`，打开 http://localhost:5173 。

### 2. 用 OpenAI（约 10 分钟）

把 `.env` 切到 Option B，填上 key。

### 3. 用自己的显卡（约 1–2 小时，大部分在下载）

测试环境：Windows 11 + WSL2 Ubuntu，vLLM 0.36.0，Python 3.12，NVIDIA 驱动 621.47。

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

然后把 `.env` 切到 Option C。想复现上面的数字，还要用文件末尾的 OpenAI 向量配置；离线的 `hash` 向量只够试跑。

## 复现这些数字

```bash
python -m scripts.eval_suite --concurrency 2 --tag mine      # 100 题各跑 3 次，约 5 分钟
python -m scripts.probe_refusal                              # 选拒答阈值，约 1 分钟
python -m scripts.bench --target engine                      # 只压测推理引擎
python -m scripts.bench --target api --levels 8 --requests 300   # 压测完整接口
```

把 `DEVICE_CONTEXT`、`KB_PREFETCH`、`INTENT_ROUTER`、`DIRECT_REPLY`、`ANSWER_CHECK` 设成 `0`，可以逐项关掉改动做对比。修正参数类型没有开关。

## 怎么看待这些数字

- **最后一步的证据不算强**：73 到 78 是多对 7 题、少对 2 题，有可能是运气。单看拒答（30/60 到 51/60）更有说服力。
- **拒答有代价**：产品问答从 48/63 次降到 44/63 次，有些本来能答的题也被拒了。
- **接口延迟包含网络时间**：向量由 OpenAI 计算，每个问题要来回一次。
- **发请求和跑模型是同一台笔记本**，`max_model_len=4096`。
- **已知短板**：指令不清楚时很少反问（9 次只对 2 次），有时会选错设备。
- **设备是模拟的**，没有接真实的门锁或摄像头。

## 跟着学

- [自己动手搭一遍](docs/build-guide.md)：六个阶段，带时间估计（英文）
- [踩过的坑](docs/pitfalls.md)：出了什么问题，怎么找到的（英文）
- [给 AI 助手用的 Skill](skills/home-agent-on-6gb/SKILL.md)：让 Claude 之类的助手带你安装、评测和调优

## 许可证

[MIT](LICENSE)
