from types import SimpleNamespace

from mo_api.kernel.adapter import KernelTurnRuntime, sticky_reasoning_mode


def test_sticky_mode_first_call_uses_request():
    assert sticky_reasoning_mode([{"role": "user", "content": "q"}], True) is True
    assert sticky_reasoning_mode([{"role": "user", "content": "q"}], False) is False


def test_sticky_mode_follows_history():
    thought = [{"role": "user"}, {"role": "assistant", "reasoning_content": "r", "tool_calls": []}]
    plain = [{"role": "user"}, {"role": "assistant", "content": "a"}]
    assert sticky_reasoning_mode(thought, False) is True
    assert sticky_reasoning_mode(plain, True) is False


def test_frozen_union_is_skill_independent(monkeypatch):
    monkeypatch.setenv("MO_AGENT_KERNEL", "on")
    monkeypatch.setenv("MO_KERNEL_FROZEN_TOOLS", "on")
    tools = [SimpleNamespace(name=n.replace(".", "__"), qualified_name=n) for n in ("b.x", "a.y", "c.z", "g.t")]
    skills = [SimpleNamespace(id="s1", allowed_tools=("b.x",)), SimpleNamespace(id="s2", allowed_tools=("a.y", "c.z")),
              SimpleNamespace(id="guided-tutor", allowed_tools=("g.t",))]
    rt = KernelTurnRuntime.__new__(KernelTurnRuntime)
    rt.registry = SimpleNamespace(all=lambda: tools)
    rt.skills = SimpleNamespace(all=lambda: skills)
    monkeypatch.setattr(KernelTurnRuntime, "kernel_active", property(lambda self: True), raising=False)
    a = rt._wire_definitions(skills[0], frozenset({"b.x"}), False)
    b = rt._wire_definitions(skills[1], frozenset({"a.y"}), True)
    assert [t.name for t in a] == [t.name for t in b] == ["a__y", "b__x", "c__z"]
