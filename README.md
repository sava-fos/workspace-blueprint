# Workspace Blueprint

A blank Git workspace for people who work with AI assistants. Pick up yesterday’s work in a new
chat, see why a decision was made, and hand a task to someone using another tool.

## Start in three steps

1. In GitHub, choose **Use this template → Create a new repository**. Pick a name and choose
   **Private** for work you intend to keep private.
2. Clone your new repository and open its folder in your preferred editor or assistant.
3. Describe the project and paste the first message below. You can start with Markdown alone.
   The optional tools use Python 3.9+ and its standard library.

Start with [PROJECT.md](PROJECT.md). It holds the goal, priorities, sources and boundaries.
Anyone joining later can read the same notes, regardless of which assistant wrote them.

## Give your assistant this first message

> Read AGENTS.md and PROJECT.md. Show me the active work and anything that needs a decision.
> If this is a new project, use my description to draft the project brief and open the first
> useful thread. Ask only what you need to get started. Keep everything in this folder.
> Before finishing, leave a handoff and show me what changed in Git.

If your assistant can't open a repository, give it those two files and only the relevant notes.
Copy its proposed changes back after review. The project still works as plain Markdown.

## Where to look

| Question | Location |
|---|---|
| What are we trying to do? | [Project brief](PROJECT.md) |
| What should I pick up next? | [Open threads](now/) |
| Why did we choose this? | [Decisions](decisions/) |
| What facts have we checked? | [Knowledge](knowledge/) |
| How do we repeat a task? | [Skills](skills/) |
| What is ready to share with collaborators? | [Reviewed work](work/) |
| What did we finish? | [Closed threads](archive/) and Git |
| Where do raw files and private inputs go? | Create `local/` on this machine. Git ignores it. |

## Working in Git

After reviewing the helper, run `python3 workspace.py assemble` to generate `NOW.md` and `DECISIONS.md`.
On Windows use `py -3` wherever this guide says `python3`. The helpers require Python 3.9 or
later, with no third-party packages. You can edit any source note directly.

Start with `git status --short --branch`. Use a branch for a risky change. Stage specific files,
read `git diff --cached` and commit the reason. Git stores committed notes and deliverables.
A collaborator needs your latest commit to see them. Use a separate authorized remote for this
project if you need sync. Check `git remote -v` before pushing.

A Git clone is a copy of the project's history. Share a clean starter with someone starting
their own project. Review history as well as current files before sharing a working project.
Git ignores are a convenience. They cannot stop an assistant from reading a file, revoke access,
remove an earlier commit or replace an encrypted backup. Use separate permissions, accounts
or machines for sensitive work.

## Example of one task

The commands below are examples. They create files only if you run them.

```sh
python3 workspace.py start pilot "Choose the pilot" --next "Compare two pilot locations"
python3 workspace.py claim pilot --by analyst
python3 workspace.py handoff pilot --by analyst --state waiting --next "Owner to confirm the location" --note "Costs checked against the quotes."
python3 workspace.py decide location "Pilot location" --topic pilot --choice "Use the north site for the pilot." --why "It has capacity this month." --source "Owner approval in the planning meeting"
python3 workspace.py close pilot --result "Location confirmed. The next project can start."
```

An ID is a short lowercase name with digits or hyphens. Each open item has one state
(`Active`, `Next`, `Waiting` or `Later`), a concrete next step and a handoff. Handoffs and closure
release the claim. Use `release pilot --by analyst` to give up a claim early. Claims expire after
24 hours. Repeating a claim as its owner renews it. Claims are advisory, local to one checkout and
enforced by these helpers. They cannot block a direct file edit. Across clones, coordinate with
branches, explicit owners in the thread and merge review.

### Writing a thread by hand

Create `now/<id>.md` with a level-one title and the three bold fields below. Replace the date
with today's date and the question with a concrete next step. Keep its state and next action
current when the work changes.

```markdown
# Task title

**State** Active

**Next** What should the next person do?

**Updated** YYYY-MM-DD

## Handoff

What changed, what was verified, and which questions are still open?
```

When the work closes, move the note to `archive/` with its outcome. For decisions, write
`decisions/YYYY-MM-DD-<id>.md` with a title, a `**Source**` line, the choice, scope and reason.

## Pick up a task

On a branch named `topic/pilot`, the startup brief shows the open pilot task, its local
owner and the next action. On shared branches, the brief prioritizes work that needs review,
waiting tasks and active claims. You can always name a task directly.

Run `python3 workspace.py focus pilot` to read its source notes. In the thread, link to a
tracked Markdown file using a relative link such as `[Plan](../knowledge/plan.md)`. Focus
includes direct references in knowledge and decisions, plus decisions tagged with
`--topic pilot` or linking back to the thread. It reads the current files, including edits
since staging. It skips remote URLs, images and code examples. Check unlinked sources separately.

Focus prints whole files within a default budget of 12,000 source characters. It names
deferred files and signals an incomplete result. Use `focus pilot --full` for all selected
text. Review missing or untracked references yourself before relying on the handoff.
Review all output before sharing it with another person or service.

## Resume a task

Run `python3 workspace.py resume pilot` to see the current owner, next action, related
sources and other open work. On `topic/pilot` you can omit the ID. Keep using `brief --resume`
for recent commits and open edits. Use `focus pilot` to read the current source notes.

If you know the last commit you actually reviewed, add `--since` and its ID. For instance,
after setting `BASE` to that commit, run `python3 workspace.py resume pilot --since "$BASE"`.
The comparison walks local first-parent history. It groups edits by source, including rule
removals and temporary reversals. Local edits are flagged separately. A decision edited
alongside a task is a lead to check. It does not establish a dependency or grant permission.

Live and waiting work stays visible. Use `--all` for the backlog, unchanged sources and
detailed counts, or `--json` for structured output. Unknown history, incomplete checks or a
stale citation produce a warning and a nonzero exit. Use the remaining information as a
starting point, then reopen current sources. No last-read position is stored.

For a release review, append `--release SOURCE DEPLOYED COMMIT RECEIPT` and optionally
exact changed paths. Supply a Git checkout with a local main branch, a separate deployed
root, the requested commit ID and a trusted JSON installation record with a `commit` field.
The tool compares directly copied source files with their Git versions at the same paths.
It lists uncovered files from the commit's first-parent diff. It does not run the inspected
code. Check transformed outputs, service health and test results separately.

## Share one passage

The outline recognizes Markdown headings, bold list items and bold labels at the start of
a line, including indented updates. It ignores examples inside fenced code. Choose the
line containing the update you need. For example, in a workspace with a committed plan,
you could inspect it and cite the entry containing line 6.

```sh
python3 workspace.py map knowledge/plan.md
python3 workspace.py cite knowledge/plan.md 6 --read
```

Copy the first output line, in the form `commit:path:line`, into a handoff. To check a
reference, run `python3 workspace.py locate "commit:path:line" --read` with the actual value.
Quote references containing spaces. Omit `--read` for a location without the passage.

References work on clean tracked Markdown in the same repository. If the file changed,
the locator reports the new range of a unique exact match and asks you to review the diff.
It returns an error for changed context, missing history, a rewrite or ambiguity. Check the
current source before relying on it. If a file was renamed or has local edits, use its
current outline and inspect the original directly. Reading an entry does not replace
checking the surrounding rules.

## See what changed

If you reviewed a committed version, use its ID from the focus view or Git history.
Set BASE to that ID. The example uses HEAD to inspect local edits alone.

```sh
BASE=HEAD
python3 workspace.py changes "$BASE"
python3 workspace.py changes "$BASE" now/pilot.md knowledge/plan.md
```

The first preview lists changed notes. The second shows the net change to the working files,
including staged and unstaged edits. Lines starting with `-` show the previous wording and
`+` shows the new wording. Each change includes up to three surrounding lines on either side.
Moved notes appear as a deletion and an addition. Check `git status` for untracked files.

Use exact repository-relative paths for tracked Markdown in `now`, `decisions`, `knowledge`,
`skills` and `archive` or a top-level project guide. A preview that exceeds 12,000 characters
defers whole diffs and reports an incomplete result. Append `--full` to see the full comparison.
Review output before sharing it. Deleted wording may be sensitive.

Read the current sources on a new task, after a handoff or when the prior version is uncertain.
Unchanged exceptions may be outside the preview. Git cannot reconstruct an earlier uncommitted
version or show a change that was undone between the two endpoints. No reading history is saved.

## Review decisions

Run `python3 workspace.py distill` for the normal health check and a short advisory report.
The comparison uses the last seven days of local first-parent history or the first commit of
a newer project. No schedule is installed. Use `python3 workspace.py distill --decisions`
for all candidate locations, changed limits, earlier and current line ranges, and commit IDs.
Add `--since` with a reviewed commit ID for a different window or `--json` for structured output.

Check the earlier decision against the current passage, then read the surrounding conditions.
Wording first added elsewhere in the same commit may be a move. Check local edits separately.
The scan compares recurring wording in committed decisions, guides, skills and knowledge.
It can miss paraphrases and short clauses. It never edits notes, grants permission or decides
which version takes precedence.

If two constraints already have explicit scope, `python3 workspace.py distill --compare-rules`
accepts a JSON pair on standard input. Here is a pair of overlapping limits.

```json
[
  {"topic":"capacity","group":"all","value":"max:15:items"},
  {"topic":"capacity","group":"pilot","value":"min:16:items"}
]
```

Use `capacity` for item counts, `spacing` for durations and `time` with the same `clock`
for time windows. Operators are `min`, `max`, `eq` or `range`, with inclusive bounds and units
`items`, `sec`, `min` or `hour`. For release, approval, drafting and publication, use topics
`release`, `approve`, `draft`, or `publication` with `allow` or `deny`.
Groups use `all` or slash-separated paths. Siblings are assumed disjoint. Optional `phase`,
`channel` and `condition` default to all. Effective days start at `start` and exclude `until`.
Only active rules participate. Mark a draft or retired rule with `status`. Explicit
`exception` or `supersedes` values must point to the other rule's `ref`.

A conflict means the supplied constraints cannot both hold. A clear result means they can
coexist or their scopes do not overlap. Review uncertain inputs manually and check primary
sources. No registry or extra fields on existing notes are required.

## Commands people use most

Run `python3 workspace.py` followed by one of the commands below. On macOS or Linux you
can also use `bin/brief`, `bin/map`, `bin/claims`, `bin/assemble` and `bin/distill`.

| Command | Result |
|---|---|
| `brief` or `brief --resume` | Current work and claims, plus recent Git history and edits on resume |
| `resume pilot` | Task, dependencies and team status. Add `--since` with a reviewed commit ID for changes. |
| `changes <commit> [note.md ...]` | List changed notes or show specific changes since a reviewed commit |
| `focus pilot` | Read the task and linked sources. Omit the ID on the matching topic branch. |
| `pulse` or `pulse --all` | See owners, blockers and up to five actions per active group. Use `--all` for the backlog and every action in full. |
| `packet pilot` | Print the instructions, project brief and just the pilot thread for a chat without file access. Review before sharing. |
| `map` or `map knowledge` | Topic counts or a guide index |
| `map decisions "pilot"` | Matching note locations and sections |
| `map PROJECT.md "sources"` | Matching passages in their original wording |
| `claims` | Active local claims |
| `assemble` | Refresh derived views without overwriting manual edits |
| `check` | Find broken links, incomplete notes, stale views and ignored files already tracked |

For a deeper review, ask the assistant to follow the [distill skill](skills/distill/SKILL.md).
Age alone is a poor reason to remove a file.

## Optional automatic startup

The shared instructions are in [AGENTS.md](AGENTS.md). This repo includes entry files for
Claude Code, Gemini CLI and GitHub Copilot. For any other assistant, point it to AGENTS.md.
Actual loading and available permissions depend on the host.

On macOS or Linux, after reviewing the code, you can run `python3 workspace.py hooks codex`
or `python3 workspace.py hooks claude` to add a local SessionStart brief. The helper refuses
to replace an existing configuration. Review any trust prompts in the app. Use the same command
with `--remove` to uninstall a matching hook. Remove it before moving the folder and reinstall
afterward. Local hooks do not travel through Git. No background jobs are installed.

For native skill discovery on systems with directory symlinks, use `python3 workspace.py skill-link codex`
or `python3 workspace.py skill-link claude`. These create local links to the same `skills/` folder.
Add `--remove` to remove a matching link. If linking is unavailable, open the relevant SKILL.md directly.
