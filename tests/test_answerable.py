"""资料里没有答案就由代码拒答；判断不出来、要操作设备时，一律照常。"""

from __future__ import annotations

import json
import math

import httpx
import pytest

from app.agent import run_turn
from app.answerable import (
    LIMIT,
    REFUSAL,
    AnswerChecker,
    build_checker,
    evidence,
    is_follow_up,
    log_odds,
    spec_line,
)
from app.config import Settings
from app.llm.scripted import ScriptedGateway, call
from app.schemas import CardFrame, ChatRequest, DeltaFrame
from app.session import InMemorySessionStore
from scripts.eval_suite import load_suite
from scripts.probe_refusal import ROOT, auc, blocked, counts, pick
from tests.conftest import collect
from tests.d5_support import USER, world5
from tests.test_intent import Router

pytestmark = pytest.mark.anyio


def reply(**probs: float) -> dict:
    top = [{"token": k, "logprob": math.log(v)} for k, v in probs.items()]
    return {"choices": [{"logprobs": {"content": [{"top_logprobs": top}]}}]}


def test_log_odds():
    assert log_odds(reply(**{"是": 0.5, " 是": 0.25, "否": 0.25})) == pytest.approx(math.log(3))
    assert log_odds(reply(**{"否": 0.9, "这": 0.1})) == -LIMIT
    assert log_odds(reply(**{"是": 0.9})) == LIMIT
    assert log_odds(reply(**{"这": 1.0})) is None


async def test_checker_asks_for_one_token():
    def handler(req: httpx.Request):
        body = json.loads(req.content)
        assert body["max_tokens"] == 1 and body["logprobs"]
        assert body["messages"][1]["content"].endswith('问题："电量\\n要求"')
        return httpx.Response(200, json=reply(**{"是": 0.5, "否": 0.5}))

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    assert await AnswerChecker("http://x/v1", "", "m", 0, client).score("电量\n要求", "资料") == 0


def test_spec_line_is_readable_and_empty_without_data():
    line = spec_line("门锁", {"key_capacity": {"face": 20}, "storage": ["cloud", "sd"], "talk": True})
    assert line == "门锁：最多可录入 人脸 20 个；录像存储方式：云存储、SD 卡"
    assert spec_line("门锁", {"talk": True}) == ""
    assert "没有查到" in evidence("", "")


class Checker:
    min_score = 0.0

    def __init__(self, score):
        self.result, self.seen = score, []

    async def score(self, query, material):
        self.seen.append(material)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


async def turn(score, answer, intent="knowledge", texts=("门锁能防水吗",), app_id="lechange"):
    w, store, sid = world5(), InMemorySessionStore(), None
    w.deps.kb_prefetch, w.deps.router, w.deps.checker = True, Router(intent), Checker(score)
    for text in texts:
        llm = ScriptedGateway(list(answer) if isinstance(answer, list) else [answer])
        req = ChatRequest.model_validate({"text": text, "session_id": sid, "client": {"app_id": app_id}})
        frames = await collect(run_turn(req, USER, llm, store, tools=w.reg, deps=w.deps))
        assert frames[-1].finish_reason == "stop"
        sid = frames[0].session_id
    said = "".join(f.text for f in frames if isinstance(f, DeltaFrame))
    return said, llm, w.deps.checker, frames, store


async def test_no_answer_is_refused_by_code_without_sources():
    said, llm, checker, frames, store = await turn(-5, "门锁可以防水 [1]。")
    assert said == REFUSAL["zh"]
    assert not [f for f in frames if isinstance(f, CardFrame)]
    assert not {"kb_search", "get_model_capabilities"} & {t.name for t in llm.calls[0].tools}
    session = store.get_or_create(frames[0].session_id, USER, "lechange")
    assert store.history(session)[-1].content == REFUSAL["zh"]  # 模型编的话不能进历史
    assert "指纹 100 个" in checker.seen[0]


async def test_english_refusal():
    said, *_ = await turn(-5, "Yes, it is.", texts=("Is the lock waterproof?",), app_id="imou_life")
    assert said == REFUSAL["en"]


@pytest.mark.parametrize("score", [5, 0, None, RuntimeError("down")])
async def test_answers_normally_when_supported_or_unknown(score):
    said, *_ = await turn(score, "可以的。")
    assert said == "可以的。"


@pytest.mark.parametrize("intent", ["status", "control", "high_risk", "other"])
async def test_other_intents_are_never_refused(intent):
    said, _, checker, *_ = await turn(-5, "你好。", intent=intent)
    assert said == "你好。" and checker.seen == []


async def test_misrouted_device_request_can_still_use_tools():
    said, *_ = await turn(-5, [[call("list_devices")], "有三台。"], texts=("帮我看看都有哪些设备",))
    assert said == "有三台。"


async def test_follow_up_is_not_refused():
    said, *_ = await turn(-5, "书房的是 50%。", texts=("入户门锁能录几个指纹", "那书房的呢"))
    assert said == "书房的是 50%。"
    assert not is_follow_up("那书房的呢", False) and is_follow_up("How much is it then?", True)


def test_only_built_for_vllm():
    assert build_checker(Settings(llm_provider="openai")) is None
    assert build_checker(Settings(llm_provider="vllm", answer_check=0)) is None
    assert build_checker(Settings(llm_provider="vllm", answer_min_score=-7.5)).min_score == -7.5


def row(score, answerable):
    return {"x": score, "answerable": answerable}


def test_pick_limits_false_blocks():
    rows = [row(s, True) for s in (-7, 8, 9)] + [row(s, False) for s in (-9, -8, 7, 8.5)]
    t = pick(rows, "x")
    assert counts(rows, "x", t) == (3, 1) and 7 < t < 8
    assert not blocked(row(None, True), "x", 0)
    assert auc([row(9, True), row(1, False)], "x") == 1


def test_dev_questions_do_not_overlap_the_suite():
    lines = (ROOT / "seed/refusal_dev.jsonl").read_text(encoding="utf-8").splitlines()
    dev = [json.loads(line) for line in lines]
    assert sum(r["answerable"] for r in dev) == 26 and len({r["query"] for r in dev}) == 46
    assert not {r["query"] for r in dev} & {t for c in load_suite() for t in c["turns"]}
