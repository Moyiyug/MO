# skill: python-ml-setup
- 先看服务端绑定的 Python、版本约束、现有工作区 .venv 和支持配置。沿用同一来源、环境指纹及命令已核对的解释器和依赖结果。准备新环境只用工作区 .venv，安装和下载先获批准。
- 用已探测的解释器创建副本式环境（`python -m venv --copies .venv`），不要用指向外部环境的软链接或硬链接。uv 已设 `UV_LINK_MODE=copy`，不要覆盖。
- venv 解释器：Linux/macOS `.venv/bin/python`，Windows `.venv\Scripts\python.exe`；不要依赖 activate。已固定目标仍受当前计划绑定。环境准备好后请求用户在计划面板生成环境修订、重新批准并开始执行，不自行把旧授权切换到新解释器。
- Python 版本按完整 requires-python 范围、requirements marker/extras 和平台选择，不只取第一个版本号。动态 setup.py 依赖只标记未解析，不为探测执行它。
- torch 等原生库的可用版本需要实际安装器解析或官方兼容表支持。无 GPU 时优先建议 CPU 配置；不根据版本号猜 CUDA wheel 地址，不把固定版本自动判为冲突。
- 安装失败先看 run_and_verify 的日志分类和恢复选项。下载故障只按原来源、依赖和环境申请一次重试。再次失败、拒绝或取消后，保留日志并等用户处理。改包版本、索引或系统工具需修订方案再审批。
- 缓存写到工作区：已设置 PIP_CACHE_DIR/UV_CACHE_DIR/HF_HOME 指向工作区 .cache，不要改到 ~ 下。
- 安装成功只说明安装命令结束。复用前批准该环境并用 run_and_verify 核对所需依赖的导入和实际版本：`<venv_python> -c "import 包名; print(包名.__version__)"`。部分安装也必须核对。
