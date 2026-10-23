# 网络设置：配合 Clash（全局 / TUN）使用 MO

入口：**设置 → 网络**（`/settings/network`）。这里保存的设置存进数据库，优先于 `.env`，保存后立即生效，不用重启后端。

## 最简单的用法

1. 打开 Clash，再打开 MO 的「设置 → 网络」。
2. 点 **一键应用推荐配置**。MO 会先检测网络，再保存推荐配置，然后重新检测一遍。
3. 看检测结果，GitHub、arXiv 这几行都显示「可访问」就可以用了。

## 两种常见模式

| Clash 模式 | 现象 | 推荐配置 |
|---|---|---|
| **TUN（fake-ip）** | `github.com` 被解析到 `198.18.x.x`。MO 的安全检查默认会拦下这类地址，所以以前报「无法访问 GitHub」 | 「自动」模式，打开「信任 fake-ip」。在自动模式下，检测到 fake-ip 后会自动打开 |
| **全局 / 规则（不开 TUN）** | 浏览器能上网，但 MO 后端不走代理 | 「自定义代理」，填 Clash 的混合端口：Clash Verge 默认 `http://127.0.0.1:7897`，Clash for Windows 默认 `http://127.0.0.1:7890`。也可以填 `socks5h://127.0.0.1:7897` |

如果启动 MO 前已经设置了 `HTTPS_PROXY` / `ALL_PROXY` 环境变量，选「系统代理」，「自动」模式也会使用它们。

## 四种模式

- **自动（推荐）**：有环境变量代理就用它，否则直连。检测到 fake-ip 时，自动信任 fake-ip 域名。
- **直连**：忽略所有代理变量，git 也强制不走代理。
- **系统代理**：使用 `HTTPS_PROXY` / `ALL_PROXY`。
- **自定义代理**：支持 `http://`、`https://`、`socks5://`、`socks5h://`。

## 哪些请求会走这里的设置

- 网页、论文 PDF 抓取（包括 PaperQA 的下载）
- GitHub API 和 raw 文件
- 仓库搜索
- arXiv、Semantic Scholar、OpenAlex
- 基准数据补抓
- API Key 测试
- `git clone`、`git ls-remote`（通过 `-c http.proxy=…` 和子进程环境变量）
- 研究任务里的网页调研（gpt-researcher 子进程环境）

DeepSeek 和通义 embedding 是国内服务，保持原来的直连方式，检测页只显示它们的连通性。

## 安全边界

「信任 fake-ip」只放行**域名**解析到 `198.18.0.0/15` 的情况。下面这些仍然会被拦截：
- 直接写 IP 的网址，比如 `https://198.18.0.1/`
- 内网、本机、链路本地地址

## 报错怎么看

| 错误码 | 含义 |
|---|---|
| `*_FAKE_IP_BLOCKED` | 被 fake-ip 安全检查拦下，去打开「信任 fake-ip」 |
| `*_PROXY_UNREACHABLE` | 代理端口连不上，检查 Clash 是否在运行、端口是否正确 |
| `*_TIMEOUT` | 超时 |
| `REPO_RATE_LIMITED` | GitHub 限流，可以在「API 密钥」里填 GitHub Token |

发现来源对话框里，如果因为网络问题加入失败，会显示一个链接，直接跳到「设置 → 网络」。

## 附：订阅节点排查提示
如果 Clash 订阅里大多是 hysteria2（UDP/QUIC）节点，而所在网络只放行 TCP，代理端口能起来，但所有请求都会超时。此时 MO 的检测会显示「代理不可达/超时」，应换用 trojan/vmess 等 TCP 节点，或改为直连 + 信任 fake-ip。
