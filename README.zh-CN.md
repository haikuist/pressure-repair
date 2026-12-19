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

范围说清楚：Pressure Repair 主要是一个会话内的反馈修复协议。可选的可审批规则层可以在本机跨会话记住你明确批准、按项目隔离的返工规则。它只保存获批的规则文本、项目标识、状态和时间戳，不抓取原始对话转录，也不会更新模型权重或自行学习。

## 一个安装包

Pressure Repair 只发布一个安装包：

- 完整的 `skills/pressure-repair/` 文件夹包含恢复协议、领域检查和本地规则助手。
- `.codex-plugin/`、`.claude-plugin/` 和 `hooks/` 中的插件清单与 SessionStart hook 让已批准规则在新会话自动加载。

旧 Core/Plus 拆分已取消：只有一个包、一个行为身份。只支持 Skill 的宿主可以复制完整的 `skills/pressure-repair/` 文件夹；支持插件的宿主应安装插件，让规则自动加载。不要同时安装插件和同技能的手动副本。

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
请读取 pressure-repair 仓库及其 README。安装单个 pressure-repair 包：支持插件的宿主
使用插件和 SessionStart hook；只支持 Skill 的宿主复制完整的 skills/pressure-repair
文件夹。规则只保存在本地。
```

如果你的智能体支持插件，把本仓库添加为插件市场并安装 `pressure-repair`。如果只支持 Skill，把完整的 `skills/pressure-repair/` 文件夹复制到智能体的 skills 目录，并保留 `pressure-repair` 文件夹名。跨会话加载已批准规则需要插件安装。

## 什么时候触发

只有当前存在交付物或工作上下文，并且用户明确要求返工、再次指出同一问题、上一轮修复失败或要求重新检查时，才应触发。

不要把“标题缩短一点”这类普通局部修改升级成完整恢复流程。

## 已批准的返工规则

只有用户明确批准的规则才会生效。插件的 prompt hook 会监听返工信号，保存一条 `suggested` 候选规则供确认，并在返工提示中主动注入相关的已批准规则。候选规则在用户批准前绝不会生效；完成修复后，Agent 可以一次询问用户是否批准或忽略候选。

一条规则是一句按项目隔离的简短 if-then 规则，由 `skills/pressure-repair/scripts/repair_rules.py` 保存在本地。新会话最多加载当前项目 5 条有效规则。用户可以要求查看规则、批准或忽略候选、禁用或启用已批准规则，或删除规则。当前用户指令始终优先于已保存规则；如果已保存规则与当前指令冲突，会披露冲突并询问是否停用旧规则。被禁用、忽略或删除的规则不会自动复活。只保存规则文本、项目标识、状态、出现次数和时间戳；不抓取原始对话转录，也不按内容类型过滤规则文本。

内置助手支持 `add`、`list`、`approve`、`dismiss`、`disable`、`enable`、`delete` 和 `context`，只使用 Python 3 标准库。

## 验证状态

实测过：安装后返工更稳。

## 仓库内容

- [`skills/pressure-repair/SKILL.md`](skills/pressure-repair/SKILL.md)：恢复协议、领域检查和已批准规则行为。
- [`skills/pressure-repair/scripts/repair_rules.py`](skills/pressure-repair/scripts/repair_rules.py)：本地规则存储、文件锁和 SessionStart 上下文。
- [`skills/pressure-repair/agents/openai.yaml`](skills/pressure-repair/agents/openai.yaml)：Skill UI 元数据。
- [`.codex-plugin/plugin.json`](.codex-plugin/plugin.json)、[`.claude-plugin/plugin.json`](.claude-plugin/plugin.json) 和 [`hooks/codex-hooks.json`](hooks/codex-hooks.json)：插件包装与 hook。
- [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)：第三方声明与许可引用。
- [`docs/maintainer-iteration.md`](docs/maintainer-iteration.md)：维护与发布说明。

恢复协议不依赖运行时服务或第三方包。已批准规则记忆只使用 Python 3 标准库和本地文件，不需要数据库或网络调用。

## 许可证

[MIT](LICENSE)
