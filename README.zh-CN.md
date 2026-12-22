# Pressure Repair / 压力修复

[English](README.md) · [中文](README.zh-CN.md)

[![最新 Release](https://img.shields.io/github/v/release/haikuist/pressure-repair?display_name=tag)](https://github.com/haikuist/pressure-repair/releases/latest)
[![许可证：MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3](https://img.shields.io/badge/python-3-blue.svg)](skills/pressure-repair/scripts/repair_rules.py)
[![状态：实验版](https://img.shields.io/badge/status-experimental-orange.svg)](https://github.com/haikuist/pressure-repair)

[![pressure-repair](https://github-readme-stats.vercel.app/api/pin/?username=haikuist&repo=pressure-repair&theme=dark&hide_border=true)](https://github.com/haikuist/pressure-repair)
**人工批准、本地存储、零 LLM 开销的 harness 记忆，用于返工修复。**

Pressure Repair 是套在模型外面的 harness，不是往链路里再塞一个模型：一层适用于任何 AI 工作流的反馈修复护栏，把用户的不满转化为一次有依据、最小范围的修复，而不是继续嘴硬，或把做对的部分一起推翻。

Agent 被否定后，不该全盘重写，也不该继续硬撑。它应该先查清真正的问题，只修该修的部分，把已经做对的留下来。

这里的 harness 指模型外围的护栏：没有额外的模型调用来决定该记什么，没有向量检索，也不会在后台偷偷改你的配置。一个确定性的本地助手保存按项目隔离的短规则文本，并按固定上限加载回来。

### 审批门就是设计本身

- **不会自己生效。**检测到的返工候选只保存为 `suggested`，在你明确批准前始终不生效。被忽略、禁用或删除的规则不会自己复活。
- **注入有上限。**新会话最多加载 5 条已批准规则，返工提示最多注入 3 条相关规则。已批准的文本不会膨胀成没有边界的记忆堆。
- **当前指令永远优先。**如果已保存的规则和你刚说的事冲突，Agent 必须披露冲突，并询问是否停用旧规则。
- **确定性、可审计、不调额外模型。**助手只用 Python 标准库和本地文件；写入、合并、检索规则都不调用 LLM。每条规则都有状态和来源，可以用 `list` 查看，再禁用或删除。

这就是它和邻近工具的分界线。自动吸收观察的记忆层可能在人没点头的情况下悄悄漂移；自动改配置的 harness 框架会在任务做到一半时把脚下的规则换掉。Pressure Repair 故意把记忆做得很“素”：人批准过的文本、存在本地、按上限加载，没有隐式漂移。

> **版本说明：**最新 Release 是 **v0.8.1**，修复跨端路径/数值/大小写折叠一致性，将 Python 旧库迁移移入共享锁，增加陈旧锁回收保护、默认关闭的私有调试日志、DSH 异步锁等待、更严格的返工信号与候选满提醒、对齐的 Codex/WorkBuddy hook 探测，以及 55 个回归测试；同时包含上一版本的数据安全改动与 `doctor`/`status` 诊断。核心 Skill 行为与 v0.5.2 一致。

### 为什么需要规则记忆

修复协议本身是无状态的。0.3–0.5 只补了针对具体失败的最小能力：

- **0.3——批准的规则记忆：**用户反复强调的返工要求原本会在会话之间丢失，只能每次重说。现在规则按项目保存在本地，且只有用户明确批准后才生效。
- **0.4——安全的候选规则：**如果自动把每次返工线索都存成永久规则，误读或一次性抱怨会变成长期约束。候选只保持 `suggested` 状态，不会自动生效，修复结束后最多询问一次是否批准。
- **0.5——多宿主适配：**只有一个宿主不够用。轻量适配包和 `ADAPTING.zh-CN.md` 把同样的行为带到更多宿主，同时保持同一个本地规则库。

## 带来的行为变化

**改进前：**用户说报告第三部分跑题。模型先道歉，然后把整篇报告重写，顺手删掉了原本最有说服力的已核实证据。

**改进后：**

```text
偏差在第三部分，不在证据表或第二部分。我只修改第三部分，保留已核实数据和第二部分，
并先交付修改后的第三部分供你验证。
```

Pressure Repair 旨在让模型：

- 先检查原始目标和当前交付物，不只对语气作出反应。
- 区分真实缺陷与没有证据的指责。
- 保留未被批评且仍然有效的细节。
- 在任务复杂或不确定时，一次只交付一个可验证单元。
- 只问一个真正高价值的问题，不连续盘问用户。
- 做不到时说明真实能力边界，不假装完成或无限重试。

它不会让所有模型拥有相同能力，也不能替代领域工具、权限或宿主环境已有的审批规则。它不是影视、图片、写作、编程或研究的生产工作流。

Pressure Repair 主要是一个会话内的反馈修复协议。可选规则层把按项目隔离的规则文本保存在本机。只有用户明确批准的规则才会生效。B 阶段可以先把候选文本以 `suggested` 状态保存，但候选不会生效。助手不会抓取原始对话转录、更新模型权重或自行学习。

## 一个安装包

Pressure Repair 只发布一个安装包：

- 完整的 `skills/pressure-repair/` 文件夹包含恢复协议、领域检查和本地规则助手。
- `.codex-plugin/`、`.claude-plugin/` 和 `hooks/` 中的插件清单与 hook 在会话开始时加载已批准规则。B 阶段还会监听返工提示并管理候选建议。
- [`adapters/`](adapters/README.md) 下的宿主适配包在 WorkBuddy、DSH、Antigravity 上提供同样的注入与监听。所有宿主共用一个本地规则库：`~/.pressure-repair/rules.json`。

旧 Core/Plus 拆分已取消：只有一个包、一个行为身份。

**只安装一种形态。**不要同时安装插件和同技能的手动副本。自动 `SessionStart` 与 `UserPromptSubmit` hook 行为需要插件安装；只复制 Skill 不会安装这些 hook。

## 安装

正常使用请安装最新 tagged Release；只有测试未发布改动时才用 `main`。每个宿主
只装**一种**形态：插件/适配包（含 hook），或 `skills/pressure-repair/` 副本
（无自动 hook）。不要同时安装。

| 宿主 | 推荐路径 | 状态 |
| --- | --- | --- |
| [Codex](#codex) | 仓库根目录插件 | 插件安装与 hook 冒烟已通过 |
| [Claude Code](#claude-code) | 插件或纯 Skill | 已在 Windows 2.1.353 + DeepSeek 兼容端点实测 |
| [WorkBuddy](adapters/workbuddy/README.md) | 适配插件 | 5.13.2 实测 |
| [DeepSeek Harness / DSH](adapters/dsh/README.md) | 适配 bundle + skill | 0.3.0-rc.4 实测 |
| [Antigravity](adapters/antigravity/README.md) | 适配插件 | 2.41.3 实测；默认启用 |
| [其他宿主](#其他宿主) | 纯 Skill 或 `ADAPTING.zh-CN.md` | 取决于宿主事件机制 |

### Codex

#### 插件：推荐，包含 hook

安装当前 v0.8.1 Release：

```bash
codex plugin marketplace add haikuist/pressure-repair --ref v0.8.1
codex plugin add pressure-repair@pressure-repair
codex plugin list
```

测试未发布的 `main` 时，把 `--ref v0.8.1` 换成 `--ref main`。安装后启动新的
Codex 会话，让随包 Skill 和 hook 加载。市场使用
`.agents/plugins/marketplace.json`，插件清单是 `.codex-plugin/plugin.json`，
hook 配置是 `hooks/codex-hooks.json`。

#### 纯 Skill：没有自动 hook

把完整的 `skills/pressure-repair/` 文件夹复制到以下任一位置，并保留文件夹名：

- 用户级：`~/.agents/skills/pressure-repair/`
- 当前仓库：`.agents/skills/pressure-repair/`

Windows PowerShell 首次安装到用户级目录的示例：

```powershell
New-Item -ItemType Directory -Force "$HOME\.agents\skills" | Out-Null
Copy-Item -Recurse "C:\path\to\pressure-repair\skills\pressure-repair" "$HOME\.agents\skills\pressure-repair"
```

复制后启动新的 Codex 会话。此路径提供恢复协议和本地规则助手，但不会安装
插件 hook，也不会自动加载规则。

### Claude Code

> **验证状态 — 部分实测：** 已在 Windows 上用 Claude Code 2.1.353 对接 DeepSeek 兼容端点（`deepseek-flash`，不是官方订阅环境）测试：插件安装、hook 执行和 SessionStart 注入通过；提示时规则注入与候选提取、禁用/卸载、其他平台及官方订阅模型仍未测试。下面的命令仍是参考安装路径。

#### 从 Git 安装插件：包含 hook

Claude Code v2.1.337 或更新版本可以直接安装单插件仓库。在交互式 Claude Code 终端会话中亲自输入：

```text
/plugin marketplace add haikuist/pressure-repair
/plugin install pressure-repair@pressure-repair
```

该命令把仓库当前默认分支安装到用户作用域并重新加载插件。可在 shell 中核对：

```bash
claude plugin list
```

安装后启动新会话，让 `SessionStart` hook 执行。插件使用 `.claude-plugin/plugin.json` 和 `hooks/hooks.json`。

#### v0.8.1 Release 压缩包：单会话插件加载

只测试 v0.8.1 Release 资产、不做持久安装时：

```bash
claude --plugin-url "https://github.com/haikuist/pressure-repair/releases/download/v0.8.1/pressure-repair-0.8.1.zip"
```

`--plugin-url` 只为该会话加载压缩包，不会为未来会话安装插件。

#### 纯 Skill：没有自动 hook

把完整的 `skills/pressure-repair/` 文件夹复制到以下任一位置，并保留文件夹名：

- 用户级：`~/.claude/skills/pressure-repair/`
- 当前项目：`.claude/skills/pressure-repair/`

Windows PowerShell 首次安装到用户级目录的示例：

```powershell
New-Item -ItemType Directory -Force "$HOME\.claude\skills" | Out-Null
Copy-Item -Recurse "C:\path\to\pressure-repair\skills\pressure-repair" "$HOME\.claude\skills\pressure-repair"
```

复制后启动新的 Claude Code 会话。此路径提供恢复协议和本地规则助手，但不会
安装插件 hook，也不会自动加载规则。

### WorkBuddy、DSH、Antigravity

已实测适配包在 [`adapters/`](adapters/README.md)，各适配包 README 有本宿主的确切安装步骤：

- **WorkBuddy**（5.13.2 实测）：本地市场插件，见
  [`adapters/workbuddy/`](adapters/workbuddy/README.md)。SessionStart 注入 +
  UserPromptSubmit 候选提取。Hook 是 WorkBuddy 未公开能力；未来版本若收紧，
  skill 层仍可独立工作。
- **DeepSeek Harness / DSH**（0.3.0-rc.4 实测）：Cordis bundle + skill 副本，
  见 [`adapters/dsh/`](adapters/dsh/README.md)。经 DSH 插件管理器安装，
  不要手改 profile 清单。
- **Antigravity**（2.41.3 实测）：原生插件，见
  [`adapters/antigravity/`](adapters/antigravity/README.md)。安装后默认启用。
  它直接运行随包 hook 并使用 `python3`/`python` 回退，不需要修改本机路径；
  若想保持关闭，用 `agy plugin disable pressure-repair`。

### 其他宿主

没有现成适配包时，把 [ADAPTING.zh-CN.md](ADAPTING.zh-CN.md) 交给你的 agent。
那是把 Pressure Repair 适配到新宿主的契约：规则库格式、注入与候选上限、
只问一次、标记验证，以及宿主没有 hook 事件时的纯 Skill 降级。

### 安装后自检

1. **宿主能看到包：**运行宿主的插件列表命令（如 `codex plugin list` 或
   `agy plugin list`），确认 Pressure Repair 已列出且启用状态符合预期。
   Antigravity 全新安装默认启用；如果你主动关闭，则保持禁用。
2. **运行规则助手诊断：**在项目根目录运行
   `python "<plugin>/skills/pressure-repair/scripts/repair_rules.py" doctor --project .`
   和 `status --project .`（按需改用 `python3`）。`doctor` 应显示
   `"ok": true`、`"fail": 0`；在宿主之外的 shell 里看到
   `hook_environment` 警告属正常。全新项目里 counts 全为 0 也属正常，说明该项目还没有规则，不代表没装上。`doctor` 和 `status` 在 0.6 开发阶段引入，自 v0.7.0 Release 起包含。
3. **验证宿主自动加载：**项目里至少有一条已批准规则时，启动新的宿主会话。
   会话应加载该规则，`context --project .` 应显示 `loaded_count > 0` 且
   `context` 非空。

### 让你的 AI 帮你安装

把仓库地址和宿主告诉 AI；除非你明确要求 `main`，它应安装最新 tagged Release：

```text
请读取 pressure-repair 仓库及其 README。为我的宿主安装一种 pressure-repair
形态：支持插件时使用插件或现成适配包及其 hook；纯 Skill 环境复制完整的
skills/pressure-repair 文件夹。我的宿主没有现成适配包时照 ADAPTING.zh-CN.md 做。
除非我明确要求 main，否则使用最新 tagged Release。不要同时安装两种形态。
规则只保存在本地。安装后如果助手支持 doctor/status，请运行并报告失败项。
```

## 规则管理命令速查

助手位于安装包内的 `skills/pressure-repair/scripts/repair_rules.py`。从当前项目根目录运行命令；`--project` 默认使用当前目录。

插件安装时，把下方示例路径替换成宿主显示的实际插件根目录。手动安装到用户级目录时，助手通常位于：

- Codex：`~/.agents/skills/pressure-repair/scripts/repair_rules.py`
- Claude Code：`~/.claude/skills/pressure-repair/scripts/repair_rules.py`

Bash 设置：

```bash
RULES="/absolute/path/to/skills/pressure-repair/scripts/repair_rules.py"
```

PowerShell 设置：

```powershell
$RULES = "C:\absolute\path\to\skills\pressure-repair\scripts\repair_rules.py"
```

表格使用 Bash 语法。PowerShell 中把 `python "$RULES"` 改为 `python $RULES`。使用本机已有的 Python 3 命令（`python` 或 `python3`）。

| 操作 | 命令 |
| --- | --- |
| 查看当前项目与规则库摘要 | `python "$RULES" status` |
| 运行安装诊断 | `python "$RULES" doctor` |
| 查看当前项目规则 | `python "$RULES" list` |
| 查看所有项目规则 | `python "$RULES" list --all` |
| 保存一条已明确批准的规则 | `python "$RULES" add --when "返工涉及报告章节" --then "保留已核实证据，只修改有缺陷的章节"` |
| 按 ID 批准候选规则 | `python "$RULES" approve rule-...` |
| 按 ID 忽略候选规则 | `python "$RULES" dismiss rule-...` |
| 按 ID 禁用已批准规则 | `python "$RULES" disable rule-...` |
| 按 ID 重新启用已批准规则 | `python "$RULES" enable rule-...` |
| 用户明确确认后删除规则 | `python "$RULES" delete rule-... --yes` |
| 预览当前项目的会话开始上下文 | `python "$RULES" context` |

需要明确指定项目时添加 `--project "/path/to/project"`。修改规则时，如果规则属于另一个项目，命令会拒绝操作；请从所属项目运行，或传入该项目路径。

`status` 和 `doctor` 在 0.6 开发阶段引入，自 v0.7.0 Release 起包含。

命令行为要点：

- `add` 前必须获得明确批准；它创建的是生效中的 `on` 规则。
- 候选使用 `approve` 或 `dismiss`。`disable` 和 `enable` 只用于已批准规则，不用于 `suggested` 或 `dismissed` 候选。
- `delete` 必须带 `--yes`；只有用户明确确认删除后才能传入。
- 被禁用、忽略或删除的规则不会自动复活。

## 与已有工作流配合

Pressure Repair 可以补充领域专用 Skill：

```text
领域工作流创作或修改
→ 用户报告失败
→ Pressure Repair 确定修复边界
→ 领域工作流执行和验证
```

领域 Skill 继续负责技术生产、渲染、测试、来源核验及其他必要步骤。Pressure Repair 决定失败意味着什么、可以修改什么、必须保留什么，以及何时把控制权交还领域工作流。

组合提示示例：

```text
使用我的写作工作流完成文档。当我拒绝结果或连续指出失败时，使用
pressure-repair 判断最小修复范围，然后返回写作工作流执行并验证。
```

## 什么时候触发

只有当前存在交付物或工作上下文，并且用户明确要求返工、再次指出同一问题、上一轮修复失败或要求重新检查时，才应触发。

不要把“标题缩短一点”这类普通局部修改升级成完整恢复流程。

## 已批准规则与候选返工规则

一条规则是一句按项目隔离的简短 if-then 规则，由 `skills/pressure-repair/scripts/repair_rules.py` 保存在本地。

| 状态 | 含义 | 是否生效 |
| --- | --- | --- |
| `on` | 用户明确批准的规则 | 是 |
| `off` | 已批准但被禁用的规则 | 否 |
| `suggested` | 等待确认的候选；文本已保存在本地 | 否 |
| `dismissed` | 用户已拒绝的候选 | 否 |

B 阶段行为：

- `UserPromptSubmit` hook 监听已支持的返工信号和规则线索，不是每条返工提示都会生成候选。
- 检测到的候选保存为 `suggested`，批准前绝不生效。
- 完成修复后，Agent 应询问一次是否批准或忽略候选，不应打断当前修复来询问。
- 每个项目最多同时保存 5 条 `suggested` 候选。
- 新会话最多加载当前项目 5 条 `on` 规则。
- 返工提示中，hook 除候选外最多注入 3 条相关的 `on` 规则。

当前用户指令始终优先于已保存规则。如果已保存规则与当前指令冲突，Agent 必须披露冲突并询问是否停用旧规则。Pressure Repair 不声称能自动解决多条已保存规则之间的所有冲突；请用 `list` 查看，再禁用或删除不需要的规则。

### 规则存在哪里

助手按以下顺序使用第一个可用位置：

1. `PRESSURE_REPAIR_RULES_FILE`：JSON 文件的完整覆盖路径。
2. 默认：`~/.pressure-repair/rules.json`。

如果旧宿主沙盒库存在于 `$CLAUDE_PLUGIN_DATA/rules.json`、`$PLUGIN_DATA/rules.json` 或 `$CODEX_HOME/pressure-repair/rules.json`，且 home 库还不存在，助手会把旧库一次性复制到 home 库。已存在的 home 库绝不会被覆盖；`doctor` 会报告检测到的旧库。

存储内容包括规则文本、项目标识、状态、来源、出现次数和时间戳。B 阶段还包括不生效的候选文本；不包括原始对话转录。助手不按内容类型过滤规则文本。

助手只使用 Python 3 标准库和本地文件，不需要数据库、网络调用、模型训练或第三方包。

## 验证状态

实验版。公开验证记录已从 `main` 移除；各版本已记录的范围请查对应 Release notes，轻量宿主实测清单见 [docs/tested-environments.md](docs/tested-environments.md)。本 README 不声称已完成独立跨模型验证，也不声称不同模型效果一致。

计划冻结到 1.0 的稳定边界见 [docs/1.0-contract.zh-CN.md](docs/1.0-contract.zh-CN.md)。它是开发契约，不代表 1.0 已发布。

## 试用反馈入口

如果你试用了 Pressure Repair，欢迎到
[GitHub Issues](https://github.com/haikuist/pressure-repair/issues)
反馈实际结果——没帮上忙的情况也值得说。请尽量写明：

- 使用的宿主（例如 Codex、Claude Code、WorkBuddy、DSH、Antigravity）；
- 安装的版本号；
- 已批准规则是否生效（会话开始时是否加载、返工提示时是否给出候选），以及你观察到的现象；
- 如方便，附一个最小合成示例和相关的 `doctor` 输出。

不要粘贴私密对话、密钥或个人文件。这里是试用反馈入口，不代表效果承诺。

## 仓库内容

- [`skills/pressure-repair/SKILL.md`](skills/pressure-repair/SKILL.md)：恢复协议、领域检查和已批准规则行为。
- [`skills/pressure-repair/scripts/repair_rules.py`](skills/pressure-repair/scripts/repair_rules.py)：本地规则存储、文件锁、候选处理、hook 上下文，以及 `status`/`doctor` 诊断。
- [`skills/pressure-repair/agents/openai.yaml`](skills/pressure-repair/agents/openai.yaml)：Skill UI 元数据。
- [`.codex-plugin/plugin.json`](.codex-plugin/plugin.json)、[`.claude-plugin/plugin.json`](.claude-plugin/plugin.json) 和 [`hooks/codex-hooks.json`](hooks/codex-hooks.json)：插件包装与 hook。
- [`adapters/`](adapters/README.md)：已实测的 WorkBuddy、DSH、Antigravity 适配包，共用 `~/.pressure-repair/rules.json`。
- [`ADAPTING.zh-CN.md`](ADAPTING.zh-CN.md)：没有现成适配包的宿主的自适配契约。
- [`docs/tested-environments.md`](docs/tested-environments.md)：轻量宿主兼容清单。
- [`docs/1.0-contract.zh-CN.md`](docs/1.0-contract.zh-CN.md)：到 1.0 的稳定契约与阶段门槛。
- [`tests/`](tests/test_pressure_repair.py)：本地规则助手的标准库回归测试。
- [`scripts/validate_release.py`](scripts/validate_release.py) 和 [`.github/workflows/ci.yml`](.github/workflows/ci.yml)：发布校验（JSON、版本号一致、README 本地链接）与 Windows/macOS/Linux CI。
- [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)：第三方声明与许可引用。
- [`docs/maintainer-iteration.md`](docs/maintainer-iteration.md)：维护与发布说明。

## 许可证

[MIT](LICENSE)
