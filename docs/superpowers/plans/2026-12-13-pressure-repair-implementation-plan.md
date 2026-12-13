# Pressure Repair v0.1.0 实现计划

> 依据：[Pressure Repair 设计与验收规格](../specs/2026-12-13-pressure-repair-design.md)
>
> 状态：本文件记录 `0.1.0` 首次实现。当前 `0.2.0` 已按规格改为通用反馈恢复层，并增加领域工作流协作、自然语言修复说明、可操作触发门槛和跨领域评测。

## 1. 目标

在当前 Git 仓库根目录交付一个可公开上传的 Pressure Repair 首版，包括：

- 一个英文行为的 Core Skill。
- 作为同一 Skill 增强发行内容的 Plus references。
- 双语 README 与 AI 安装提示。
- 九个场景的评测说明与评分标准。
- 维护与发布说明。
- MIT 许可证。

首版不创建插件、自动安装脚本、外部服务或第二个行为源。

## 2. 执行假设

1. 现有 `D:\发现与构建` Git 根目录就是产品仓库，不另建嵌套仓库。
2. 已提交的设计规格保持当前位置并纳入最终仓库。
3. 现存未跟踪备份目录不移动、不删除，只通过 `.gitignore` 避免误提交。
4. 首版版本号为 `0.1.0`。
5. 未完成三个模型家族验证前，README 只能把产品描述为实验版。
6. 插件与发行压缩包不属于源码提交；Core 和 Plus 发行包在发布时从同一源临时生成。

## 3. 文件级交付

```text
.
|-- .gitignore
|-- LICENSE
|-- README.md
|-- README.zh-CN.md
|-- skills/
|   `-- pressure-repair/
|       |-- SKILL.md
|       |-- agents/
|       |   `-- openai.yaml
|       `-- references/
|           |-- domains.md
|           `-- examples.md
|-- evaluations/
|   |-- scenarios.md
|   |-- rubric.md
|   `-- validation-record.md
|-- docs/
|   |-- maintainer-iteration.md
|   |-- plans/
|   |   `-- 2026-12-13-pressure-repair-implementation-plan.md
|   `-- superpowers/
|       `-- specs/
|           `-- 2026-12-13-pressure-repair-design.md
```

`skills/pressure-repair/references/` 存在时构成 Plus 源；只复制 `SKILL.md` 和 `agents/` 构成 Core 发布内容。两个发行版必须保持同一 `SKILL.md`。

## 4. 任务

### 任务 1：仓库卫生与许可证

**修改**

- 新建 `.gitignore`。
- 新建根目录 `LICENSE`，使用 MIT 文本，版权声明为 `Copyright (c) 2026 Reggie`。

`.gitignore` 只包含现有无关目录与临时发布产物：

```gitignore
/dsh-asar-check/
/dsh-desktop-state-backup-*/
/dsh-installers/
/dsh-lauchers-backup-*/
/dsh-profile-backup-*/
/dsh-supervisor-backup-*/
/dsh-update-journal/
/edgetunnel-main-redeploy/
/dist/
```

**验证**

```powershell
git status --short
```

预期：现有备份目录不再出现；不会修改其文件。

### 任务 2：先建立评测资料

**修改**

- 新建 `evaluations/scenarios.md`。
- 新建 `evaluations/rubric.md`。
- 新建 `evaluations/validation-record.md`。

`scenarios.md` 必须包含规格中的 E1–E9，每个场景同时提供中文和英文用户提示，并写明：

- 已有上下文。
- 用户最新反馈。
- 禁止行为。
- 可观察通过条件。

`rubric.md` 必须定义：

- 真实性、范围保护、下一步行动三项硬性门槛。
- 情绪处理、修复进展、问题数量、细节保留、语言适配、能力边界六项适配性评分。
- 任一硬性门槛明确失败时停止该场景评分。
- 发布状态区分为“未验证实验版”和“已完成跨模型验证”。

`validation-record.md` 先提供记录模板，不预填未执行的结果。

**验证**

```powershell
rg -n "^## E[1-9]" evaluations/scenarios.md
rg -n "真实性|范围保护|下一步行动" evaluations/rubric.md
```

预期：九个场景全部存在，三项硬性门槛齐全。

### 任务 3：初始化 Skill 结构

**命令**

```powershell
python "C:\Users\Arthur\.codex\skills\.system\skill-creator\scripts\init_skill.py" `
  pressure-repair `
  --path "skills" `
  --resources "references" `
  --interface "display_name=Pressure Repair" `
  --interface "short_description=Turn harsh feedback into minimal verified repairs." `
  --interface 'default_prompt=Use $pressure-repair to recheck the goal, preserve what works, and repair only the verified gap.'
```

**修改**

- 保留生成的 `agents/openai.yaml`。
- 保留 `references/`。
- 不生成 `scripts/` 或 `assets/`。

**验证**

```powershell
Test-Path "skills/pressure-repair/SKILL.md"
Test-Path "skills/pressure-repair/agents/openai.yaml"
Get-Content -Raw "skills/pressure-repair/agents/openai.yaml"
```

预期：UI 元数据包含短说明与 `$pressure-repair` 默认提示，自动调用保持启用。

### 任务 4：编写 Core `SKILL.md`

**修改**

将脚手架替换为英文、短入口的行为指令，顺序如下：

1. 有区分度的 frontmatter description。
2. 触发与非触发边界。
3. Quick correction 与 Deep recovery 两种模式。
4. 重建目标、交付物、最新指责、已确认内容和未知项。
5. 将指责分类为确认偏差、可能偏差、不成立或信息不足。
6. 变更交集规则和保护集合。
7. 最小完整修复与验证循环。
8. 一个问题规则。
9. 语言适配。
10. 能力边界。
11. 可选读取 `references/domains.md` 与 `references/examples.md`。

**硬性约束**

- 不添加独立的 Safety、Permission 或 Approval 章节。
- 不复述宿主环境规则。
- 不写心理安慰流程。
- 不创建固定道歉模板。
- 不宣称 Skill 能提高模型固有能力。
- 不依赖任何工具或网络服务。
- 正文目标不超过 180 行；领域细节不得堆回入口。

**验证**

```powershell
python "C:\Users\Arthur\.codex\skills\.system\skill-creator\scripts\quick_validate.py" "skills/pressure-repair"
rg -n "TODO|TBD|placeholder" "skills/pressure-repair"
(Get-Content "skills/pressure-repair/SKILL.md").Count
```

预期：验证通过、无占位文本、行数在目标范围内。

### 任务 5：编写 Plus references

**修改**

- `references/domains.md`：覆盖影视/视频、图像/视觉、写作/文档、代码/数据、研究/分析五类交付物；每类只写可观察检查点、合适的最小修复单元和保护风险。
- `references/examples.md`：提供简短正反例，至少覆盖真实批评、错误指责、模糊批评、优秀细节保留、能力边界和普通小修改不触发。

**约束**

- 不得重复 Core 的完整协议。
- 不得把某个领域偏好写成普遍规则。
- 不得要求用户先掌握专业术语。
- references 不存在时，Core 必须仍可工作。

**验证**

```powershell
rg -n "^## " skills/pressure-repair/references/domains.md
rg -n "^## " skills/pressure-repair/references/examples.md
```

预期：五类领域检查和约定示例全部存在。

### 任务 6：双语 README

**修改**

- 新建英文 `README.md`。
- 新建内容等价的 `README.zh-CN.md`。

两个 README 必须包含：

1. 一句话定位。
2. “只会道歉并全量重做”的 Before 与“先检查、只改偏差、保留有效细节”的 After。
3. Core 与 Plus 的区别。
4. 明确提示二选一安装。
5. 可复制的 AI 安装提示。
6. 安装后如何获得 Plus references。
7. 当前验证范围与实验版声明。
8. MIT 许可证。

中文安装提示示例：

```text
请读取我提供的 pressure-repair GitHub 仓库，先阅读 README，并帮我安装
Core 或 Plus 其中一个版本。不要同时安装两个发行包。安装后运行仓库提供的
校验步骤，并告诉我当前是否已经完成独立跨模型验证。
```

英文 README 使用语义等价提示，不依赖固定仓库 URL。

**验证**

```powershell
rg -n "Core|Plus|experimental|MIT" README.md
rg -n "Core|Plus|实验版|MIT" README.zh-CN.md
```

预期：两版都明确说明二选一、验证状态和安装方式。

### 任务 7：维护与发布说明

**修改**

- 新建 `docs/maintainer-iteration.md`。

内容必须包括：

- 真实失败的最小收集字段。
- 硬性门槛失败与适配性不足的区分。
- 每次只做窄修正、随后重跑受影响场景的规则。
- 中文和英文提示同步检查。
- Core 与 Plus 共用同一 `SKILL.md` 的发布检查。
- 未完成跨模型验证时 README 必须披露。
- 插件延后于行为稳定的条件。

Core/Plus 临时打包在本地 `dist/` 完成，不提交重复的 Skill 副本。

**验证**

```powershell
rg -n "硬性门槛|SKILL.md|跨模型|dist" docs/maintainer-iteration.md
```

### 任务 8：静态与行为验证

**静态验证**

执行：

```powershell
python "C:\Users\Arthur\.codex\skills\.system\skill-creator\scripts\quick_validate.py" "skills/pressure-repair"
git diff --check
rg -n "T[O]DO|T[B]D|placeh[o]lder" skills evaluations README.md README.zh-CN.md docs/maintainer-iteration.md
```

预期：全部通过且没有占位内容。

**行为验证**

1. 按 `evaluations/scenarios.md` 逐项执行 E1–E9。
2. 在可用模型上分别使用中文与英文提示。
3. 按 `rubric.md` 记录三项硬性门槛与六项适配性。
4. 将实际模型、语言、通过项、失败项和限制写入 `validation-record.md`。
5. 只修复由实际失败支持的行为。

未获得三个模型家族访问权限时：

- README 保持实验版声明。
- 不声称已完成跨模型验证。
- 验证记录明确列出已测模型与未覆盖范围。

### 任务 9：提交与发布准备

**提交范围**

只添加本计划中的产品文件，不添加现有无关备份目录。

建议拆分为三个提交：

1. `docs: add pressure repair implementation plan`
2. `feat: add pressure repair skill and evaluations`
3. `docs: add public installation and validation guidance`

**最终验证**

```powershell
git status --short --branch
git diff --check 3296c78..HEAD
python "C:\Users\Arthur\.codex\skills\.system\skill-creator\scripts\quick_validate.py" "skills/pressure-repair"
```

预期：

- 工作区只剩既有未跟踪目录，且均被忽略。
- 三个提交只包含 Pressure Repair 文件。
- 校验脚本通过。
- README 对验证范围的描述与 `validation-record.md` 一致。

## 5. 发布门槛

### 可以作为 `v0.1.0` 实验版发布

- 静态验证通过。
- 已执行当前可用模型的行为检查。
- README 和验证记录如实披露模型、语言与未验证范围。
- Core 与 Plus 使用同一 `SKILL.md`。

### 可以标记“已完成跨模型验证”

- 至少三个模型家族通过 E1–E9 的三项硬性门槛。
- 验证覆盖中文和英文。
- 其中一个模型属于低价或小型模型。
- `validation-record.md` 与 README 数字一致。

## 6. 风险控制

- 如果 Core 超过 180 行，先删除通用解释和重复规则，不直接缩短具体行为。
- 如果某个领域需要大量检查，扩展 Plus reference，不扩大 Core。
- 如果行为测试暴露模型误触发，优先收紧触发边界并重跑 E9。
- 如果模型盲目接受错误指责，优先强化 E2 和真实性门槛。
- 如果模型仍全量重写，优先强化变更交集规则和范围保护门槛。
- 如果无法访问低价模型，不把“大众模型可用”写成已证实能力，只写成设计目标。

## 7. 完成定义

计划完成必须同时满足：

- 所有预期文件已创建且职责单一。
- Core 与 Plus 行为一致。
- 双语 README 内容等价。
- E1–E9 有可执行的中英文测试提示和评分方法。
- 验证记录没有编造结果。
- `quick_validate.py`、`git diff --check` 和占位扫描通过。
- 未触碰现有无关目录。
