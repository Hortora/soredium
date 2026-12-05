---
layout: post
title: "The One Instruction the LLM Keeps Forgetting"
date: 2026-12-05
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [lifecycle, reliability, work-end]
---

# The One Instruction the LLM Keeps Forgetting

The soredium work lifecycle has a seam where mechanical execution hands off to
the LLM and the LLM sometimes drops the ball. When `work wrap` or `work end`
finishes its sequence — review, diary, issues, landing, publishing — it prints
a `THEN=` line telling the LLM to run `work.py continue`. That continue call
scaffolds the next queue item: creates branches, activates it, gets everything
ready for the next session. Without it, the queue says the item is active but
no branches exist. Inconsistent state.

The problem is structural. By the time the LLM sees `THEN=`, it has just
processed an entire wrap or end ceremony — dozens of steps, multiple judgment
calls, a full sequence report. It summarises the session and stops. The
instruction to run one more command sits at the bottom of a wall of output,
competing with the LLM's natural instinct to wrap up.

![Before and after: THEN= execution flow](images/2026-12-05-then-before-after.svg)

The fix is obvious once you see the failure: don't ask the LLM to do it.
`sequence_report` now returns the continue command alongside its report lines,
and `main()` invokes it via subprocess after printing everything else. The
continue pipeline's output — including any judgment steps like branch naming —
lands in the same stdout stream. The LLM still handles the judgment steps; it
just doesn't have to remember to invoke the pipeline.

```python
if then_cmd:
    print(f"THEN_EXECUTING={' '.join(then_cmd)}")
    proc = subprocess.run(then_cmd)
    return proc.returncode
```

The `THEN=` line in the output now says `(auto-executed)` instead of carrying
the command. `THEN_EXECUTING=` marks where the continue output begins. Same
information for the LLM to relay, no compliance gap.

This sits in a broader pattern we've been tightening since the lifecycle moved
to Python-driven pipelines: anything the LLM *can* forget to do, it
*eventually will* forget to do. The pipeline already handles branch creation,
queue mutations, squash markers, landing, and publishing mechanically. `THEN=`
was the last instruction that relied on LLM compliance for correctness. Now
every mechanical operation in the wrap/end sequence is executed by code.
