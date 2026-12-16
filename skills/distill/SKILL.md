---
name: distill
description: Review workspace continuity, stale guidance, competing decisions and handoffs when someone requests a project cleanup or health check.
---

# Review the workspace

Use `python3 workspace.py check` for structural issues. Compare recent Git changes to the relevant
project instructions, open threads, primary evidence and decisions. Without Git, state that you
reviewed only the available snapshot.

- Check whether another person could pick up each active thread. Surface missing owners, outcomes,
  sources and next steps. Keep genuine questions separate from tasks that can proceed independently.
- Look for instructions that turned one build's choices into permanent constraints. Preserve explicit
  exceptions and explain conflicting evidence. A file's age or length alone does not establish disuse.
- Check the staged diff for local paths, private material and generated files before sharing.
- For an audit, rank findings by impact. If cleanup was requested, fix clear issues at the source,
  leave live work alone, rebuild the views and verify the result. Do not discard unique evidence.

Report material changes, unresolved risks and any choice that needs a human decision.
