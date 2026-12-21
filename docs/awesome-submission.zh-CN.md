# Awesome 列表提交备稿 — Pressure Repair

**状态：仅备稿，未提交。**

## 建议条目

```markdown
- [Pressure Repair](https://github.com/hchengrui9-del/pressure-repair) - 实验版 AI Agent 反馈修复层，把拒绝和重复返工转化为有依据、范围受控的修复，同时保留仍然有效的部分。包含 Codex 与 Claude Code 插件包装、已实测的 WorkBuddy / DSH / Antigravity 适配包、本地按项目隔离的已批准规则，以及候选需明确批准的 hook。
```

## 简短简介

一个实验版恢复层，帮助 AI Agent 重新检查被否定的工作，保留有效内容，只修已经核实的缺口，而不是盲目全部重写。

## 完整简介

Pressure Repair 补充已有编程、写作、研究、设计和媒体工作流。它解释失败反馈、限制修复范围、保护有效细节，再把生产与验证交还领域工作流。

v0.8.1 Release 是单包，包含本地、按项目隔离的已批准规则记忆、B 阶段候选 hook、`doctor`/`status` 诊断、规则库版本安全、共享锁旧库迁移、跨端一致性修复、CI 发布校验、1.0 兼容契约，以及 WorkBuddy、DSH、Antigravity 的已实测适配包。支持的返工信号可以生成不生效的 `suggested` 候选，提示时可注入相关已批准规则，候选只有明确批准后才生效。各宿主共用一个本地规则库；助手只使用 Python 3 标准库和本地 JSON，不训练模型，也不抓取原始对话转录。

## 分类建议

1. **Developer Tools / 开发者工具**——与仓库现有插件清单分类一致。
2. **AI Agents / Agent Skills**——适合按 Agent 能力组织的列表。
3. **Workflow Reliability / Feedback Recovery（工作流可靠性 / 反馈恢复）**——目标列表有更细可靠性分区时使用。

优先选择目标列表已有分区，不要只为这一条目新建分类。

## 建议标签

`ai-agents`、`agent-skills`、`feedback-recovery`、`rework`、`bounded-repair`、`claude-code`、`codex`、`hooks`、`local-rules`、`python-3`、`experimental`、`mit`

## 链接

- 仓库：https://github.com/hchengrui9-del/pressure-repair
- 最新 Release（v0.8.1）：https://github.com/hchengrui9-del/pressure-repair/releases/tag/v0.8.1
- 英文 README：https://github.com/hchengrui9-del/pressure-repair/blob/main/README.md
- 中文 README：https://github.com/hchengrui9-del/pressure-repair/blob/main/README.zh-CN.md
- 许可证：https://github.com/hchengrui9-del/pressure-repair/blob/main/LICENSE

## 供审核者核对的边界

- 最新 tagged Release 是 v0.8.1，包含宿主适配包、B 阶段候选 hook、`doctor`/`status` 诊断、数据安全与跨端一致性修复以及 CI 发布校验。
- Claude Code 已在 Windows 2.1.353 上对接 DeepSeek 兼容端点实测；其他平台及剩余生命周期的步骤不声称已测试。
- 实验版；不声称已完成独立跨模型验证，也不声称不同模型效果一致。
- 它是恢复层，不是领域生产工作流。
- 不更新模型权重、不自我训练、不自动进化规则。
