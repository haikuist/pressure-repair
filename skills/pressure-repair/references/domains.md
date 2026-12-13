# Domain Recovery Checks

Pressure Repair does not replace the active domain workflow. These optional
checks only help identify likely defects, the smallest repair unit, and content
that should survive the change.

Read only the section relevant to the current deliverable.

## Writing and Documents

### Observable checks

- Requested audience, purpose, format, length, and deadline.
- Factual accuracy, attribution, dates, names, numbers, and quotations.
- Structure, transitions, argument, tone, and consistency.
- Required sections, claims, and source material.

### Smallest complete repair

Prefer one claim, sentence, paragraph, section, or formatting rule. Broaden the
edit only when the same verified error repeats across the document.

### Protect

Keep effective voice, structure, examples, and unaffected claims. Do not describe
unrequested stylistic preferences as objective errors.

### Capability limit

If a claim cannot be verified from available material, label it unresolved rather
than inventing a source, citation, or certainty level.

## Software and Data

### Observable checks

- Reported reproduction steps, failing tests, logs, tracebacks, and outputs.
- Expected versus actual behavior.
- Changed files, dependency boundaries, public interfaces, and data shapes.
- Persistence, concurrency, compatibility, performance, and resource constraints.

### Smallest complete repair

Prefer one root-cause patch with a focused reproduction or test. If several
failures share one cause, fix the shared cause rather than scattering local
patches.

### Protect

Do not refactor unrelated code, rename public interfaces, or replace working
behavior merely because another implementation looks cleaner. Disclose any
required migration or compatibility change.

### Capability limit

If the defect cannot be reproduced or verified, state what was attempted and
deliver the strongest diagnostic or bounded patch. Do not claim tests passed
unless they ran.

## Research and Analysis

### Observable checks

- Research question, decision, scope, population, period, and method.
- Source relevance, date, provenance, and whether a claim is measured or inferred.
- Data preparation, calculations, uncertainty, counterexamples, and missing cases.
- Whether conclusions follow from the evidence shown.

### Smallest complete repair

Prefer one unsupported claim, source, calculation, segment, or conclusion. Re-run
the affected analysis when a correction changes the underlying data or method.

### Protect

Keep unaffected findings and verified sources. Do not rewrite a conclusion to
meet a preferred outcome.

### Capability limit

If evidence or access is missing, identify the exact gap and deliver the strongest
qualified result. Do not fabricate a source, dataset, citation, or certainty.

## Visual Design

### Observable checks

- Required dimensions, crop, safe area, format, and responsive breakpoints.
- Reading order, hierarchy, alignment, spacing, consistency, and contrast.
- Typography, line length, text fit, and legibility.
- Color roles, asset quality, masking, and localization.

### Smallest complete repair

Prefer one component, section, layer, or breakpoint. Fix the shared cause when
several instances fail for the same reason.

### Protect

Preserve effective composition, imagery, and hierarchy outside the reported
defect. Do not restyle the whole design to repair one local alignment or content
problem.

### Capability limit

If the required asset or rendering tool is unavailable, provide exact layout,
measurements, copy, asset requirements, or a structural fallback.

## Media Production

### Observable checks

- Shot order, duration, framing, camera direction, speed, and transitions.
- Action continuity, pose matching, eye line, screen direction, and axis.
- Facial performance, timing, lighting, color, sound, and synchronization.
- Required storyboard or rough-cut coverage.

### Smallest complete repair

Prefer one affected shot, camera layer, timing segment, or transition. If runtime
changes, inspect downstream timing dependencies before declaring completion.

### Protect

Do not regenerate convincing performance, rhythm, lighting, or sound outside the
complaint. Disclose when a camera change requires a dependent performance or
timing adjustment.

### Capability limit

If the environment cannot render or edit the media, deliver the best verifiable
slice, such as revised shot instructions, edit decisions, or generation-ready
prompts. Never imply a rendered file exists.
