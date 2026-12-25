# 更新日志

此处记录 Pressure Repair 的重要变更。格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本使用语义化版本风格标签。

## 0.3–0.5 的动机

- **0.3——批准的规则记忆：**无状态修复协议记不住会话之间反复出现的返工要求，用户只能每次重说。现在规则按项目保存在本地，且只有用户明确批准后才生效。
- **0.4——安全的候选规则：**如果自动把每次返工线索都存成永久规则，误读或一次性抱怨会变成长期约束。候选只保持 `suggested` 状态，不会自动生效，修复结束后最多询问一次。
- **0.5——多宿主适配：**只有一个宿主不够用。轻量适配包和 `ADAPTING.zh-CN.md` 把同样的行为带到更多宿主，同时保持同一个本地规则库。

## [0.8.5] — 2026-12-26

### 修复
- 根目录 DSH 组合包声明：新增仓库根目录 `package.json`，声明 `"dsh": { "bundle": { "patch": "./adapters/dsh/cordis.patch.yml" } }`（包名 `dsh-pressure-repair`，`"type": "module"`，入口与语言文件 `exports` 映射到 `adapters/dsh/` 下，`"files": ["adapters/dsh"]`，无任何生命周期构建脚本），使在 DSH 插件管理器中直接填入 GitHub 仓库地址安装为有效组合包，不再报 `not-bundle`（“这个包没有声明组合包，不能作为插件管理”）。补充清单回归测试（`168 个测试`）。
- 在 v0.8.4 之上的复审修复版本（包含发布后的复审修复提交 `63b7fbd` 与 `cde54f2`）：回归测试套件更新为 **168 个测试**（v0.8.4 为 159 个；`cde54f2` 时为 167 个，另加根目录组合包清单测试 1 个）。规则库 schema `version: 1` 与适配器包版本号（`1.0.0`）保持不变；核心插件清单版本号升级为 `0.8.5`。
- 将提示词与 DSH `agent/pre-step` 钩子统一收口到 `retrieve_injection` / `retrieveInjection`：动态槽位自动排除常驻规则，非返工提示仅递增 `hits`，返工提示才递增 `seen_count`/`reinforce_count`，复用 `dynamic_fingerprint` 避免重复写日志，动态标题统一为 `Relevant approved rules:`。
- 对齐 CLI 与提示词两端的 `mute`/`unmute` 契约：`once=True` 在缺失或空会话 ID 时直接拒绝（绝不回退到 `*`）；CLI 禁止不带 `once` 传 `--session`；`unmute` 不传 `--session` 时清除所有会话与全局静音；`unmute --session` 在仍受全局静音约束时返回 `still_muted_globally` 与提示；提示词支持 `mute` / `unmute` 并返回一行确认或错误反馈；`session-mutes.json` 保留 `*` 并限制非通配会话键最多 200 个。
- 统一 `_normalize_text` / `normalizeText` 的内部空白折叠，改用共享显式 Unicode 空白集合（`_SOURCE_TRIM_CHARS` / `SOURCE_TRIM_RE`，明确不含 `U+FEFF`）。
- 将 Python >= 3.12 版本守卫下沉到核心读写/钩子函数（`_require_supported_python`）与 Antigravity `pr_hook.py`，阻止 Python 3.10 通过模块导入绕过检查；修正 CLI 报错文案为 `Python 3.12+ is required (minimum 3.12; 3.12-3.13 tested).`。
- `select_sync_rules` / `selectSyncRules` 复用检索的 `_canonical_tags`、`_normalize_context_path`、basename 兜底及共享文件/标签命中辅助函数。
- 零规则注入决策现在也在 `injection.log` 写入 `[pr: injected 0 rules]`；`hooks/codex-hooks.json` 恢复标准 2 空格 JSON 缩进并使用非嵌套 PowerShell 的 `python` → `python3` 探测；`add` 命中 `off`/`dismissed` 规则时校验跨项目作用域收窄并在 `hint` 中明确说明作用域未变更。
- 修复 `63b7fbd` 复审剩余项：提示词 `unmute <id> once` 先检查 `still_muted_globally` 再判断 `unchanged`（彻底未静音改用 `is not currently muted`）；`_MUTE_COMMAND_RE` / `MUTE_COMMAND_RE` 改用共享显式 Unicode 空白类（不含 `U+FEFF`）；明确 `off`/`dismissed` 作用域未变更的 `hint` 措辞；同步 `docs/1.0-contract*`、`README*` 与 `docs/tested-environments.md`（167 个测试）中的常驻/动态排序键与仅返工提示递增 `seen_count` 说明。

## [0.8.4] — 2026-12-25

### 新增
- 规则证据标记（0.8.4）：规则公开 `seen_count`（重复触发证据计数）与 `source`（显式 `add` 为 `user`，hook 候选为 `hook-candidate`），并保留同步的旧 `origin` 别名。缺少字段的旧规则读取时按 `seen_count: 1`、`source: user`（有 `origin` 时沿用）兼容，不因读取而重写规则库。
- 重复命中同一返工提示时，已生效规则在注入路径上作为相关规则命中即递增 `seen_count`（同步刷新 `updated_at`），`suggested` 候选同样递增；已忽略规则保持抑制且不阻断其他生效规则计数。（最终检索注入层在 2 常驻 + 3 动态预算内按 `路径/工具精确命中 → 关键词命中数 → reinforce_count / last_triggered_at / hits` 排序，Python 与 DSH JS 双端一致。）
- 证据标记加固：DSH pre-step 去重改用最后一条真实用户消息的身份/ID（空字符串 ID 回退消息下标），新消息重复同一提示仍会被处理；`source` 使用共享空白集合与完整 Unicode casefold 归一化为 `user | hook-candidate`（旧 `origin: hook` 映射为 `hook-candidate`，非法值回退合法 `origin` 再回退 `user`）；`seen_count` 强制转换与读取在 Python/JS 完全一致（ASCII 十进制字符串、截断、安全整数上界），单个非规范 `seen_count` 字面量不再让 JS 整库不可读，且每次写库都会把所有规则的 `seen_count` 规范化为安全整数且 >= 1（绝不写出 `Infinity`、`NaN` 或 `null`）；未加载提示改为中性 `active rule(s)`，ADAPTING/FAQ 格式文档与公开字段对齐。
- 可选规则元数据：`tags`、`file_globs`、`supersedes`、`last_triggered_at`；缺少字段的旧规则读取为空列表/null 且不重写规则库，触发时刷新 `last_triggered_at`。
- 受管区块投影（`sync`，Python/DSH JS 双端对等）：把最多 5 条适用于当前项目的已批准规则（项目级加 global，`--project-only` 排除 global）投影到 `CLAUDE.md`、`AGENTS.md`、`.cursorrules` 或 `.pressure-repair/RULES.md`；排序依次为 `--tag`/`--file` 命中、`seen_count`、`last_triggered_at`，被 `supersedes` 指向以及 off/suggested/dismissed 规则不投影。`count`/`sha256` 标记幂等，已有区块原地替换并保留换行风格与 BOM，无区块则追加，缺失目标仅显式指定才创建，损坏标记报行号中止；`--dry-run` 只输出计划 diff 不落盘；凭证与隐私数据脱敏并给出警告，不阻断、不回显原始密钥。
- sync 审查加固（16 项）：脱敏完整私钥区块、Slack `xapp-` token、小写 Windows 与 `/root` 家目录路径；`--dry-run` 的 diff 脱敏旧区块密钥且严格零写入/不迁移旧规则库；标记解析使用 ASCII 有界计数并拒绝内部 `U+FEFF`；渲染字段先折叠换行、替换孤立代理项再算哈希（往返幂等）；`supersedes` 只作用于适用规则；`add` 在所有命中已有规则分支应用显式元数据；JS glob `?` 按 Unicode 码点匹配；按数值 epoch 毫秒排序并回退规则 id；只消费一层开头 BOM 并保留纯 CR 换行风格；多目标先准备/fsync后替换，失败回滚、报失败目标并清理临时文件（含只读临时文件）；`seen_count` 共用 trim 语义；为全部 16 项补 Python/JS 对等回归测试（152 个测试）。
- sync 复审修项：`addRule` 将 `null` extras 字段（`tags`、`fileGlobs`/`file_globs`、`supersedes`）视为未指定并保留已有元数据，与 Python `None` 一致；`home-path` 脱敏在两端使用逐字符相同的显式 ASCII 空白类（`\x1c`/`\uFEFF` 不再因 `\s` 差异分裂）；sync 返回的 `rules` 与 `warnings` 字符串在两端统一将孤立代理项归一为 `U+FFFD`，Python CLI 序列化不再崩溃且双端返回值一致。新增 3 个双端对拍测试（152 个测试）。
- 捕获二次复审修项：确认/征求意见尾巴疑问句（`好吗`/`行不行`/`what do you think`/`does that sound good`/`should we do that` 等）会整块过滤该分句的所有逗号片段（选项标记不再把 `还是不对` 误判为选项），此类疑问句不会生成候选或占满 5 槽队列；一次性/自我纠错背景不再丢弃具体指令子句（`change it to ...`、`改成 ...`、`use ...`、`restore ...`），针对具体对象的 `把...` 编辑仍保持过滤；`下次再`/`下次还是` 不再笼统视为一次性标记，`下次再写 SQL 时不要拼接字符串` 等未来规则可正常捕获，而成对出现的 `这次...下次再...` 临时编辑仍按一次性处理；`I’d like`/`I'd like` 前缀剥离恢复可达；多子句候选用规范化 `; ` / `, ` 拼接，提取值与 NFKC 落库 `then` 完全一致。新增 5 个双端回归测试（152 个测试）。
- 确认尾巴白名单扩展：中不中/妥不妥/中吗/eh/yeah/huh/yep/innit/isn't it/don't you think/does that work 等方言与英文短确认尾巴在双端都会整块过滤该疑问句的所有逗号片段，此类疑问句不会误写 suggested 或占用 5 槽候选队列。新增 1 个双端回归测试与 5 条日常反例 fixture（152 个测试）。
- 补充 Python/JS 对等回归测试，覆盖证据字段默认值、来源写入、生效规则注入计数、DSH 消息身份去重、已忽略规则不阻断、store 数值格式与写回往返、原型污染安全、Unicode 来源归一化、注入排序与 `sync` 受管区块投影（152 个测试）。
- 检索注入层（Python/DSH JS 对等）：混合硬预算为 2 常驻 + 最多 3 动态。常驻槽位在会话开始仅加载生效的项目级规则（优先 `always`，其次 `reinforce_count` 最高；`global` 只参与动态检索）。动态检索在每轮任务及文件/工具上下文变化时运行，只用本地确定性信号（文件路径/通配符、提示词/命令关键词、显式或推断的任务类型标签），并做硬过滤（已批准 `on`、作用域适用、未静音/被取代/屏蔽/冷却、至少一项命中）与分层桶排序（路径/工具精确命中、关键词命中数、历史 `reinforce_count`/最近触发/`hits`）。零命中的动态槽位保持为空绝不凑数；纯探索/闲聊/只读问答与显式当前指令覆盖跳过动态注入；每次注入头部固定包含当前指令优先的中文声明。新增 `--always`、规则元数据 `always`/`reinforce_count`/`hits`、`retrieve`/`inject`、一键 `mute <规则 ID> once`（写入 `session-mutes.json`，不删除规则，支持提示词命令）、`unmute`，以及 `injection.log` 中的极简指纹 `[pr: injected N rules: ...]`。DSH pre-step 现在在普通任务轮次与工具上下文变化时也会检索，并按上下文去重；补充 Python/JS 对等测试（159 个测试）。

### 改动
- **捕获可靠性**：`_REWORK_SIGNAL_RE` 扩展有边界的纠正信号（如 `incorrect`、`fix (?:it )?this`、`wrong approach`、`you're wrong`、`that is wrong`、`I wanted`、`change it to`、`不对(?=[，,])`、`你理解错了`、`搞反了`），弱偏好表达只保留在线索侧；直引号与弯引号 `['’]` 在信号/线索/前缀正则中统一匹配。`_RULE_CUE_RE`、前缀剥离与子句级疑问句/一次性/自我纠错过滤解耦并与 DSH 同步：选项疑问句整块过滤所有逗号子句，背景一次性/自我纠错短语不再丢弃独立的长期规则子句，具体的「这个 <名词>」指令仍可提取。疑问句、一次性编辑、自我纠错与日常闲聊 0 条误写 `suggested`（65 条日常反例，含 5 条选项疑问句与 10 条确认尾巴疑问句，Python 与 DSH 均如此）。仓库内 28 条固定语料上信号层召回 16/17（94.1%，HEAD 基线 7/17 = 41.2%），误报 0/11；候选提取 11/17，误报 0/11；DSH 同步相同正则、零规则 `CAPTURE_GUIDANCE` 注入与有信号无候选时的兜底引导（纯疑问或纯一次性提示除外）。候选 `then` 会剥离投诉前缀并归一第一人称表达；`approve <id> --when ... --then ...`（Python 与 DSH `approveRule`）可补全或修正候选的 `when`/`then`；`add` 会把显式 `when`/`then` 应用到匹配的 `suggested` 候选，且不会删除或忽略其它 suggested 候选。新增 13 个双端回归测试（152 个测试）。

- 确认尾巴误吞修复：选项疑问句过滤不再丢弃含可复用规则线索的子句，`以后...，懂吗？`、`keep..., correct?` 等明确纠正可正常提取；普通提议/确认问句仍保持静默，不会挤满 5 槽候选队列。新增 1 个双端回归测试（159 个测试）。

- Windows Codex P0 修复：hook 改为直接执行 `python -X utf8 "$env:PLUGIN_ROOT/..."`，移除被外层展开的嵌套 PowerShell，SessionStart 与 UserPromptSubmit 可实际注入 2 常驻 + 最多 3 动态。`mute <规则 ID> once` 现在必须提供 `--session`；不带 `once` 才是显式全局静音，避免模型重复调用 CLI 把单会话静音写成通配全局静音（159 个测试）。
- 跨平台检索路径修复：绝对路径的 root 与文件在 `file_globs` 匹配前统一 realpath，避免 Windows/macOS 的软链接、短路径等 realpath 别名使项目内 `tests/**` 规则漏配并被纯关键词规则抢占首位。补充 Python/DSH 别名回归，测试总数保持 159 项。
- Python 最低版本改为 3.12，当前支持并测试的区间为 Python 3.12-3.13；CI 仅覆盖 3.12 与 3.13（移除 3.10；注：`v0.8.3` tag 的 CI 仍包含 3.10）；Python 3.14 提前标注为尚未支持或验证。
## [0.8.3] — 2026-12-23

规则作用域分层：已批准规则现在可分项目级（默认）与全局级。

### 新增
- 规则新增 `scope: project | global` 字段。无此字段的老规则按项目级兼容；非法 scope 读取时拒绝且不改写规则库。
- `add`/`approve` 支持 `--scope` 与 `--global`；批准时可提升为全局规则，全局规则在现有加载/相关上限内跨项目注入。
- 跨项目安全：在当前项目批准其他项目的全局规则会被拒绝，不再静默缩窄；`add --global` 命中已有规则会应用作用域变更并返回 `updated`。
- Python/JS 作用域行为完全对齐，差分测试验证（88 个测试）。

## [0.8.2] — 2026-12-23

深度审查修补版本：独立全代码审计的全部发现已修复并复验通过（75 个测试）。

### 修复
- Hook stdin 编码：hook 以 `-X utf8` 运行、助手将 stdin 重配为 UTF-8，中文 Windows 的 GBK 环境下 UTF-8 载荷不再被误解码（此前返工信号检测与非 ASCII 项目路径静默失效）。
- 并发写：Windows 上原子替换对 `PermissionError` 重试；锁等待在持续读错误时遵守截止时间、不再无限忙等；规则库读取接受 UTF-8 BOM；POSIX 上替换后 fsync 父目录。
- 跨端一致性：DSH 候选长度/截断按 Unicode 码点计数与 Python 一致，候选校验拒绝控制字符，`seen_count` 强制转换与迁移摘要与 Python 完全对齐。
- 项目标识：Windows 与 macOS 对 project_id 做大小写折叠，并以双 id 兼容读保证 macOS 旧 id 下的历史规则继续加载（不重写、不孤立）。
- WorkBuddy/Antigravity transcript 回退不再臆造不存在的项目；`doctor` 真实探测目录可写性，不再在 Windows 上轻信 `os.access`；DSH 对同一会话内重复的 pre-step 提示去重。

## [0.8.1] — 2026-12-22

审查驱动的修补版本，聚焦跨端一致性、规则库安全与 hook 日志隐私。

### 新增
- 跨语言 JSON 契约测试，覆盖 `~` 展开、软链接/realpath 身份、数值字面量安全、Unicode NFKC/大小写折叠边界夹具、中英混排返工信号、陈旧锁回收、异步锁等待、调试日志轮转与 `seen_count` 兜底（共 55 个测试）。
- `repair_rules.py` 暴露公共 `prompt_hook_context()` 与 `file_lock()`，供 CLI、WorkBuddy、Antigravity 共用。
- Python 与 DSH 的锁清理新增 `.reclaim` 互斥保护，避免延迟删除误删新锁。
- 通过 `PRESSURE_REPAIR_DEBUG=1` 启用 0o600 轮转调试日志（DSH、WorkBuddy、Antigravity）；默认关闭，且不再写入环境变量字典。

### 变更
- DSH 支持 `~` 展开、与 Python 对齐的 realpath/软链接解析、`PRESSURE_REPAIR_RULES_FILE` 空白裁剪，并将数值字面量安全检查接入主读取路径（不安全大整数、任意指数/科学计数法字面量、高精度小数、`-0` 与非整数写法会被拒绝，而不是被静默舍入）。
- Python 旧库迁移在共享文件锁内重新扫描并校验旧库。
- DSH 锁等待改用异步退避，不再用 `Atomics.wait` 阻塞事件循环；候选提取只读取最后一条有效用户消息并兼容纯字符串 content。
- 独立单词 `again` 不再触发返工检测；候选队列满（5/5）时注入明确的 approve/dismiss 提醒；英文关键词边界在 Python 与 JavaScript 中统一为 ASCII 边界，中英混排文本行为一致。
- Codex 与 WorkBuddy hook 对齐静默 `python` → `python3` 探测；WorkBuddy/Antigravity 保留显式 `PRESSURE_REPAIR_RULES_FILE` 覆盖，不人为注入 home 覆盖，并保留旧宿主环境变量以继续执行一次性旧库迁移。
- Python/DSH 校验拒绝非字符串必填字段与非有限 JSON 常量；DSH 更新写入使用 0o600 文件、fsync 与私有目录，并统一 `seen_count` 与排序语义。
- WorkBuddy 路径解码支持非 Windows 路径（含带时间戳的 transcript slug）并限制候选数量，移除硬编码 `D:\workbuddy` 兜底；Antigravity 去重状态使用共享锁与随机临时文件。
- 规则 ID 与相似度将 NFKC 固定为 Python 3.12 / Unicode 15 语义（含 37 个在新版 Unicode 中 NFKC 映射不同的码点例外表），并采用由 Python `str.casefold()` 生成的完整 Unicode 大小写折叠表（含 U+0131、Cherokee、U+A7F1 与 U+1CCD6 边界夹具），在 Python 与 JavaScript 间对齐；`SKILL.md` 补充 `status`/`doctor` 与候选满提示。
- CI 覆盖 Python 3.10 与 3.12、检查 DSH 语法并禁止测试 skip；`validate_release.py` 增加 SKILL.md 核心漂移、过期版本引用及 hook/插件相对路径检查。

### 修复
- `doctor` 将合法 schema 版本与结构错误分开报告，拒绝显式 `version: null` 以及非法 `NaN`/UTF-8/超大整数 JSON 时不崩溃也不误报版本；`add` 对匹配的 `off`/`dismissed` 规则返回重新激活提示。
- Hook 调试日志通过 `os.open(..., 0o600)` 以私有权限创建并在 1 MiB 时原子替换轮转；WorkBuddy/Antigravity 日志不再写入环境变量。
- `.reclaim` 清理只在写入的 token 匹配时删除；过期 reclaim 清理在删除前重新核对 age 与 owner。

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
- 文档收口：明确 `doctor`/`status` 可用版本（0.6 开发阶段引入，v0.7.0 Release 首次发布），并统一版本引用、Claude Code 验证状态、旧库迁移说明、提交备稿和 Issue 模板。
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

[Unreleased]: https://github.com/haikuist/pressure-repair/compare/v0.8.5...main
[0.8.5]: https://github.com/haikuist/pressure-repair/compare/v0.8.4...v0.8.5
[0.8.4]: https://github.com/haikuist/pressure-repair/compare/v0.8.3...v0.8.4
[0.8.3]: https://github.com/haikuist/pressure-repair/compare/v0.8.2...v0.8.3
[0.8.2]: https://github.com/haikuist/pressure-repair/compare/v0.8.1...v0.8.2
[0.8.1]: https://github.com/haikuist/pressure-repair/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/haikuist/pressure-repair/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/haikuist/pressure-repair/compare/v0.5.3...v0.7.0
[0.5.3]: https://github.com/haikuist/pressure-repair/compare/v0.5.2...v0.5.3
[0.5.2]: https://github.com/haikuist/pressure-repair/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/haikuist/pressure-repair/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/haikuist/pressure-repair/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/haikuist/pressure-repair/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/haikuist/pressure-repair/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/haikuist/pressure-repair/releases/tag/v0.2.1
