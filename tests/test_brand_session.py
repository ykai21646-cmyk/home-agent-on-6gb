import pytest

from app.brand import UnknownBrandError, get_brand
from app.session import InMemorySessionStore


def test_brand_names():
    zh = get_brand("lechange").system_prompt()
    en = get_brand("imou_life").system_prompt()
    assert "小乐" in zh and "乐橙" in zh
    assert "yeemo" in en and "Imou Life" in en
    assert "小乐" not in en


def test_unknown_brand():
    with pytest.raises(UnknownBrandError):
        get_brand("xx")


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_session_created_and_reused():
    st = InMemorySessionStore()
    s1 = st.get_or_create(None, "u1", "lechange")
    s2 = st.get_or_create(s1.id, "u1", "lechange")
    assert s1.id == s2.id and s1.id.startswith("s_")


def test_session_not_shared_across_users_or_brands():
    st = InMemorySessionStore()
    s1 = st.get_or_create(None, "u1", "lechange")
    st.append_turn(s1, "hi", "hello")
    other_user = st.get_or_create(s1.id, "u2", "lechange")
    other_brand = st.get_or_create(s1.id, "u1", "imou_life")
    assert other_user.id != s1.id and st.history(other_user) == []
    assert other_brand.id != s1.id


def test_session_expires():
    clock = Clock()
    st = InMemorySessionStore(ttl_s=60, clock=clock)
    s1 = st.get_or_create(None, "u1", "lechange")
    clock.t += 61
    assert st.get_or_create(s1.id, "u1", "lechange").id != s1.id


def test_history_window():
    st = InMemorySessionStore(max_turns=2)
    s = st.get_or_create(None, "u1", "lechange")
    for i in range(5):
        st.append_turn(s, f"q{i}", f"a{i}")
    h = st.history(s)
    assert [m.content for m in h] == ["q3", "a3", "q4", "a4"]
    assert [m.role for m in h] == ["user", "assistant", "user", "assistant"]
