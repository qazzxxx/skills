# qazzxxx/skills

自用 **Agent Skills** 合集，遵循 [Agent Skills 开放规范](https://agentskills.io/specification)：每个技能一个目录，包含 `SKILL.md`（YAML frontmatter + 使用说明）以及 `scripts/`、`assets/` 等资源；用到的模板文件全部随仓库分发，安装后即可直接使用。

## 包含的技能

| Skill | 用途 | 依赖 | 随附模板 / 资源 |
| --- | --- | --- | --- |
| [`dingtalk-leave-summary`](skills/dingtalk-leave-summary/SKILL.md) | 汇总钉钉待审批中的休班 / 调休 / 请假单：按天统计人数、列出全部提交人从早到晚的提交顺序与提交人清单，并生成柱状图 | `dws` CLI（钉钉已授权）+ `python3`（仅标准库） | `assets/chart_template.html` 图表模板、`scripts/summarize_pending.py` |
| [`fengsu-petty-cash`](skills/fengsu-petty-cash/SKILL.md) | 按「姓名 金额」清单套用内置银行打款模板生成备用金申请 `.xls`，并可在用户确认后提交钉钉 OA「付款申请」审批 | `dws` CLI（钉钉已授权）+ `python3`（仅标准库） | `assets/template.xls` 银行打款模板、`scripts/create_application.py`、`scripts/submit_oa.py`、`agents/openai.yaml` |
| [`alipay-batch-pay`](skills/alipay-batch-pay/SKILL.md) | 把「风速软件代付登记」`.xlsx` 自动填充到内置的支付宝批量付款上传模板，生成可直接上传支付宝批量转账的 `.xls`（收款方姓名取「人员」列、备注默认「代付转账」） | `python3` + `openpyxl` / `xlrd` / `xlutils` / `xlwt` | `assets/支付宝批量付款文件上传模板.xls` 支付宝官方模板、`scripts/fill_alipay.py`、`agents/openai.yaml` |

**通用前置条件**

- `python3` ≥ 3.10（`dingtalk-leave-summary` 与 `fengsu-petty-cash` 只用标准库，无需 `pip install`）。
- `alipay-batch-pay` 需要表格依赖，首次使用前安装一次即可：`python3 -m pip install openpyxl xlrd xlutils xlwt`。
- `dingtalk-leave-summary`、`fengsu-petty-cash` 需本机可执行 `dws` 命令且钉钉账号已授权（`dws profile list --format json` 能正常返回）。

## 安装

### 方式一：`npx skills`（标准命令，适用于 Claude Code / Codex / Cursor / CodeBuddy 等 70+ Agent）

```bash
# 先看仓库里有哪些 skill（不安装）
npx skills add qazzxxx/skills --list

# 全局安装全部 skill 到所有检测到的 Agent
npx skills add qazzxxx/skills --skill '*' --agent '*' -g -y

# 只装到指定 Agent（全局）
npx skills add qazzxxx/skills --skill '*' -a claude-code codex -g -y
```

（在项目目录里去掉 `-g` 即安装到项目级 `.claude/skills`、`.agents/skills` 等目录；`npx skills add qazzxxx/skills` 不加参数则是交互式选择。）

### 方式二：一键安装脚本（支持 WorkBuddy）

```bash
curl -fsSL https://raw.githubusercontent.com/qazzxxx/skills/main/install.sh | bash
```

- 默认安装**全部** skill 到本机已存在的 Agent 技能目录：`~/.workbuddy/skills`、`~/.claude/skills`、`~/.codex/skills`、`~/.agents/skills`（一个都没有时默认装到 WorkBuddy 的 `~/.workbuddy/skills`）。
- 指定目标：`curl -fsSL https://raw.githubusercontent.com/qazzxxx/skills/main/install.sh | bash -s -- --target workbuddy`
- 指定技能：`... | bash -s -- --skill fengsu-petty-cash --target workbuddy`
- 只查看不安装：`... | bash -s -- --list`
- 符号链接方式（便于 `git pull` 更新）：`... | bash -s -- --link`
- 已安装的同名 skill 目录会被覆盖为最新版，不影响其它 skill。也可在本地仓库里直接运行 `bash install.sh`。

### 方式三：交给 Agent 安装

把下面这段直接发给 Agent 即可：

```text
请把 GitHub 仓库 https://github.com/qazzxxx/skills 中的全部 skill 安装到本机：
1) 运行：curl -fsSL https://raw.githubusercontent.com/qazzxxx/skills/main/install.sh | bash
   （若只想装到 WorkBuddy，用：curl -fsSL https://raw.githubusercontent.com/qazzxxx/skills/main/install.sh | bash -s -- --target workbuddy）
2) 或者：git clone --depth 1 https://github.com/qazzxxx/skills.git /tmp/qazz-skills && cp -R /tmp/qazz-skills/skills/* ~/.workbuddy/skills/
3) 安装后确认 dingtalk-leave-summary、fengsu-petty-cash、alipay-batch-pay 三个目录里的 SKILL.md、scripts/、assets/ 均已就位。
```

### 方式四：手动 clone

```bash
git clone https://github.com/qazzxxx/skills.git
cp -R skills/dingtalk-leave-summary skills/fengsu-petty-cash skills/alipay-batch-pay ~/.workbuddy/skills/   # 目标目录按需替换
```

## 目录结构

```text
.
├── install.sh                              # 一键安装脚本（WorkBuddy / Claude / Codex / 通用 agents）
├── skills/
│   ├── dingtalk-leave-summary/
│   │   ├── SKILL.md
│   │   ├── assets/chart_template.html      # 柱状图模板（自带示例数据，可独立预览）
│   │   └── scripts/summarize_pending.py    # 解析 dws JSON 并汇总
│   ├── fengsu-petty-cash/
│   │   ├── SKILL.md
│   │   ├── agents/openai.yaml
│   │   ├── assets/template.xls             # 银行打款模板（随仓库分发）
│   │   └── scripts/
│   │       ├── create_application.py       # 套模板生成备用金申请 .xls
│   │       └── submit_oa.py                # 提交钉钉 OA 付款申请并核验附件
│   └── alipay-batch-pay/
│       ├── SKILL.md
│       ├── agents/openai.yaml
│       ├── assets/支付宝批量付款文件上传模板.xls   # 支付宝官方批量付款模板（随仓库分发）
│       └── scripts/fill_alipay.py          # 代付登记 .xlsx → 支付宝批量付款 .xls
└── README.md
```

## 使用与维护

- **自包含**：各技能只按相对路径读取自己目录下的模板与脚本（如 `fengsu-petty-cash/scripts/create_application.py` 默认使用 `../assets/template.xls`，`alipay-batch-pay/scripts/fill_alipay.py` 默认使用 `../assets/支付宝批量付款文件上传模板.xls`），整个 skill 目录复制到任何位置都能直接运行。
- **更新**：重新执行安装命令（脚本或 `npx skills add`）即可覆盖为最新版。
- **卸载**：删除对应 Agent 技能目录下的 `dingtalk-leave-summary/`、`fengsu-petty-cash/`、`alipay-batch-pay/` 目录。
- **新增技能**：在 `skills/<skill-name>/SKILL.md` 添加规范格式的技能（frontmatter 含 `name`、`description`），模板放 `assets/`、脚本放 `scripts/`，推送后 `npx skills add` 会自动发现。
- **安全提示**：`fengsu-petty-cash` 提交 OA 属于不可逆外部动作，只有用户明确确认后才会执行，并内置重复在途单拦截。`alipay-batch-pay` 只生成批量付款表格、不执行任何转账，但产物含收款人支付宝账号与金额，请勿上传到公开位置。本仓库为 public，`skills/fengsu-petty-cash/assets/template.xls` 内含收款人银行账户等模板信息，请注意仓库可见性。
