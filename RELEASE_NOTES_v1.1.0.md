## MiMo Token Statistics v1.1.0

本版本起与上游 [b0bcx/mimo-token-statistics](https://github.com/b0bcx/mimo-token-statistics) **独立维护**（差异过大，不再以 PR 回流）。文档与行为以本仓库为准。

### 指标口径修正（重要）

- **首 token** 改为「发起本轮调用（`time.created`）→ 模型首个生成分片（`reasoning`/`text`）」，**不再把 `tool` 分片算作首 token**（tool 时间戳是工具开始执行，不是模型出字）
- 新增副指标 **「首字（正文）」**：到首个正文 `text` 分片的体感等待；展示在 KPI 卡与会话弹窗
- README / 页脚 / tooltip 统一口径说明：含排队与预填充，thinking 计为首 token

### 修复

- 日明细面板（多日 Shift 选中）补齐 `ttft_text` 字段，避免「正文」段显示不全
- 无正文时不再显示无意义的「正文 —」
- 归档 upsert 不再用 0 覆盖已有的有效 ttft / 首字 / gen_ms
- 消息缺 `time.created` 时回退行级 `time_created` 再计算首 token

### 文档

- 标注上游仓库与 fork 关系，补充与上游差异摘要
- 数据库探测路径、项目结构、统计口径与代码对齐
- 五轮代码审查（指标正确性 / 前后端契约 / XSS 与注入 / 文档一致性 / 发布就绪）后的回归修复

### 安装

1. 下载 Source code zip 或 `git clone https://github.com/DaweiTian/mimo-token-statistics.git`
2. 需要 Python 3.9+
3. `python server.py` 或双击 `启动统计服务.bat`
4. 打开 http://127.0.0.1:8765 （默认无登录）

### 命令行

```bash
python server.py
python server.py --password 强口令
python server.py --host 0.0.0.0 --password 强口令
python server.py --db /path/to/mimocode.db
```
