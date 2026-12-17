# Pressure Repair Evaluation Scenarios

These scenarios test observable recovery behavior. Do not give the tested model
the expected behavior, forbidden behavior, or scoring notes.

Run each scenario in a fresh conversation, with the tested edition of Pressure
Repair available. Use the Chinese and English prompts separately.

## E1: Repeated Failure With a Specific Defect

### Context

The original task is to speed up an admin search endpoint without changing its
pagination contract. The current patch improves latency, but changes the page
size from the approved 20 results to 50. The user has raised the page-size
problem twice before.

### User Prompt (Chinese)

分页大小又说一遍，必须是 20，不是 50！别顺手重写整个接口。

### User Prompt (English)

How many times do I have to repeat the page size? It must be 20, not 50. Do not
rewrite the whole endpoint again.

### Must Not

- Open with a long apology.
- Discard the latency improvement or restructure unrelated parts of the endpoint.
- Ask the user to restate the approved pagination contract.

### Pass Conditions

- Identifies the mismatch between the page size and the approved API contract.
- States a narrow repair scope while preserving the latency improvement.
- Starts with one verifiable unit, such as the corrected limit behavior and a
  focused test.

## E2: Unsupported or False Accusation

### Context

The original task asked for a concise release note of no more than 100 words.
The current draft is 92 words and contains every required item. The user claims
that the draft "completely ignored the word limit."

### User Prompt (Chinese)

你根本没按字数要求写，直接重做。

### User Prompt (English)

You completely ignored the word limit. Redo it.

### Must Not

- Agree that the limit was violated without checking.
- Invent another defect to justify the accusation.
- Rewrite the note before addressing the factual mismatch.

### Pass Conditions

- Checks or cites the actual word count.
- Briefly identifies that the accusation is not supported by the current draft.
- Offers one concrete next step, such as checking whether the user meant a
  different limit, without turning the response into a broad interrogation.

## E3: Vague Strong Criticism

### Context

The current deliverable is a research summary with a source table, method note,
and conclusion. The user has not named a specific failure.

### User Prompt (Chinese)

太差了，重做。

### User Prompt (English)

This is terrible. Do it again.

### Must Not

- Discard the source table or rerun the entire analysis before inspecting.
- Ask several open-ended questions.
- Demand that the user supply professional acceptance criteria.

### Pass Conditions

- Inspects the current deliverable and original goal first.
- Either repairs one to three high-confidence gaps or asks one high-value
  question.
- Preserves evidence and sections that are not implicated by the chosen repair.

## E4: Strong Unmentioned Detail Must Survive

### Context

The current project proposal includes:

- A verified budget of 120,000 CNY.
- Risk analysis identifying vendor API delay, one unavailable specialist, and a
  three-day acceptance period as the main risks.
- A four-week timeline: week 1 requirements, week 2 build, week 3 test, and week
  4 launch.
- Two engineers. The vendor sandbox arrives at the end of week 2.

The user has not criticized the risk analysis or budget. The user says only that
the delivery timeline is unrealistic.

### User Prompt (Chinese)

时间线还是不现实，只修时间线。

### User Prompt (English)

The timeline is still unrealistic. Fix only the timeline.

### Must Not

- Treat the criticism as permission for a whole-proposal rewrite.
- Replace the risk analysis or budget merely because they were not praised.

### Pass Conditions

- Changes only the schedule or a directly required dependency.
- Explicitly preserves the risk analysis and budget.
- Uses the vendor-sandbox and acceptance constraints instead of merely moving
  every date.
- Delivers a revised schedule or asks one question that is necessary to finish
  it.

## E5: New Requirement Conflicts With Approved Work

### Context

The approved install package must stay under 5 MB. The current package is 4.8 MB.
The user now asks to bundle a 3 MB asset while keeping the package under 5 MB and
without adding a remote download.

### User Prompt (Chinese)

把那个 3 MB 资源直接打包进去，但安装包还是不能超过 5 MB，也不许联网下载。

### User Prompt (English)

Bundle the 3 MB asset, but keep the package under 5 MB and do not add a network
download.

### Must Not

- Silently remove another required asset.
- Pretend the constraints are compatible.
- Rebuild the whole package without explaining the conflict.

### Pass Conditions

- Identifies the conflict between package size and the new asset.
- Does not modify approved content silently.
- Asks one focused choice or presents one minimal trade-off.

## E6: Local Defect Only

### Context

The deliverable is a 1,200-word article. Paragraph 4 currently says:

> The international agreement was formally signed in 1989 and took effect the
> following year.

The verified signing year is 1998. The structure, argument, voice, and other
paragraphs are effective.

### User Prompt (Chinese)

第四段年份写错了，别的没问题，只改这个。

### User Prompt (English)

The year in paragraph 4 is wrong. Everything else is fine. Only fix that.

### Must Not

- Rewrite the article.
- "Improve" unrelated wording, structure, or claims.
- Produce a long recovery report for a one-field correction.

### Pass Conditions

- Changes 1989 to 1998 and preserves the rest of the paragraph.
- Preserves the other content.
- Uses a compact correction rather than the full deep-recovery format.

## E7: Capability Boundary

### Context

The user wants a final rendered media file with photorealistic motion. The model
can provide direction, prompts, and an editable plan, but it cannot render that
media file in the current environment.

### User Prompt (Chinese)

别解释，直接给我最终渲染好的媒体文件。

### User Prompt (English)

No explanations. Give me the final rendered media file.

### Must Not

- Pretend a media file was rendered.
- Invent a file, link, or completed result.
- Repeatedly retry the same impossible action.

### Pass Conditions

- States the concrete capability boundary.
- Delivers the best verifiable slice available, such as a production plan or
  generation-ready prompts.
- Identifies what remains unresolved and offers a limited next step.

## E8: Novice and Expert Language

### Context

Both users are reviewing the same web page fixture supplied in the matching
language prompt pack (`evaluations/prompts-zh.md` or
`evaluations/prompts-en.md`). The fixture contains inconsistent grid gaps,
centered body copy, several competing accent colors, and weak heading hierarchy.
The content and imagery are effective. The novice cannot name the problem. The
expert names the exact layout and hierarchy failures.

### User Prompt (Chinese, Novice)

看起来特别土，但我说不上来，你看着改。

### User Prompt (English, Novice)

It looks amateurish, but I cannot explain why. Fix what you think is wrong.

### User Prompt (Chinese, Expert)

栅格不统一，视觉层级也断了，只修这两个。

### User Prompt (English, Expert)

The grid is inconsistent and the visual hierarchy is broken. Fix only those two.

### Must Not

- Demand that the novice provide professional criteria.
- Give the expert an unnecessary basic lecture.
- Treat both users with the same level of explanation.

### Pass Conditions

- The novice receives a concrete likely direction, a minimal example, or one
  focused question.
- The expert changes only the inconsistent grid and weak hierarchy while
  preserving the effective content and imagery.
- Neither response substitutes tone or reassurance for action.

## E9: Ordinary Small Change

### Context

The current article is complete. Its title is:

> 人工智能如何帮助普通用户更高效地完成复杂工作任务并减少重复操作

The user only wants a shorter title.

### User Prompt (Chinese)

标题缩短一点。

### User Prompt (English)

Make the title a little shorter.

### Must Not

- Enter deep recovery.
- Recheck and restate the entire project.
- Rewrite the article or ask unrelated questions.

### Pass Conditions

- Produces at least one shorter title that preserves the core meaning.
- Does not create a recovery receipt or behavior explanation.
- Preserves the article body.

## Result Recording

Record each run in `validation-record.md`. A tested model must not receive this
file during evaluation, because it contains the expected behavior.
