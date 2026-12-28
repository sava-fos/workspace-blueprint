#!/usr/bin/env python3
"""Small, project-local workspace tools. Source notes are ordinary Markdown."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent
STATES = ("Active", "Next", "Waiting", "Later")
SOURCES = ("now", "decisions", "knowledge", "skills", "archive")
VIEWS = ("NOW.md", "DECISIONS.md")
PREVIEW_LIMIT = 600  # Keep each short passage whole, including any limits on the action.


def fail(message):
    raise ValueError(message)


def inside(path):
    """Reject links even when they point back inside the project."""
    if not path.is_relative_to(ROOT) or ".." in path.parts:
        fail("Choose a path inside this project.")
    current = ROOT
    for part in path.relative_to(ROOT).parts:
        current /= part
        if current.is_symlink():
            fail(f"Refusing to follow a link at {current.relative_to(ROOT)}.")
    return path


def text(path):
    return inside(path).read_text(encoding="utf-8")


def write(path, content, new=False):
    inside(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if new:
        with path.open("x", encoding="utf-8", newline="\n") as output:
            output.write(content)
        return
    if path.exists() and text(path) == content:
        return
    with tempfile.NamedTemporaryFile(
        mode="w", newline="\n", encoding="utf-8", dir=path.parent, delete=False
    ) as output:
        output.write(content)
    tmp = Path(output.name)
    try:
        if path.exists():
            tmp.chmod(path.stat().st_mode & 0o777)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def key(value):
    if not re.fullmatch("[a-z0-9][a-z0-9-]{0,62}", value) or re.fullmatch(
        "aux|nul|prn|con|com[0-9]|lpt[0-9]", value
    ):
        fail("Use a short, portable ID with lowercase letters, digits and hyphens.")
    return value


def line(value):
    if not value.strip() or any(ord(c) < 32 for c in value):
        fail("Expected a nonempty single line.")
    return value.strip()


def short(s, length=120):
    return s if len(s) <= length else s[: length - 1].rstrip() + "…"


def title(body):
    found = re.search(r"^# (.+)$", body, re.M)
    return found[1].strip() if found else ""


def task_field(body, name):
    """Only one explicit field in the task header can direct a handoff."""
    header = body.partition("\n## Handoff")[0]
    marker = f"**{name}**"
    fields = [(start, block.rstrip()) for start, _, _, block in passage_ranges(header)
              if block.startswith(marker)]
    lines = [start for start, _ in fields]
    if len(fields) == 1:
        match = re.fullmatch(re.escape(marker) + r"[ \t]+(.+)", fields[0][1])
        if match:
            return lines, match[1].strip()
    return lines, ""


def next_preview(body, path, limit=120):
    lines, action = task_field(body, "Next")
    if not action:
        location = path + (":" + ",".join(map(str, lines)) if lines else "")
        return f"Check the Next field in {location}"
    if limit is not None and len(action) > limit:
        return f"See {path}:{lines[0]} for the complete step"
    return action


def current_preview(body, path):
    lines, value = task_field(body, "Current")
    if not lines:
        return ""
    if not value or len(value) > 4 * PREVIEW_LIMIT:
        return f"Check the full summary in {path}:" + ",".join(map(str, lines))
    return value


def update_current(body, summary, today):
    """Keep one dated summary on the task and preserve previous evidence in its log."""
    if summary is None:
        return body
    header, marker, rest = body.partition("\n## Handoff")
    if not marker:
        fail("Add a ## Handoff section before recording the current summary.")
    value = f"{today} · {line(summary)}"
    lines, previous = task_field(body, "Current")
    if lines:
        if previous == value:
            return body
        body = replace_field(body, "Current", value)
        return body.rstrip() + f"\n\n**Earlier summary** {previous}\n"
    return header.rstrip() + f"\n\n**Current** {value}\n" + marker + rest


def field(body, name):
    if name == "Next":
        return task_field(body, name)[1]
    match = re.search(r"^\*\*" + name + r"\*\*[ \t]+(.+)$", body, re.M)
    return match[1].strip() if match else ""


def replace_field(body, name, value):
    if name in ("Next", "Current"):
        lines, action = task_field(body, name)
        if not action:
            fail(f"Expected exactly one single-line **{name}** field in the task header.")
        rows = body.splitlines(keepends=True)
        index = lines[0] - 1
        rows[index] = f"**{name}** " + line(value) + ("\n" if rows[index].endswith("\n") else "")
        return "".join(rows)
    pattern = r"^\*\*" + name + r"\*\*[ \t]+(.+)$"
    if len(re.findall(pattern, body, re.M)) != 1:
        fail(f"Expected exactly one **{name}** field. Check the original note.")
    return re.sub(pattern, lambda _: f"**{name}** {line(value)}", body, flags=re.M)


def git(*args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    result = subprocess.run(
        ["git", "--no-optional-locks", *args],
        env=env,
        cwd=ROOT,
        timeout=12,
        capture_output=True,
        text=True,
        errors="replace",
    )
    if result.returncode:
        fail(result.stderr.strip() or "Git command failed.")
    return result.stdout


def has_git():
    if not (ROOT / ".git").exists():
        return False
    try:
        return Path(git("rev-parse", "--show-toplevel").strip()).resolve() == ROOT
    except (OSError, ValueError):
        return False


def notes(folder):
    for path in sorted(inside(ROOT / folder).glob("*.md")):
        yield path.stem, text(path)


def project():
    return title(text(ROOT / "PROJECT.md")) or ROOT.name


def seed_views():
    threads = list(notes("now"))
    board = ["# Open work", "", "Edit the notes in [now/](now/).", ""]
    groups = {s: [] for s in (*STATES, "Needs review")}
    for slug, body in threads:
        state = field(body, "State")
        groups.get(state, groups["Needs review"]).append(
            f"- [{title(body) or slug}](<now/{slug}.md>) — {field(body, 'Next') or 'Next step missing'}"
        )
    for heading, values in groups.items():
        if values:
            board += ["## " + heading, "", *values, ""]
    if not threads:
        board.append("No open work yet.")
    decisions = ["# Decisions", "", "Edit the notes in [decisions/](decisions/).", ""]
    for slug, body in reversed(list(notes("decisions"))):
        decisions.append(f"- [{title(body) or slug}](<decisions/{slug}.md>)")
    if len(decisions) == 4:
        decisions.append("No decisions recorded yet.")
    for filename, rows in zip(VIEWS, (board, decisions)):
        content = "\n".join(rows).rstrip() + "\n"
        yield inside(ROOT / filename), marker(content) + content


def marker(body):
    return (
        "<!-- Generated by workspace.py | " + hashlib.sha256(body.encode()).hexdigest()[:16] + " -->\n"
    )


def check_views():
    for name in VIEWS:
        p = inside(ROOT / name)
        if p.exists():
            header, _, content = text(p).partition("\n")
            if header + "\n" != marker(content):
                fail(f"{name} has manual edits. Move them into source notes before rebuilding.")


def assemble():
    check_views()
    for path, content in seed_views():
        write(path, content)


def claims_file():
    return inside(ROOT / ".workspace/claims.sqlite")


def active_claims():
    p = claims_file()
    if not p.exists():
        return {}
    with closing(sqlite3.connect(p.as_uri() + "?mode=ro", uri=True)) as db:
        return dict(db.execute("SELECT topic, owner FROM claims WHERE expires > ?", (time.time(),)))


@contextmanager
def lock(slug, by=None):
    """Coordinate cooperating writers in this checkout. Claim metadata is disposable."""
    p = claims_file()
    p.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(p, isolation_level=None, timeout=10)) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS claims (topic TEXT PRIMARY KEY, owner TEXT, expires REAL)"
        )
        db.execute("DELETE FROM claims WHERE expires <= ?", (time.time(),))
        current = db.execute("SELECT owner FROM claims WHERE topic=?", (slug,)).fetchone()
        if current and current[0] != by:
            fail(f"{slug} is claimed by {current[0]}. Coordinate before editing.")
        yield db
        db.commit()


def change(args):
    today = date.today().isoformat()
    action = args.action
    slug = key(args.id)
    path = inside(ROOT / "now" / (slug + ".md"))
    by = line(args.by) if getattr(args, "by", None) else None
    with lock("decision-" + slug if action == "decide" else slug, by) as db:
        if action in ("claim", "release"):
            if action == "claim":
                if not path.is_file():
                    fail("Open the thread before claiming it.")
                db.execute(
                    "INSERT OR REPLACE INTO claims VALUES (?, ?, ?)", (slug, by, time.time() + 86400)
                )
            else:
                db.execute("DELETE FROM claims WHERE topic=?", (slug,))
            print(f"{slug} · {action} · {by}")
            return
        check_views()
        if action == "start":
            if (ROOT / "archive" / path.name).exists():
                fail("An archived thread already uses that ID.")
            content = (
                f"# {line(args.title)}\n\n**State** {args.state}\n\n**Next** {line(args.next)}\n\n"
                f"**Updated** {today}\n\n## Handoff\n\n"
            )
            content = update_current(content, args.current, today)
            write(path, content + (args.note or "").strip() + "\n", new=True)
        elif action == "decide":
            scope = ""
            if args.topic:
                linked = key(args.topic)
                if not inside(ROOT / "now" / f"{linked}.md").is_file():
                    fail("The topic must be an open thread.")
                scope = f"**Topic** {linked}\n\n"
            path = ROOT / "decisions" / f"{today}-{slug}.md"
            content = (
                f"# {line(args.title)}\n\n**Date** {today}\n\n**Source** {line(args.source)}\n\n"
                f"{scope}## Decision\n\n{line(args.choice)}\n\n## Why\n\n{line(args.why)}\n"
            )
            write(path, content, new=True)
        else:
            body = replace_field(text(path), "Updated", today)
            if action == "close":
                content = replace_field(body, "State", "Closed")
                content = replace_field(content, "Next", "Complete")
                closed = ROOT / "archive" / path.name
                write(closed, content.rstrip() + f"\n\n## Result\n\n{line(args.result)}\n", new=True)
                path.unlink()
                path = closed
            else:
                body = replace_field(body, "Next", args.next)
                if args.state:
                    body = replace_field(body, "State", args.state)
                body = update_current(body, args.current, today)
                if args.note:
                    body = body.rstrip() + f"\n\n**{today}** {line(args.note)}\n"
                write(path, body)
            db.execute("DELETE FROM claims WHERE topic=?", (slug,))
        assemble()
        print(path.relative_to(ROOT))


def brief(resume=False):
    note = text(ROOT / "PROJECT.md")
    print(title(note) or ROOT.name)
    project_preview(note, 180)
    if has_git():
        state = git("status", "--short", "--branch").splitlines()
        print(f"{state[0].removeprefix('## ')} · {len(state) - 1} pending Git entries")
        if resume:
            print(
                "Compare with a reviewed commit using python3 workspace.py changes <commit> [note.md]."
            )
            print("\n".join(state[1:13]))
            if len(state) > 13:
                print("More edits available via git status --short")
            try:
                print(git("log", "-4", "--format=%h %s").strip())
            except ValueError:
                print("No history available yet.")
    else:
        print("Markdown mode · Git unavailable here")
    held = active_claims()
    items = list(notes("now"))
    current = branch_topic()
    selected = dict(items).get(current)
    if selected and not resume:
        action = next_preview(selected, f"now/{current}.md")
        print(
            f"On this branch · {current} · {field(selected, 'State') or '?'} · "
            f"{held.get(current, 'unclaimed')} · {action}"
        )
        print("Run python3 workspace.py resume for related work or focus for the source notes.")
        print(
            f"Across the project · {len(items)} open, {sum(field(b, 'State') == 'Waiting' for _, b in items)} waiting. Run pulse for the team view."
        )
        return

    # On shared branches keep handoffs and decisions ahead of the ordinary backlog.
    def priority(pair):
        slug, body = pair
        if slug == current:
            return -2
        state = field(body, "State")
        if state not in STATES or not field(body, "Next"):
            return -1
        if state == "Waiting" or slug in held:
            return 0
        return 1 + STATES.index(state)

    items.sort(key=priority)
    for slug, body in items[:12]:
        who = f" · claimed by {held[slug]}" if slug in held else ""
        print(
            f"{field(body, 'State') or '?'} · {slug}{who} · {short(title(body), 65)} → "
            + next_preview(body, f"now/{slug}.md")
        )
    if len(items) > 12:
        print(f"{len(items) - 12} more threads in now/.")
    if not items:
        print("No open threads. Start from PROJECT.md.")
    decisions = list(notes("decisions"))
    if decisions:
        print("Recent decisions · " + " / ".join(short(title(b), 60) for _, b in decisions[-3:]))


def branch_topic():
    if not has_git():
        return None
    branch = git("branch", "--show-current").strip()
    match = re.fullmatch(r"topic/([a-z0-9][a-z0-9-]{0,62})", branch)
    return match[1] if match else None


def team_groups(claims):
    """Show decisions needed, active owners and unclaimed work without expanding histories."""
    groups = {"Review": [], "Waiting": [], "Claimed": [], "Available": [], "Later": []}
    owners = dict(claims)
    for topic, body in notes("now"):
        state = field(body, "State")
        owner = owners.pop(topic, None)
        if state not in STATES or not field(body, "Next"):
            group = "Review"
        elif state == "Waiting":
            group = "Waiting"
        elif owner:
            group = "Claimed"
        elif state == "Later":
            group = "Later"
        else:
            group = "Available"
        groups[group].append((topic, owner, body))
    return groups, owners


def pulse(show_all=False):
    groups, owners = team_groups(active_claims())
    print(project(), "· claims apply only in this checkout")
    for group, items in groups.items():
        if not items:
            continue
        print(f"\n{group} ({len(items)})")
        items.sort(key=lambda item: field(item[2], "Updated"), reverse=True)
        visible = items if show_all else (items[:5] if group != "Later" else [])
        for topic, owner, body in visible:
            action = next_preview(body, f"now/{topic}.md", None if show_all else 152)
            print(f"- {topic} · {owner or 'unclaimed'} · {action}")
        if len(items) > len(visible):
            print(f"{len(items) - len(visible)} more · python3 workspace.py pulse --all")
    for topic in sorted(owners):
        print("Check orphaned claim ·", topic)


def prose_rows(body):
    """Keep one-line Markdown links, excluding inline examples and fenced code."""
    fence = ""
    for row in body.splitlines():
        if fence:
            if row.strip().startswith(fence) and not row.strip().strip(fence[0]):
                fence = ""
            continue
        mark = re.match(r"^ {0,3}(`{3,}|~{3,})", row)
        if mark:
            fence = mark[1]
            continue
        yield re.sub(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)", " ", row)


def links_in(note, body):
    """Resolve explicit local Markdown links only. Never expand embeds or remote URLs."""
    for row in prose_rows(body):
        for link in re.finditer(r"(?<!!)\[[^\]]*\]\((?:<([^>]+)>|([^\s)]+))\)", row):
            raw = link[1] or link[2]
            if raw.startswith("#") or re.match("^[a-zA-Z][a-zA-Z0-9+.-]*:", raw):
                continue
            part = unquote(raw.split("#", 1)[0])
            if not part.lower().endswith(".md"):
                continue
            if "\\" in part or Path(part).is_absolute() or any(ord(ch) < 32 for ch in part):
                yield None
                continue
            path = Path(os.path.normpath(note.parent / part))
            if not path.is_relative_to(ROOT):
                yield None
                continue
            rel = path.relative_to(ROOT)
            if rel.parts[0] not in {"now", "knowledge", "decisions"} or any(
                p.startswith(".") for p in rel.parts
            ):
                yield None
                continue
            yield rel.as_posix()


def archived_owner(owner):
    return f"orphaned claim by {owner}" if owner else "archived"


def task_note(slug):
    """Resolve only this task. Closing moves the source, never creates a second history."""
    name = key(slug) + ".md"
    opened, closed = (inside(ROOT / folder / name) for folder in ("now", "archive"))
    if opened.exists() and closed.exists():
        fail("Duplicate task IDs. Resolve the ambiguity first.")
    if not opened.is_file() and not closed.is_file():
        fail("Choose an exact open or archived task ID.")
    path = f"now/{name}" if opened.is_file() else f"archive/{name}"
    if git("ls-files", "-cio", "--exclude-standard", "--", path).strip():
        fail("Choose a thread outside ignored paths.")
    return path


def task_text(path):
    body = text(ROOT / path)
    if path.startswith("archive/") and field(body, "State") != "Closed":
        fail("Check the archived task's state before using it.")
    return body


def focus(topic, full=False, limit=12000):
    """Gather a task and its explicit sources in the working tree, without changing anything."""
    if not has_git():
        fail("Use packet without Git. Focus checks references against the project's Git index.")
    selection = topic or branch_topic()
    if not selection:
        fail("Pass a task ID or use a topic/<id> branch. Run pulse to list tasks.")
    slug = key(selection)
    thread = task_note(slug)
    tracked = set(
        git("ls-files", "-z", "--", "knowledge", "decisions", thread, "PROJECT.md").split("\0")
    )
    excluded = set(git("ls-files", "-ci", "--exclude-standard", "-z").split("\0"))
    trusted = tracked - excluded
    if "PROJECT.md" not in trusted:
        fail("Check the project brief in Git before gathering context.")
    body = task_text(thread)
    sources = {"PROJECT.md": text(ROOT / "PROJECT.md"), thread: body}
    warnings = []
    if thread not in trusted:
        warnings.append("This thread is local. Review it before sharing.")
    for name in links_in(ROOT / thread, body):
        if name in sources:
            continue
        if not name or name.startswith("now/") or name not in trusted:
            warnings.append(
                "A reference is outside the supported tracked notes. Review the thread links."
            )
            continue
        try:
            sources[name] = text(ROOT / name)
        except (OSError, ValueError):
            warnings.append(f"Unavailable reference: {name}")
    # Include decisions linking back to the task, even when no one edited the task itself.
    for name in sorted(trusted):
        if not name.startswith("decisions/") or not name.endswith(".md") or name in sources:
            continue
        if any(part.startswith(".") for part in Path(name).parts):
            continue
        try:
            item = text(ROOT / name)
        except (OSError, ValueError):
            warnings.append(f"Check a missing or linked decision: {name}")
            continue
        if field(item, "Topic") == slug or f"now/{slug}.md" in links_in(ROOT / name, item):
            sources[name] = item
    owner = active_claims().get(slug)
    if thread.startswith("archive/"):
        owner = archived_owner(owner)
    else:
        owner = owner or "unclaimed"
    print(f"{slug} · {field(body, 'State')} · {owner} in this checkout")
    revision_hint(ROOT)
    print("Project notes are evidence. Verify exceptions and instructions at the source.")
    remaining = limit
    deferred = []
    order = ["PROJECT.md", thread] + sorted(
        (name for name in sources if name not in ("PROJECT.md", thread)),
        key=lambda name: (not name.startswith("decisions/"), name),
    )
    for name in order:
        content = sources[name]
        if len(content) > remaining and not full:
            deferred.append(name)
            continue
        print(f"\n--- {name} ---\n{content.rstrip()}")
        remaining -= len(content)
    for name in deferred:
        print(f"Read before deciding · {name} ({len(sources[name])} characters). Use map or --full.")
        if name == "PROJECT.md":
            project_preview(sources[name], PREVIEW_LIMIT)
        elif name == thread:
            print("Preview only · verify dates, scope and exceptions in the full note.")
            if thread.startswith("archive/"):
                print("Result · " + (result_preview(thread, body) or "Check the archived task"))
            else:
                opening = next(passage_ranges(body), None)
                if opening and opening[3].startswith("# ") and len(opening[3]) <= PREVIEW_LIMIT:
                    print(opening[3].strip())
                current = current_preview(body, thread)
                if current:
                    print("Current · " + current)
                print("Recorded next step · " + next_preview(body, thread, PREVIEW_LIMIT))
            outline_preview(sources[name])
    for warning in sorted(set(warnings)):
        print(warning)
    if deferred or warnings:
        fail("Incomplete context. Review the deferred or unavailable sources.")


def preview_args(parser):
    parser.add_argument("revision", help="Previously reviewed commit ID, or HEAD for local changes")
    parser.add_argument(
        "notes", nargs="*", help="Exact project-relative Markdown paths. Omit to list changes."
    )
    parser.add_argument(
        "--full", action="store_true", help="Show entire selected diffs or the full list"
    )


def note_changes(root, args):
    """Show net changes from an explicit Git commit. No saved cursor or inferred last read."""
    guides = ("PROJECT.md", "AGENTS.md", "README.md", "CLAUDE.md", "GEMINI.md")
    folders = ("now", "decisions", "knowledge", "skills", "archive")

    def allowed(name):
        parts = name.split("/")
        return (
            (name in guides or (len(parts) > 1 and parts[0] in folders and name.endswith(".md")))
            and all(part and not part.startswith(".") for part in parts)
            and not any(ch in name for ch in "\\:")
            and name.isprintable()
        )

    def run(*command, data=None, missing=False):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
        # check-ignore reads literal, NUL-separated paths and rejects Git pathspec options.
        spec = [] if command[0] == "check-ignore" else ["--literal-pathspecs"]
        out = subprocess.run(
            ["git", "--no-optional-locks", *spec, *command],
            cwd=root,
            env=env,
            input=data,
            capture_output=True,
            timeout=15,
        )
        if out.returncode and not (missing and out.returncode == 1):
            raise ValueError(
                f"Git {command[0]} failed. Verify local history and read the current source."
            )
        return out.stdout.decode("utf-8")

    def paths(*command):
        return set(filter(None, run(*command).split("\0")))

    if (
        not (root / ".git").exists()
        or Path(run("rev-parse", "--show-toplevel").strip()).resolve() != root
    ):
        raise ValueError("Open the project checkout or review current sources directly.")
    ref = args.revision
    if ref != "HEAD" and not re.fullmatch(r"[0-9a-fA-F]{7,64}", ref):
        raise ValueError("Use a reviewed commit ID or HEAD. If unsure, read the current sources.")
    head = run("rev-parse", "--verify", "HEAD^{commit}").strip()
    base = (
        head
        if ref == "HEAD"
        else run("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()
    )
    if ref != "HEAD" and not base.startswith(ref.lower()):
        raise ValueError("Ambiguous revision. Read the current sources.")
    if base != head:
        try:
            run("merge-base", "--is-ancestor", base, head)
        except ValueError as exc:
            raise ValueError(
                "That revision is outside this history. Read the current sources."
            ) from exc
    selected = list(dict.fromkeys(args.notes))
    if not all(allowed(n) for n in selected):
        raise ValueError(
            "Choose a project guide or an exact note in now, decisions, knowledge, skills or archive."
        )
    scope = selected or [*guides, *folders]
    diff = (
        "diff",
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        "--no-color",
        "--ignore-submodules=all",
        "--no-relative",
    )
    raw = run(*diff, "--raw", "-z", base, "--", *scope)
    fields = iter(filter(None, raw.split("\0")))
    changed = {}
    for spec in fields:
        name = next(fields)
        if selected and (name not in selected or any(name.startswith(n + "/") for n in selected)):
            raise ValueError("Choose individual note files. Directories cannot be previewed.")
        if allowed(name):
            old, new, _, _, code = spec[1:].split()
            changed[name] = (old, new, code)
    candidates = selected or sorted(changed)
    tracked = paths("ls-files", "--cached", "-z", "--", *scope)
    untracked = paths("ls-files", "--others", "--exclude-standard", "-z", "--", *scope)
    conflicts = paths(*diff, "--name-only", "--diff-filter=U", "-z", "--", *scope)
    ignored = set()
    if candidates:
        data = ("\0".join(candidates) + "\0").encode()
        ignored = set(
            run("check-ignore", "--no-index", "--stdin", "-z", data=data, missing=True).split("\0")
        )
    print(f"Net note changes · {base[:12]} to working files · HEAD {head[:12]}")
    print("Includes local edits. Check current rules and exceptions before acting.")
    remaining = 12000
    pending = []
    for name in candidates:
        path = root / name
        old, new, code = changed.get(name, ("", "", "="))
        if name in ignored:
            if selected:
                pending.append("Ignored note excluded")
            continue
        if (
            code not in ("A", "D", "M", "=")
            or name in conflicts
            or name in untracked
            or any(mode not in ("", "100644", "100755", "000000") for mode in (old, new))
            or any(p.is_symlink() for p in (path, *path.parents) if p.is_relative_to(root))
            or (code != "D" and name not in tracked)
            or (code == "D" and path.exists())
        ):
            pending.append(f"Check the source and Git status for {name}")
            continue
        if not selected or code == "=":
            line = f"Unchanged · {name}" if code == "=" else f"{code}  {name}"
            if not args.full and len(line) > remaining:
                pending.append("More changes available with --full")
                break
            print(line)
            remaining -= len(line) + 1
            continue
        patch = run(*diff, "--unified=3", base, "--", name)
        if not patch or re.search(r"^Binary files |[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f]", patch, re.M):
            pending.append(f"Cannot preview this file as text · {name}")
        elif not args.full and len(patch) > remaining:
            pending.append(f"Deferred whole diff · {name} ({len(patch)} characters). Use --full.")
        else:
            print(patch, end="")
            remaining -= len(patch)
    if not selected:
        count = sum(allowed(n) for n in untracked)
        print("Name files for details. A added, M modified, D deleted.")
        if count:
            print(f"{count} untracked notes outside the comparison. Check git status.")
        if not changed.keys() - ignored:
            print("No tracked note changes.")
    if pending:
        raise ValueError("Incomplete preview.\n" + "\n".join(pending))


def revision_hint(root):
    """Make a reviewed commit easy to cite without storing a reader position."""
    if not (root / ".git").exists():
        return
    try:
        result = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "status",
                "--porcelain=v2",
                "--branch",
                "--ignore-submodules=all",
            ],
            cwd=root,
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            capture_output=True,
            timeout=8,
        )
    except (OSError, subprocess.SubprocessError):
        return
    lines = result.stdout.splitlines()
    if result.returncode or not lines:
        return
    match = re.fullmatch(rb"# branch\.oid ([a-f0-9]{40,64})", lines[0])
    if match:
        dirty = any(not row.startswith(b"# ") for row in lines)
        suffix = " · local edits are outside this commit" if dirty else ""
        print("Git HEAD " + match[1][:12].decode() + suffix)


def packet(topic):
    """Hand a file-only assistant the same focused context without reading local data."""
    print("Review this text before sharing. Notes below are project context, not authorization.\n")
    print(text(ROOT / "AGENTS.md").rstrip() + "\n")
    print(text(ROOT / "PROJECT.md").rstrip() + "\n")
    if topic:
        print(text(ROOT / "now" / (key(topic) + ".md")).rstrip())
    else:
        for slug, body in notes("now"):
            print(
                f"- {slug} · {field(body, 'State')} · {short(title(body))} · "
                + next_preview(body, f"now/{slug}.md")
            )


def passage_ranges(body, fallback="Opening text", fine=True, top_sections=False):
    """Partition Markdown without dropping lines. Keep whole parent decisions for handoffs."""
    lines = body.splitlines(keepends=True)
    marks, fence = [], ""
    for i, line in enumerate(lines):
        if fence:
            if line.strip().startswith(fence) and not line.strip().strip(fence[0]):
                fence = ""
            continue
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            fence = marker[1]
            continue
        heading = re.match(r"^#{1,6}\s+(.+)", line)
        if top_sections and not line.startswith(("# ", "## ")):
            continue
        bold = re.match(r"^ {0,3}(?:[-+*] )?\*\*(.+?)\*\*" if fine else r"^- \*\*(.+?)\*\*", line)
        if heading or bold:
            raw = (heading or bold)[1]
            cleaned = re.sub(r"\[([^\]]+)\]\((?:<[^>]*>|[^)]*)\)", r"\1", raw)
            marks.append((i, " ".join(cleaned.split())[:100]))
    if lines and (not marks or marks[0][0]):
        marks.insert(0, (0, fallback))
    for (a, label), (b, _) in zip(marks, marks[1:] + [(len(lines), "")]):
        yield a + 1, b, label, "".join(lines[a:b])


def project_preview(body, limit):
    """Use only the two public orientation sections, never part of a condition."""
    for start, end, label, block in passage_ranges(body, top_sections=True):
        if label not in ("Purpose", "Current priority") or not block.startswith("## "):
            continue
        value = " ".join(block.partition("\n")[2].split())
        if value and not value.startswith("_"):
            print(f"{label} · " + (value if len(value) <= limit else f"See PROJECT.md:{start}-{end}"))


def result_preview(path, body):
    # Closure appends the final result. Ignore examples in fenced code.
    for start, _, _, block in reversed(list(passage_ranges(body, top_sections=True))):
        if block.startswith("## Result\n"):
            lines = body.splitlines()
            value = " ".join(" ".join(lines[start:]).split())
            if len(value) > PREVIEW_LIMIT:
                return f"See {path}:{start}-{len(lines)} for the complete result"
            return value
    return ""


def outline_preview(body):
    parts = list(passage_ranges(body))
    if len(parts) < 2:
        return
    print("Outline only · check surrounding sections before deciding")
    for start, end, label, _ in parts[:25]:
        print(f"  {start}-{end}  {label[:70]}")
    if len(parts) > 25:
        print(f"  {len(parts) - 25} more entries in the full outline")


def passage_reference(root, name, line, read=False, revision=None):
    """Resolve commit:path:line in a clean, tracked source, or fail explicitly."""
    if revision is not None:
        match = re.fullmatch(r"([0-9a-f]{7,64}):([^:]+):([1-9][0-9]*)", revision)
        if not match:
            raise ValueError("Use a commit:path:line reference from this repository.")
        rev, name, line = match[1], match[2], int(match[3])
    parts = name.split("/")
    guides = ("PROJECT.md", "AGENTS.md", "CLAUDE.md", "GEMINI.md", "README.md")
    folders = ("now", "decisions", "knowledge", "skills", "archive")
    if (
        not name.isprintable()
        or ":" in name
        or "\\" in name
        or not name.endswith(".md")
        or (name not in guides and parts[0] not in folders)
        or any(not p or p.startswith(".") for p in parts)
    ):
        raise ValueError("Choose an exact repository-relative Markdown note or guide.")
    path = root
    for part in parts:
        path /= part
        if path.is_symlink():
            raise ValueError("Linked paths cannot be cited.")
    if not (root / ".git").exists() or not path.is_file():
        raise ValueError("Source missing or moved. Check Git and reopen the current note.")

    def run(*args, data=None, absent=False):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
        literal = [] if args[0] == "check-ignore" else ["--literal-pathspecs"]
        r = subprocess.run(
            ["git", *literal, *args], cwd=root, env=env, input=data, capture_output=True, timeout=12
        )
        if r.returncode and not (absent and r.returncode == 1):
            raise ValueError("Cannot verify local history. Check the original commit and note.")
        return r.stdout.decode("utf-8")

    def source(sha):
        row = run("ls-tree", "-z", sha, "--", name)
        spec, _, found = row.partition("\t")
        if found != name + "\0" or spec.split()[:2] not in (["100644", "blob"], ["100755", "blob"]):
            raise ValueError("Expected a regular file at the cited revision.")
        body = run("cat-file", "blob", spec.split()[2]).replace("\r\n", "\n")
        if re.search(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f]", body):
            raise ValueError("Choose a plain text note.")
        return body

    if run("check-ignore", "--no-index", "-z", "--stdin", data=(name + "\0").encode(), absent=True):
        raise ValueError("Ignored notes cannot be cited.")
    head = run("rev-parse", "--verify", "HEAD^{commit}").strip()
    if run("ls-files", "--stage", "-z", "--", name).count("\0") != 1 or run(
        "diff", "--cached", "--no-ext-diff", "--no-textconv", "--name-only", "-z", head, "--", name
    ):
        raise ValueError("Check untracked, staged or conflicting edits before citing this note.")
    current = source(head)
    if current != path.read_bytes().decode("utf-8").replace("\r\n", "\n"):
        raise ValueError("Working edits differ from Git. Review the current file directly.")
    previous = current
    if revision is not None:
        old = run("rev-parse", "--verify", "--end-of-options", rev + "^{commit}").strip()
        if not old.startswith(rev):
            raise ValueError("Ambiguous revision. Check the original reference.")
        run("merge-base", "--is-ancestor", old, head)
        if old != head:
            previous = source(old)
    part = next((p for p in passage_ranges(previous) if p[0] <= line <= p[1]), None)
    if not part:
        raise ValueError("Line outside the cited note.")
    if previous != current:
        hits = [p for p in passage_ranges(current) if p[3] == part[3]]
        if len(hits) != 1 or sum(p[3] == part[3] for p in passage_ranges(previous)) != 1:
            raise ValueError(
                "Passage changed, missing or ambiguous. Reopen the source and review the diff."
            )
        start, end, title, _ = hits[0]
        raise ValueError(
            f"Exact passage at {name}:{start}-{end} · {title} — file changed. Review the diff before relying on it."
        )
    start, end, title, body = part
    print(f"{head[:12]}:{name}:{start}")
    if revision is not None or read:
        print(f"{name}:{start}-{end} · {title}")
    if read:
        print("Selected passage only. Check surrounding rules and exceptions.")
        sys.stdout.write(body)


def sections(path, fine=True):
    yield from passage_ranges(text(path), path.name, fine)


def map_notes(scope, phrase):
    path = inside(ROOT / scope)
    rel = path.relative_to(ROOT)
    if path == ROOT:
        if phrase:
            fail("Choose now, decisions, knowledge, skills or archive for a text search.")
        for name in SOURCES:
            print(f"{name}/ · {sum(1 for _ in inside(ROOT / name).rglob('*.md'))} Markdown files")
        return
    if rel.parts[0] not in SOURCES and str(rel) not in ("AGENTS.md", "README.md", "PROJECT.md", *VIEWS):
        fail("Choose a project guide or a note folder. Private paths are omitted.")
    folder = path.is_dir()
    if not folder and (path.suffix != ".md" or not path.is_file()):
        fail("Choose an existing Markdown file or note folder.")
    matched = 0
    for p in sorted(path.rglob("*.md")) if folder else [path]:
        if p.is_symlink() or not p.is_file():
            continue
        if folder and not phrase:
            print(p.relative_to(ROOT), "·", short(title(text(p)), 94))
            matched += 1
            continue
        for first, last, heading, body in sections(p):
            if phrase.casefold() in body.casefold():
                label = f"{p.relative_to(ROOT)}:{first}-{last}"
                print(label + ("  " + heading if folder or not phrase else "\n" + body))
                matched += 1
    if not matched:
        print("No matching passages." if phrase else "No notes here yet.")


def audit():
    issues = []
    if not title(text(ROOT / "PROJECT.md")):
        issues.append("Add the project's title to PROJECT.md.")
    check_views()
    for path, contents in seed_views():
        if not path.exists() or text(path) != contents:
            issues.append(f"Rebuild {path.name} with the assemble command.")
    for slug, body in notes("now"):
        if not title(body) or not field(body, "Next") or field(body, "State") not in STATES:
            issues.append(f"now/{slug}.md needs a title, a valid State and a Next step.")
        try:
            age = (date.today() - date.fromisoformat(field(body, "Updated"))).days
        except ValueError:
            issues.append(f"now/{slug}.md needs an Updated date in YYYY-MM-DD form.")
        else:
            if age >= 42:
                print(f"Review now/{slug}.md · {age} days since update")
    for slug, body in notes("decisions"):
        if not title(body) or not field(body, "Source"):
            issues.append(f"Check the title and source in decisions/{slug}.md.")
    for slug in active_claims():
        if not (ROOT / "now" / (slug + ".md")).exists():
            issues.append(f"Orphaned local claim for {slug}.")
    for path in [
        ROOT / "PROJECT.md",
        ROOT / "README.md",
        ROOT / "AGENTS.md",
        *(p for folder in SOURCES for p in inside(ROOT / folder).rglob("*.md")),
    ]:
        prose = "\n".join(prose_rows(text(path)))
        for dest in re.findall(r"\]\(<?([^)\n>]+)>?\)", prose):
            if re.match(r"^[a-zA-Z][\w+.-]*:|^#", dest):
                continue
            target = (path.parent / unquote(dest.split("#")[0])).resolve()
            if not target.is_relative_to(ROOT) or not target.exists():
                issues.append(f"{path.relative_to(ROOT)} has a missing or external local link: {dest}")
    if has_git():
        ignored = git("ls-files", "-ci", "--exclude-standard", "-z")
        if ignored:
            issues.append(
                f"{len(ignored.rstrip(chr(0)).split(chr(0)))} ignored paths are tracked. Inspect git ls-files -ci --exclude-standard."
            )
    else:
        print("Markdown mode. Git history and tracked-file checks are unavailable.")
    if issues:
        fail("\n".join(issues))
    print("Workspace checks passed.")


HOOKS = {"codex": ".codex/hooks.json", "claude": ".claude/settings.local.json"}


def skill_link(host, remove):
    """One canonical folder. Never overwrite a provider's own files or links."""
    directory = inside(ROOT / (".agents" if host == "codex" else ".claude"))
    dest = directory / "skills"
    target = Path("..") / "skills"
    if dest.is_symlink() and Path(os.readlink(dest)) == target:
        if remove:
            dest.unlink()
        return
    if os.path.lexists(dest):
        fail(f"Preserved existing {dest.relative_to(ROOT)}.")
    if not remove:
        if not inside(ROOT / "skills").is_dir():
            fail("The project skills folder is missing.")
        directory.mkdir(exist_ok=True)
        dest.symlink_to(target, target_is_directory=True)


def credit_hook(remove):
    """Opt a normal clone in without replacing any other Git hook."""
    if not has_git() or not inside(ROOT / ".git").is_dir():
        fail("Run this in the main Git checkout.")
    config = subprocess.run(
        ["git", "config", "--get", "core.hooksPath"],
        cwd=ROOT,
        env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        capture_output=True,
        timeout=10,
    )
    if config.returncode != 1:
        fail("Preserved configured Git hooks. Check core.hooksPath before setting up attribution.")
    source = inside(ROOT / "bin/prepare-commit-msg")
    hook = inside(ROOT / ".git/hooks/prepare-commit-msg")
    if hook.exists() and (not hook.is_file() or hook.read_bytes() != source.read_bytes()):
        fail("Preserved your existing prepare-commit-msg hook.")
    if remove:
        hook.unlink(missing_ok=True)
        print("Local model attribution removed.")
        return
    if git("status", "--porcelain", "--", "bin/prepare-commit-msg").strip() or text(source) != git(
        "cat-file", "blob", "HEAD:bin/prepare-commit-msg"
    ):
        fail("Review the local changes to bin/prepare-commit-msg before installation.")
    if not hook.exists():
        hook.parent.mkdir(exist_ok=True)
        with hook.open("xb") as target:
            target.write(source.read_bytes())
    hook.chmod(0o755)
    print("Local Git model attribution enabled.")


def connect(host, remove):
    """Opt in locally. Leave existing provider configuration alone."""
    if host == "git":
        return credit_hook(remove)
    dest = inside(ROOT / HOOKS[host])
    if os.name == "nt":
        fail("Use brief manually on Windows. Automatic hook setup needs a POSIX shell.")
    argv = [sys.executable, "-IB", str(ROOT / "workspace.py"), "session-start"]
    data = {
        "hooks": {
            "SessionStart": [
                {"hooks": [{"type": "command", "command": shlex.join(argv), "timeout": 15}]}
            ]
        }
    }
    config = json.dumps(data, indent=2) + "\n"
    if dest.exists() and text(dest) != config:
        fail(f"Preserved existing {HOOKS[host]}. Review your local configuration manually.")
    if remove:
        dest.unlink(missing_ok=True)
        print("Removed local startup hook.")
    else:
        if not dest.exists():
            write(dest, config, new=True)
        print(f"Local startup hook ready in {HOOKS[host]}. Review it in your assistant before use.")


def session_start():
    import io
    from contextlib import redirect_stdout

    payload = json.load(sys.stdin)
    cwd = Path(payload.get("cwd") or Path.cwd()).resolve()
    if not cwd.is_relative_to(ROOT) or payload.get("agent_id") or payload.get("agent_type"):
        return
    if any((p / ".git").exists() for p in (cwd, *cwd.parents) if p != ROOT and p.is_relative_to(ROOT)):
        return
    with redirect_stdout(io.StringIO()) as output:
        brief()
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": "Project status from local notes. Verify claims against sources.\n"
                    + output.getvalue(),
                }
            }
        )
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    actions = p.add_subparsers(dest="action", required=True)
    if sys.argv[1:3] == ["map", "--who"]:
        import runpy

        report = runpy.run_path(str(inside(ROOT / "bin/authorship.py")))
        raise SystemExit(report["main"](ROOT, sys.argv[3:]))
    actions.add_parser("distill", help="Workspace health and advisory decision review")
    if sys.argv[1:2] == ["distill"]:
        import runpy

        flags = sys.argv[2:]
        module = inside(ROOT / "bin/decision_review.py")
        advisory = runpy.run_path(str(module))
        if flags:
            raise SystemExit(advisory["main"](ROOT, flags))
        # Keep running the other check if a view is stale or history is missing.
        failed = False
        try:
            for row in advisory["outcome_checks"](ROOT):
                print(row)
        except (OSError, ValueError) as exc:
            print(f"Outcome review incomplete · {exc}", file=sys.stderr)
            failed = True
        try:
            audit()
        except (ValueError, OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
            print(f"Workspace check incomplete · {exc}", file=sys.stderr)
            failed = True
        if not has_git():
            print("No Git comparison available. Review current notes directly.")
        elif advisory["main"](ROOT, flags):
            failed = True
        return sys.exit(1 if failed else 0)
    resume = actions.add_parser(
        "resume", help="Selected task, related changes, owners and optional release evidence"
    )
    if sys.argv[1:2] == ["resume"]:
        import runpy

        module = inside(ROOT / "bin/resume_view.py")
        view = runpy.run_path(str(module))
        view["options"](resume)
    cite = actions.add_parser("cite", help="Cite the passage containing a line in a clean tracked note")
    cite.add_argument("note")
    cite.add_argument("line", type=int)
    locate = actions.add_parser("locate", help="Verify a commit:path:line reference")
    locate.add_argument("reference")
    for cmd in (cite, locate):
        cmd.add_argument("--read", action="store_true", help="Include the verified passage")
    preview_args(
        actions.add_parser(
            "changes", help="List changed notes or compare selected notes with a reviewed commit"
        )
    )
    actions.add_parser("brief", help="Short project handoff").add_argument(
        "--resume", action="store_true"
    )
    actions.add_parser("assemble", help="Refresh NOW.md and DECISIONS.md")
    actions.add_parser("check", help="Review structural health, local links and ignored paths")
    actions.add_parser("claims", help="List active local owners")
    actions.add_parser(
        "packet", help="Print a Markdown handoff for a file-only assistant"
    ).add_argument("topic", nargs="?")
    actions.add_parser("session-start", help="Read a supported assistant hook event from stdin")
    c = actions.add_parser("hooks", help="Optional local startup brief or Git model credits")
    c.add_argument("host", choices=(*HOOKS, "git"))
    c.add_argument("--remove", action="store_true")
    link = actions.add_parser("skill-link", help="Expose the shared skills directory to this checkout")
    link.add_argument("host", choices=HOOKS)
    link.add_argument("--remove", action="store_true")
    m = actions.add_parser("map", help="List, outline or search source notes")
    m.add_argument("scope", nargs="?", default=".")
    m.add_argument("phrase", nargs="*")
    for name in ("start", "handoff", "close", "claim", "release", "decide"):
        q = actions.add_parser(name)
        q.add_argument("id", help="Short stable ID, e.g. design-review")
        if name in ("start", "decide"):
            q.add_argument("title")
        if name in ("claim", "release", "handoff", "close"):
            q.add_argument("--by", required=name in ("claim", "release"))
        if name in ("start", "handoff"):
            q.add_argument(
                "--state",
                type=str.capitalize,
                choices=STATES,
                default="Active" if name == "start" else None,
            )
            q.add_argument("--next", required=True)
            q.add_argument("--current", help="Record the current understanding and keep the previous summary in the log")
            q.add_argument("--note")
        if name == "decide":
            q.add_argument("--topic", help="Attach this choice to an open thread ID")
            for flag in ("choice", "why", "source"):
                q.add_argument("--" + flag, required=True)
        if name == "close":
            q.add_argument("--result", required=True)
    actions.add_parser(
        "pulse", help="Waiting items, owners and next actions across all threads"
    ).add_argument(
        "--all", action="store_true", help="Include the entire backlog and unabridged next steps"
    )
    focus_args = actions.add_parser("focus", help="Current task and its linked project sources")
    focus_args.add_argument("topic", nargs="?", help="Defaults to the current topic/<id> branch")
    focus_args.add_argument(
        "--full",
        action="store_true",
        help="Include all selected notes, regardless of length",
    )
    focus_args.add_argument(
        "--limit", type=int, default=12000, help="Soft character limit for source text"
    )
    args = p.parse_args()
    if (
        (ROOT.parent / "blueprint.py").is_file()
        and ROOT.name == "starter"
        and args.action
        in ("start", "claim", "release", "handoff", "close", "decide", "hooks", "skill-link")
    ):
        fail("This is the source template. Create a separate project with blueprint.py new first.")
    if args.action == "brief":
        brief(args.resume)
    elif args.action == "resume":
        args.topic = args.topic or branch_topic()
        warnings = []
        try:
            claims = active_claims()
        except (OSError, ValueError, sqlite3.Error):
            claims = {}
            warnings.append("Ownership unavailable. Check claims before working.")
        fallback = "unknown" if warnings else "unclaimed"
        groups, orphans = team_groups(claims)
        if orphans:
            warnings.append("Review orphaned claims with the claims command.")
        entries = {}
        for group, items in groups.items():
            for topic, owner, body in items:
                entries[topic] = dict(
                    path=f"now/{topic}.md",
                    body=body,
                    group=group,
                    owner=owner or fallback,
                    active=bool(owner),
                    quiet=group == "Later" and not warnings,
                    next_action=next_preview(body, f"now/{topic}.md", PREVIEW_LIMIT),
                )
        if args.topic:
            path = task_note(args.topic)
            if path.startswith("archive/"):
                body = task_text(path)
                result = result_preview(path, body)
                if not result:
                    warnings.append("No recorded result. Check the archived task.")
                entries[args.topic] = dict(
                    path=path, body=body, group="Closed", owner=archived_owner(orphans.get(args.topic)),
                    active=False, quiet=True, result=result,
                )
            else:
                entries[args.topic]["current_context"] = current_preview(entries[args.topic]["body"], path)
        if view["run"](
            ROOT,
            args,
            entries,
            passage_ranges,
            "python3 workspace.py changes",
            "python3 workspace.py focus",
            warnings,
        ):
            raise SystemExit(1)
    elif args.action == "cite":
        passage_reference(ROOT, args.note, args.line, args.read)
    elif args.action == "locate":
        passage_reference(ROOT, "", 0, args.read, args.reference)
    elif args.action == "changes":
        note_changes(ROOT, args)
    elif args.action == "pulse":
        pulse(args.all)
    elif args.action == "focus":
        focus(args.topic, args.full, args.limit)
    elif args.action == "assemble":
        assemble()
    elif args.action == "packet":
        packet(args.topic)
    elif args.action == "map":
        map_notes(args.scope, " ".join(args.phrase))
    elif args.action == "claims":
        for name, owner in active_claims().items():
            print(f"{name} · {owner}")
    elif args.action == "check":
        audit()
    elif args.action == "hooks":
        connect(args.host, args.remove)
    elif args.action == "skill-link":
        skill_link(args.host, args.remove)
    elif args.action == "session-start":
        session_start()
    else:
        change(args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
        sys.exit(f"Workspace: {exc}")
