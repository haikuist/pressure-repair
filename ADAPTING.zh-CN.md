# 把 Pressure Repair 适配到新宿主

[中文](ADAPTING.zh-CN.md) · [English](ADAPTING.md)

Pressure Repair 分两层：

- **Skill 层**——`skills/pressure-repair/`（修复协议 + 规则助手），能加载
  `SKILL.md` 的宿主都能用。
- **Hook 层**——会话开始自动注入已批准规则、监听返工提示提取候选规则。
  这需要宿主事件机制，按宿主逐个适配。已实测的适配包在
  [`adapters/`](adapters/README.md)，Codex 与 Claude Code 的包装在仓库根目录。

宿主不在列表里时，有文件和 shell 权限的 agent 可以照这份契约自己适配。
先读已有适配包，照它们的形状做，不要另造一套。

## 契约

适配包必须提供三件事，且不改变核心行为：

1. **Skill 加载。** 宿主加载 `skills/pressure-repair/SKILL.md`，外加一小段
   宿主附录：插件根目录在哪、本宿主 approve/dismiss/list 的确切命令。
2. **混合注入（2 常驻 + 最多 3 动态）。** 会话开始（或系统提示组装）时，
   最多注入 **2** 条常驻的当前项目级（`scope=project`）生效（`on`）规则，
   优先 `always`，其次 `reinforce_count` 最高；`global` 规则不常驻。每轮
   任务及文件/工具上下文变化时，最多动态检索 **3** 条生效规则（项目级或
   `global`），只用本地确定性信号：文件路径/通配符、提示词/命令关键词、
   显式或推断的任务类型标签。硬过滤只保留已批准、适用、未静音、未被取代、
   未屏蔽、未冷却的规则，且至少命中路径、关键词或标签之一；零命中槽位保持
   为空，绝不凑数。排序为路径/工具精确命中、关键词命中数、历史印证
   （`reinforce_count`、最近触发时间、`hits`）。纯探索/闲聊/只读问答和显式
   一次性覆盖会跳过动态检索。注入头部包含 `build_context` 的优先级措辞
   （已保存规则是用户先前批准的默认，当前用户指令永远优先）及固定句子
   `若与用户当前显式指令冲突，以当前指令为准。`；冲突必须披露并询问是否
   禁用旧规则。每次注入在规则库旁的 `injection.log` 追加一行极简指纹
   `[pr: injected N rules: id1, id2]`。`mute <规则 ID> once` 可在当前会话
   屏蔽规则而不删除。
3. **返工监听。** 每条用户提示检测返工信号和规则线索。明确线索生成状态为
   `suggested` 的候选规则。候选**永不自动生效**。修复完成后 agent 只问
   **一次**是否批准或忽略候选；不得为询问打断修复，后续轮次也不再追问。
   返工提示时最多注入 **3** 条相关生效规则（同一动态预算）。每项目最多
   **5** 条 `suggested` 候选。

**双端一致性：** `adapters/dsh/index.js` 是 `repair_rules.py` 的独立
JavaScript 重写。修改 `repair_rules.py` 中任何正则、路径或规范化逻辑时，
必须在同一提交中同步修改 `index.js`，并补充一条跨语言 parity 测试用例。

不可妥协项：

- **共用规则库。** 所有宿主读写同一个本地文件
  `~/.pressure-repair/rules.json`（覆盖变量：
  `PRESSURE_REPAIR_RULES_FILE`）。若宿主设置了 `repair_rules.py` 会采纳的
  插件数据目录变量（如 `CLAUDE_PLUGIN_DATA`），适配包必须把路径钉回共用
  位置——规则库按宿主悄悄分裂是 bug。
- **复用助手脚本。** 优先调用
  `skills/pressure-repair/scripts/repair_rules.py`（仅 Python 3 标准库），
  不要重写规则逻辑。它的 hook 入口是 `hook-session-start` 和
  `hook-user-prompt`，输出 `hookSpecificOutput.additionalContext` JSON。
  宿主不能 shell out 时，忠实移植存储形状、项目身份、候选提取和上限
  （JavaScript 移植见 DSH 适配包）。
- **项目身份**是会话工作目录的 git 根（或目录本身），哈希方式同
  `project_identity`。宿主若在一次性临时文件夹里跑会话，要归一化到稳定
  项目目录，让已批准规则跨会话存活。
- **失败隔离。** 规则库损坏、Python 缺失、hook 出错，都不能阻断会话或
  用户提示。失败放行，可本地记日志，永不记录提示词原文。
- **仅本地。** 无网络调用、无遥测、不抓原始对话转录。规则文本按批准原样
  保存；不要给用户已批准规则加内容审查。
- **每宿主只装一种形态。** 同一宿主不要同时装适配包和手动 skill 副本。

## 规则库格式

`~/.pressure-repair/rules.json`：

```json
{
  "version": 1,
  "rules": [
    {
      "id": "rule-<12 位十六进制>",
      "project_id": "proj-<12 位十六进制>",
      "project_name": "<文件夹名>",
      "when": "<触发情形，可空，最多 240 字>",
      "then": "<要求动作，最多 500 字>",
      "status": "on | off | suggested | dismissed",
      "scope": "project | global",
      "created_at": "<UTC ISO 时间戳>",
      "updated_at": "<UTC ISO 时间戳>",
      "source": "user | hook-candidate",
      "origin": "user | hook-candidate",
      "seen_count": 1,
      "always": false,
      "reinforce_count": 1,
      "hits": 0,
      "tags": ["可选标签"],
      "file_globs": ["docs/**/*.md"],
      "supersedes": "rule-<12 位十六进制> | null",
      "last_triggered_at": "<UTC ISO 时间戳> | null"
    }
  ]
}
```

`scope` 对旧规则默认 `project`。`source` 是规范的证据来源标记（显式 `add`
为 `user`，hook 候选为 `hook-candidate`），`origin` 与之同步；旧
`origin: "hook"` 读取时映射为 `hook-candidate`。缺少这些字段的旧规则读取为
`seen_count: 1`、`source: "user"`，且不会重写规则库。可选元数据（`tags`、`file_globs`、`supersedes`、`last_triggered_at`）为增量字段；旧规则读取为空列表/null。

状态：`on` = 已批准且生效；`off` = 已批准但禁用；`suggested` = 待审候选，
不生效；`dismissed` = 已拒绝候选，不生效。禁用、忽略、删除的规则永不
自动复活。写入必须原子（临时文件 + 替换）并带锁文件，同 `repair_rules.py`。

规则管理命令（在项目根运行，或传 `--project <路径>`）：

```text
repair_rules.py list [--all]
repair_rules.py add --when "<情形>" --then "<动作>"   # 仅限明确批准
repair_rules.py add ... --scope project|global --tag TAG --file-glob GLOB --supersedes ID --always
repair_rules.py approve <rule-id>
repair_rules.py dismiss <rule-id>
repair_rules.py disable <rule-id> / enable <rule-id>
repair_rules.py delete <rule-id> --yes                # 用户确认后
repair_rules.py context                               # 预览会话开始注入内容
repair_rules.py retrieve --prompt "<任务>" [--file PATH] [--command CMD] [--tag TAG] [--session ID] [--dry-run]
repair_rules.py mute <规则 ID> once --session ID      # 一键会话静音
repair_rules.py mute <规则 ID>                          # 显式全局静音
repair_rules.py unmute <规则 ID> [--session ID]
```

## 适配步骤

1. **先只读探查宿主。** 找到它的 skill 机制、hook/事件机制（会话开始、
   用户提交或等价物）、插件清单格式、安装/启用/禁用流程。动手前先看安装
   目录、配置目录和自带文档。
2. **判定三项能力。** Skill 加载、注入、返工监听各自落到*原生*、*降级*
   或*受阻*。宿主没有事件机制就停在 skill 层并明说——不要伪造 hook。
3. **改宿主配置前先备份。** JSON 配置以无 BOM 的 UTF-8 写入，重启宿主前
   严格解析回读。（手写 profile 清单带 BOM 曾让宿主启动即崩；优先用宿主
   自己的插件管理器，不要手改清单。）
4. **做最薄的适配包**满足契约：清单、hook 注册、归一化项目目录并钉住
   共用规则库的包装层、skill 加宿主附录。
5. **用标记验证（见下）。** 自报成功不算验证。
6. **清理测试规则**，把适配包留在用户要求的状态（启用或禁用）。

## 标记验证

用一个别处不存在的唯一标记字符串，例如 `PR-<宿主>-VERIFY-<日期>`：

1. **注入：** 批准一条含标记的规则，开新会话，让模型只回复上下文里的
   标记字符串，必须原样复现。
2. **候选 + 只问一次：** 发一条带明确规则线索的返工提示（如「又不对，
   重做。以后写总结必须先给结论再给细节。」）。查规则库：`suggested`
   候选存在且不生效。模型先完成修复，再只问一次是否保存该规则。
3. **批准 → 下会话：** 批准候选，再开新会话，确认两条已批准规则都注入。
   另一条留作 `suggested` 的候选必须保持不生效。
4. **禁用检查：** 禁用适配包，重启，发一条消息——无 hook 输出、无注入、
   模型正常回复。

之后删除标记规则（`delete <rule-id> --yes`），确认规则库条数回到之前的值。

## 降级为纯 Skill

注入或监听在你的宿主上受阻时，只装 skill 层：把完整的
`skills/pressure-repair/` 文件夹复制到宿主的 skill 目录。修复协议和手动
规则管理（`add`/`list`/`approve`/`dismiss`）照常可用；规则改为 agent
通过 `context` 或 `list` 读取时生效，不再自动注入。记录安装方式时把这个
限制写清楚。
