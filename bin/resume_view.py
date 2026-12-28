"""On-demand task resume. Derive context from local notes and an explicit Git base."""

from __future__ import annotations

import io
import json
import os
import posixpath
import re
import shlex
import subprocess
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote

FOLDERS = ("now", "decisions", "knowledge", "skills")
REGULAR = (b"100644", b"100755")
FAILURES = (ValueError, OSError, subprocess.SubprocessError)


def options(parser):
    parser.add_argument("topic", nargs="?", help="Open or archived thread ID")
    parser.add_argument("--since", metavar="COMMIT", help="First-parent commit you previously reviewed")
    parser.add_argument(
        "--all", action="store_true", help="Include the backlog and detailed change counts"
    )
    parser.add_argument("--json", action="store_true", help="Print structured evidence")
    parser.add_argument(
        "--release",
        nargs="+",
        metavar="ARG",
        help="Source checkout, deployed root, full commit ID, JSON receipt and optional file paths",
    )


def git(repo, *args, data=None, allow=()):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    literal = [] if args[0] == "check-ignore" else ["--literal-pathspecs"]
    r = subprocess.run(
        ["git", *literal, "-C", repo, *args], input=data, env=env, capture_output=True, timeout=30
    )
    if r.returncode and r.returncode not in allow:
        raise ValueError(f"Cannot verify local Git {args[0]}. Reopen current sources.")
    return r.stdout


def commit(repo, ref):
    if ref != "HEAD" and not re.fullmatch(r"[a-f0-9]{7,64}", ref):
        raise ValueError("Use a reviewed commit ID.")
    sha = git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
    if ref != "HEAD" and not sha.startswith(ref):
        raise ValueError("Ambiguous revision.")
    return sha


def eligible(name):
    parts = name.split("/")
    return (
        len(parts) > 1
        and parts[0] in (*FOLDERS, "archive")
        and name.endswith(".md")
        and name.isprintable()
        and ":" not in name
        and chr(92) not in name
        and all(p and not p.startswith(".") for p in parts)
    )


def tree(repo, sha, folders=FOLDERS, accepts=eligible):
    notes = {}
    for entry in git(repo, "ls-tree", "-rz", sha, "--", *folders).split(b"\0"):
        if not entry:
            continue
        head, raw = entry.split(b"\t", 1)
        mode, kind, oid = head.split()
        name = raw.decode()
        if accepts(name) and kind == b"blob" and mode in REGULAR:
            notes[name] = oid
    return notes


def material(repo, ids):
    if not ids:
        return {}
    data = io.BytesIO(git(repo, "cat-file", "--batch", data=b"".join(k + b"\n" for k in sorted(ids))))
    result = {}
    for oid in sorted(ids):
        found, kind, size = data.readline().split()
        if found != oid or kind != b"blob":
            raise ValueError("Missing source revision.")
        result[oid] = data.read(int(size)).decode()
        if data.read(1) != b"\n":
            raise ValueError("Truncated Git object.")
    if data.read():
        raise ValueError("Unprocessed Git data.")
    return result


def revisions(repo, base, head, topic, *, review=None):
    """Task views use IDs for indirect sources. Reviews request an explicit set of guidance files."""
    folders, accepts = review if review else ((*FOLDERS, f"archive/{topic}.md"), eligible)
    initial = tree(repo, base, folders, accepts)
    final = initial if base == head else tree(repo, head, folders, accepts)
    steps = []
    commits = []
    if base != head:
        if base.encode() not in git(repo, "rev-list", "--first-parent", head).splitlines():
            raise ValueError("Choose a reviewed commit on this first-parent history.")
        raw = git(
            repo,
            "log",
            "--first-parent",
            "--reverse",
            "--diff-merges=first-parent",
            "--no-renames",
            "--no-abbrev",
            "--raw",
            "--no-ext-diff",
            "--no-textconv",
            "--format=%H",
            "-z",
            base + ".." + head,
            "--",
            *folders,
        )
        fields = iter(raw.split(b"\0"))
        for field in fields:
            if not field:
                continue
            if not field.strip().startswith(b":"):
                commits.append(field.strip().decode())
                steps.append({})
                continue
            name = next(fields, b"").decode()
            if not name or not steps:
                raise ValueError("Incomplete Git history.")
            if accepts(name):
                mode, oid = field.strip().split()[1:4:2]
                steps[-1][name] = oid if mode in REGULAR else None
    names = set(initial) | set(final)
    for step in steps:
        names.update(step)
    excluded = set()
    if names:
        listed = git(
            repo,
            "check-ignore",
            "--no-index",
            "-z",
            "--stdin",
            data=("\0".join(sorted(names)) + "\0").encode(),
            allow=(1,),
        )
        excluded = set(listed.decode().split("\0"))

    def need(name):
        return (
            review is not None
            or name.startswith("decisions/")
            or (name.startswith(("now/", "archive/")) and slug(name) == topic)
        )

    bodies = material(
        repo,
        {
            oid
            for part in (initial, final, *steps)
            for name, oid in part.items()
            if oid and name not in excluded and need(name)
        },
    )

    def parsed(group):
        return {
            n: bodies.get(oid, oid) if need(n) else oid for n, oid in group.items() if n not in excluded
        }

    initial = parsed(initial)
    final = parsed(final)

    def events():
        current = initial
        for revision, step in zip(commits, steps):
            after = current.copy()
            for n, value in parsed(step).items():
                if value is None:
                    after.pop(n, None)
                else:
                    after[n] = value
            changed = {n for n in step if current.get(n) != after.get(n)}
            if changed:
                if review:
                    yield revision, current, after, changed
                else:
                    yield current, after, changed
            current = after
        if current != final:
            raise ValueError("History did not reproduce the final note tree.")

    return initial, final, events()


def slug(path):
    return re.sub(r"^\d+-", "", Path(path).stem) if path.count("/") > 1 else Path(path).stem


def prose(body):
    fence = ""
    for line in body.splitlines():
        if fence:
            if line.strip().startswith(fence) and not line.strip().strip(fence[0]):
                fence = ""
            continue
        mark = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if mark:
            fence = mark[1]
            continue
        yield line


@lru_cache(maxsize=2048)
def links(name, body, *, fragments=False):
    """Read one-hop relative references, including workspace-root paths in code spans."""
    result = set()
    for line in prose(body):
        # Keep literal source paths. A Markdown demonstration in a code span is not a link.
        line = re.sub(
            r"(`+)(.*?)\1",
            lambda m: (
                m[0]
                if re.fullmatch(
                    r"(?:[.]+/|now/|knowledge/|skills/|decisions/)[^\n`]+\.md(?:#[^\n`]*)?", m[2]
                )
                else " "
            ),
            line,
        )
        for m in re.finditer(
            r"(?<!!)\[[^\]]*\]\((?:<([^>]+)>|([^\s)]+))\)|`([^`]+?\.md(?:#[^`]*)?)`", line
        ):
            value, _, anchor = next(g for g in m.groups() if g).partition("#")
            value = unquote(value)
            # A filename in prose is often shorthand. Only a Markdown link implies
            # a sibling file without a directory prefix.
            if m[3] and "/" not in value:
                continue
            if not value.endswith(".md") or value.startswith("/") or ":" in value:
                continue
            if value.split("/")[0] in ("now", "knowledge", "skills", "decisions"):
                target = value
            elif value.startswith(("./", "../")) or "/" not in value:
                target = posixpath.join(posixpath.dirname(name), value)
            else:
                continue
            target = posixpath.normpath(target)
            if eligible(target):
                result.add(
                    target + "#" + anchor if fragments and anchor and anchor.isprintable() else target
                )
    return frozenset(result)


def citations(body):
    for line in prose(body):
        for match in re.finditer(
            r"(?<![\w:])([a-f0-9]{7,64}:(?:now|knowledge|skills|decisions)/[^`<:>\n]+?\.md:[1-9]\d*)\b",
            line,
        ):
            sha, name, line_no = match[1].split(":")
            if eligible(name):
                yield sha, name, int(line_no)


def thread(notes, topic):
    rows = [n for n in notes if n.startswith(("now/", "archive/")) and slug(n) == topic]
    if len(rows) > 1:
        raise ValueError("Duplicate task IDs. Resolve the ambiguity first.")
    return rows[0] if rows else None


def rule_parts(name, body, topic, ranges):
    # Thread IDs in fenced/inline examples must not count as decision metadata.
    visible = "\n".join(prose(body))
    if re.search(r"^\*\*Topic\*\*[ \t]+" + re.escape(topic) + r"[ \t]*$", visible, re.M):
        return (body,)
    return tuple(block for _, _, _, block in ranges(body, fine=False) if refers_to(name, block, topic))


def refers_to(name, block, topic):
    """Match a task reference outside code examples in the entire parent decision."""
    clean = "\n".join(re.sub(r"(`+).*?\1", "", line) for line in prose(block))
    return bool(re.search(r"\[thread:\s*" + re.escape(topic) + r"\]", clean)) or any(
        n.startswith("now/") and slug(n) == topic for n in links(name, block)
    )


def dependencies(notes, path, topic, rules):
    """Use whole linked notes, but only the relevant blocks of reverse-linked decisions."""
    result = {n: ("direct", notes.get(n)) for n in links(path, notes[path]) if n != path}
    for _, n, _ in citations(notes[path]):
        if n != path:
            result[n] = ("citation", notes.get(n))
    for n, text in notes.items():
        if n.startswith("decisions/") and n not in result:
            selected = rules(n, text)
            if selected:
                result[n] = ("rule", selected)
    return result


def transition(before, after, topic, rules):
    old, new = thread(before, topic), thread(after, topic)
    if not old or not new:
        return {}, "created" if new else "closed" if old else None
    left, right = dependencies(before, old, topic, rules), dependencies(after, new, topic, rules)
    changes = {}
    for source in left.keys() | right.keys():
        if left.get(source) == right.get(source):
            continue
        if source not in after and source in before:
            state = "deleted"
        elif source not in right:
            state = "removed rule" if left[source][0] == "rule" else "link removed"
        elif source not in left:
            state = "new rule" if right[source][0] == "rule" else "new link"
        elif source not in before:
            state = "restored"
        elif left[source][0] == "rule" or right[source][0] == "rule":
            state = "rule edited"
        else:
            state = "edited"
        changes[source] = state
    if old.startswith("now/") and new.startswith("archive/"):
        return changes, "closed"
    return changes, "moved" if old != new else "edited" if before[old] != after[new] else None


def summarize(events, initial, final, topic, rules):
    counts = defaultdict(Counter)
    activity = Counter()
    paired = Counter()
    for before, after, touched in events:
        changed, task = transition(before, after, topic, rules)
        if task:
            activity[task] += 1
        # A same-commit note is a lead, never automatic evidence of a dependency.
        if (
            task == "edited"
            and sum(p.startswith("now/") for p in touched) == 1
            and sum(p.startswith("decisions/") for p in touched) == 1
        ):
            for item in touched:
                if item.startswith("decisions/") and item not in changed:
                    paired[item] += 1
        for path, kind in changed.items():
            counts[path][kind] += 1
    net, _ = transition(initial, final, topic, rules)
    details = {}
    for path, why in counts.items():
        status = net.get(path, "intermediate changes only")
        if activity["created"] or activity["closed"]:
            status = "scope changed"
        details[path] = {"state": status, "events": dict(why)}
    return dict(activity), details, {n: c for n, c in paired.items() if n not in details}


def dirty_notes(repo, head, topic):
    folders = (*FOLDERS, f"archive/{topic}.md")
    changed = git(
        repo,
        "diff",
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        "--name-only",
        "-z",
        head,
        "--",
        *folders,
    )
    new = git(
        repo,
        "ls-files",
        "--others",
        "--exclude-standard",
        "-z",
        "--",
        *folders,
    )
    return {n for n in (changed + new).decode().split("\0") if n and eligible(n)}


def citation_alerts(repo, head, notes, body, ranges, dirty):
    alerts = {}
    for original, name, line in sorted(set(citations(body))):
        if name in dirty or name not in notes:
            alerts[name] = "citation requires current source review"
            continue
        try:
            old = commit(repo, original)
            git(repo, "merge-base", "--is-ancestor", old, head)
            old_id = tree(repo, old).get(name)
            new_id = tree(repo, head).get(name)
            if not old_id or not new_id:
                raise ValueError("Missing source.")
            sources = material(repo, {old_id, new_id})
            previous = list(ranges(sources[old_id]))
            part = next((p for p in previous if p[0] <= line <= p[1]), None)
            if not part:
                raise ValueError("Bad line")
            if old_id != new_id:
                hits = [p for p in ranges(sources[new_id]) if p[3] == part[3]]
                if len(hits) != 1 or sum(p[3] == part[3] for p in previous) != 1:
                    raise ValueError("Changed or ambiguous passage.")
                alerts.setdefault(name, f"exact text at {hits[0][0]}-{hits[0][1]}, changed context")
        except FAILURES:
            alerts[name] = "unresolved citation"
    return alerts


def release_evidence(values):
    """Check explicitly requested files. Never run commands from a receipt or certify tests."""
    if len(values) < 4:
        raise ValueError("Supply source, deployed root, commit ID and receipt.")
    source, live, request, receipt, *selected = values
    source = Path(source).expanduser().resolve(strict=True)
    live = Path(live).expanduser().resolve(strict=True)
    receipt = Path(receipt).expanduser()
    if (
        not (source / ".git").exists()
        or not live.is_dir()
        or source == live
        or receipt.is_symlink()
        or not receipt.is_file()
        or receipt.stat().st_size > 1000000
    ):
        raise ValueError("Check the source, separate deployment and JSON receipt.")
    record = receipt.read_bytes()
    meta = json.loads(record)
    installed = meta.get("commit") if isinstance(meta, dict) else None
    if not isinstance(installed, str) or not re.fullmatch("(?:[a-f0-9]{40}|[a-f0-9]{64})", installed):
        raise ValueError("Missing or invalid installation commit.")
    if request == "HEAD":
        raise ValueError("Name the exact reviewed release commit.")
    wanted = commit(source, request)
    commit(source, installed)
    main = git(source, "rev-parse", "--verify", "refs/heads/main").decode().strip()
    if git(source, "rev-parse", "--is-shallow-repository").strip() != b"false":
        raise ValueError("Full history is required to verify a release.")
    parent = git(source, "rev-list", "--parents", "-1", wanted).decode().split()[1:]
    if parent:
        raw = git(
            source,
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-renames",
            "--name-only",
            "-z",
            parent[0],
            wanted,
        )
    else:
        raw = git(source, "ls-tree", "--name-only", "-rz", wanted)
    scope = set(filter(None, raw.decode().split("\0")))
    supported = {
        n
        for n in scope
        if n.isprintable()
        and ":" not in n
        and chr(92) not in n
        and Path(n).suffix in (".py", ".md", ".sh", ".toml", ".sql", ".js", ".ts")
        and all(p and not p.startswith(".") for p in n.split("/"))
    }
    paths = sorted(set(selected) if selected else supported)
    if not paths or not set(paths) <= supported:
        raise ValueError("Choose directly deployed source files changed in this commit.")

    def includes(a, b):
        try:
            git(source, "merge-base", "--is-ancestor", a, b)
            return True
        except ValueError:
            return False

    merged = includes(wanted, main)
    aligned = merged and includes(installed, main) and includes(wanted, installed)
    result = dict(
        revision=wanted[:12],
        merged=merged,
        receipt="contains revision" if aligned else "behind or unrelated",
        checked=0,
        scope=len(scope),
        source="unknown",
        runtime="unknown",
        check="unknown",
        drift=[],
        uncovered=sorted(scope),
    )
    if not aligned:
        return result

    def regular(rev):
        found = {}
        for row in git(source, "ls-tree", "-rz", rev, "--", *paths).split(b"\0"):
            if row:
                spec, n = row.split(b"\t", 1)
                mode, kind, oid = spec.split()
                if mode in REGULAR and kind == b"blob":
                    found[n.decode()] = oid
        return found

    def matches(folder, n, expected):
        f = folder
        for part in n.split("/"):
            f = f / part
            if f.is_symlink():
                return False
        return f.is_file() and f.read_bytes() == expected

    base = regular(wanted)
    deployed = regular(installed)
    latest = regular(main)
    source_ok = True
    checked = set()
    for name in paths:
        if name not in base or base[name] != deployed.get(name):
            continue
        data = git(source, "cat-file", "blob", base[name].decode())
        checked.add(name)
        if not matches(live, name, data):
            result["drift"].append(name)
        if base[name] != latest.get(name) or not matches(source, name, data):
            source_ok = False
    if (
        git(source, "rev-parse", "--verify", "refs/heads/main").decode().strip() != main
        or record != receipt.read_bytes()
    ):
        raise ValueError("Release changed during verification. Retry.")
    result.update(
        checked=len(checked),
        uncovered=sorted(scope - checked),
        runtime="drift"
        if result["drift"]
        else "matched compared bytes"
        if checked
        else "scope changed or removed",
        source="checkout or main differs" if not source_ok else "matches" if checked else "unknown",
    )
    return result


def run(root, args, entries, ranges, compare, focus_cmd, warnings=()):
    """Use native team data and the current source text. No new session state."""
    topic = args.topic
    if topic not in entries:
        raise ValueError("Choose an exact open task ID from the full team view.")
    title = entries[topic]
    path, body = title["path"], title["body"]
    warnings = list(warnings)
    head = base = None
    activity, details, paired = {}, {}, {}
    dirty = set()

    @lru_cache(maxsize=1024)
    def rules(name, source):
        return rule_parts(name, source, topic, ranges)

    current = {}
    try:
        if not (root / ".git").exists():
            raise ValueError("Git history unavailable. Read current notes.")
        head = commit(root, "HEAD")
        dirty = dirty_notes(root, head, topic)
        if args.since:
            if args.since == "HEAD":
                raise ValueError("Use a previously reviewed commit ID.")
            base = commit(root, args.since)
        first, current, events = revisions(root, base or head, head, topic)
        if base:
            activity, details, paired = summarize(events, first, current, topic, rules)
    except FAILURES as exc:
        warnings.append(f"Comparison incomplete. {exc}")
        base = None
        if head and not current:
            try:
                _, current, _ = revisions(root, head, head, topic)
            except FAILURES:
                pass
    deps = {}
    if current:
        deps = dependencies(current, path, topic, rules) if path in current else {}
        for n, status in citation_alerts(root, head, current, body, ranges, dirty).items():
            details.setdefault(n, {"state": "reference", "events": {}})["citation"] = status
            warnings.append(f"Check citation in {n}.")
    else:
        warnings.append("No committed note context available. Check the original files.")
    # Preserve committed dependencies if a local edit has removed them.
    direct = links(path, body) | {n for _, n, _ in citations(body)}
    if head and path not in current:
        warnings.append("Selected thread has no tracked source at this revision. Check local files.")
    for n in direct:
        if n == path:
            continue
        deps.setdefault(n, None)
        if n not in current:
            details.setdefault(n, {"state": "unresolved link", "events": {}})["missing"] = True
            warnings.append(f"Check unavailable source {n}.")
    for n in set(deps) - direct:
        if current.get(n) is None:
            details.setdefault(n, {"state": "unresolved link", "events": {}})["missing"] = True
    local = sorted(n for n in dirty if n == path or n in deps or n.startswith("decisions/"))
    visible = [
        k for k, row in entries.items() if args.all or k == topic or row["active"] or not row["quiet"]
    ]
    related = {slug(name) for name in deps if name.startswith("now/")}
    visible.sort(key=lambda k: (k != topic, k not in related))
    team = [(k, {field: entries[k][field] for field in ("group", "owner", "active")}) for k in visible]
    evidence = None
    if args.release:
        try:
            evidence = release_evidence(args.release)
            if evidence["uncovered"] or evidence["drift"] or evidence["source"] != "matches":
                warnings.append("Release comparison incomplete or mismatched.")
        except FAILURES:
            evidence = {
                "problem": "Release evidence unavailable. Check the revision, receipt and selected scope."
            }
            warnings.append(evidence["problem"])
    if head:
        try:
            if commit(root, "HEAD") != head or dirty_notes(root, head, topic) != dirty:
                warnings.append("Checkout changed during review. Refresh this view.")
        except FAILURES:
            warnings.append("Could not recheck Git. Refresh this view.")
    card = dict(
        task=topic,
        path=path,
        head=head,
        base=base,
        compare=compare,
        focus=focus_cmd,
        activity=activity,
        details=details,
        dependencies=sorted(deps),
        coedited=paired,
        team=team,
        total=len(entries),
        local=local,
        dirty_count=len(dirty),
        handoff=evidence,
        warnings=warnings,
        current_context=title.get("current_context", ""),
        next_action=title.get("next_action", ""),
        result=title.get("result", ""),
    )
    print(json.dumps(card, ensure_ascii=False) if args.json else render(card, args.all))
    return 1 if warnings else 0


def quantity(number, noun):
    return f"{number} {noun}" + ("" if number == 1 else "s")


def render(card, expand=False):
    out = [f"{card['task']} · {(card['head'] or 'unavailable')[:12]} · {card['path']}"]
    if card["team"]:
        first, *rest = card["team"]
        row = first[1]
        out.append(f"{row['group']} · {row['owner']}")
    else:
        out.append("Ownership unknown. Check current claims.")
    if card["result"]:
        out.append("Result · " + card["result"])
    if card.get("current_context"):
        out.append("Current · " + card["current_context"])
    if card["next_action"]:
        out.append("Recorded next step · " + card["next_action"])
    out.append("Sources · " + card["focus"] + " " + shlex.quote(card["task"]))
    for warning in card["warnings"]:
        if not card["handoff"] or warning != card["handoff"].get("problem"):
            out.append("Review needed · " + warning)
    if card["local"]:
        out.append("Local edits outside the comparison · " + ", ".join(card["local"]))
    if card["dirty_count"] > len(card["local"]):
        out.append(
            f"{quantity(card['dirty_count'] - len(card['local']), 'other changed note')}. Check git status."
        )
    if not card["base"]:
        out.append("Fresh read · check the current thread, rules and live status.")
    else:
        a = card["activity"]
        out.append(
            f"Since {card['base'][:12]} · {quantity(sum(a.values()), 'task revision')} · {quantity(len(card['details']), 'linked source')} to review"
        )
        if a.get("closed") or a.get("created"):
            out.append("Task lifetime changed. Start from current sources.")
        elif not card["dependencies"] and not card["details"]:
            out.append("No tracked dependencies named. Check related decisions directly.")

    removals = {"deleted", "removed rule", "link removed"}

    def order(pair):
        p, d = pair
        return (
            not (
                "missing" in d
                or "citation" in d
                or p.startswith("decisions/")
                or removals.intersection(d["events"])
                or d["state"] not in ("edited", "intermediate changes only")
            ),
            p.startswith("now/"),
            p,
        )

    ordinary = []
    for name, d in sorted(card["details"].items(), key=order):
        edits = sum(d["events"].values())
        parts = [d["state"]]
        if d.get("missing"):
            parts.append("missing now")
        if d.get("citation"):
            parts.append(d["citation"])
        if edits:
            parts.append(quantity(edits, "update"))
        if expand:
            parts.extend(f"{key} ×{num}" for key, num in d["events"].items())
        else:
            parts.extend(sorted(removals.intersection(d["events"]) - {d["state"]}))
        line = f"  {name} · " + " · ".join(parts)
        if order((name, d))[0]:
            ordinary.append(line)
        else:
            out.append(line)
    out.extend(ordinary if expand else ordinary[:4])
    if not expand and len(ordinary) > 4:
        out.append(f"{len(ordinary) - 4} more linked updates · --all")
    if expand or not card["base"]:
        out.extend("  Source · " + n for n in card["dependencies"] if n not in card["details"])
    if card["coedited"]:
        label = "Also edited in the same commit · relationship unconfirmed"
        if expand or len(card["coedited"]) == 1:
            out.append(label)
            out.extend(
                f"  {p} · {quantity(n, 'paired edit')}" for p, n in sorted(card["coedited"].items())
            )
        else:
            out.append(
                f"{quantity(len(card['coedited']), 'decision file')} edited alongside this task · --all for paths"
            )
    if card["handoff"]:
        ev = card["handoff"]
        if "problem" in ev:
            out.append(ev["problem"])
        else:
            out.append(
                f"Release {ev['revision']} · {ev['checked']} of {ev['scope']} changed files compared"
            )
            branch = "on main" if ev["merged"] else "outside main"
            out.append(f"  Git · {branch} · receipt {ev['receipt']}")
            if ev["source"] != "matches":
                out.append(f"  Current source · {ev['source']}")
            if ev["drift"]:
                out.append("  Drift · " + ", ".join(ev["drift"]))
            out.append(
                f"  Installed files · {ev['runtime']} · tests {ev['check']} · service health unknown"
            )
            if ev["uncovered"]:
                out.append("  Unchecked changes · " + ", ".join(ev["uncovered"]))
    if card["base"] and (card["details"] or card["activity"]):
        base = card["base"][:12]
        out.append(f"Review · {card['compare']} {base}")
        restored = [n for n, d in card["details"].items() if d["state"] == "intermediate changes only"]
        if restored:
            out.append(
                f"Reverted edits · git --literal-pathspecs log --oneline {base}..{(card['head'] or 'unavailable')[:12]} -- "
                + " ".join(shlex.quote(n) for n in sorted(restored))
            )
    if len(card["team"]) > 1 or card["total"] > 1:
        if any(row["active"] for _, row in rest):
            out.append("● active chat")
        groups = defaultdict(list)
        for key, row in rest:
            groups[row["group"]].append(("● " if row["active"] else "") + key)
        for group, keys in groups.items():
            out.append(group + " · " + ", ".join(keys))
        deferred = card["total"] - len(card["team"])
        if deferred:
            out.append(f"{deferred} quieter threads · --all")
    if card["base"]:
        out.append("History covers committed notes. Check current rules and live status.")
    return "\n".join(out)
