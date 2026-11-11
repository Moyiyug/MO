# skill: python-ml-setup
- 先看服务端绑定的可运行 Python、版本约束和支持配置；已批准复用现有解释器且无需依赖时直接使用。需要新环境时只建工作区 .venv，安装和下载先获批准，不修改系统/全局环境。
- 用已探测的解释器创建副本式环境（`python -m venv --copies .venv`），不要用指向外部环境的软链接或硬链接。uv 已设 `UV_LINK_MODE=copy`，不要覆盖。
- venv 解释器：Linux/macOS `.venv/bin/python`，Windows `.venv\Scripts\python.exe`；不要依赖 activate。已固定目标仍受当前计划绑定。环境准备好后请求用户在计划面板生成环境修订、重新批准并开始执行，不自行把旧授权切换到新解释器。
- Python 版本按完整 requires-python 范围、requirements marker/extras 和平台选择，不只取第一个版本号。动态 setup.py 依赖只标记未解析，不为探测执行它。
- torch 等原生库的可用版本需要实际安装器解析或官方兼容表支持。无 GPU 时优先建议 CPU 配置；不根据版本号猜 CUDA wheel 地址，不把固定版本自动判为冲突。
- 安装失败先看 classify_error 和真实日志，区分求解冲突、缺 wheel、编译、网络及权限。改包版本、索引或镜像会改变环境/授权范围，先确认，再用 fix_log 记录原因和回滚方式。
- 缓存写到工作区：已设置 PIP_CACHE_DIR/UV_CACHE_DIR/HF_HOME 指向工作区 .cache，不要改到 ~ 下。
- 装完立刻用 run_and_verify 验证：`<venv_python> -c "import 包名; print(包名.__version__)"`。
