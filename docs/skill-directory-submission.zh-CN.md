# Skill 目录提交备稿 — Pressure Repair

**状态：仅备稿，未提交。字段名请按目标目录的真实表单调整。**

## 身份信息

| 字段 | 备稿内容 |
| --- | --- |
| 显示名 | Pressure Repair |
| Slug / 包名 | `pressure-repair` |
| 一句话标语 | 修复已核实的缺口，而不是重做整个交付物。 |
| 当前 Release | v0.8.1 |
| 开发状态 | 实验版；宿主适配包、B 阶段候选 hook、`doctor`/`status` 诊断、数据安全与跨端一致性修复及 CI 已包含在 v0.8.1 |
| 许可证 | MIT |
| 作者 / 发布者 | `hchengrui9-del` |

## 目录摘要

面向被否定或反复失败工作的 Agent 反馈修复层。Pressure Repair 重新核对目标与交付物，区分已确认缺陷和缺乏依据的指责，保留有效细节，把修复限制在最小可验证范围。

## 完整简介

Pressure Repair 是与领域 Skill 协作的恢复层，不替代领域 Skill。当前交付物被否定、同一缺陷再次出现、上一轮修复失败或用户要求重新检查时可以使用。普通局部修改仍按普通修改处理。

核心行为：

- 深度恢复前重新核对原始目标、当前交付物、最新反馈、已认可内容和未知项。
- 保留未受影响的已认可和工作中的内容。
- 修复一个可验证单元，再把生产与验证交还领域工作流。
- 缺少的信息可能改变修复方向时，最多问一个聚焦问题。
- 到达能力边界时说明限制，交付当前最强可用切片，不冒充完成了不可得结果。

规则层：

- v0.8.1 提供本地、按项目隔离的已批准规则、会话开始加载、候选 hook、`doctor`/`status` 诊断、版本安全的规则库、共享锁旧库迁移、跨端一致性修复、CI 发布校验，以及共用本地规则库的 WorkBuddy、DSH、Antigravity 适配包。
- B 阶段已包含：返工提示检测、不生效的 `suggested` 候选、明确的 `approve` / `dismiss` 管理，以及提示时注入相关已批准规则。
- 只有 `on` 规则生效；当前用户指令始终优先于已保存规则。
- 使用本地 JSON；助手只依赖 Python 3 标准库，不发起网络调用。

## 分类建议

**Developer Tools → Agent Skills / Workflow Reliability（开发者工具 → Agent 技能 / 工作流可靠性）**

如果目标目录只有扁平分类，选择 **Developer Tools** 或 **AI Agents**。不要归类为编程、写作、研究或媒体生产套件；这些仍由领域工作流负责。

## 建议标签

`agent-skills`、`ai-agents`、`feedback`、`rework`、`error-recovery`、`scope-protection`、`claude-code`、`codex`、`hooks`、`local-storage`、`python-3`、`experimental`

## 兼容性与要求

- Codex：插件市场与 CLI 插件浏览器已在真实宿主实测；README 也记录用户级或仓库级手动 Skill 放置方式。
- WorkBuddy 5.13.2、DSH 0.3.0-rc.4、Antigravity 2.41.3：适配包已在真实宿主实测。
- Claude Code：已在 Windows 2.1.353 上对接 DeepSeek 兼容端点实测；其他平台及剩余生命周期的步骤不声称已测试。
- 本地规则助手和 hook 需要 Python 3。
- 不需要运行时服务、数据库、第三方 Python 包、模型训练或网络化记忆。

## 链接

| 字段 | URL |
| --- | --- |
| 主页 / 仓库 | https://github.com/hchengrui9-del/pressure-repair |
| Release | https://github.com/hchengrui9-del/pressure-repair/releases/tag/v0.8.1 |
| Installation (English) | https://github.com/hchengrui9-del/pressure-repair/blob/main/README.md#install |
| 安装说明（中文） | https://github.com/hchengrui9-del/pressure-repair/blob/main/README.zh-CN.md#安装 |
| 规则助手源码 | https://github.com/hchengrui9-del/pressure-repair/blob/main/skills/pressure-repair/scripts/repair_rules.py |
| 许可证 | https://github.com/hchengrui9-del/pressure-repair/blob/main/LICENSE |

## 审核备注

- 不要描述为自我改进、自我训练或自动进化。
- 不要声称候选规则在批准前已经生效。
- B 阶段候选 hook、宿主适配包、`doctor`/`status` 诊断、数据安全与跨端一致性修复及 CI 发布校验是 v0.8.1 Release 的一部分。
- Claude Code 已在 Windows 上对接 DeepSeek 兼容端点实测；其他平台及剩余生命周期的步骤不声称已测试。
- 本备稿不声称已完成独立跨模型验证。
