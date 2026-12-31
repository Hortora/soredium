# Handler: recover_plan_offer

A closed branch still has a plan with open items, and this area has no plan of its
own. Present the options:

```
Found a plan with {ORPHANED_REMAINING} remaining items on closed branch {ORPHANED_BRANCH}.
Next item: {ORPHANED_NEXT}

  1) Carry forward (Recommended)
     Make it this area's plan and continue with it.

  2) Start fresh
     Leave it where it is and create a new plan for this issue only.
```

Run the command for the user's choice. Never write a plan file yourself: the
command puts it at the one place this area reads.

- **Carry forward**: `python3 ~/.claude/skills/work-start/recover_plan.py carry-forward workspace=$WORKSPACE`
- **Start fresh**: `python3 ~/.claude/skills/work-start/recover_plan.py discard workspace=$WORKSPACE`

If it prints `ERROR=plan_exists`, this area already has a plan and nothing was
changed: tell the user which file it named, and discard.

Then call the orchestrator with:
```
step_done=recover_plan_offer
```
