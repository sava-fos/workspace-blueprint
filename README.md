# Workspace Blueprint

A blank Git workspace for people who work with AI assistants.

## Start a project

1. Select **Use this template** and **Create a new repository**. Choose **Private** for private work.
2. Clone your new repository and open it in your editor or assistant.
3. Describe your project in your own words or start with the message below.

For automatic model credits, review `bin/prepare-commit-msg` and run
`python3 workspace.py hooks git` once in each clone. The project also works as plain Markdown.

Open this folder in your assistant and describe what you want to accomplish. Your team
can pick up the work in a new chat using [the project brief](PROJECT.md) and [open tasks](now/).

> Read AGENTS.md and PROJECT.md. Start from my request, check what’s already in progress
> and tell me about any decision I need to make. If the project is blank, draft the brief
> and start the first useful task. Leave a handoff and show me what changed in Git.

If your assistant can't open the folder, give it those two files and the relevant notes.
Review its suggestions before copying them back. Plain Markdown is enough to get started.

## Where to look

| I need | Open |
|---|---|
| Goals, priorities and authority | [PROJECT.md](PROJECT.md) |
| Active work, blockers and next steps | [now](now/) |
| Decisions and their sources | [decisions](decisions/) |
| Reference material and reusable methods | [knowledge](knowledge/) and [skills](skills/) |
| Reviewed deliverables and completed work | [work](work/) and [archive](archive/) |

Keep credentials and raw inputs outside Git. Create `local/` for private working files.
Git ignores this folder, but ignores cannot restrict an assistant’s access, erase past commits
or protect a backup. Check permissions and history before sharing.

## Working in Git

Check `git status --short --branch`, stage specific files, read `git diff --cached` and commit
the reason. Use branches and review for overlapping changes. Share the latest commit with
collaborators through an authorized remote. Check `git remote -v` before pushing.

The local builder sets up Git attribution in new projects using default hooks. For a clone,
review `bin/prepare-commit-msg` and run `python3 workspace.py hooks git` once in that checkout.
Existing hooks are preserved. Append `--remove` to remove the matching copy.
Run `python3 workspace.py map --who` for the share of current nonblank lines last edited by
each recorded model. Add `--model "Opus 5.5"` for files, or a file path and `--line 6`
for one commit. An edit credit does not establish original authorship or approval.

The local hook identifies Codex and Claude models from their current sessions. It retries
automatically and stops a recognized agent commit if the model cannot be verified. Edits remain
intact. Retry from the active session. Model and available effort labels travel with shared
commits. Chat text and session IDs stay local. Git clones do not inherit active hooks.
Local model corrections in the dedicated Git notes ref `agent-attribution` appear as
recovered. A session credit on the original commit always wins.

## Optional tools

The helpers use Python 3.9+ and Git. On Windows replace `python3` with `py -3`. After reviewing
the helpers, run `python3 workspace.py assemble` to build the optional NOW and DECISIONS views.
Edit the original notes. Run `python3 workspace.py brief` for an overview.

<details>
<summary>Start, hand off and close a task</summary>

## Example of one task

```sh
python3 workspace.py start pilot "Choose the pilot" --next "Compare two sites"
python3 workspace.py claim pilot --by analyst
python3 workspace.py handoff pilot --by analyst --state waiting --next "Confirm site" --current "Both sites fit the budget. Only North has step-free access." --note "Costs checked."
python3 workspace.py decide location "Pilot site" --topic pilot --choice "North" --why "Available" --source "Owner approval"
python3 workspace.py close pilot --result "Site confirmed."
```

Use short lowercase IDs with digits or hyphens. Claims apply to this checkout, expire after
24 hours and renew on repeat. Use `release pilot --by analyst` to release early. Handoffs
and closure release the claim. Direct file edits bypass claims. Across clones, record the owner
in the thread and coordinate through Git.

For a long task, use `--current` on `start` or `handoff` to keep a short, dated account of
the goal, current state, what the evidence showed and what remains unresolved. Link the
evidence in the same line. Replacing the summary keeps the earlier version in the handoff
log. Omit `--current` to leave it alone. Use `--note` for details you only need in the log.

For an important result you can only observe later, add a line to the task or use
`--note "**Verify after** the first event. Check the access log for successful step-free entry."`
on a handoff. `python3 workspace.py distill` finds these lines even after closure. Once the
result is known, replace the line with the dated finding and its source.

To write `now/pilot.md` by hand, use the layout below with today’s date. Keep the next step
and its conditions together on one `**Next**` line before the handoff. Other states are
`Next`, `Waiting` and `Later`. Move completed tasks to `archive/` with their outcome.
In `decisions/YYYY-MM-DD-<id>.md`, include a title, `**Source**`, choice, scope and reason.
For temporary exceptions, record the exact dates or the event that ends them. The date in
the filename tells you when the decision was written.

```markdown
# Choose the pilot
**State** Active
**Next** Compare two sites after the host confirms access
**Updated** YYYY-MM-DD
**Current** YYYY-MM-DD · We need step-free access. [Site checks](../knowledge/sites.md) favor North.

## Handoff
What are we trying to accomplish, what was checked and what is still open?
```

</details>

<details>
<summary>Resume work, check sources and see what changed</summary>

## Resume a task

Run `python3 workspace.py` with a command below. Omit the ID for focus or resume on a matching
`topic/pilot` branch. On shared branches the brief prioritizes issues, waiting work and claims.

| Command | What it shows |
|---|---|
| `focus pilot` | Current thread, project brief and linked sources |
| `resume pilot` | Owner, current summary and next step or archived result, related sources and team status. Add `--all` for details or `--json` for data. |
| `brief --resume` | Recent commits and open edits |
| `pulse` or `pulse --all` | Team actions, five per active group or every action including the backlog |
| `claims` | Local owners |
| `packet pilot` | Instructions and handoff for an assistant without file access. Review before sharing. |

The brief shows the purpose and current priority you fill in on `PROJECT.md`. Keep those
sections short and suitable for a startup brief. If a step or section is too long for a
short view, follow its line reference to read all the conditions.

Link a tracked guide in the task with `[Plan](../knowledge/plan.md)`. Focus reads current
files including local edits, direct knowledge and decision links, and decisions tagged for
the task or linking back. Check external, missing, untracked and unlinked sources separately.
Say how to use an example. An old announcement can illustrate tone even if its offer has expired.

## Share one passage

Use `map knowledge "phrase"` to find locations, `map knowledge/plan.md` for an outline or
add a phrase to read matching passages. `cite knowledge/plan.md 6 --read` gives the passage
containing line 6 and a reference. Verify it with `locate "commit:path:line" --read`.
Omit `--read` for just the location. References require clean tracked Markdown. If the file
changed, check the diff and surrounding exceptions even if the exact passage relocated.

## See what changed

Closing a task moves its note into `archive/`. Use the same ID with `resume` for the recorded result
or `focus --full` for the whole note. Neither reopens the task or reads private chat logs.
Treat the result as history. Check current settings in the running system before acting.

Use `resume pilot --since COMMIT` for related changes since a commit you reviewed, including
temporary reversals. Co-edits are leads. `changes COMMIT` lists net changes. Add exact note
paths for diffs. Use `HEAD` for local edits alone. Check untracked files with `git status`.
Git cannot recover earlier unsaved text. No last-read position is stored.

Focus and change previews defer whole files over 12,000 source characters. If the task is
deferred, focus shows a short opening, current summary and next step, or the result for a closed
task. A preview still reports incomplete context. Use `--full` for complete output.
After a handoff or compaction, check the goal, scope and dates against the source. Review deleted
text before sharing. For a deployment, add `--release SOURCE DEPLOYED COMMIT RECEIPT` to
resume. Use a checkout with main, a separate deployed root and a trusted JSON receipt with
a `commit` field. Check uncovered files, built outputs, tests and service health independently.

</details>

<details>
<summary>Check workspace health and review decisions</summary>

## Review decisions

Run `python3 workspace.py check` for broken links, incomplete tasks, stale views and ignored
paths in Git. `python3 workspace.py distill` adds advisory checks on the last week of committed
guidance. Add `--decisions` for every location and revision, `--since COMMIT` for another
baseline or `--json` for data. Verify apparent moves, local edits and paraphrases manually.
The [distill skill](skills/distill/SKILL.md) explains source review. For structured rules,
`python3 workspace.py distill --compare-rules --help` shows the schema and an example.

</details>

<details>
<summary>Connect an assistant or enable the optional startup brief</summary>

## Optional automatic startup

Claude Code, Gemini CLI and GitHub Copilot have entry files. Other assistants can read
[AGENTS.md](AGENTS.md). Actual loading and permissions depend on the host.

On macOS or Linux, review the code and run `python3 workspace.py hooks codex` or
`python3 workspace.py hooks claude` for a local SessionStart brief. Review any trust prompts.
The helper preserves existing configurations. Append `--remove` before moving the project and
reinstall afterward. Hooks stay local. No background jobs are installed.

Use `skill-link codex` or `skill-link claude` with the same Python helper for local skill
discovery. Append `--remove` to undo it. Where symlinks are unavailable, open the skill directly.
The `bin/` shortcuts include brief, map, claims, assemble and distill.

</details>
