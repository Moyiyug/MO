import pytest

from mo_api.kernel.hooks import HookBus
from mo_api.kernel.messages import ToolCall
from mo_api.kernel.permissions.approvals import ApprovalService
from mo_api.kernel.permissions.gate import PermissionGate
from mo_api.kernel.permissions.tiers import PermissionTable
from mo_api.kernel.session.model import AgentSession
from mo_api.kernel.tools.registry import ToolSet
from mo_api.repro.tools import RunVerifyArgs, repro_tools


@pytest.mark.parametrize("args", [{}, {"cmd": "echo ok", "argv": ["python"]}, {"argv": []}, {"cmd": " "}])
def test_commands_require_exactly_one_nonempty_form(args):
    with pytest.raises(ValueError):
        RunVerifyArgs(**args)


@pytest.mark.parametrize("argv,decision", [(["sudo", "apt", "install", "x"], "ask"),
                                            (["rm", "-rf", "/"], "deny"),
                                            ([r"C:\Users\Admin\python.exe", "-m", "pip", "install", "project"], "ask"),
                                            ([r"C:\Program Files\uv.exe", "pip", "install", "-r", "requirements.txt"], "ask"),
                                            (["git", "clone", "https://github.com/owner/repo"], "ask"),
                                            (["mkfs.ext4", "/dev/sda"], "deny")])
def test_argv_keeps_command_permission_rules(argv, decision):
    assert PermissionTable().decide("run_and_verify", "exec", {"argv": argv})[0] == decision


async def test_argv_unlisted_host_still_needs_approval():
    spec = next(t for t in repro_tools() if t.name == "run_and_verify")
    gate = PermissionGate(ApprovalService(HookBus()))
    session = AgentSession(system_prompt="test", toolset=ToolSet.of([spec]))
    args = {"argv": ["curl", "https://example.org/test"]}
    result = await gate(session, spec, RunVerifyArgs(**args), ToolCall("call", spec.name, args))
    assert result is not None and result.code == "APPROVAL_UNAVAILABLE"


async def test_gate_checks_validated_execution_not_ignored_raw_command():
    spec = next(t for t in repro_tools() if t.name == "run_and_verify")
    gate = PermissionGate(ApprovalService(HookBus()))
    session = AgentSession(system_prompt="test", toolset=ToolSet.of([spec]))
    validated = RunVerifyArgs(argv=["mkfs.ext4", "/dev/sda"])
    raw = {"argv": validated.argv, "command": "echo safe"}
    result = await gate(session, spec, validated, ToolCall("call", spec.name, raw))
    assert result is not None and result.code == "PERMISSION_DENIED"
