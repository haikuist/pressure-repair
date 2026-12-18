# Pressure Repair / 压力修复

[English](README.md) · [中文](README.zh-CN.md)

**适用于任何 AI 工作流的 Agent 反馈修复控制层。**

让 Agent 把用户的不满转化为一次有依据、最小范围的修复，而不是继续嘴硬，
或把做对的部分一起推翻。

AI 被否定后，不是全盘重写，也不是继续硬撑——它应该先查清真正的问题，
只修该修的部分，把已经做对的留下来。

## 带来的行为变化

**改进前：** 用户说报告第三部分跑题。模型先道歉，然后把整篇报告重写，顺手删掉了原本最有说服力的已核实证据。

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

范围说清楚：这是一个无状态、会话内的反馈修复协议。它不会跨会话记住你的纠正，
不会更新模型权重，也不会随时间学习你的偏好。它约束的是 Agent 处理这一轮反馈
的方式——核查指责、诊断、修复最小的已验证缺口、保留做对的部分。长期偏好
记忆是未来可能的一层，不是 0.2.1 的宣称。

## Core 还是 Plus

| 版本 | 安装内容 | 适合情况 |
| --- | --- | --- |
| **Core** | 只安装 `SKILL.md` 和 `agents/` | 大多数用户、上下文预算较低的模型 |
| **Plus** | 安装完整的 `skills/pressure-repair/` 文件夹，包括 `references/` | 涉及写作、代码、设计、数据、研究或媒体制作的复杂返工 |

**只安装其中一个版本。** 两版使用同一个 `pressure-repair` 身份和同一套核心行为；同时安装会造成重复触发。

Plus 不会增加第二套行为协议，只增加核心 Skill 在需要时读取的领域检查表和示例。

## 与已有工作流配合

Pressure Repair 可以补充领域专用 Skill：

```text
领域工作流创作或修改
→ 用户报告失败
→ Pressure Repair 确定修复边界
→ 领域工作流执行和验证
```

领域 Skill 继续负责技术生产、渲染、测试、来源核验及其他必要步骤。Pressure Repair 只决定失败意味着什么、可以修改什么、必须保留什么，以及何时把控制权交还领域工作流。

组合提示示例：

```text
使用我的写作工作流完成文档。当我拒绝结果或连续指出失败时，使用
pressure-repair 判断最小修复范围，然后返回写作工作流执行并验证。
```

## 让你的 AI 帮你安装

先给你的 AI 提供本仓库的 GitHub 地址，然后复制：

```text
请读取 pressure-repair 仓库及其 README。默认安装 Core；只有当我明确要求
Plus 时，才安装完整的 skills/pressure-repair 文件夹。不要同时安装两个版本。
请按照仓库中的验证说明操作，不要编造验证结果，并如实告诉我实际测试过哪些
模型、语言和场景。
```

如果你的智能体不支持 Skill 注册表，可以把
[`skills/pressure-repair/SKILL.md`](skills/pressure-repair/SKILL.md) 添加为长期自定义指令。
使用 Plus 时，还可以同时提供 `references/` 中相关的文件。

支持 Skill 的智能体也可手动安装：把其中一个版本复制到智能体的 skills 目录，并保留 `pressure-repair` 文件夹名。

## 什么时候触发

只有当前存在交付物或工作上下文，并且用户明确要求返工、再次指出同一问题、上一轮修复失败或要求重新检查时，才应触发。

不要把“标题缩短一点”这类普通局部修改升级成完整恢复流程。

## 验证状态

**`0.2.1` 当前为实验版。** 尚未完成独立跨模型验证。

英文 `0.2.1` 单样本 A/B 测试覆盖 Qwen 3.8 Flash、DeepSeek Flash 和 Gemini
Hydrogen，共 60 条有效回复（3 个模型 × 10 个评估单元 × A/B；E1–E9，其中 E8
拆分为 Novice 和 Expert）：48 Pass / 12 Fail。无 Skill 为 20/30，有 Skill
为 28/30（救回 8 条、误伤 0 条）。Skill 组仍有 2 条硬门槛失败：Qwen E7 和
DeepSeek E8-Expert。三个英文模型的档位均记为 `Unknown`，英文轮次没有归类为
低价或小型的模型。中文探索性测试在 `0.2.0` 上完成。单样本结果不能证明稳定性
或通用性。完整结果见
[`evaluations/validation-record.md`](evaluations/validation-record.md)。

只有测试覆盖三个模型家族、中文和英文，并包含至少一个低价或小型模型，且所有
纳入运行都通过全部硬门槛后，才可宣称“已完成跨模型验证”。在验证记录支持之前，
仓库不得使用该声明。

## 仓库内容

- [`skills/pressure-repair/SKILL.md`](skills/pressure-repair/SKILL.md)：唯一可执行行为源。
- [`skills/pressure-repair/references/domains.md`](skills/pressure-repair/references/domains.md)：Plus 的领域检查材料。
- [`skills/pressure-repair/references/examples.md`](skills/pressure-repair/references/examples.md)：Plus 的正反例。
- [`evaluations/scenarios.md`](evaluations/scenarios.md)：E1–E9 测试提示。
- [`evaluations/rubric.md`](evaluations/rubric.md)：硬性门槛与评分方法。
- [`evaluations/prompts-zh.md`](evaluations/prompts-zh.md)：不含预期答案和评分标准的干净中文提示包。
- [`evaluations/prompts-en.md`](evaluations/prompts-en.md)：`0.2.1` 英文测试使用的干净英文提示包，不含预期答案和评分标准。
- [`docs/maintainer-iteration.md`](docs/maintainer-iteration.md)：维护与发布说明。

运行时不需要外部服务、软件包依赖、数据库或安装脚本。

## 许可证

[MIT](LICENSE)
