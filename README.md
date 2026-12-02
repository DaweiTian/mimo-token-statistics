# MiMo Token Statistics

本地 **Xiaomi MiMo Desktop** 的 Token 用量统计看板。

纯 Python 标准库后端 + 静态前端，**零第三方依赖**，拷贝即跑。只读解析本机 `mimocode.db`，统计口径永久归档进 `data/archive.db`，不调用小米 API，不上传任何数据。

> **上游来源**：本项目 fork 自 [b0bcx/mimo-token-statistics](https://github.com/b0bcx/mimo-token-statistics)（MIT）。  
> 在上游基础上做了大量功能性与口径性改动（增量扫描与归档合并、费用估算、首 token / 首字口径、访问控制与安全加固、开机自启等），差异过大，**不再以 PR 形式回流上游**，在此独立维护。  
> 文档与行为均以**本仓库代码**为准；若你只想要极简原版，请直接使用上游仓库。

```
每日贡献热力图  ·  24h 分模型堆叠  ·  模型/项目/Provider/会话用量  ·  Token 构成  ·  洞察卡片  ·  CSV 导出
```

![看板预览](./assets/dashboard.png)

## 功能

- **每日消耗**：GitHub 风格贡献热力图（约 26 周）。悬停查看当日构成；单击展开当日明细；**Shift + 点击**可多选日期，右侧「时段活跃」以及下方的模型 / 项目 / Provider / 会话用量都会按选中日期重新汇总（再点取消）
- **时段活跃**：24 小时分模型堆叠柱状图。单击某柱查看该小时明细；**Shift + 点击**可多选小时聚合查看
- **模型用量 / 项目用量**：默认 5 条，可调条数；支持按消耗、最近、轮次、次均、输入、输出、缓存、命中率排序；点击可展开明细（含平均响应时长）
- **Provider 用量**：按 `providerID` 汇总排行，点击展开指标（响应 p50 / 均值）、模型分布与主要会话
- **Token 构成**：输入 / 输出 / 推理 / 缓存读 / 缓存写 五段堆叠条 + 占比图例
- **活跃模式**：周几 × 小时热力图，一眼看出一周里的工作节奏
- **会话用量**：表格 + 关键词搜索（标题 / 项目 / 模型）+ 项目 / 模型筛选 + 排序与条数控制
- **会话弹窗**：消耗 / 请求·次均 / 入·出·缓存 / 命中率 + Provider 分布 + 模型分布 + 每次请求明细（含响应耗时）
- **KPI**：历史累计（不受区间影响）、预估总费用（跟随区间）、今日消耗、区间合计、会话请求、缓存命中率、活跃天数、首 token、生成速度、请求时长（p50）；首 token 卡片附「首字（正文）」体感值；区间合计 / 会话请求带**环比**徽标（与上一等长周期对比，「今天」与昨天同时刻对比）
- **费用估算**：设置面板可按模型 ID 配置单价（元/百万 tokens，输入 / 输出 / 缓存命中分开），未配置的模型走默认单价；缓存写入按输入单价计。KPI「预估总费用」与模型 / 项目 / Provider 明细里的费用都按此折算
- **洞察卡片**：峰值日、峰值时段、日均消耗、最耗模型、最耗项目、工具调用占比（随时间范围变化）
- **CSV 导出**（含 provider / duration_ms / finish 列）、主题默认**跟随系统**（可手动切换并记住）、在线时 15 秒自动刷新（可暂停；快捷键 `R` 立即刷新）
- 响应式布局：窄屏热力图横向滚动并默认露出最近日期；会话表在手机上隐藏项目列、筛选分行
- **访问密码**：默认关闭（打开即用）；`--password 你的密码` 可启用登录，适合局域网 / 内网穿透场景
- 右上角齿轮可打开**设置**（启用登录后可修改访问密码、查看数据说明）

> 术语：界面中的「请求」为带 tokens 的 assistant 消息次数；「次均」= 该范围内总消耗 ÷ 请求次数。

## 环境要求

| 项 | 要求 |
|----|------|
| Python | 3.9+（仅标准库） |
| 数据 | 本机安装并使用过 Xiaomi MiMo Desktop |
| 数据库 | 本机 `mimocode.db`（启动时自动探测） |

数据库按以下优先级自动探测，命中即用：

1. `--db` 参数或 `MIMO_DB_PATH` 环境变量指定的完整路径
2. `$MIMOCODE_HOME/data/mimocode.db` 或 `$MIMOCODE_DATA_DIR/mimocode.db`（MiMoCode 数据目录迁移后的新位置，如 `D:\mimocode\data\mimocode.db`）；也兼容该目录下直接放置的 `mimocode.db`
3. 各盘符下 `\mimocode\data\mimocode.db`
4. 非 Windows：`$XDG_DATA_HOME/mimocode/mimocode.db`
5. 旧版位置 `~/.local/share/mimocode/mimocode.db`

## 快速开始

### 方式一：GitHub Releases（无需安装 Git）

1. 打开 [Releases](https://github.com/DaweiTian/mimo-token-statistics/releases) 下载最新 Source code zip
2. 解压后进入目录
3. 运行：

```bash
python server.py
```

Windows 可双击 `启动统计服务.bat`——它在**后台**启动服务，不弹黑色终端窗口，服务日志写入同目录 `server.log` / `server.err.log`；停止时运行 `停止统计服务.bat`。

### 方式二：git clone

```bash
git clone https://github.com/DaweiTian/mimo-token-statistics.git
cd mimo-token-statistics

# 默认仅本机 http://127.0.0.1:8765（局域网访问需显式 --host 0.0.0.0）
python server.py

# 或
python server.py --host 0.0.0.0            # 局域网 / 内网穿透
python server.py --db "/path/to/mimocode.db"
python server.py --password 强口令        # 启用登录
```

Windows 可双击 `启动统计服务.bat`（后台启动、无黑窗）；结束时运行 `停止统计服务.bat`。

**开机自启**：双击 `安装开机自启.bat` 会注册计划任务「MiMo Token Statistics」——当前用户登录后延迟 15 秒静默拉起服务（无任何窗口，仅监听 `127.0.0.1`）；`卸载开机自启.bat` 可移除。启动脚本会检测端口防重复，手动启动与自启不会叠出两个进程。服务空闲约 13 分钟后自动释放内存缓存，常驻占用回落到低水位。

浏览器打开：http://127.0.0.1:8765  

默认无登录，打开即用。如需访问密码，加 `--password 你的密码`（或设环境变量 `MIMO_STATS_PASSWORD`）启用登录。

## 访问控制

| 项 | 说明 |
|----|------|
| 默认监听 | `127.0.0.1`（仅本机；需要局域网 / 公网时显式 `--host 0.0.0.0`） |
| 登录 | 默认关闭；`--password 你的密码` 或设 `MIMO_STATS_PASSWORD` 后启用 |
| 启用时改密码 | 设置面板内可改（仅当前进程有效，重启后以启动参数为准） |
| 强制关闭 | `python server.py --no-auth`（与 `--password` 同时给出时以此为准） |
| 会话 | 登录成功后下发 HttpOnly Cookie，约 30 天有效 |
| 防暴力破解 | 同一 IP 登录连续失败 10 次后锁定 5 分钟 |

> 对外暴露（局域网 / 公网）时建议启用 `--password` 强口令；本工具不是专业鉴权网关，必要时再套一层反向代理 TLS / 防火墙 / IP 白名单。


## 统计口径

数据来自本机 `mimocode.db` 与 `data/archive.db` 的并集（见下「归档库」），解析 **assistant** 消息中的 `tokens` 字段；统计过程不调用小米 API，源库以只读方式打开（`mode=ro`）。

**归档库**：客户端删除会话时 `mimocode.db` 里的行会一并消失，实时统计会跟着缩水。因此服务会把每条统计行按 message id upsert 进 `data/archive.db`（只增不删），出数时合并「归档 ∪ 当前库」。归档表**只存统计口径字段**（token 计数 / 模型 / Provider / 耗时与派生速度 ttft / 首字 / gen_ms / speed / thru，以及会话标题与目录），**不存任何消息正文**。

源库扫描按 `time_updated` 水位线增量进行，只读上次之后新增或被改写的行（水位线存在 `data/archive.db` 的 `sync_state` 表里）；水位线与归档写入同一事务推进，同步中途失败就从旧进度重扫，不会漏行。首扫自动全量建仓。

- **总消耗** = `input + output + reasoning + cache.read + cache.write`  
  （消息中存在 `tokens.total` 时优先使用该字段）
- **命中率** = `cache.read / (cache.read + cache.write + input)`
- **Provider**：取消息 `providerID`（如 `mimo-desktop`、`xiaomi-token-plan-cn`），按数据源原样展示，不自动合并
- **请求时长** = `time.completed - time.created`（毫秒）；KPI 展示 p50，明细含 p90 / 最长 / 均值。进行中或缺时间戳的请求不计入
- **首 token** = 发起本轮调用（`time.created`）到模型首个生成分片（`reasoning` / `text`）的间隔（毫秒）；含排队与预填充，thinking 计为首 token，**不含**工具执行。`tool` 分片是工具开始执行、不是模型出字，不参与计算。synthetic 分片一律跳过；计算值大于请求总时长时视为不可用（不计入分位数）
- **首字（正文）** = 到首个非 synthetic `text` 分片的间隔；体感指标，表示用户看见正文的速度。无正文的轮次（只 reasoning + tool）不计入
- **生成速度** = `(output+reasoning) ÷ 分片流式时长`（reasoning/text 分片 `updated-created` 之和）；剔除时间戳失真样本
- **吞吐** = `(output+reasoning) ÷ 全程耗时`，含排队、预填充与工具执行，偏保守
- **工具调用占比**：`finish = "tool-calls"` 的请求次数 ÷ 总请求次数（衡量 agentic 强度）
- **活跃天数 / 连续天数**：所选范围内有消耗的自然日数；「最长连续」为最长连号活跃天数，「当前连续」从范围最后一天（含今天）往前数
- **环比**：N 天范围与紧邻的上一个 N 天对比（消耗 / 请求次数的百分比变化）；「今天」与昨天 0 点至同一时刻对比；「全部」不展示环比
- **`mimo-auto`**：旧版 **mimocode CLI** 的 `mimo-auto` 模型 ID，历史数据中仍可能出现。
- **模型 ID 说明**（按数据源原样展示，不自动合并）：
  - `mimo-flash` / `mimo-pro`：桌面端 **Smart** 入口自动路由后的具体模型
  - `mimo-x-flash-preview` / `mimo-x-pro-preview`：未走 Smart 路由的**常规** flash / pro 模型
  - 同一批数据里新旧或不同入口 ID 可能并列出现在排行中

## 数据来源

| 路径 | 用途 |
|------|------|
| 本机 `mimocode.db`（自动探测，见「环境要求」） | 会话与消息 token（必需） |
| `data/archive.db`（自动创建，运行期数据） | 统计口径永久归档，防删除会话后统计缩水（不含会话内容） |
| Windows：`%APPDATA%\Xiaomi MiMo\Partitions\xiaomi-account\...\Cookies` | 可选：SSO cookie，供 `/api/quota` 查询周配额 |
| macOS：`~/Library/Application Support/Xiaomi MiMo/...` | 同上 |

主统计路径不依赖 cookie；配额接口失败时静默降级，不影响看板。

## HTTP API

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/` | 看板页面（启用登录时需登录） |
| GET | `/login` | 登录页（未启用登录时跳转 `/`） |
| POST | `/api/login` | 登录。JSON：`{"password":"..."}`；成功下发 Cookie |
| POST | `/api/logout` | 注销当前会话 |
| POST | `/api/password` | 修改访问密码（启用登录后可用；仅当前进程有效） |
| GET | `/api/auth` | 当前鉴权开关与是否已登录 |
| GET | `/api/settings` | 读取服务端设置（模型单价等） |
| POST | `/api/settings` | 保存设置。JSON：`{"costPrices":{"default":{...},"models":{...}}}` |
| GET | `/api/overview?range=` | 聚合统计。`range`: `today` \| `7` \| `14` \| `30` \| `90` \| `all`（别名 `/api/usage`） |
| GET | `/api/day-hourly?date=` | 某日 24 小时分模型（日历联动） |
| GET | `/api/days-hourly?dates=` | 多日合并小时分布，`dates` 为逗号分隔日期（Shift 多选） |
| GET | `/api/session?id=` | 单会话明细（最近请求列表） |
| GET | `/api/export.csv?range=` | 按当前范围导出 CSV |
| GET | `/api/health` | 健康检查（别名 `/api/status`） |
| GET | `/api/quota` | 可选：读本机 cookie 查询官方周配额 |
| GET | `/api/refresh` | 清空聚合缓存与全量 items 内存缓存 |

`/api/overview`、`/api/day-hourly`、`/api/days-hourly`、`/api/session`、`/api/export.csv` 均支持可选的 `providers` / `models` 查询参数（逗号分隔，用于全站筛选），以及 `/api/overview?range=all` 返回的 `all_time`（历史累计，不受 `range` 影响，供「历史累计」卡片）。

`/api/overview` 响应中还包含 `weekday_hour`（周几 × 小时，界面「活跃模式」已渲染）、`by_provider`（Provider 排行）、`composition`（Token 构成）、`activity`（活跃 / 连续天数）、`trend`（环比）与 `totals` 中的时长 / 工具调用字段，可供二次开发使用。

## 项目结构

```
.
├── server.py           # HTTP 服务 + SQLite 聚合（纯标准库）
├── index.html          # 看板入口
├── css/style.css
├── js/app.js
├── assets/dashboard.png
├── 启动统计服务.bat     # Windows 后台启动（无黑窗，日志写 server.log / server.err.log）
├── 停止统计服务.bat     # Windows 停止后台服务
├── 安装开机自启.bat     # 注册计划任务「MiMo Token Statistics」（登录自启）
├── 卸载开机自启.bat     # 移除上述计划任务
├── 安装开机自启.ps1     # 上面两个 bat 的实现
├── 自启-启动服务.vbs    # 计划任务专用无窗口启动器（延迟 15 秒 + 静默模式）
├── data/               # 运行期生成：archive.db 归档库（不入库）
├── settings.json       # 运行期生成：模型单价等设置（不入库）
├── RELEASE_NOTES_v*.md # 历史版本说明
├── LICENSE
└── README.md
```

## 与上游的差异（摘要）

相对 [b0bcx/mimo-token-statistics](https://github.com/b0bcx/mimo-token-statistics) 的主要改动（本仓库已全部落地，文档以本仓库为准）：

- **统计引擎**：`time_updated` 水位线增量扫描；「归档 ∪ 当前库」合并，删会话不缩水；闲时释放内存缓存
- **指标口径**：首 token（`created → reasoning/text`，排除 tool 执行分片）、首字（正文）、生成速度 / 吞吐、工具调用占比
- **费用估算**：按模型 ID 配置单价，KPI 与明细折算预估费用
- **筛选与导出**：全局 Provider / 模型筛选；CSV 含 provider / duration_ms / finish
- **访问控制**：默认仅 `127.0.0.1`、登录默认关闭、防暴力破解；静态目录穿越与 CSV 公式注入等安全加固
- **Windows 集成**：后台启动 / 停止脚本、计划任务开机自启（无窗口）

## 安全与隐私

- 默认监听 **`127.0.0.1`**，仅本机可访问；需要局域网 / 内网穿透时显式加 `--host 0.0.0.0`
- 登录默认关闭；**对外暴露时请用 `--password` 启用强口令**，未登录时看板与 `/api/*` 返回 401 并跳转登录页
- 只读打开数据库，不修改 MiMo 客户端数据  
- 主统计路径无网络上报；仅在显式访问 `/api/quota` 时可能读取本机 cookie 并请求小米接口  
- **请勿**将真实 `mimocode.db` 或含个人用户名路径的截图提交到公开仓库  
- 对外暴露前请启用 `--password` 强口令，并尽量使用 HTTPS（反代 / 隧道 TLS）  

## 常见问题

**页面提示找不到数据库**  
先确认 MiMo Desktop 已登录并产生过会话；服务启动时会打印「已搜索」的候选路径清单，可对照确认数据库实际位置，再用 `--db`（或 `MIMO_DB_PATH` 环境变量）指定完整路径。

**排行里出现两个很像的模型**  
可能来自不同入口或客户端阶段：`mimo-flash` / `mimo-pro` 是 Smart 自动路由结果；`mimo-x-flash-preview` / `mimo-x-pro-preview` 是常规 flash / pro；`mimo-auto` 是旧版 mimocode CLI 模型。服务按数据源原样展示，不会自动合并。

**「今天」切「全部」有点慢**  
只有第一次启动会全量扫一遍库并建立水位线，之后都是增量扫描（只读新增 / 被改写的行），结果在内存里缓存约 180 秒，各时间范围切换通常只有几十毫秒。可点「刷新」强制重建缓存。若持续无请求超过约 13 分钟，服务会自动释放缓存（下次访问按水位线增量重建），让常驻后台的内存占用回落到低水位。

**自动刷新会不会很耗性能？**  
基本不耗。默认每 15 秒请求一次本机聚合接口，服务端有约 180 秒缓存，通常只是读缓存 JSON，不会每次重扫数据库；页面切到后台会自动暂停轮询。若仍想省电，可点「在线」暂停，或只按 `R` 手动刷新。

## License

[MIT](./LICENSE)

基于 [b0bcx/mimo-token-statistics](https://github.com/b0bcx/mimo-token-statistics)（MIT）衍生；本仓库改动同样以 MIT 发布。
