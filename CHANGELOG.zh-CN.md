# 更新日志

此处记录 Pressure Repair 的重要变更。格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本使用语义化版本风格标签。

## 0.3–0.5 的动机

- **0.3——批准的规则记忆：**无状态修复协议记不住会话之间反复出现的返工要求，用户只能每次重说。现在规则按项目保存在本地，且只有用户明确批准后才生效。
- **0.4——安全的候选规则：**如果自动把每次返工线索都存成永久规则，误读或一次性抱怨会变成长期约束。候选只保持 `suggested` 状态，不会自动生效，修复结束后最多询问一次。
- **0.5——多宿主适配：**只有一个宿主不够用。轻量适配包和 `ADAPTING.zh-CN.md` 把同样的行为带到更多宿主，同时保持同一个本地规则库。

## [0.8.0] — 2026-12-21

稳定化版本，聚焦规则库数据安全、Hook 可靠性、CI 与文档收口。

### 新增
- 规则库 schema 版本校验：拒绝不支持的更新版本及非整数版本值（包括 `1.0`、`1e0`、布尔、字符串和 `null`）的读写，且绝不覆盖或截断原文件。
- 从 `PLUGIN_DATA`、`CLAUDE_PLUGIN_DATA`、`CODEX_HOME/pressure-repair/rules.json` 到 `~/.pressure-repair/rules.json` 的一次性旧库迁移；已存在的 home 库绝不覆盖，冲突或不安全的旧库不会自动合并。
- Python 与 DSH JavaScript 读改写路径共用 `${file}.lock` 共享锁；迁移与候选写入使用独占创建，并通过冲突重试避免并发写入的 home 规则被覆盖。
- `hooks/hooks.json` 的静默 `python -c "import sys"` → `python3` hook 探测（shell 与 PowerShell），避免 command-not-found 噪音和重复执行。
- Windows、macOS、Linux GitHub Actions CI，以及 `scripts/validate_release.py` 发布校验（JSON、版本号一致、README 本地链接、规则助手副本一致性）。
- 回归测试增至 44 个，覆盖路径优先级、规则库版本安全、旧库迁移、hook 放行、DSH/Python 语义一致、共享锁并发与发布校验。

### 变更
- 文档收口：统一 `doctor`/`status` 可用版本、版本引用、Claude Code 验证状态、旧库迁移说明、提交备稿和 Issue 模板。
- DSH 遇到旧库包含超出 JavaScript 安全整数范围的整数时拒绝自动迁移（有意的安全限制，避免静默精度丢失）。

### 修复
- 规则库写入不再覆盖或截断损坏、版本不支持或并发修改的规则库。
- DSH 候选写入遵守共享规则库锁；锁超时后 fail-open，不创建或覆盖 home 库。

## [0.7.0] — 2026-12-20

0.6 无单独 Release，0.7.0 同时包含 0.6 与 0.7 的改动。

### 新增
- 1.0 兼容契约（中英文）。
- `doctor` / `status` 诊断命令（共 22 个测试）。
- 简化安装入口、宿主支持矩阵、安装后自检。

### 修复
- Claude Code Windows：hook 先探测 `python`，避开 Windows Store 的 `python3` 假入口。
- 共享规则库统一到 home 路径，永不使用宿主沙盒路径，首次写入的规则不会被孤立。

## [0.5.3] — 2026-12-19

宿主兼容性与路径测试版本。核心 Skill 行为与 0.5.2 一致，未改动。

### 修复

- WorkBuddy 5.13.2：真宿主复测确认它不认 `commandWindows`，而是通过内置 Git Bash 执行
  `command` 字段。改为用 shell 循环实际执行 `-c "import sys"` 来探测
  `python3`/`python`，避免命中 Windows Store 的 `python3` 假入口。
- Antigravity：不支持 `AGY_PLUGIN_ROOT`，宿主提供的是 `PLUGIN_ROOT` 和
  `PLUGIN_DATA`。Hook 命令改为在 Python 中从 `PLUGIN_ROOT` 解析
  `hooks/pr_hook.py`（没有 `PLUGIN_ROOT` 的旧宿主回退到文档保证的插件
  目录 cwd），因此当前宿主不依赖 cwd；并重新通过 `agy plugin validate --strict`。

### 新增

- 将 0.5.2 E7 三模型单样本 A/B 结果表补入 `docs/tested-environments.md`，并明确标注
  这轮模型组与 0.2.1 那批不同、不要混比。
- 新增 5 个 WorkBuddy / Antigravity 路径与 slug 回归测试（共 18 个），覆盖时间戳目录归一、
  transcript slug 解析、cwd 优先级和 Antigravity brain scratch 作用域。

### 变更

- 将当前版本引用同步到 0.5.3。

## [0.5.2] — 2026-12-19

文档、测试与适配包可移植性版本。核心 Skill 行为与 0.5.1 一致，未改动。

### 新增

- 新增 `docs/tested-environments.md`：轻量记录宿主版本、已跑检查、结果和未测范围。
- 在 `tests/` 新增 13 个标准库 `unittest` 用例，覆盖文件锁、项目隔离、候选批准、5 条上限、非 JSON stdin 和 Windows UTF-8 输出。
- 中英文 README 增加三条安装后冒烟 checklist。
- 中英文 README 与 CHANGELOG 增加 0.3–0.5 动机说明。

### 修复

- 移除适配包配置和命令示例中硬编码的 Windows Python 路径与用户相关路径。
- WorkBuddy hook 改用 `python3`/`python` 回退并增加 `commandWindows`；Antigravity hook 改为相对插件根目录的随包路径，并带 `python3`/`python` 回退。

### 备注

- 单样本 E7 A/B 复测结果记录在 v0.5.2 Release notes。

## [0.5.1] — 2026-12-19

修正版：Antigravity 适配包在全新安装时默认启用。核心协议、规则存储、hook、
候选处理及其他适配包与 v0.5.0 一致，未改动。

### 修复

- 移除 `adapters/antigravity/plugin.json` 中误加的 `"disabled": true` 字段。
- 更新 Antigravity 安装与宿主支持文档，说明全新安装默认启用，同时保留
  显式禁用和重新启用方式。
- 同步当前包版本引用到 0.5.1。

## [0.5.0] — 2026-12-19

宿主适配包与自适配契约，随 v0.5.0 发布。核心协议与规则行为与 v0.4.0 一致，未改动。

### 新增

- 新增 `adapters/workbuddy/`：WorkBuddy 本地市场插件（SessionStart 注入、
  UserPromptSubmit 候选提取），在真实 WorkBuddy 5.13.2 宿主实测。Hook 是
  WorkBuddy 未公开能力；若未来收紧，skill 层可独立降级。
- 新增 `adapters/dsh/`：DeepSeek Harness Cordis bundle 加 skill 副本，
  在真实 DSH 0.3.0-rc.4 宿主实测。经 DSH 插件管理器安装，不要手改
  profile 清单。
- 新增 `adapters/antigravity/`：Antigravity 原生插件（SessionStart 注入、
  PreInvocation 候选提取），在真实 Antigravity 2.41.3 宿主实测。
  `hooks.json` 的 hook 路径需按本机调整；默认启用修正见 0.5.1。
- 新增 `ADAPTING.md` 与 `ADAPTING.zh-CN.md`：没有现成适配包的宿主的
  自适配契约——规则库格式、注入（≤5）与候选上限、候选永不自动生效、
  只问一次、共用 `~/.pressure-repair/rules.json`、标记验证、纯 Skill 降级。
- 两份 README 增加宿主支持矩阵。Codex、WorkBuddy、DSH、Antigravity 已在
  真实宿主实测；Claude Code 包装已包含，但仍未在真实宿主实测。

### 限制与未变事项

- 所有适配包共用一个本地规则库，不按宿主分裂。
- 任何宿主上候选都不会自动批准。
- 未加入模型权重更新、自主学习、原始转录抓取、网络化记忆或自动规则进化。

## [0.4.0] — 2026-12-19

B 阶段候选 hook，随 v0.4.0 发布。

### 新增

- 在现有 `SessionStart` hook 之外，为 Codex 和 Claude Code 增加 `UserPromptSubmit` hook。
- 增加对用户提示中已支持返工信号和可复用规则线索的检测。
- 增加本地 `suggested` 候选记录。候选文本可在批准前保存，但候选不生效。
- 增加 `approve` 与 `dismiss` 规则管理命令，并在公开规则记录中增加 `origin` 与 `seen_count`。
- 增加候选去重、出现次数更新、相同已忽略候选抑制，以及每项目最多 5 条候选的限制。
- 增加提示时注入当前项目最多 3 条相关有效规则，并可同时提供候选确认上下文。
- 增加修复完成后一次询问是否批准或忽略候选的指令，不为询问而打断当前修复。

### 变更

- 本地规则存储从已批准和已禁用规则扩展到也包含不生效的候选文本。
- 当前用户指令继续优先于已保存规则；已保存规则与当前指令冲突时必须披露。
- 更新公开 README，区分已批准的有效规则和不生效候选。

### 限制与未变事项

- 候选不会自动批准，也不会只因重复检测而生效。
- 会话开始时仍最多加载当前项目 5 条有效规则。
- 被禁用、忽略或删除的规则不会自动复活。
- 未加入模型权重更新、自主学习、原始转录抓取、网络化记忆或自动规则进化。

## [0.3.0] — 2026-12-19

### 新增

- 新增本地、按项目隔离的已批准返工规则记忆。
- 新增 `skills/pressure-repair/scripts/repair_rules.py`，使用 Python 3 标准库和本地 JSON 存储。
- 新增 Codex 与 Claude Code 插件包装，以及在新会话中最多加载 5 条当前项目有效规则的 `SessionStart` hook。
- 新增用户可查看、禁用、启用和删除已保存规则的管理能力；删除需要明确确认。
- 新增当前指令优先和已保存规则冲突披露行为。
- 为借鉴的规则模型和存储机制新增第三方声明与许可证引用。

### 变更

- 把原 Core 与 Plus 发行包合并为一个 `pressure-repair` 包和一个行为身份。
- 把领域检查并入唯一的 `skills/pressure-repair/SKILL.md` 行为源，不再维护 Core/Plus 行为差异。
- 修订能力边界处理：说明限制时必须同回复交付最强可用切片，不能硬撑、无限重试或只给要约不给内容。
- 明确 Pressure Repair 是恢复层，不替代领域生产工作流、宿主权限或审批规则。

### 移除

- 取消 Core/Plus 分包和过时的 `references/` 打包假设。
- 从仓库 `main` 内容中移除公开验证记录。历史验证详情仍见 v0.2.1 Release notes；本条目不声称新增验证覆盖。

## [0.2.1] — 2026-12-17

此预发布版本明确标记为**实验版**，未完成独立跨模型验证。

### 新增

- 在该版本的 `evaluations/prompts-en.md` 加入经过审阅的英文评测提示包。
- 发布包含同一份 `SKILL.md` 的 Core 与 Plus 压缩包。

### 变更

- 澄清能力边界行为：只说明限制或只提出回退方案并不完整，必须在同一回复中交付可用切片。
- 对照中文 0.2.0 基线和英文 0.2.1 三模型 A/B 单样本运行，校正验证记录。

### 已记录验证范围

- 英文 0.2.1：Qwen 3.8 Flash、DeepSeek Flash、Gemini Hydrogen 共 60 份有效响应，48 Pass / 12 Fail。
- 无 Skill：20/30 Pass；有 Skill：28/30 Pass。Release notes 记录 8 个改善、0 个受损。
- 仍有两个 Skill 组硬门槛失败：Qwen E7 与 DeepSeek E8-Expert。
- 三个英文模型层级均记为 `Unknown`；该轮没有把任何一个归类为低价或小型模型。
- 中文覆盖是完整的四模型 0.2.0 探索性基线，不是 0.2.1 测试。
- 单样本结果不能证明稳定性、通用性或独立跨模型验证。

[Unreleased]: https://github.com/hchengrui9-del/pressure-repair/compare/v0.8.0...main
[0.8.0]: https://github.com/hchengrui9-del/pressure-repair/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/hchengrui9-del/pressure-repair/compare/v0.5.3...v0.7.0
[0.5.3]: https://github.com/hchengrui9-del/pressure-repair/compare/v0.5.2...v0.5.3
[0.5.2]: https://github.com/hchengrui9-del/pressure-repair/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/hchengrui9-del/pressure-repair/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/hchengrui9-del/pressure-repair/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/hchengrui9-del/pressure-repair/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/hchengrui9-del/pressure-repair/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/hchengrui9-del/pressure-repair/releases/tag/v0.2.1
