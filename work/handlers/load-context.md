# Handler: load_context

Used by both `continue` and `resume` pipelines. The branch exists and mechanical setup is done. Orient the session.

1. Read `META_STATE` from the ACTION output
2. Read the queue with `python3 ~/.claude/skills/work-slot/plan_manager.py detect $WORKSPACE`
   for progress and the active issue. Never search the disk for a plan file. Display:
   ```
   ━━━ Queue state ━━━
   Active issue: #N — title
   ━━━━━━━━━━━━━━━━━━━
   ```
3. Read work notes for the active item (`queue/<branch>/WORK-NOTES.md` in the notes
   store or slot root; the folder holds notes only, never a plan). Summarise last session's narrative and current state.
4. Run health check if not already done by the pipeline
5. Summarise what the last session accomplished and continue working

After orienting, call the orchestrator with:
```
step_done=load_context
```

Do NOT invoke work-start — the branch and scaffold already exist.
