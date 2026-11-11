# skill: windows-quirks
- 常用 Python 命令优先用 run_and_verify 的 argv 数组：程序和参数分开，cwd 单独传仓库内路径。多步骤分开调用，逐步检查结果；不要用 `;` 串命令掩盖中间错误。
- 确需 shell 时先看探测结果：PowerShell 5.1 不支持 `&&`，环境变量用 `$env:NAME`。带引号的程序路径需要调用运算符 `&`；路径单引号要双写。不要把 Bash 的 `export`、`source` 或 heredoc 原样提交。
- .sh 脚本先只读检查；不能可靠迁移时说明需要哪种平台，申请已支持的执行环境。不要自动改用其他 shell 或绕过隔离。
- venv 解释器是 `.venv\Scripts\python.exe`；路径用反斜杠或在 Python 内用 pathlib；中文/空格路径要加引号。
- 编码：设 `PYTHONUTF8=1`；读写文件显式 `encoding='utf-8'`；控制台 GBK 乱码不是错误本身。
- DataLoader `num_workers>0` 在 Windows 用 spawn，脚本没有 `if __name__ == '__main__':` 会报错 → 设 num_workers=0。
- 轮子支持取决于包版本、Python、平台和索引；不得仅凭包名断言没有 Windows 版本。静态画像不等于安装可行，实际解析失败后区分版本冲突、无 wheel、编译、网络和权限；需要替代或跳过时先确认目标范围。
- 路径长度：避免很深的目录；`WinError 206` 时把工作区换短路径。
- 文件被占用（WinError 32）：先结束占用进程，再重试。
