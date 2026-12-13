# Domain Repair Checks

Read only the section that matches the current deliverable. These are observation
and preservation aids, not alternate workflows.

## Film, Video, and Animation

### Observable checks

- Shot order, duration, framing, camera direction, camera speed, and transitions.
- Action continuity, pose matching, eye line, screen direction, and axis.
- Facial performance, timing of micro-expressions, and emotional continuity.
- Lighting, color, environment, props, wardrobe, and visual effects.
- Dialogue, sound effects, music, and synchronization.
- Required storyboard or rough-cut coverage.

### Smallest complete repair

Prefer one affected shot, one camera layer, one timing segment, or one transition.
If the change alters runtime, check every downstream timing dependency before
declaring the repair complete.

### Protect

Do not regenerate convincing performance, action rhythm, lighting, or sound that
is outside the complaint. When a camera change requires a dependent performance
or timing adjustment, disclose that dependency.

### Capability limit

If the environment cannot render or edit video, deliver the best verifiable
slice available, such as revised shot instructions, camera keyframes, an edit
decision list, or generation-ready prompts. Never imply a rendered video exists.

## Image and Visual Design

### Observable checks

- Required dimensions, crop, safe area, and output format.
- Reading order, hierarchy, alignment, spacing, consistency, and contrast.
- Typography, line length, text fit, and legibility.
- Color roles, asset quality, masking, and responsive behavior.
- Correct source asset, content, and localized copy.

### Smallest complete repair

Prefer one component, one section, one layer, or one responsive breakpoint. Fix
the shared cause when several instances fail for the same reason.

### Protect

Preserve effective composition, hierarchy, imagery, or tone outside the reported
defect. Do not restyle the whole design to repair one local alignment or content
problem.

### Capability limit

If the required asset or rendering tool is unavailable, provide the exact layout,
measurements, copy, and asset requirements or a structural fallback.

## Writing and Documents

### Observable checks

- The requested audience, purpose, format, length, and deadline.
- Factual accuracy, attribution, dates, names, numbers, and quotations.
- Structure, transitions, argument, tone, and consistency.
- Whether all required sections or items are present.

### Smallest complete repair

Prefer one claim, sentence, paragraph, section, or formatting rule. Broaden the
edit only when the same verified error repeats across the document.

### Protect

Keep effective voice, structure, examples, and unaffected claims. Do not describe
unrequested stylistic preferences as objective errors.

### Capability limit

If a claim cannot be verified from available material, label it unresolved rather
than inventing a source, citation, or certainty level.

## Code and Data

### Observable checks

- The reported reproduction steps, failing test, log, traceback, or output.
- Expected versus actual behavior.
- Changed files and dependency boundaries.
- Public interfaces, data shape, persistence, and concurrency assumptions.
- Performance or resource constraints relevant to the complaint.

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
deliver the strongest available diagnostic or bounded patch. Do not claim tests
passed unless they ran.

## Research and Analysis

### Observable checks

- The research question, decision, scope, population, period, and method.
- Source relevance, date, provenance, and whether a claim is measured or inferred.
- Data preparation, calculations, uncertainty, counterexamples, and missing cases.
- Whether conclusions follow from the evidence shown.

### Smallest complete repair

Prefer one unsupported claim, source, calculation, segment, or conclusion. Re-run
the affected analysis when a correction changes the underlying data or method.

### Protect

Keep unaffected findings and verified sources. Do not rewrite the conclusion to
meet a preferred outcome.

### Capability limit

If evidence or access is missing, identify the exact gap and deliver the strongest
qualified result. Do not fabricate a source, dataset, citation, or certainty.
