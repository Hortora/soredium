---
layout: post
title: "One Step, Three Responsibilities"
date: 2026-12-05
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [work-lifecycle, pipeline, separation-of-concerns]
---

# One Step, Three Responsibilities

The scaffold step in the work-start pipeline had been carrying too much. Duplicate work detection, queue activation, .plan header updates, and worklog recording — all bundled into one script. When any part failed, everything after it was skipped.

The specific failure: `skip-duplicate-check` was meant to override a duplicate conflict, but the override bypassed the entire scaffold step. The queue item was never activated. The .plan header still referenced the old issue. Downstream operations — task injection, work-end landing — operated on the wrong item.

![Pipeline step ordering before and after the split](images/2026-12-05-scaffold-split.svg)

The fix was separation. We extracted the duplicate check into its own pipeline step (`duplicate_check.py`) that runs before scaffold. The pipeline engine already knows how to skip individual steps — that's what `step_done=duplicate_check outcome=skipped` does. Now when the LLM skips the duplicate check, scaffold still runs and correctly activates the queue, updates the header, and records in the worklog.

The investigation for the companion issue (#660) turned up something worth pinning down. Queue activation actually happens in `apply_route()`, before the pipeline even starts. The scaffold step was never responsible for activation — it only updates header fields when the queue already exists. Claude traced the full code path from `_named_start` through `create_branches` through `scaffold` and confirmed the activation persists on disk regardless of scaffold outcome. Four tests now pin that invariant.

The pattern here is familiar: a step that does one thing grows to do three, and the failure modes of the three things become entangled. The duplicate check is a gate — pass or fail. The scaffold is a mutation — write state. These have different error semantics. A gate that fails should not prevent a mutation that would succeed independently. Separating them into distinct pipeline steps made each one's failure mode clean.
