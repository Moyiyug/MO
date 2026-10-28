# skill: windows-quirks
- Shell 是 PowerShell：用 `;` 分隔命令，环境变量 `$env:NAME="v"`，不要用 `export`、`&&`（pwsh7 才支持）、`source`。bash 脚本（.sh）不能直接跑：读出其中命令改写成 pwsh，或用 Git Bash（若存在）。
- venv 解释器是 `.venv\Scripts\python.exe`；路径用反斜杠或在 Python 内用 pathlib；中文/空格路径要加引号。
- 编码：设 `PYTHONUTF8=1`；读写文件显式 `encoding='utf-8'`；控制台 GBK 乱码不是错误本身。
- DataLoader `num_workers>0` 在 Windows 用 spawn，脚本没有 `if __name__ == '__main__':` 会报错 → 设 num_workers=0。
- 无 Windows 轮子：triton、deepspeed、flash-attn、apex（需编译），旧版 bitsandbytes、pycocotools；优先找替代或跳过该功能并在报告注明。
- 路径长度：避免很深的目录；`WinError 206` 时把工作区换短路径。
- 文件被占用（WinError 32）：先结束占用进程，再重试。
