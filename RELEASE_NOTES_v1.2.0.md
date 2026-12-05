## MiMo Token Statistics v1.2.0

看板交互与视觉体验版本：修复热力图 hover 溢出，重做设置页，新增小米汽车色系主题与用量占比饼图。

### 修复

- **活跃模式 / 每日热力图**：最右侧方格 hover 放大不再撑出卡片滚动条，消除整页滚动条闪烁（改用不参与 overflow 计算的 outline 高亮）
- **设置页分区 tab**：移出滚动区固定在标题栏下方，不再被弹窗头部遮挡

### 新增

- **主题色（小米汽车色系）**：熔岩橙 / 海湾蓝 / 橄榄绿 / 霞光紫 / 寒霜青 / 璀璨红 / 雅灰 / 曜夜蓝，明暗两套均适配，本地记忆
- **明暗模式三段切换**：系统 / 浅色 / 深色，替代原先的开关
- **用量占比饼图**：Provider 占比与模型占比环形图（纯 SVG，无新依赖），跟随时间区间与热力图选中日期，图例 hover 高亮扇区
- **价格步进器**：成本设置里的数字输入改为贴合主题的自定义上下步进控件

### 设置页 UI/UX

- 分区导航：账号 / 外观 / 偏好 / 成本 / 说明，支持点击定位与滚动联动
- 「外观」独立卡片，打开设置自动聚焦关闭按钮

### 体验细节

- 滚动超过一屏出现「回到顶部」
- 点击 KPI 数值复制到剪贴板并轻提示
- 饼图与设置页窄屏自适应，无横向溢出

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
