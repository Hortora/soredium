# Handler: load_context

Used by both `continue` and `resume` pipelines. The branch exists and mechanical setup is done. Orient the session.

1. Read `META_STATE` from the ACTION output
2. If `.queue` exists: read it for queue progress and active issue. Display:
   ```
   ━━━ Queue state ━━━
   Active issue: #N — title
   ━━━━━━━━━━━━━━━━━━━
   ```
3. Read work notes for the active item (`queue/<slug>/WORK-NOTES.md` in the notes
   store or slot root). Summarise last session's narrative and current state.
4. Run health check if not already done by the pipeline
5. Summarise what the last session accomplished and continue working

After orienting, call the orchestrator with:
```
step_done=load_context
```

Do NOT invoke work-start — the branch and scaffold already exist.
