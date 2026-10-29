from mo_api.kernel.sandbox.platform import ShellSpec
from mo_api.kernel.permissions.tiers import PermissionTable
from mo_api.kernel.tools.builtin.bash import BASH_TOOL, shell_tool


def test_posix_keeps_bash():
    assert shell_tool("linux") is BASH_TOOL
    assert shell_tool("darwin") is BASH_TOOL


def test_windows_powershell_51_gets_native_pwsh_tool():
    t = shell_tool("windows", ShellSpec("powershell", ("powershell.exe",), "5.1.22621"))
    assert t.name == "pwsh" and "Windows PowerShell 5.1" in t.description
    assert "Out-File -Encoding utf8" in t.description and "not bash" in t.description
    assert "command" in t.args_model.model_json_schema()["properties"]


def test_windows_pwsh7_description():
    t = shell_tool("windows", ShellSpec("pwsh", ("pwsh.exe",), "7.4.6"))
    assert t.name == "pwsh" and "PowerShell 7" in t.description and "5.1:" not in t.description


def test_windows_cmd_only_falls_back_to_bash_tool():
    assert shell_tool("windows", ShellSpec("cmd", ("cmd.exe",))) is BASH_TOOL


def test_pwsh_gets_shell_rules():
    table = PermissionTable()
    assert table.decide("pwsh", "exec", {"command": "Format-Volume -DriveLetter D"})[0] == "deny"
    assert table.decide("pwsh", "exec", {"command": "sudo rm"})[0] == "ask"
