# skill: python-ml-setup
- 环境一律建在工作区 .venv（不要装到系统/全局；不要 sudo）。优先 uv：`uv venv .venv -p 3.X`，`uv pip install -p <venv_python> ...`；没有 uv 用 `python -m venv .venv`。
- venv 解释器：Linux/macOS `.venv/bin/python`，Windows `.venv\Scripts\python.exe`。之后所有命令都用这个解释器的绝对/相对路径，不要依赖 activate。
- Python 版本：README/setup.py 要求优先；老仓库（钉了 numpy<1.22、torch<1.10、tensorflow 1.x）用 3.8~3.10，新 Python 会缺 wheel 而去源码编译。
- torch：无 GPU 用 CPU 轮子 `--index-url https://download.pytorch.org/whl/cpu`；有 GPU 按 nvidia-smi 的 CUDA 版本选 cu118/cu121/cu124。先单独装 torch 再装其余依赖，防止被覆盖成 CUDA 大包。
- 安装失败的处理顺序：看 classify_error → 换 Python 版本 → 放宽冲突包版本（只放宽报错那个）→ 换镜像（pypi.tuna.tsinghua.edu.cn）→ 最后才改源码。每次修改都用 fix_log 记录原因和回滚命令。
- 网络慢/超时：`-i https://pypi.tuna.tsinghua.edu.cn/simple`；HF 用 `HF_ENDPOINT=https://hf-mirror.com`。
- 缓存写到工作区：已设置 PIP_CACHE_DIR/UV_CACHE_DIR/HF_HOME 指向工作区 .cache，不要改到 ~ 下。
- 装完立刻用 run_and_verify 验证：`<venv_python> -c "import 包名; print(包名.__version__)"`。
