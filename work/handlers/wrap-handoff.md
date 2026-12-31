# Handler: handoff

Update the work notes for the active queue item.

The work notes live at `queue/<branch>/WORK-NOTES.md` in the notes store (`.notes/`)
or the slot root. The folder holds notes only: never put a plan there. This is a persistent logbook, not a one-shot handoff — extend it,
don't replace it.

1. What was finished this session, and what state the active item is in.
2. What is next in the queue.
3. Anything the next session must know that is not in an issue.
4. Commit via the notes store (or at the slot root).
5. Report: `step_done=handoff outcome=completed produced=1`

Do not run any other `work.py` command from inside this step. When the sequence
completes it prints `THEN=`: that is what to run afterwards.
