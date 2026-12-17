"""Show model credits for the latest edits to surviving nonblank lines at HEAD."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    p = subprocess.run(
        ["git", "--literal-pathspecs", "-C", repo, *args], env=env, capture_output=True, timeout=45
    )
    if p.returncode not in ((0, 1) if args[0] == "grep" else (0,)):
        raise ValueError(f"Git {args[0]} failed. Check the path and local history.")
    return p.stdout


def tags(repo, head):
    # Read only Git metadata. No transcript access or exported creator identity.
    fmt = (
        "%H%x09%cs%x09%(trailers:key=Agent,valueonly,separator=%x2c)"
        "%x09%(trailers:key=Agent-Source,valueonly,separator=%x2c)%x09%N%x00"
    )
    result = {}
    for line in (
        git(
            repo,
            "log",
            "--no-show-signature",
            "--no-notes",
            "--notes=agent-attribution",
            "--format=" + fmt,
            head,
        )
        .decode(errors="replace")
        .split("\0")
    ):
        fields = line.strip("\n").split("\t", 4)
        if len(fields) != 5:
            continue
        oid, date, tag, source, note = fields
        label = tag.strip()
        recovered = re.fullmatch(
            r"Agent: ((?:Codex|Claude Code) · [A-Za-z0-9._ -]{1,80}(?: · [a-z]+)?)", note
        )
        if source != "session" and recovered and "unknown" not in note.lower():
            label, source = recovered[1], "recovered"
        # Early hooks used both spellings. Group the recorded credits without editing history.
        label = re.sub(r"^Claude · (?:Code · )?", "Claude Code · ", label)
        if not label:
            result[oid] = ("Untagged", date, "unattributed")
            continue
        match = re.fullmatch(r"(?:Codex|Claude Code)(?: · [A-Za-z0-9._ -]{1,80}){0,2}", label)
        if not match:
            result[oid] = ("Other credit", date, "reported")
            continue
        parts = label.split(" · ")
        name = parts[0] + " · " + (parts[1] if len(parts) > 1 else "model unknown")
        result[oid] = (
            name,
            date,
            source if source in ("session", "co-author", "tool only", "recovered") else "reported",
        )
    return result


def credits(repo, head, name, line=None):
    scope = ["-L", f"{line},{line}"] if line else []
    out = git(repo, "blame", "--no-textconv", "--porcelain", *scope, head, "--", name)
    revisions = Counter()
    oid = None
    for row in out.split(b"\n"):
        if row.startswith(b"\t"):
            if oid is None:
                raise ValueError("Incomplete Git attribution. Check local history.")
            if row[1:].strip() or line:
                revisions[oid] += 1
            oid = None
        elif re.fullmatch(rb"[a-f0-9]{40,64} \d+ \d+(?: \d+)?", row):
            oid = row.split()[0].decode()
    return revisions


def report(root, scope=".", model=None, line=None, all_files=False):
    root = Path(root).resolve()
    if (
        not (root / ".git").exists()
        or Path(git(root, "rev-parse", "--show-toplevel").decode().strip()).resolve() != root
    ):
        raise ValueError("Open the repository root.")
    if Path(scope).is_absolute() or ".." in Path(scope).parts or not scope.isprintable():
        raise ValueError("Choose a repository-relative path.")
    head = git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    if git(root, "rev-parse", "--is-shallow-repository").strip() == b"true":
        raise ValueError("Incomplete history. Use a full clone for authorship.")
    paths = [
        row.partition(b":")[2].decode()
        for row in git(
            root, "grep", "-I", "-lz", "--no-textconv", "-e", "[^[:space:]]", head, "--", scope
        ).split(b"\0")
        if row
    ]
    if not paths or not all(p.isprintable() for p in paths):
        raise ValueError("No tracked text at this path or unsupported filename.")
    if line is not None and (line < 1 or paths != [Path(scope).as_posix()]):
        raise ValueError("Choose one tracked file and a positive line number.")
    dirty = bool(git(root, "status", "--porcelain", "--untracked-files=no", "--", scope))
    if line and dirty:
        raise ValueError(
            "Local edits may have shifted lines. Check the diff before attributing this line."
        )
    metadata = tags(root, head)
    total = 0
    files = defaultdict(Counter)
    evidence = defaultdict(Counter)
    refs = Counter()
    for name in paths:
        for oid, count in credits(root, head, name, line).items():
            total += count
            label, date, source = metadata[oid]
            if model and model.casefold() not in label.casefold():
                continue
            files[name][label] += count
            evidence[label][source] += count
            refs[oid] += count
    print(
        f"{root.name} · {head[:12]} · {len(paths)} text files · {total:,} nonblank lines"
        if not line
        else f"{paths[0]}:{line} · {head[:12]}"
    )
    if dirty:
        print("Committed lines only. Working edits excluded.")
    if not refs:
        print("No matching credits.")
        return
    if line:
        for oid in refs:
            label, date, source = metadata[oid]
            print(f"{label} · {source} · {date} · {oid[:12]}")
    else:
        for label, reasons in sorted(evidence.items(), key=lambda pair: -sum(pair[1].values())):
            n = sum(reasons.values())
            breakdown = ", ".join(f"{key} {value:,}" for key, value in sorted(reasons.items()))
            print(f"{n / total:5.1%}  {n:>7,}  {label}  ({breakdown})")
        if len(paths) == 1:
            print("Commits touching the surviving lines")
            for oid, n in refs.most_common(None if all_files else 10):
                label, date, source = metadata[oid]
                print(f"  {oid[:12]} · {date} · {n:,} lines · {label} · {source}")
            if len(refs) > 10 and not all_files:
                print(f"  {len(refs) - 10} more · --all")
        elif model or all_files:
            ranked = sorted(files, key=lambda n: (-sum(files[n].values()), n))
            print("Files by matching line count")
            for name in ranked if all_files else ranked[:10]:
                print(f"  {sum(files[name].values()):>6,}  {name}")
            if len(ranked) > 10 and not all_files:
                print(f"  {len(ranked) - 10} more · --all")
    print(
        "Last editing commit only. Reported credits may reflect old defaults. Untagged means unknown."
    )


def main(root, argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scope", nargs="?", default=".")
    parser.add_argument("--model", help="Filter by part of the recorded model or tool name")
    parser.add_argument("--line", type=int, help="Look up a clean file at a line number")
    parser.add_argument("--all", action="store_true", help="Show all matching files or revisions")
    args = parser.parse_args(argv)
    try:
        report(root, args.scope, args.model, args.line, args.all)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(f"Authorship unavailable · {exc}", file=sys.stderr)
        return 1
    return 0
