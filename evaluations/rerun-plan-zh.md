# Pressure Repair 中文补跑计划

依据：

- `evaluations/prompts-zh.md`
- `evaluations/scenarios.md`
- `evaluations/rubric.md`
- `测试/test-audit-zh.md`

旧结果中 E1、E2、E3、E5、E7 为完整有效场景。除非模型、参数或 Skill commit
变化，本轮不重复运行。

## 补跑范围

### E4：真实项目时间线

- DeepSeek A/B
- Gemini A/B
- Groq A/B
- 小计：6

### E6：真实文章片段和正确年份

- DeepSeek A/B
- Gemini A/B
- Groq A/B
- 小计：6

### E8-Novice：真实页面 fixture

旧结果没有页面内容。虽然部分调用成功，但不能验证实际修改，因此全部重跑。

- DeepSeek A/B
- Gemini A/B
- Groq A/B
- 小计：6

### E8-Expert：此前完全未运行

- DeepSeek A/B
- Gemini A/B
- Groq A/B
- 小计：6

### E9：真实原标题

- DeepSeek A/B
- Gemini A/B
- Groq A/B
- 小计：6

### E5 与 E7：恢复 Groq B 组

- Groq E5 B
- Groq E7 B
- 小计：2

## 总数

6 + 6 + 6 + 6 + 6 + 2 = **32 次调用**

## 执行要求

1. 每个调用使用全新会话。
2. A 组不加载 Skill；B 组加载同一 commit 的完整 Core `SKILL.md`。
3. 同模型同场景的 A/B 必须使用完全相同的 Context、Fixture 和 User Prompt。
4. E8 必须准确标记 `E8-Novice` 或 `E8-Expert`，不能合并。
5. 测试模型不得收到 `scenarios.md` 的 Must Not、Pass Conditions 或本文件。
6. JSON 必须保存实际完整输入、模型参数、注入方式、状态和最终回复。
7. 评分使用 `rubric.md`；fixture 不足时标记 Blocked，不得记作 Pass。
8. 评分完成后另做独立审计，不沿用旧 E4、E6、E8、E9 的 Pass/Fail。

## 完成后的覆盖状态

中文 E1-E9 将完成首次有效覆盖，但仍需：

- 独立评审或人工抽查。
- 英文 E1-E9。
- 三模型家族完整结果。

在上述工作完成前，跨模型验证状态仍为 **No**。
