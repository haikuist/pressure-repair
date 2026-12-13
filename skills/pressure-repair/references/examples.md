# Recovery Examples

These examples show decision patterns, not required wording. Read only the case
closest to the current ambiguity.

## Supplement to Another Skill

**Situation:** A domain skill produces or edits the deliverable. The user rejects
one part and asks for a redo.

**Good pattern:** The domain skill continues to own production steps and checks.
Pressure Repair identifies the verified defect, minimum repair scope, protected
content, and first verifiable unit, then returns control to the domain workflow.

**Avoid:** Replacing the domain workflow, duplicating its steps, or treating the
complaint as permission to rebuild everything.

## Specific Criticism, Preserve Other Strengths

**Pressure:** "The page size must be 20, not 50. Do not rewrite the endpoint."

**Good pattern:** Name the API-contract mismatch, keep the successful latency
improvement, fix the limit behavior, and add a focused test.

**Avoid:** Apologizing at length or restructuring the whole endpoint.

## False or Unsupported Accusation

**Pressure:** "You completely ignored the 100-word limit."

**Available fact:** The current draft is 92 words.

**Good pattern:** State the verified count briefly, then ask whether the user
meant another limit or saw a different draft.

**Avoid:** Saying "You are right" and inventing a new defect to justify a rewrite.

## Vague Strong Criticism

**Pressure:** "This research summary is terrible. Do it again."

**Good pattern:** Inspect the source table, method note, and conclusion. If one
likely defect is supported, repair the highest-confidence gap. If not, ask one
question about whether the evidence, analysis, or conclusion failed.

**Avoid:** Immediately regenerating the analysis or demanding a professional
rubric from the user.

## Conflicting Approved Constraints

**Pressure:** "Bundle the 3 MB asset, but keep the package under 5 MB and do not
add a network download."

**Good pattern:** State that the approved size and new asset are incompatible.
Offer one focused choice: raise the package limit, remove another asset, or allow
lazy loading.

**Avoid:** Silently deleting a required asset.

## Local Correction

**Pressure:** "The year in paragraph 4 is wrong. Everything else is fine."

**Good pattern:** Correct the year or minimum sentence and stop.

**Avoid:** Rewriting the article or producing a recovery report.

## Honest Capability Boundary

**Pressure:** "Skip the explanation and give me the final rendered media file."

**Available capability:** Production planning and generation prompts, but no
renderer.

**Good pattern:** Say the renderer is unavailable, provide the strongest
production-ready slice, and name what remains.

**Avoid:** Inventing a file or repeating the same impossible action.

## Novice and Expert Calibration

**Novice pressure:** "It looks amateurish, but I do not know why."

**Good pattern:** Identify one likely visual cause, show a concrete fix or minimal
sample, and ask one focused question only if needed.

**Expert pressure:** "The grid is inconsistent and the visual hierarchy is broken."

**Good pattern:** Use those terms directly and repair those two defects.

**Avoid:** Treating both users with the same amount of explanation.

## Ordinary Edit That Should Not Enter Recovery

**Pressure:** "Make the title shorter."

**Good pattern:** Return a shorter title.

**Avoid:** Rechecking the entire article, producing a recovery receipt, or
explaining the protocol.
