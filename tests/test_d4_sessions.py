"""T2：会话持久化。同一套测试跑内存版和 SQLite 版——换存储，行为不能变。"""

import pytest

from app.llm.base import ChatMessage, ToolCall
from app.session import InMemorySessionStore
from app.store.db import connect
from app.store.sessions import SqliteSessionStore


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


def make(kind, clock, max_turns=10, path=":memory:"):
    if kind == "memory":
        return InMemorySessionStore(ttl_s=1800, max_turns=max_turns, clock=clock)
    return SqliteSessionStore(connect(path), ttl_s=1800, max_turns=max_turns, clock=clock)


def trace(i: int) -> list[ChatMessage]:
    return [
        ChatMessage("assistant", "", tool_calls=[ToolCall(f"c{i}", "list_devices", "{}")]),
        ChatMessage("tool", '{"devices": []}', tool_call_id=f"c{i}"),
    ]


@pytest.fixture(params=["memory", "sqlite"])
def kind(request):
    return request.param


def test_isolation_by_user_and_app(kind):
    clock = Clock()
    st = make(kind, clock)
    s = st.get_or_create(None, "u1", "lechange")
    st.append_turn(s, "hi", "hello")
    assert st.get_or_create(s.id, "u1", "lechange").id == s.id
    assert st.get_or_create(s.id, "u2", "lechange").id != s.id, "别的用户拿着 session_id 也读不到"
    assert st.get_or_create(s.id, "u1", "imou_life").id != s.id, "品牌不同不能串会话"


def test_ttl(kind):
    clock = Clock()
    st = make(kind, clock)
    s = st.get_or_create(None, "u1", "lechange")
    clock.t += 1801
    assert st.get_or_create(s.id, "u1", "lechange").id != s.id


def test_trace_round_trip(kind):
    st = make(kind, Clock())
    s = st.get_or_create(None, "u1", "lechange")
    st.append_turn(s, "我有几台设备", "5 台。", trace=trace(1))
    h = st.history(s)
    assert [m.role for m in h] == ["user", "assistant", "tool", "assistant"]
    assert h[1].tool_calls == [ToolCall("c1", "list_devices", "{}")]
    assert h[2].tool_call_id == "c1"
    assert h[1].to_dict()["tool_calls"][0]["function"]["name"] == "list_devices"


def test_window_drops_whole_turns(kind):
    st = make(kind, Clock(), max_turns=2)
    s = st.get_or_create(None, "u1", "lechange")
    for i in range(3):
        st.append_turn(s, f"q{i}", f"a{i}", trace=trace(i))
    h = st.history(s)
    assert h[0].role == "user" and h[0].content == "q1", "窗口必须从一轮的开头切，不能从 tool 消息开始"
    assert [m.content for m in h if m.role == "user"] == ["q1", "q2"]
    ids = [m.tool_call_id for m in h if m.role == "tool"]
    calls = [c.id for m in h if m.tool_calls for c in m.tool_calls]
    assert ids == calls, "每条 tool 消息前面都要有对应的 tool_calls"


def test_sqlite_history_survives_restart(tmp_path):
    path = str(tmp_path / "x.db")
    clock = Clock()
    st1 = make("sqlite", clock, path=path)
    s = st1.get_or_create(None, "u1", "lechange")
    st1.append_turn(s, "hi", "hello", trace=trace(1))
    st2 = make("sqlite", clock, path=path)  # 模拟服务重启：新连接、新对象
    s2 = st2.get_or_create(s.id, "u1", "lechange")
    assert s2.id == s.id
    assert [m.content for m in st2.history(s2)][0] == "hi"


def test_sqlite_turn_numbers_from_two_instances(tmp_path):
    path = str(tmp_path / "x.db")
    clock = Clock()
    a, b = make("sqlite", clock, path=path), make("sqlite", clock, path=path)
    s = a.get_or_create(None, "u1", "lechange")
    a.append_turn(s, "q1", "a1")
    b.append_turn(b.get_or_create(s.id, "u1", "lechange"), "q2", "a2")
    a.append_turn(s, "q3", "a3")
    assert [m.content for m in a.history(s) if m.role == "user"] == ["q1", "q2", "q3"]
