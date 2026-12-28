"""Read-only decision review. Report evidence locations, never grant authority or edit notes."""

from __future__ import annotations

import argparse
import json
import re
import runpy
import subprocess
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from functools import lru_cache
from math import inf
from pathlib import Path

GUIDES = ("AGENTS.md", "CLAUDE.md", "PROJECT.md", "GEMINI.md")
CUES = re.compile(
    r"\b(?:only|never|not|no|must|until|unless|except|requires?|required|always|"
    r"approv(?:al|e|ed)|forbid|prohibit|mandatory|at least|at most|maximum|minimum|limit|"
    r"pause|hold|avoid|before|after|for now|for this (?:batch|run|test))\b",
    re.I,
)
QUANTITY = re.compile(
    r"\b(?:\d+(?:[.:]\d+)?(?:[-–]\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"eleven|twelve|fifteen|twenty|thirty|sixty)\s*(?:minutes?|hours?|days?|weeks?|"
    r"messages?|seconds?|per|am|pm|items?|requests?|times?)\b|\b\d+(?:\.\d+)?%",
    re.I,
)


def normalized(text):
    # Keep the wording, including negations and units. Ignore Markdown wrapping and source footnotes.
    text = re.sub(r"\*\(.*?\)\*", " ", text)
    text = re.sub(r"\[([^\]]+)\]\((?:<[^>]*>|[^)]*)\)", r"\1", text)
    return " ".join(text.replace("**", "").casefold().split())


def passages(text):
    """Keep label continuations together, including source line ranges. Exclude fenced examples."""
    start, rows, fence = 1, [], ""
    for i, line in enumerate(text.splitlines() + [""], 1):
        if fence:
            if line.strip().startswith(fence) and not line.strip().strip(fence[0]):
                fence = ""
            continue
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        heading = re.match(r"^#{1,6}\s", line)
        if marker or heading or not line.strip() or re.match(r"^\s*(?:[-*+] |\*\*)", line):
            if rows:
                yield start, i - 1, normalized(" ".join(rows))
                rows = []
            if marker:
                fence = marker[1]
            if marker or heading or not line.strip():
                continue
        if not rows:
            start = i
        rows.append(re.sub(r"^\s*(?:[-*+] )?\*\*[^*]+\*\*\s*", "", line))


def outcome_checks(repo, *, grouped=False):
    """List explicit questions only. A marker never establishes that its event occurred."""
    # A handoff entered with --note can have a date before its label.
    marker = re.compile(
        r"^ {0,3}(?:[-+*] )?(?:\*\*\d{4}-\d{2}-\d{2}\*\* +)?\*\*Verify after[.:]?\*\*(?:\s|$)"
    )
    rows = []
    folders = [repo / "now"] if grouped else [repo / "now", repo / "archive"]
    for folder in folders:
        if folder.is_symlink():
            raise ValueError(f"Check linked task folder: {folder.name}")
        for path in sorted(folder.glob("*/[0-9]*.md" if grouped else "*.md")):
            if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
                raise ValueError("Check linked or unavailable task: " + str(path.relative_to(repo)))
            body = path.read_text(encoding="utf-8")
            if "**Verify after" not in body:
                continue
            lines = body.splitlines()
            for start, end, _ in passages(body):
                if not marker.match(lines[start - 1]):
                    continue
                text = " ".join(s.strip() for s in lines[start - 1:end])
                where = f"{path.relative_to(repo)}:{start}"
                rows.append(f"  {where} · {text}" if len(text) <= 600 else f"  {where}-{end} · Read full check")
    if rows:
        yield f"Outcome checks ({len(rows)}) · verify the event before reviewing the result"
        yield from rows


def index(text):
    locations = defaultdict(list)
    for start, end, body in passages(text):
        for sentence in re.split(r"(?<=[.!?])\s+", body):
            if CUES.search(sentence) or QUANTITY.search(sentence):
                clause = sentence.strip(" .!?")
                if len(clause.split()) >= 4:
                    locations[clause].append((start, end))
    return locations


def scope(text):
    # Preserve locations and scope per passage. A change in one rule can cancel a
    # change elsewhere if we only count words across the whole file.
    spans = defaultdict(list)
    for a, b, body in passages(text):
        words = CUES.findall(body) + QUANTITY.findall(body)
        words.extend(re.findall(r"\b(?:maximum|minimum|limit|cap)(?: of| is|:)? +\d+\b", body))
        if words:
            spans[tuple(sorted(words))].append(f"{a}-{b}")
    return spans


def differing(left, right):
    result = []
    for signature, places in left.items():
        if len(places) > len(right.get(signature, ())):
            result.extend(places)
    return result


def review(repo, since=None, *, system_only=False):
    module = Path(__file__).with_name("resume_view.py")
    if module.is_symlink():
        raise ValueError("Expected a regular Git helper.")
    engine = runpy.run_path(str(module))
    git, commit = engine["git"], engine["commit"]
    if (
        not (repo / ".git").exists()
        or Path(git(repo, "rev-parse", "--show-toplevel").decode().strip()).resolve() != repo.resolve()
    ):
        raise ValueError("No Git checkout. Review the current notes directly.")
    head = commit(repo, "HEAD")
    if since:
        base = commit(repo, since)
    else:
        base = (
            git(repo, "rev-list", "-1", "--first-parent", "--before=7 days ago", head).decode().strip()
        )
        if not base:
            if git(repo, "rev-parse", "--is-shallow-repository").strip() == b"true":
                raise ValueError("History is shallow. Choose an available review base with --since.")
            base = git(repo, "rev-list", "--first-parent", head).decode().splitlines()[-1]
    folders = ("decisions", "skills", "knowledge/systems" if system_only else "knowledge", *GUIDES)

    def includes(name):
        return name in GUIDES or (engine["eligible"](name) and not Path(name).name.startswith("_"))

    old, now, events = engine["revisions"](repo, base, head, None, review=(folders, includes))
    clauses = lru_cache(maxsize=512)(index)
    current = defaultdict(list)
    for path, text in now.items():
        for clause, ranges in clauses(text).items():
            for a, b in ranges:
                current[clause].append((path, a, b))
    lead, transfer = defaultdict(set), defaultdict(set)
    commits = defaultdict(set)
    for rev, before, after, changed in events:
        for path in changed:
            if not path.startswith("decisions/"):
                continue
            commits[path].add(rev[:12])
            removed = clauses(before.get(path, "")).keys() - clauses(after.get(path, "")).keys()
            for clause in removed - clauses(now.get(path, "")).keys():
                for dest, a, b in current.get(clause, ()):
                    if path == dest:
                        continue
                    moved = (
                        dest in changed
                        and clause not in clauses(before.get(dest, ""))
                        and clause in clauses(after.get(dest, ""))
                    )
                    row = (path, dest, a, b)
                    (transfer if moved else lead)[row].add(rev[:12])
    # A mixed location still needs review. Never discard the evidence for a possible move.
    for row in lead.keys() & transfer.keys():
        lead[row].update(transfer.pop(row))

    def rows(items):
        return [
            dict(source=src, current=dest, first=a, last=b, commits=sorted(revs))
            for (src, dest, a, b), revs in sorted(items.items())
        ]

    shifts = []
    for path in sorted(commits):
        previous, latest = old.get(path, ""), now.get(path, "")
        if previous == latest:
            continue
        before, after = scope(previous), scope(latest)

        def totals(spans):
            return Counter(
                cue for signature, ranges in spans.items() for _ in ranges for cue in signature
            )

        a, b = totals(before), totals(after)
        prior_ranges = differing(before, after)
        current_ranges = differing(after, before)
        if prior_ranges or current_ranges or path not in now or path not in old:
            shifts.append(
                dict(
                    path=path,
                    prior_ranges=prior_ranges,
                    current_ranges=current_ranges,
                    removed=sorted(a - b),
                    added=sorted(b - a),
                    state="deleted" if path not in now else "added" if path not in old else "edited",
                    commits=sorted(commits[path]),
                )
            )
    dirty = git(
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
    new = git(repo, "ls-files", "--others", "--exclude-standard", "-z", "--", *folders)
    pending = sorted(n for n in (dirty + new).decode().split("\0") if n and includes(n))
    if commit(repo, "HEAD") != head:
        raise ValueError("History changed during review. Run again.")
    return dict(
        base=base,
        head=head,
        review=rows(lead),
        possible_moves=rows(transfer),
        scope=shifts,
        local=pending,
        decision_files_touched=len(commits),
    )


def report(result, *, expanded=False, command="bin/distill --decisions"):
    lines = [
        f"Decision review · {result['base'][:12]}..{result['head'][:12]} · committed evidence only"
    ]
    for key, label in (
        ("review", "Earlier wording still present"),
        ("possible_moves", "Possible transfers"),
        ("scope", "Scope and limit clues"),
        ("local", "Local notes outside comparison"),
    ):
        items = result[key]
        if not items:
            continue
        lines.append(f"  {label} ({len(items)})")
        if key == "possible_moves" and not expanded:
            continue
        for item in items if expanded else items[:5]:
            if key == "local":
                lines.append("    " + item)
                continue
            if key == "scope":
                terms = ["-" + s for s in item["removed"]] + ["+" + s for s in item["added"]]
                text = f"{item['path']} · {item['state']} · " + " ".join(
                    terms if expanded else terms[:8]
                )
                if not expanded and len(terms) > 8:
                    text += f" … {len(terms) - 8} more"
                if expanded:
                    for side, ranges in (
                        ("before", item["prior_ranges"]),
                        ("now", item["current_ranges"]),
                    ):
                        if ranges:
                            text += f" · {side} lines " + ", ".join(ranges)
            else:
                text = f"{item['source']} → {item['current']}:{item['first']}-{item['last']}"
            if expanded:
                text += " · " + ", ".join(item["commits"])
            lines.append("    " + text)
        if not expanded and len(items) > 5:
            lines.append(f"    {len(items) - 5} more")
    if len(lines) == 1:
        lines.append("  No matching review clues. Unlinked or reworded rules can still disagree.")
    if not expanded and any(result[k] for k in ("review", "possible_moves", "scope", "local")):
        lines.append(f"  All locations and commits · {command} --since {result['base'][:12]}")
    lines.append("  Check current scope, exceptions and sources. No decision was changed.")
    return lines


TOPICS = {
    "release": "release",
    "dispatch": "release",
    "approve": "approve",
    "draft": "draft",
    "publication": "publication",
    "spacing": "spacing",
    "time": "time",
    "capacity": "capacity",
    "limit": "capacity",
}
UNITS = {"sec": 1, "min": 60, "hour": 3600, "items": 1}
FIELDS = {
    "topic",
    "group",
    "channel",
    "phase",
    "condition",
    "value",
    "status",
    "ref",
    "exception",
    "supersedes",
    "clock",
    "start",
    "until",
}
DIMENSIONS = ("group", "phase", "channel", "condition")
TOKEN = re.compile(r"[a-z][a-z0-9_-]*(?:/[a-z][a-z0-9_-]*)*")


def bounds(value, topic):
    if topic not in ("spacing", "time", "capacity"):
        if value not in {"allow", "deny"}:
            raise ValueError("unsupported modality")
        return (value, value)
    op, *values, unit = value.split(":")
    if unit not in UNITS or (unit == "items") != (topic == "capacity"):
        raise ValueError("different measurement")
    if op not in ("eq", "min", "max", "range") or len(values) != (2 if op == "range" else 1):
        raise ValueError("unsupported operator")
    if not all(re.fullmatch(r"\d{1,9}(?:\.\d{1,6})?", s) for s in values):
        raise ValueError("invalid quantity")
    x = [Decimal(v) * UNITS[unit] for v in values]
    if unit == "items" and any(v != int(v) for v in x):
        raise ValueError("non-integer count")
    if x[0] > x[-1] or (topic == "time" and x[-1] >= 86400):
        raise ValueError("unsupported interval")
    return (-inf if op == "max" else x[0], inf if op == "min" else x[-1])


def normalize(rule):
    if rule.keys() - FIELDS:
        raise ValueError("unknown field")
    topic = TOPICS.get(rule["topic"])
    if not topic:
        raise ValueError("unknown topic")
    if "group" not in rule:
        raise ValueError("missing population")
    scope = {k: rule.get(k, "all") for k in DIMENSIONS}
    if not all(TOKEN.fullmatch(s) for s in scope.values()):
        raise ValueError("unknown scope")
    start, end = rule.get("start", -inf), rule.get("until", inf)
    if any(type(rule[k]) is not int for k in ("start", "until") if k in rule) or start >= end:
        raise ValueError("invalid effective period")
    if topic == "time" and not TOKEN.fullmatch(rule.get("clock", "")):
        raise ValueError("time basis missing")
    if "clock" in rule and topic != "time":
        raise ValueError("unrecognized time dependence")
    if "exception" in rule and "supersedes" in rule:
        raise ValueError("ambiguous priority")
    for flag in ("ref", "exception", "supersedes"):
        if flag in rule and not TOKEN.fullmatch(rule[flag]):
            raise ValueError("invalid reference")
    return topic, scope, start, end, bounds(rule["value"], topic)


def within(narrow, broad):
    return broad == "all" or narrow == broad or narrow.startswith(broad + "/")


def compare(a, b):
    try:
        if not isinstance(a, dict) or not isinstance(b, dict):
            raise ValueError("malformed record")
        for r in (a, b):
            if r.get("status", "active") not in {"active", "retired", "draft"}:
                return "review", "uncertain status"
        if any(r.get("status", "active") != "active" for r in (a, b)):
            return "clear", "inactive"
        t, x, s, e, v = normalize(a)
        u, y, start, end, w = normalize(b)
        if t != u:
            return "clear", "different operations"
        if e <= start or end <= s:
            return "clear", "different effective periods"
        if a.get("clock") != b.get("clock"):
            return "review", "different time bases"
        for key in ("group", "channel", "phase"):
            if not within(x[key], y[key]) and not within(y[key], x[key]):
                return "clear", "disjoint " + key
        if x["condition"] != y["condition"] and "all" not in (x["condition"], y["condition"]):
            return "review", "conditions may overlap"
        if any(k in a for k in ("exception", "supersedes")) and any(
            k in b for k in ("exception", "supersedes")
        ):
            return "review", "competing priority references"
        for child, parent, c, p, cs, ce, ps, pe in (
            (a, b, x, y, s, e, start, end),
            (b, a, y, x, start, end, s, e),
        ):
            target = child.get("exception") or child.get("supersedes")
            if not target:
                continue
            if target != parent.get("ref") or target == child.get("ref"):
                return "review", "unverified priority reference"
            narrowed = all(within(c[k], p[k]) for k in DIMENSIONS)
            if (
                "exception" in child
                and narrowed
                and cs >= ps
                and ce <= pe
                and (c != p or cs != ps or ce != pe)
            ):
                return "clear", "explicit scoped exception"
            if "supersedes" in child and c == p and cs >= ps and ce >= pe:
                return "clear", "explicit replacement"
            return "review", "verify override scope"
        if max(v[0], w[0]) <= min(v[1], w[1]):
            return "clear", "shared feasible value"
        return "conflict", "overlapping scopes require incompatible values"
    except (KeyError, TypeError, ValueError, AttributeError):
        return "review", "unrecognized or incomplete decision"


def main(repo, argv, *, system_only=False):
    example = """Supply a JSON pair on stdin with known, explicit scope.
[{"topic":"capacity","group":"all","value":"max:15:items"},
 {"topic":"capacity","group":"pilot","value":"min:16:items"}]

For capacity, spacing or time, use min, max, eq or range with inclusive bounds.
Units are items for capacity and sec, min or hour for durations. Time needs a shared clock.
For release, approve, draft or publication, use allow or deny.
Use group all or slash-separated paths with disjoint siblings. Optional channel, phase
and condition default to all. Effective days include start and exclude until.
Only active rules participate. Mark draft or retired rules with status. An exception or
supersedes field must point to the other rule's ref. A compatible pair grants no authority.
Check the original sources. No extra fields on your notes are needed."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=example if "--compare-rules" in argv else None,
    )
    parser.add_argument(
        "--decisions", action="store_true", help="Every review location and source revision"
    )
    parser.add_argument("--since", help="Earlier first-parent commit ID (default seven days)")
    parser.add_argument("--json", action="store_true", help="Complete structured review")
    parser.add_argument(
        "--compare-rules", action="store_true", help="Compare two normalized JSON rules from stdin"
    )
    args = parser.parse_args(argv)
    if args.compare_rules and (args.since or args.decisions):
        parser.error("Compare rules separately.")
    try:
        if args.compare_rules:
            pair = json.load(sys.stdin)
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError("Supply a JSON pair of normalized rules.")
            state, why = compare(*pair)
            result = dict(result=state, reason=why, advisory=True)
            print(
                json.dumps(result)
                if args.json
                else f"Advisory · {state} · {why}. Verify both original sources."
            )
            return 0
        result = review(repo, args.since, system_only=system_only)
        print(
            json.dumps(result, ensure_ascii=False)
            if args.json
            else "\n".join(report(result, expanded=args.decisions))
        )
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Decision review incomplete · {exc}", file=sys.stderr)
        return 1
