from mo_api.kernel import flags


def test_on_by_default(monkeypatch):
    monkeypatch.delenv("MO_AGENT_KERNEL", raising=False)
    assert flags.kernel_mode() == "on"
    assert flags.flow_enabled("proposal")
    for v in ("0", "off", "false", "no"):
        monkeypatch.setenv("MO_AGENT_KERNEL", v)
        assert flags.kernel_mode() == "off"


def test_master_on_flows_follow(monkeypatch):
    monkeypatch.setenv("MO_AGENT_KERNEL", "on")
    assert flags.flow_enabled("guided")
    monkeypatch.setenv("MO_KERNEL_GUIDED", "off")
    assert not flags.flow_enabled("guided")
    assert flags.flow_enabled("report")


def test_flow_on_without_master_is_off(monkeypatch):
    monkeypatch.setenv("MO_AGENT_KERNEL", "off")
    monkeypatch.setenv("MO_KERNEL_QA", "on")
    assert not flags.flow_enabled("qa")
