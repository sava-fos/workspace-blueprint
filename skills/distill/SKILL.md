---
name: distill
description: Review workspace continuity, stale guidance, competing decisions and handoffs when someone requests a project cleanup or health check.
---

# Review the workspace

Use `python3 workspace.py distill` for structural checks and the weekly decision review.
Add `--decisions` for every location and source revision. Inspect the current passages and
decision diff for older wording, changed limits and removed exceptions. Verify possible moves
before dismissing them. Treat every finding as a lead. No match does not establish agreement.
Check local edits and rephrased guidance separately. Compare recent Git changes to the relevant
project instructions, open threads, primary evidence and decisions. Without Git, state that you
reviewed only the available snapshot.

- Check whether another person could pick up each active thread. Compare the current summary
  and next step with the goal, latest evidence and original source. Preserve earlier findings
  and any unresolved exceptions. Surface missing owners or outcomes. Keep genuine questions
  separate from tasks that can proceed independently.
- For each `**Verify after**` line, check existing evidence, including on closed tasks.
  If the event or result is unclear, leave it quietly. Never trigger work to create evidence.
  During cleanup, replace a settled check with a dated result and source, or record why it
  no longer applies. Surface material failures and respect existing holds and permissions.
- Check the stated reason, scope and effective dates. Look for expired exceptions, examples used
  as current facts and one-time choices turned into permanent constraints. Preserve valid exceptions
  and explain conflicting evidence. A file's age or length alone does not establish disuse.
- Check the staged diff for local paths, private material and generated files before sharing.
- For an audit, rank findings by impact. If cleanup was requested, fix clear issues at the source,
  leave live work alone, rebuild the views and verify the result. Do not discard unique evidence.

Report material changes, unresolved risks and any choice that needs a human decision.
