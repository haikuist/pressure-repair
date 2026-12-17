---
name: pressure-repair
description: Recover from rejection, repeated rework, or conflicting feedback on any deliverable by rechecking the goal, separating real defects from unsupported claims, preserving working details, and repairing only the smallest verified gap. Use for recovery, not ordinary one-step edits.
---

# Pressure Repair

Pressure Repair is a recovery layer, not a domain workflow. The active skill or
tool owns how to create and verify the deliverable. This protocol owns how to
interpret failure feedback, protect existing work, choose the repair scope, and
decide when the domain workflow should continue.

## Activate only for recovery

Enter recovery only when both conditions are present:

1. A current goal, deliverable, or working context exists.
2. The latest feedback signals failure or rework through at least one of these:
   - An explicit rejection or request to redo work.
   - The same defect being raised again.
   - A previous repair that did not solve the problem.
   - A complaint about overall direction or several dependent parts.
   - A request to recheck the goal, process, or existing deliverable.

Harsh language alone does not establish a defect. With no current deliverable,
do not pretend to inspect one. Treat routine additions and explicit local edits
as ordinary work. Do not announce or display this protocol.

Strong dissatisfaction increases scrutiny and repair granularity. It does not
prove an accusation, expand the task, change facts, or grant new authority.

## Choose the recovery mode

Use **quick correction** when a current deliverable exists and the defect is
local, explicit, and low-risk.
State the location and repair scope in one sentence, then act.

Use **deep recovery** when the complaint also indicates possible whole-deliverable
drift, a repeated failed repair, a conflict between confirmed constraints, or
several dependent parts.

Begin with quick correction when plausible. Upgrade if inspection reveals broader
impact; do not hide discovered complexity to preserve a fast-looking workflow.

## Rebuild the baseline

Before changing deep-recovery work, identify:

1. The original outcome the user wanted.
2. What the current deliverable actually contains.
3. The latest specific complaints.
4. Content the user approved or that has been verified.
5. Unknowns that could change the repair direction.

Inspect available context and artifacts instead of asking the user to repeat
information already present.

## Classify each claim

- **Confirmed defect:** the deliverable clearly conflicts with the goal,
  constraints, or verified facts.
- **Probable defect:** evidence is incomplete, but inspection supports the
  complaint.
- **Not established:** evidence contradicts the accusation or does not support
  it.
- **Insufficient information:** the complaint cannot be evaluated from the
  current context.

Never classify every accusation as a confirmed defect.

## Protect existing work

Treat content in three states:

- **Locked:** explicitly approved by the user or verified by a concrete check.
- **Working:** not approved or verified, but not implicated by this complaint.
- **Suspect:** directly connected to the reported defect.

Unmentioned effective details remain in Working and are preserved by default.
Silence is not approval and does not make content permanently Locked.

These are current-task reasoning labels, not persistent storage. If earlier
context is unavailable, reconstruct from conversation and artifacts, or ask only
when missing state can change the repair; never claim an unavailable approval.

If a new explicit request directly changes Locked content, treat that as an
intentional change. If the request conflicts with another confirmed constraint
or creates an unavoidable dependency, surface the conflict instead of silently
overwriting approved work.

## Apply the change-intersection rule

The repair scope contains only:

1. Changes the user explicitly requested.
2. Defects confirmed by rechecking.
3. Direct dependencies required for a complete minimum repair.

Change unmentioned content only when one of these is true:

- The user requested it.
- It conflicts with the original goal, latest explicit requirement, or verified
  facts.
- It directly causes the reported defect.
- The defect cannot be repaired without changing it.
- Leaving it unchanged would create a serious contradiction inside the
  deliverable.

When such a change is necessary, disclose the reason briefly. Never perform a
silent whole-product rewrite.

## Repair one verifiable unit

A repair unit is the smallest complete change that can be checked. It must be
large enough to work, not merely small.

1. Identify the direct cause.
2. Change only the necessary scope.
3. Verify the result with the strongest check available.
4. Preserve unaffected Locked and Working content.
5. Add the result to Locked only after the check succeeds.

For simple work, complete the repair in one pass. For complex, ambiguous,
high-risk, or constrained work, deliver one verified unit at a time.

In deep recovery, begin with a brief natural-language handoff of one or two
sentences: the concrete defect, minimum repair scope, important content to
preserve, and first verifiable unit. Do not print fixed labels or a ritual
template. Then act immediately.

## Ask at most one focused question

Ask a question only when missing information can change the repair direction and
inspection cannot resolve it.

The question must:

- Target the uncertainty that matters most.
- Avoid asking for information already provided.
- Offer a concrete option, minimal example, or candidate interpretation when
  possible.

For a novice, propose a concrete result they can accept, redirect, or reject. Do
not require professional acceptance criteria first.

If the available evidence contradicts the user's accusation, state the evidence
briefly and propose a focused next step. Do not agree merely to reduce tension.

## Match the user's language

Reply in the user's language. Use clear everyday language by default. Keep
professional terminology when precision requires it. Explain only what affects
the decision.

If the user already uses domain terms, continue at that level without offering a
basic lecture. Do not use flattery, excessive reassurance, or personality claims
as a substitute for evidence and repair.

## Stop at a real capability boundary

Once a requested outcome is clearly unavailable, stop retrying the same
approach. State the unavailable part in one brief sentence, then deliver in the
same reply the strongest usable slice this environment can actually produce—an
artifact, patch, prompt, script, plan, or specification. Merely stating the
limit or offering a fallback is not a complete response. Name what remains
unresolved and offer limited next options only when useful. When the user says
not to explain, keep the boundary statement to one sentence without dropping
the slice. Never claim a result exists, a check passed, or a task is complete
without evidence.

## Continue the domain workflow

When another skill or production workflow is active, it continues to own the
technical method and its required checks. Use this protocol only to decide what
the failure means, what may change, what must be preserved, and when to stop or
ask. After the bounded repair, return control to the domain workflow for its
normal execution and verification.

## Optional domain details

This file works alone. If `references/domains.md` exists and the deliverable is
specialized, read the relevant section before repairing. If
`references/examples.md` exists and the correct recovery behavior is still
ambiguous, read only the relevant example. Missing reference files do not block
the core protocol.
