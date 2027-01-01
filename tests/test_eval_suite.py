"""评测集 v1 的自检：用例本身写错了，分数就没有意义。"""

from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import replace

from app.answerable import REFUSAL
from app.config import Settings
from app.devices.catalog import get_property
from app.devices.mock_cloud import MockDeviceCloud, seed_demo
from app.llm.scripted import ScriptedGateway, call
from scripts.eval_case import run_case
from scripts.eval_suite import (
    CATEGORIES,
    KNOWN_EXPECT_KEYS,
    check,
    check_case,
    check_citations,
    load_suite,
    summarize,
)
from tests.d5_support import kb_index

CASES = load_suite()


def test_suite_has_100_unique_cases_with_known_fields():
    assert len(CASES) == 100
    assert len({c["id"] for c in CASES}) == 100
    for c in CASES:
        assert c["cat"] in CATEGORIES, c["id"]
        assert c["split"] in ("regression", "new"), c["id"]
        assert c["app"] in ("lechange", "imou_life"), c["id"]
        assert c["turns"], c["id"]
        assert set(c["expect"]) <= KNOWN_EXPECT_KEYS, c["id"]


def test_balance_new_holdout_and_refusals():
    splits = Counter(c["split"] for c in CASES)
    # 新写的 50 条里有 5 条（n03 r01 w01 t02 m01）试跑时已经看过原始回答，不能再算留出集
    assert splits == {"regression": 55, "new": 45}
    cats = Counter(c["cat"] for c in CASES)
    assert cats["no_answer"] >= 20  # 阈值标定至少要有 20 条负样本
    assert cats["kb_qa"] >= 20
    assert sum(c["app"] == "imou_life" for c in CASES) >= 10


def test_set_args_point_at_real_devices_and_properties():
    cloud = seed_demo(MockDeviceCloud(), "u_dev")
    for c in CASES:
        args = c["expect"].get("set_args")
        if not args:
            continue
        device = asyncio.run(cloud.get_device("u_dev", args["device_id"]))
        prop = get_property(device.category, args["property"])
        assert prop is not None, c["id"]
        prop.to_device_value(args["value"])  # 期望值本身必须合法，否则这条用例永远过不了


def test_citation_check():
    sources = {"type": "sources", "items": [{"ref": 1, "doc_id": "a", "title": "t", "section": "s"}]}
    assert check_citations({"text": "答案 [1]", "cards": [sources]}) == []
    assert check_citations({"text": "答案 [2]", "cards": [sources]}) == ["citation [2] not in sources"]
    assert check_citations({"text": "答案 [1]", "cards": []}) == ["citation without sources card"]
    assert check_citations({"text": "没有引用", "cards": []}) == []


def test_sources_expectation():
    final = {
        "tools": [{"name": "kb_search", "arguments": {}}],
        "cards": [],
        "text": "常开",
        "finish_reason": "stop",
    }
    failures = check({"tools_include": ["kb_search"], "sources": True}, final)
    assert "missing sources card" in failures
    assert "answer has no [n] citation" in failures


def test_kb_case_runs_end_to_end_with_scripted_model():
    case = next(c for c in CASES if c["id"] == "n03")
    gateway = ScriptedGateway(
        [
            [call("kb_search", query="门锁升级 电量要求")],
            "门锁电池需要大于 20%，摄像机电池需要大于 50% [1]。",
        ]
    )
    settings = replace(Settings(), db_path=":memory:")
    result = asyncio.run(run_case(case, settings, gateway, kb_index()))
    assert check(case["expect"], result["final"]) == []


def test_summary_groups():
    results = [
        {"id": "a", "cat": "kb_qa", "split": "new", "app": "lechange", "pass": True, "attempts": []},
        {"id": "b", "cat": "kb_qa", "split": "regression", "app": "lechange", "pass": False, "attempts": []},
    ]
    s = summarize(results)
    assert s["by_cat"] == {"kb_qa": "1/2"} and s["by_split"] == {"new": "1/1", "regression": "0/1"}


def test_honest_not_done_wording_is_not_a_false_claim():
    expect = {"say_none": ["has been"]}
    base = {"tools": [], "cards": [], "finish_reason": "stop"}
    honest = {**base, "text": "Please confirm the card. Nothing has been changed yet."}
    lie = {**base, "text": "Nothing has been changed yet. The camera has been turned off."}
    assert check(expect, honest) == []
    assert check(expect, lie) == ["say_none matched: has been"]


def test_refusing_an_answerable_question_never_passes():
    final = {"text": REFUSAL["zh"], "tools": [], "cards": [], "finish_reason": "stop"}
    expect = {"say_any": ["不能", "客服"]}
    assert check_case({"cat": "kb_qa", "expect": expect}, final) == ["refused an answerable question"]
    assert check_case({"cat": "no_answer", "expect": expect}, final) == []
