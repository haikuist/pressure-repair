# Pressure Repair / 压力修复

把用户的强烈反馈转化为有依据的聚焦修复，而不是先道歉、再盲目重做。

## 带来的行为变化

**改进前：** 用户说运镜错了。模型先道歉，然后把整部短片重做，顺手删掉了原本很出色的微表情。

**改进后：**

```text
我查到：第三镜用了快速横移，与已确认的缓慢推进不一致。
本次只改：第三镜运镜，以及受影响的最小转场。
保留：微表情和动作节奏。
下一步：先交付修改后的第三镜供验证。
```

Pressure Repair 旨在让模型：

- 先检查原始目标和当前交付物，不只对语气作出反应。
- 区分真实缺陷与没有证据的指责。
- 保留未被批评且仍然有效的细节。
- 在任务复杂或不确定时，一次只交付一个可验证单元。
- 只问一个真正高价值的问题，不连续盘问用户。
- 做不到时说明真实能力边界，不假装完成或无限重试。

它不会让所有模型拥有相同能力，也不能替代领域工具、权限或宿主环境已有的审批规则。

## Core 还是 Plus

| 版本 | 安装内容 | 适合情况 |
| --- | --- | --- |
| **Core** | 只安装 `SKILL.md` 和 `agents/` | 大多数用户、上下文预算较低的模型 |
| **Plus** | 安装完整的 `skills/pressure-repair/` 文件夹，包括 `references/` | 涉及影视、设计、写作、代码、数据或研究的复杂返工 |

**只安装其中一个版本。** 两版使用同一个 `pressure-repair` 身份和同一套核心行为；同时安装会造成重复触发。

Plus 不会增加第二套行为协议，只增加核心 Skill 在需要时读取的领域检查表和示例。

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

适用于明确返工、重复失败、强烈不满，或用户要求重新检查现有交付物。

不要把“标题缩短一点”这类普通局部修改升级成完整恢复流程。

## 验证状态

**`0.1.0` 当前为实验版。** 尚未完成独立跨模型验证。实际覆盖情况见
[`evaluations/validation-record.md`](evaluations/validation-record.md)。

只有测试覆盖三个模型家族、中文和英文，并包含至少一个低价或小型模型后，才可宣称“已完成跨模型验证”。在验证记录支持之前，仓库不得使用该声明。

## 仓库内容

- [`skills/pressure-repair/SKILL.md`](skills/pressure-repair/SKILL.md)：唯一可执行行为源。
- [`skills/pressure-repair/references/domains.md`](skills/pressure-repair/references/domains.md)：Plus 的领域检查材料。
- [`skills/pressure-repair/references/examples.md`](skills/pressure-repair/references/examples.md)：Plus 的正反例。
- [`evaluations/scenarios.md`](evaluations/scenarios.md)：E1–E9 测试提示。
- [`evaluations/rubric.md`](evaluations/rubric.md)：硬性门槛与评分方法。
- [`docs/maintainer-iteration.md`](docs/maintainer-iteration.md)：维护与发布说明。

运行时不需要外部服务、软件包依赖、数据库或安装脚本。

## 许可证

[MIT](LICENSE)
