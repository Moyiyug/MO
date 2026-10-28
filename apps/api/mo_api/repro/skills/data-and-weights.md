# skill: data-and-weights
- 先看工作区和 README 是否自带样例数据/自动下载逻辑（torchvision/datasets 库通常会自己下载，走白名单网络）。
- 外部大文件一律用 fetch_asset：它会先报大小并走用户审批，>2GB 会二次确认。不要用 bash 直接 wget/curl 大文件绕过确认。
- HF 资源：fetch_asset 的 hf_repo 参数；国内网络用 hf-mirror。需登录的（gated）用 ask_user 的 secret 卡片要凭据引用，绝不让用户把 token 贴进对话。
- Google Drive/百度网盘等需要人工的：ask_user 请用户下载后给本地路径（path 卡片）。
- 用户给了服务器/集群/内网资源的使用说明：按说明执行，并把它作为项目事实记下（fix_log 的 kind=fact），下次直接用。
- 下载后用 sha256（若 README 提供）或文件大小核对；解压到工作区 data/ 或 weights/。
