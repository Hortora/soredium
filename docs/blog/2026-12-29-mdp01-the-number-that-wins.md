---
layout: post
title: "The Number That Wins"
date: 2026-12-29
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [write-content, depth-calibration, skill-design]
---

# The Number That Wins

The write-content diary form has said "length fits the content" for weeks. It also says "word counts in style guides are guidance, not caps" and "meatier topics can and should exceed them." This is all true and completely ineffective.

The personal style guide says "400–700 words per entry." That number is concrete. The principle is abstract. When both land in the same context window, the number wins every time. Claude gravitates to the safe middle of the range regardless of what happened in the session.

I confirmed this by checking December's entries. "The Decision That Wasn't" covered four fixes across three modules — alignment detection, routing auto-advance, and a genuine pipeline bug where stale progress markers survived across issue transitions. Four decisions, two pivots (each fix uncovering the next problem), one real surprise. It came out at 502 words with zero diagrams. The `begin_run` bypass bug — where routing exits before clearing progress, causing step markers from #619's start to silently persist into #730's — is a debugging story that got compressed into a single paragraph. The state flow through the pipeline would have been obvious in a diagram. No diagram was drawn.

Compare "The Parts That Don't Work Together" at 1302 words and two diagrams — a session that happened to push past the range because the content was architecturally significant enough that truncating it would have been obviously wrong. The exception that proves the typical failure mode.

The fix is a **depth assessment** — a pre-draft step that counts observable things from the session and maps them to a tier with explicit floors. Decisions made. Pivots taken. Surprises encountered. New concepts introduced. Artifacts created. Domains touched. Each is countable. The total determines whether the entry should be Light (300 words, no diagrams), Standard (500 words, 2 diagrams), Rich (800 words, 3 diagrams), or Substantial (1200+ words, 4 diagrams).

The floor is a minimum, not a target. A draft under the floor is almost certainly truncating. The ceiling remains "end when the point is made." What changes is that Claude now has a concrete number to match against that scales with the session, instead of always falling back to the fixed range.

The personal style guide's post length line now defers to the depth tier instead of stating a fixed range. The 400–700 range is still the Standard tier — it's the right length for a typical 3–4 decision session across 1–2 domains. It just isn't the right length for everything.
