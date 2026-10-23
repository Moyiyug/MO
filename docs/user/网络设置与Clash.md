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

## 附：IPv6 fake-ip、自动识别与自定义网段
开启 IPv6 的 Clash TUN 会给同一个域名同时返回 IPv4 和 IPv6 假地址。例如 Clash Verge 下，arxiv.org 会解析为 198.18.0.213 和 2001:2::d3。
MO 内置识别以下 fake-ip 网段：198.18.0.0/15、2001:2::/48（Clash Verge 的 fake-ip-range6）、fdfe:dcba:9876::/64（mihomo 文档示例）和 fc00::/18（sing-box）。`::ffff:198.18.x.x` 这种 IPv4 映射写法同样识别。只有 IPv4 或只有 IPv6 的情况都支持。
- **自动识别**：点「检测」时，MO 会解析多个知名公网域名。如果它们都落在同一个保留或私有网段里，并且各自拿到不同的地址（fake-ip 的典型特征），MO 会记下这个网段，显示为「检测已自动识别」，并推荐打开信任。如果 Clash 的 external-controller（9090/9097）无需密钥，MO 也会读取它的混合端口和 fake-ip 网段。需要密钥时跳过。
- **自定义网段**：如果改过 fake-ip-range，可以在「设置 → 网络 → 自定义 fake-ip 网段」中填写。
- **使用显式代理时**（自定义 http/socks5h，或系统代理）：域名由代理在远端解析，MO 不再用本机 DNS 结果做判断。直接写 IP 的网址、localhost、*.lan、*.local 和单段主机名仍然拦截。
- **系统代理**：「系统」模式会依次读取环境变量、Windows 注册表的 ProxyServer 和 macOS 的 `scutil --proxy`。
- 检测会扫描常见本机代理端口：7897（Clash Verge）、7890-7893、1080、10808/10809（v2rayN）、2080（sing-box）、6152/6153（Surge）、8889。
- 本机、链路本地、组播和云元数据地址无论如何都会被拦截。
- 批量加入失败时，每一条都会以 `NOTEBOOK_BATCH_ADD_FAILED … code=…` 写入后端日志。提示里按论文和仓库分组显示原因。
