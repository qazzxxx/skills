---
name: dingtalk-leave-summary
description: 汇总钉钉待处理审批中的休班/调休/请假审批：统计集中休班的日期和人数，给出全部提交人审批从早到晚的顺序，并生成柱顶直接显示数字、X 轴带星期几的柱状图。当用户提到"钉钉待办""休班审批""调休审批""请假审批""集中休班""休班汇总""提交审批顺序"等场景时使用本 skill。
agent_created: true
---

# Dingtalk Leave Summary（钉钉休班审批汇总）

## Overview

拉取钉钉当前用户的待处理审批列表，筛选出休班/调休类审批，输出三部分结果：按天休班人数汇总、**全部提交人审批从早到晚的顺序（覆盖所有单据）**、提交人清单（按各自首次提交时间排序，一人多单合并），并用 Chart.js 柱状图可视化（柱顶直接标注数字、X 轴为「MM-DD 周X」格式）。依赖钉钉 Connector（dws CLI）。

## Workflow

### Step 1: 拉取待审批数据

```bash
dws oa approval list-pending --verbose --format json > /tmp/oa_pending_$(date +%m%d).json
```

关键坑位：
- **必须加 `--verbose`**。不带时接口报 `400002 参数错误`，这不是真正的参数问题，加 `--verbose` 即可正常返回。
- 检查返回中 `values` 数量与 `hasMore`；`hasMore: true` 时按 `--page` 翻页取全。
- `values` 为空数组是正常返回（可能全部已被处理），如实告知用户，不要报错。

### Step 2: 解析与汇总

```bash
python3 <skill_dir>/scripts/summarize_pending.py /tmp/oa_pending_$(date +%m%d).json
```

脚本输出：按天人数（人数降序、含星期几与人名）、全部提交人审批提交顺序（从早到晚、同秒标注并列）、提交人清单（按首次提交时间排序、一人多单合并）。
统计规则：
- 每单的 `formMassage` 含「开始时间/结束时间/时长/请假事由」，日期区间需**逐天展开**计入每天（跨天单让中间日期也+1 人）。
- 按天计数时按提交人去重（同一人当天只算一次）。
- 同一秒提交的多单为并列顺序，用「并列」标注。

### Step 3: 输出格式

1. **按天人数汇总**：按人数降序列出「日期（周X）→ N 人 → 人名列表」，先报峰值日。
2. **全部提交人审批提交顺序（核心）**：一张完整表格覆盖**所有审批单据**，从早到晚排列——列 = 顺序（同秒并列标注）｜提交人｜提交时间 HH:MM:SS｜休班日期｜时长｜事由。用户明确要求查看"所有人提交审批从早到晚的顺序"，**不要只列某一天或峰值日的人**。
3. **提交人清单（补充）**：按每人首次提交时间排序，一人多单的合并展示（如"2 单"），方便快速看清所有人的先后。
4. 顺带观察：是否整批 16:00 定时提交、是否有迟到/抢跑/改期，峰值与上周对比趋势（有历史记录时对比，如 `.workbuddy/memory/` 日志）。

### Step 4: 柱状图

基于 `assets/chart_template.html` 渲染（模板自带示例数据，可直接打开预览，无未定义占位符）。只需替换脚本顶部的三个常量数组（保持等长、同序）：
- `labels`: 每天一项，格式 `MM-DD 周X`（星期由日期计算，周一=1…周日=7）
- `data`: 对应每天人数，按日期升序排列
- `colors`: 按下面配色规则为每天指定颜色，与 `data` 一一对应

`suggestedMax` 由模板按 `峰值人数 + 1` 自动计算（给柱顶标签留空间），无需手改。

配色（固定规则）：
- 普通日：`#1D9E75`（teal 400）
- 次高峰（第 2 多且 ≥2 人）：`#EF9F27`（amber 400）
- 峰值日：`#A32D2D`（red 600），柱顶数字同为红色加粗
- 柱顶 datalabels 直接显示「N 人」，`tooltip: enabled: false`（用户要求不悬浮显示）

深色主题下将刻度文字色 `#5F5E5A` 换为 `#B4B2A9`；浅色主题用默认。

## Resources

- `scripts/summarize_pending.py` — 解析 dws JSON、逐天展开统计、生成全部汇总文本
- `assets/chart_template.html` — 带数字标签与星期轴的 Chart.js 图表模板

## 后续处理（按需）

- 同意某单：先 `dws oa approval tasks --instance-id <processInstanceId>` 取 taskId，再 `dws oa approval approve --instance-id <id> --task-id <taskId>`；拒绝/撤销属危险操作需用户确认。
- 给提交人发消息提醒错峰走 `dws chat` 命令，发送前展示内容征求确认。
