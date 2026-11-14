# 2026-10-23 笔记本「发现来源」在 Clash TUN fake-ip 下全部被 SSRF 拒绝

核对基准：本地 `master` `c6d3936`（Merge branch `feature/network-settings`）。只读代码和本机网络，没有改产品代码。调查结束时网络设置已写回调查开始时的逻辑值：`mode=auto`、代理为空、`trust_fake_ip=true`。临时笔记本 `1277899d49a848bca2f896c35adf923f` 已删除。

用户看到的提示是：

> 加入 0 个，6 个失败：论文下载失败：出于安全原因，不能抓取内网或本机地址。

这句中文对应错误码 `URL_BLOCKED`，不是 `URL_FAKE_IP_BLOCKED`。界面只展示批量结果里第一条失败的 `detail`（`DiscoverSourcesDialog.tsx` 第 74 行），所以 6 条失败可以有不同错误码，用户仍只看见论文那句。

## 1. 环境事实

### Clash

| 项 | 值 |
|---|---|
| 客户端 | Clash Verge 2.5.4（`C:\Program Files\Clash Verge\clash-verge.exe`） |
| 核心 | Mihomo Meta **v1.19.31** windows amd64，go1.26.8，`with_gvisor`（`verge-mihomo.exe -v`） |
| 运行配置 | `%APPDATA%\io.github.clash-verge-rev.clash-verge-rev\clash-verge.yaml`（2026-10-23 13:50 写入） |
| 模式 | `mode: global` |
| TUN | `enable: true`，`stack: gvisor`，网卡名 `Mihomo`，`dns-hijack: any:53`，`auto-route: true` |
| 系统代理 | `enable_system_proxy: false`（Verge `verge.yaml`） |
| DNS | `enable: true`，`enhanced-mode: fake-ip`，`ipv6: true` |
| IPv4 fake-ip | `fake-ip-range: 198.18.0.1/16`（落在 MO 已识别的 `198.18.0.0/15` 里） |
| IPv6 fake-ip | `fake-ip-range6: 2001:2::0/64` |
| 过滤模式 | `fake-ip-filter-mode: blacklist` |
| `fake-ip-filter` | `*.lan`、`*.local`、`*.arpa`、`time.*.com`、`ntp.*.com`、`+.market.xiaomi.com`、`localhost.ptlogin2.qq.com`、`*.msftncsi.com`、`www.msftconnecttest.com`。**没有** arXiv、Semantic Scholar、GitHub、doi.org |
| 混合端口 | `mixed-port: 7897`，仅 `127.0.0.1:7897` 在听。`7890`、`7898`、`7899` 没有进程 |
| 本机路由 | 默认路由下一跳 `198.18.0.2`，接口 `Mihomo`（地址 `198.18.0.1/30`，描述 Meta Tunnel）。另一条默认路由走 WLAN `10.203.254.254` |

### 本机解析（`socket.getaddrinfo(host, 443, SOCK_STREAM)`，与 MO 守卫相同）

每个名字都同时有一条 IPv4 fake-ip 和一条 IPv6 fake-ip。Python 3.13 把两段都标成 `is_private=True`、`is_global=False`。MO 的 `notebook_ingest._is_fake_ip` 只认 IPv4 的 `198.18.0.0/15`。

| 主机 | IPv4（ingest 视为 fake-ip） | IPv6（ingest **不**视为 fake-ip） |
|---|---|---|
| arxiv.org | 198.18.0.213 | 2001:2::d3 |
| export.arxiv.org | 198.18.0.209 | 2001:2::d0 |
| ar5iv.labs.arxiv.org | 198.18.0.214 | 2001:2::d4 |
| api.semanticscholar.org | 198.18.0.211 | 2001:2::d1 |
| github.com | 198.18.0.98 | 2001:2::61 |
| api.github.com | 198.18.0.192 | 2001:2::be |
| codeload.github.com | 198.18.0.241 | 2001:2::ef |
| raw.githubusercontent.com | 198.18.0.187 | 2001:2::b9 |
| doi.org | 198.18.0.215 | 2001:2::d5 |

分类对照（同一解释器）：

| 地址 | `notebook_ingest._is_fake_ip` | `network_config.is_fake_ip` |
|---|---|---|
| 198.18.0.29 | 是 | 是 |
| 2001:2::1 | 否 | 否 |
| `::ffff:198.18.0.29`（IPv4 映射） | 否 | 是（会先拆成 IPv4） |

这次 `getaddrinfo` 返回的是原生 IPv6，不是映射地址。映射地址的差别是代码里的第二个洞，当前解析没有走到。

### 论文 PDF 实际跳转（不经过 MO 守卫，只读响应头）

- `https://arxiv.org/pdf/2312.10997`：HTTP 200，`content-type: application/pdf`，**没有 302**。最终域名就是 `arxiv.org`，解析仍是 `198.18.0.213` + `2001:2::d3`。
- `https://arxiv.org/pdf/2609.25991`（当次发现结果里的一篇）：同样 HTTP 200 PDF，无跳转，域名仍是 `arxiv.org`。
- `https://doi.org/10.1109/tii.2026.3660116`：HTTP 302 到 `https://ieeexplore.ieee.org/document/11407486/`。新域名解析为 `198.18.0.242` + `2001:2::f0`。没有跳到字面量 IP，也没有跳到 IPv6 字面量 URL。

所以拒绝发生在发请求之前，不是重定向之后才出现的。

### 代理环境变量

诊断进程和启动 API 的进程里，`HTTP_PROXY`、`HTTPS_PROXY`、`ALL_PROXY`、`NO_PROXY` 以及对应小写变量都没有设置。`GET /api/settings/network` 的 `env_proxy` 也是 `null`。

## 2. MO 当前网络设置

调查开始时 `network_settings` 单行（`updated_at` `2026-10-23T07:19:42Z`，对应用户点过「一键应用推荐配置」之后）：

```json
{
  "mode": "auto",
  "proxy_url": "",
  "trust_fake_ip": true,
  "effective_proxy": null,
  "env_proxy": null,
  "effective_trust_fake_ip": true,
  "env_trust_fake_ip": false
}
```

`.env` 的 `NOTEBOOK_URL_TRUST_FAKE_IP` / `WEB_RESEARCH_ALLOW_PRIVATE_URLS` 没有把 `env_trust_fake_ip` 打开。生效的信任来自数据库里的显式 `true`。

`POST /api/settings/network/detect` 在同一环境下的结果（2026-10-23T07:28:31Z，设置已是上面的 auto + trust）：

- `fake_ip_detected`: **false**
- `dns`：`github.com`、`api.github.com`、`arxiv.org` 的地址都是上表那一对，但每条的 `fake_ip` 都是 false
- `proxy_in_use`: 直连
- `local_proxies`: 只有 `127.0.0.1:7897`（HTTP + SOCKS5，混合端口）
- 目标探测（守卫之外的裸请求，经 TUN）：GitHub API、git ls-remote、raw、arXiv、OpenAlex 均为 ok；Semantic Scholar HTTP 429；DeepSeek HTTP 401；通义 Embedding HTTP 404
- **推荐**：`mode=auto`，`proxy_url=""`，`trust_fake_ip=null`，原因是「直连已能访问 GitHub 和论文服务，保持自动即可。」

检测把「是否 fake-ip」定义成「**每个**解析结果都落在 IPv4 `198.18.0.0/15`」（`network_config._dns`，约第 373–378 行）。只要同时有 `2001:2::/64`，整条就不是 fake-ip。因此现在再点「一键应用推荐配置」，会把显式信任写成 `null`，而不会打开针对这段 IPv6 的放行。用户 07:19 那次保存成了 `trust_fake_ip=true`，说明当时检测至少有一个主机的答案全部被认成 IPv4 fake-ip。以现在这份稳定的 A+AAAA 结果，推荐逻辑不会再这么做。

发现来源那次搜索（笔记本 `14516bb9a3a34c4eb348f13714601c86`，run `6e2c5d737eba49c38bd12451c6c772a5`，目标「搞懂智能体中的知识库建立」）已经成功列出 8 篇论文和 6 个仓库，备注是「部分论文库暂时不可用：semantic_scholar」。这和检测里的 HTTP 429 一致，不是加入失败的原因。加入接口不把失败写进这张表，所以那 6 条的原始选择没有落库。下面的复用的是这次发现结果里的链接。

## 3. 复现和拒绝点

后端批量接口（`routers/notebooks.py` `batch_add_sources`，约第 550–560 行）对每一项单独捕获 `SourceIngestError`，只放进 JSON，不写日志。当前 API 日志里没有这 6 条的堆栈或 `URL_BLOCKED` 原文。完整错误以接口返回为准。

在 `trust_fake_ip=true`、模式 auto 下，对发现结果里的 4 篇加 2 个仓库调用 `POST /api/notebooks/{id}/sources/batch`：

| ref | ok | error | detail |
|---|---|---|---|
| `arxiv:2609.25991` | 否 | `URL_BLOCKED` | 论文下载失败：出于安全原因，不能抓取内网或本机地址。 |
| `arxiv:2404.13501` | 否 | `URL_BLOCKED` | 同上 |
| `arxiv:2501.13956` | 否 | `URL_BLOCKED` | 同上 |
| `https://doi.org/10.1109/tii.2026.3660116` | 否 | `URL_BLOCKED` | 同上 |
| `https://github.com/deepset-ai/haystack` | **是** | | 见下文，没有走 GitHub |
| `https://github.com/labring/FastGPT` | 否 | `REPO_UNREACHABLE` | 无法连接 GitHub（当前网络：直连）。…… |

用户原文是「加入 0 个，6 个失败」再接论文那句。本次 4 篇论文的 `detail` 与那句逐字相同。界面若先勾论文，toast 就只显示这句。FastGPT 是独立失败，错误码不同，不会被论文失败连带标失败。haystack 这次加入成功，是因为本机 `repo_cards` 里已有 `https://github.com/deepset-ai/haystack`（2026-10-22）。`add_repo` 先找已分析任务（`notebook_service.py` 约第 716–724 行，`notebook_repo.find_analyzed_task`），找到就用本地快照，根本不访问 GitHub。同表里还有 `langchain-ai/langchain`。发现列表里的 ragflow、dify、llama_index、FastGPT 没有本地卡片。用户那 2 个仓库若都不在这张表里，就会和 FastGPT、Hello-World 一样独立失败，于是 4+2 全部失败、加入 0 个。

### 每个 URL 在哪被拒绝

论文下载没有另一套 SSRF。`papers/materialize.py` 的 `materialize_paper` 把下载函数设成 `notebook_ingest.fetch_bytes`（约第 165 行）。arXiv 先拉 `https://arxiv.org/pdf/{id}`；失败后再试 `arxiv.org/html/{id}` 和 `ar5iv.labs.arxiv.org/html/{id}`。三条都会在 DNS 检查处失败，返回给用户的是 **PDF 那一次** 的 `exc.code` / `exc.message`，前面加上「论文下载失败：」（`materialize.py` 约第 186–201 行）。元数据请求 `export.arxiv.org` 的异常被吃掉，不影响这句。

`fetch_bytes`（约第 183–192 行）每一跳都先 `validate_url_shape`，再 `_resolve_public`，然后才 `GET`。`follow_redirects=False`。重定向用 `urljoin` 得到下一跳 URL，回到循环再查一遍。本次 arXiv PDF 没有重定向；doi.org 的 302 目标是主机名，不是字面量 IP。字面量非公网 IP 会在 `validate_url_shape`（约第 95–101 行）被拒绝，而且 **不看** `trust_fake_ip`。这次没有走到那条。

实际拒绝在 `notebook_ingest._resolve_public`（约第 122–141 行）：

1. `getaddrinfo` 得到 IPv4 `198.18.*` 和 IPv6 `2001:2::*`。
2. `trust_fake_ip()` 读的是 `network_config.trust_fake_ip()`，本次为 true。数据库设置 **有被读到**。
3. 放行条件是：每个地址要么 `_is_public_ip`，要么（信任开启 **且** `_is_fake_ip`）。
4. `198.18.*` 满足第二条。`2001:2::*` 两条都不满足：`_is_public_ip` 为假（Python 把它算作 private / 非 global），`_is_fake_ip`（约第 108–113 行）只接受 IPv4 且在 `198.18.0.0/15`。
5. 于是进入失败分支。下一级只有在「每个地址都是公网 **或** IPv4 fake-ip」时才报 `URL_FAKE_IP_BLOCKED`。IPv6 破坏了这个「全部」，所以落到最后一行 `URL_BLOCKED`：「出于安全原因，不能抓取内网或本机地址。」

因此即使用户已经打开信任，文案也不是「去打开信任 fake-ip」，而是内网拒绝。`DiscoverSourcesDialog.tsx` 第 200 行的网络失败正则只含 `FAKE_IP_BLOCKED`、`PROXY_UNREACHABLE`、`TIMEOUT`、`UNREACHABLE`，**不含** `URL_BLOCKED`，论文失败时「去设置 → 网络」的链接也不会出现。

仓库在必须访问 GitHub 时走同一条 `fetch_bytes`。第一跳是 `https://api.github.com/repos/{owner}/{repo}`（`notebook_repo.fetch_github`，约第 489–501 行），解析同样是 `198.18.0.192` + `2001:2::be`，同一函数、同一行拒绝。`_github_error`（约第 446–466 行）只把 `URL_FAKE_IP_BLOCKED` 改写成 `REPO_FAKE_IP_BLOCKED`。`URL_BLOCKED` 落到末尾，变成 `REPO_UNREACHABLE`。随后的 tree、`raw.githubusercontent.com`、`codeload.github.com` 在第一跳失败后不会再请求。单独测 `https://github.com/octocat/Hello-World`（没有本地卡片）在下面每一档都是 `REPO_UNREACHABLE`。

`network_config.is_fake_ip`（约第 235–242 行）会把 IPv4 映射地址拆开，但 `_resolve_public` 用的是 `notebook_ingest._is_fake_ip`，不会拆。两套函数不一致。当前解析没用到映射地址。

## 4. 对照实验

临时笔记本上各做一次真实 `sources/batch`。守卫判断用的是同一个 `_resolve_public`。实验后已把设置写回 auto / 空代理 / `trust_fake_ip=true`。

| 实验 | 论文 | 仓库 |
|---|---|---|
| 当前：auto，信任开 | `arxiv:2312.10997` → `URL_BLOCKED`，论文下载失败那句 | Hello-World → `REPO_UNREACHABLE`（直连） |
| 信任关，仍 auto | 同上，`URL_BLOCKED`（不是 `URL_FAKE_IP_BLOCKED`） | 同上，文案里的网络仍是「直连」 |
| custom `http://127.0.0.1:7890`，信任开 | 仍是 `URL_BLOCKED`，请求没有发出 | `REPO_UNREACHABLE`，文案变成「当前网络：http://127.0.0.1:7890」。端口没在听，但错误不是代理连不上 |
| custom `http://127.0.0.1:7897`，信任开 | 仍是 `URL_BLOCKED` | `REPO_UNREACHABLE`（http://127.0.0.1:7897） |
| custom `http://127.0.0.1:7897`，信任关 | 仍是 `URL_BLOCKED` | 同上 |

`7890` 不是这台 Clash 的端口；混合端口是 `7897`。换成 `7897` 也没有用，因为 `fetch_bytes` 在连代理之前就用本机 `getaddrinfo` 做检查。TUN 劫持了 53 端口，不管 HTTP 代理填哪里，解析结果仍是 fake-ip。检测接口里那些「ok」是不经这个守卫的裸 HTTP/git，只能说明 TUN 本身能到达 GitHub 和 arXiv。

信任开和关的可见结果一样：有 `2001:2::` 时走不到「全部都是 IPv4 fake-ip、只是没开信任」那条 `URL_FAKE_IP_BLOCKED`。若某一时刻解析只剩 `198.18.*`，信任开就会放行，信任关才会变成 `URL_FAKE_IP_BLOCKED`。当前这台机器不是那种时刻。

## 5. 结论

**根因：** Clash TUN 的 fake-ip 是双栈的。IPv4 `198.18.0.1/16` 已被「信任 fake-ip」放行；IPv6 `2001:2::/64`（基准测试地址，Python 视为 private）没有进入允许集合。`_resolve_public` 要求每一个解析结果都合格，于是在信任已经打开时仍返回 `URL_BLOCKED`。论文 PDF 下载用的就是这条守卫，没有另一套不读 `network_settings` 的检查。设置被读到了，允许范围不够。

重定向不是这次的触发点。arXiv PDF 没有跳转；doi 跳到 `ieeexplore.ieee.org` 主机名，下一跳会因同一对地址再被拒绝。没有观察到字面量 IP 或 IPv6 URL。

两个仓库不是被论文错误连带标记的。批量循环按条捕获。没有本地分析记录的仓库会自己请求 `api.github.com`，撞上同一行检查，再被包成 `REPO_UNREACHABLE`。有 `repo_cards` 的仓库（本机的 haystack、langchain）会跳过网络，所以可以成功。

检测还有一个连带问题：`fake_ip` 要求全部答案都是 IPv4 fake-ip。双栈时 `fake_ip_detected=false`，再点「应用推荐配置」会推荐 `trust_fake_ip=null`，自动模式也不会因为 `_auto_fake_ip()` 打开信任。

### 涉及位置

- `apps/api/mo_api/services/notebook_ingest.py`：`_is_public_ip`，`_is_fake_ip`，`_trust_fake_ip`，`_resolve_public`，`validate_url_shape` 的字面量 IP 分支，`fetch_bytes` 的逐跳重定向
- `apps/api/mo_api/services/network_config.py`：`is_fake_ip`（会拆映射地址，仍只认 IPv4 `198.18.0.0/15`），`trust_fake_ip`，`_dns` / `resolves_to_fake_ip` 的 `all(...)`，`recommend`
- `apps/api/mo_api/services/papers/materialize.py`：`materialize_paper` 用 `fetch_bytes`，并把 PDF 失败包成「论文下载失败：」
- `apps/api/mo_api/services/notebook_repo.py`：`fetch_github`，`_github_error` 不把 `URL_BLOCKED` 当成 fake-ip
- `apps/api/mo_api/services/notebook_service.py`：`add_repo` 的本地分析短路
- `apps/api/mo_api/routers/notebooks.py`：`batch_add_sources` 按条返回，不记日志
- `apps/web/src/features/notebook/DiscoverSourcesDialog.tsx`：toast 只用第一条 `detail`；`URL_BLOCKED` 不算网络失败

### 建议修法

不要关掉 SSRF，也不要把 `198.18.0.0/15` 或 `2001:2::/64` 当成公网。

1. 信任开启时，主机名解析结果若落在 IPv4 `198.18.0.0/15` **或** IPv6 `2001:2::/64`（Clash 的 `fake-ip-range6`；放宽到文档用的 `2001:2::/48` 也可以，但不要放行其它私网、回环、链路本地），视为 fake-ip。字面量 IP URL 仍由 `validate_url_shape` 拒绝，包括直接写 `198.18.*` 或 `[2001:2::…]`。
2. 只保留一个 `is_fake_ip`：`notebook_ingest._is_fake_ip` 与 `network_config.is_fake_ip` 对齐，包括拆开 IPv4 映射地址。守卫不要再维护一份更窄的判断。
3. 仍要求每个解析结果都是公网或（信任开启时的）fake-ip。混进 `10/8`、`127/8`、`fe80::/10` 等继续 `URL_BLOCKED`。
4. 检测和 `_auto_fake_ip` 用同一套 fake-ip 判断。双栈 fake-ip 应让 `fake_ip_detected=true`，推荐配置继续是「自动 + 信任」，而不是因为多了一条 `2001:2::` 就声称直连正常、把信任清掉。
5. 信任已开但出现未识别的 fake-ip 族时，返回 `URL_FAKE_IP_BLOCKED`（或等价码），不要再用内网那句。这样仓库包装和发现来源的「去设置 → 网络」才能对上。逐跳重定向的现有结构可以保留。

不建议用「改成 custom 代理」当修复。本机 7890 没在听；7897 在听，但守卫在连接代理之前就用被 TUN 劫持的 DNS 做了决定。
