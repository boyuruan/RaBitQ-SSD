# pstr-decide 0.1.0+g3d43cce, installed with: ssh pstr-central pstr decide-script > .pstr/decide.py
# Do not edit this copy; run that command again to upgrade it.
"""pstr-decide: a local, zero-dependency MCP server for design decisions in docs/decisions/.

Agents interact with compact IR through two tools (`decisions` to read key points, `decide` to
write or update); the files on disk are rendered in MADR Full format for people to read in Git."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from .errors import Refusal
except ImportError:

    class Refusal(Exception):  # type: ignore[no-redef]
        def __init__(self, code: str, message: str, fix: str, data: dict[str, Any] | None = None):
            super().__init__(f"{code}: {message}")
            self.code = code
            self.message = message
            self.fix = fix
            self.data = data or {}

        def to_dict(self) -> dict[str, Any]:
            return {"result": "refused", "code": self.code, "message": self.message, "fix": self.fix, **self.data}


# The version of this copy. `pstr decide-script` writes the installed pstr version here; the
# source in the pstr repository says "source".
VERSION = "0.1.0+g3d43cce"

DECIDE_TRIGGER = (
    "Settled design decisions live in docs/decisions/ as MADR files for people to read. "
    "Never read, write or edit files in docs/decisions/ directly: call decisions to read "
    "their key points, and call decide to record or update one."
)

DECIDE_DESCRIPTION = (
    "Record or update a design decision from compact IR; mechanically renders a MADR Full "
    "file at docs/decisions/D-NNN-slug.md. Omit id to create the next decision (slug and area "
    "required); pass id (such as D-001) to update that decision in place: fields you leave out "
    "keep their current values, and an empty list clears a list."
)

DECISIONS_DESCRIPTION = (
    "Read settled decisions in docs/decisions/ without reading verbose MADR files. With no "
    "argument: the areas and an index of the decisions in force; with area: the key points of "
    "that area's decisions in force; with id (such as D-001): any decision in full, including one "
    "no longer in force. Two files with one number, from branches that each took it, are listed "
    "under duplicates until a person renumbers one in Git."
)

CANDIDATE_STATUS = ("chosen", "rejected", "deferred", "open")
DECISION_STATUS = ("accepted", "proposed", "rejected", "deprecated")
# The rest (rejected, deprecated, superseded by D-NNN) stay readable by id, out of the way.
IN_FORCE = ("accepted", "proposed")
AREAS_FILE = "areas.md"
INDEX_FILE = "README.md"

DECIDE_BUDGETS: dict[str, int] = {
    "slug": 60,
    "subject": 200,
    "context": 600,
    "text": 1500,
    "driver": 250,
    "drivers_max": 6,
    "candidate_text": 200,
    "candidate_why": 300,
    "candidate_reopen": 150,
    "candidates_max": 8,
    "consequence": 250,
    "consequences_max": 6,
    "area": 40,
    "area_description": 200,
}

SPLIT_FIX = "Shorten it, or split it into separate decisions. Nothing is truncated or summarised for you."

_SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_ID_RE = re.compile(r"^D-(\d+)$")
_SUPERSEDED_RE = re.compile(r"^superseded by D-(\d+)$")
_FILE_RE = re.compile(r"^D-(\d+)-([a-z0-9]+(?:-[a-z0-9]+)*)\.md$")
_CHOSEN_RE = re.compile(r'^Chosen option: "(.+?)"')
_TITLE_ID_RE = re.compile(r"^D-\d+: ")
_AREA_LINE_RE = re.compile(r"^- ([a-z0-9]+(?:-[a-z0-9]+)*): (.+)$")
# Free text must not pass for the file's structure. A line that would read as a heading, or an
# outcome whose first line reads as the chosen-option line, is written with one more leading
# backslash and read back with one fewer, so every text survives the round trip.
_HEADING_LIKE = re.compile(r"^\\*#")
_HEADING_ESCAPED = re.compile(r"^\\+#")
_CHOSEN_LIKE = re.compile(r"^\\*Chosen option: ")
_CHOSEN_ESCAPED = re.compile(r"^\\+Chosen option: ")


def _today() -> str:
    # timezone.utc, not datetime.UTC (3.11+): this file runs under whatever python3 the host has.
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")  # noqa: UP017


def _maker() -> str:
    return os.environ.get("PSTR_PERSON") or getpass.getuser()


def _check_len(name: str, value: Any, cap: int) -> None:
    if value is None:
        return
    if not isinstance(value, str):
        raise Refusal("INVALID_ARGUMENT", f"{name} must be text, not {type(value).__name__}.", f"Send {name} as a string.")
    n = len(value)
    if n > cap:
        raise Refusal(
            "OVER_BUDGET",
            f"{name} is {n} characters; the cap is {cap}, so it is {n - cap} over.",
            SPLIT_FIX,
            {"field": name, "length": n, "cap": cap, "excess": n - cap},
        )


def _require_text(name: str, value: Any, cap: int, *, single_line: bool = False) -> str:
    if not isinstance(value, str) or not value.strip():
        raise Refusal("MISSING_FIELD", f"{name} is required and must be non-empty text.", f"Send {name}.")
    text = value.strip()
    if single_line and ("\n" in text or "\r" in text):
        raise Refusal("INVALID_ARGUMENT", f"{name} must be a single line.", f"Put the one-line text in {name} and details in text.")
    _check_len(name, text, cap)
    return text


def _validate_slug(slug: Any, cap: int) -> str:
    s = _require_text("slug", slug, cap, single_line=True)
    if not _SLUG_RE.fullmatch(s):
        raise Refusal(
            "INVALID_SLUG",
            f"slug {s!r} must be lowercase ASCII letters, digits and hyphens.",
            "Use a short kebab-case slug such as 'remove-decide-from-pstr'.",
        )
    return s


def _validate_status(status: Any) -> str:
    if status is None:
        return "accepted"
    if isinstance(status, str):
        s = status.strip()
        if s in DECISION_STATUS:
            return s
        if m := _SUPERSEDED_RE.fullmatch(s):
            return f"superseded by D-{int(m.group(1)):03d}"
    raise Refusal(
        "INVALID_STATUS",
        f"status must be one of {', '.join(DECISION_STATUS)} or 'superseded by D-NNN'; got {status!r}.",
        "Use accepted, proposed, rejected, deprecated, or 'superseded by D-001'.",
    )


def _validate_strings(name: str, values: Any, cap: int, max_items: int) -> list[str]:
    if values is None:
        return []
    if not isinstance(values, list):
        raise Refusal("INVALID_ARGUMENT", f"{name} must be a list.", f"Send {name} as a JSON list of strings.")
    if len(values) > max_items:
        raise Refusal(
            "OVER_BUDGET",
            f"{name} has {len(values)} entries; the cap is {max_items}.",
            SPLIT_FIX,
        )
    return [_require_text(f"{name}[{i}]", v, cap, single_line=True) for i, v in enumerate(values)]


def _validate_candidates(cands: Any, budgets: dict[str, int]) -> list[dict[str, Any]]:
    if cands is None:
        return []
    if not isinstance(cands, list):
        raise Refusal("INVALID_ARGUMENT", "candidates must be a list.", "Send candidates as a JSON list.")
    if len(cands) > budgets["candidates_max"]:
        raise Refusal(
            "OVER_BUDGET",
            f"candidates has {len(cands)} entries; the cap is {budgets['candidates_max']}.",
            SPLIT_FIX,
        )
    out: list[dict[str, Any]] = []
    chosen = 0
    seen: dict[str, str] = {}
    for i, c in enumerate(cands):
        if isinstance(c, str):
            c = {"text": c}
        if not isinstance(c, dict):
            raise Refusal("INVALID_ARGUMENT", f"candidates[{i}] must be an object.", "Send {text, status?, why?, reopen?}.")
        label = c.get("id") or f"c{i + 1}"
        text = _require_text(f"candidates[{label}].text", c.get("text"), budgets["candidate_text"], single_line=True)
        # The file names an option by its text, so two options with one text read back as one.
        if text in seen:
            raise Refusal(
                "DUPLICATE_OPTION",
                f"candidates {seen[text]} and {label} are both {text!r}.",
                "Give each option its own text; one option has one status.",
            )
        seen[text] = label
        status = c.get("status") or "open"
        if status not in CANDIDATE_STATUS:
            raise Refusal(
                "INVALID_ARGUMENT",
                f"candidates[{label}].status must be one of {', '.join(CANDIDATE_STATUS)}; got {status!r}.",
                "Use chosen, rejected, deferred or open.",
            )
        if status == "chosen":
            chosen += 1
        item: dict[str, Any] = {"text": text, "status": status}
        if status in ("rejected", "deferred"):
            why = c.get("why")
            reopen = c.get("reopen")
            if not isinstance(why, str) or not why.strip() or not isinstance(reopen, str) or not reopen.strip():
                raise Refusal(
                    "CANDIDATE_NEEDS_WHY",
                    f"candidate {label} is {status} but lacks why or reopen.",
                    "Say why it was not chosen and when it may reopen (or 'never').",
                )
            item["why"] = _require_text(f"candidates[{label}].why", why, budgets["candidate_why"], single_line=True)
            item["reopen"] = _require_text(f"candidates[{label}].reopen", reopen, budgets["candidate_reopen"], single_line=True)
        else:
            for k in ("why", "reopen"):
                if c.get(k) is not None:
                    item[k] = _require_text(f"candidates[{label}].{k}", c[k], budgets[f"candidate_{k}"], single_line=True)
        out.append(item)
    if chosen > 1:
        raise Refusal(
            "TOO_MANY_CHOSEN",
            f"a decision has at most one chosen candidate; {chosen} are chosen.",
            "Keep one chosen; if two things were decided, write two decisions.",
        )
    return out


def _git_root(cwd: Path) -> Path | None:
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, OSError):
        return None
    return Path(top)


def decisions_dir(cwd: str | Path | None = None) -> Path:
    env = os.environ.get("PSTR_DECISIONS_DIR")
    if env:
        return Path(env).expanduser()
    cwd = Path(cwd or os.getcwd())
    return (_git_root(cwd) or cwd) / "docs" / "decisions"


def _cite_base() -> Path:
    """Where the session's paths start: the repository it runs in, else its working directory."""
    cwd = Path.cwd()
    return (_git_root(cwd) or cwd).resolve()


def _cite(path: Path, base: Path) -> str:
    """The path of a decision file as the session can open it: relative inside base, else absolute."""
    full = path.resolve()
    try:
        return full.relative_to(base).as_posix()
    except ValueError:
        return str(full)


def _scan_existing(directory: Path) -> dict[int, list[tuple[str, Path]]]:
    """Each number with its files. A number has two files when branches that each took it merge."""
    found: dict[int, list[tuple[str, Path]]] = {}
    if not directory.exists():
        return found
    for path in sorted(directory.iterdir()):
        m = _FILE_RE.match(path.name)
        if m and path.is_file():
            found.setdefault(int(m.group(1)), []).append((m.group(2), path))
    return found


def _the_file(existing: dict[int, list[tuple[str, Path]]], id: Any, target_dir: Path, fix: str) -> tuple[int, str, Path]:
    m = _ID_RE.match(id.strip()) if isinstance(id, str) else None
    if not m:
        raise Refusal("INVALID_ID", f"{id!r} is not a decision id.", f"Use D-001 (or {fix}).")
    num = int(m.group(1))
    files = existing.get(num)
    if not files:
        raise Refusal(
            "UNKNOWN_DECISION",
            f"D-{num:03d} does not exist in {target_dir}.",
            f"Call decisions with no id to see existing decisions, or {fix}.",
        )
    if len(files) > 1:
        names = " and ".join(path.name for _, path in files)
        raise Refusal(
            "DUPLICATE_DECISION",
            f"D-{num:03d} is {names}: branches that each took the number were merged.",
            f"Ask a person to renumber one of them in Git to D-{max(existing) + 1:03d}, its file name and its title; "
            "until then neither can be read or updated by id.",
        )
    slug, path = files[0]
    return num, slug, path


# ---- areas: the list people keep ---------------------------------------------------------


def read_areas(directory: Path) -> dict[str, str]:
    """Each area people keep, with what it covers, in the order they added them."""
    path = directory / AREAS_FILE
    if not path.exists():
        return {}
    found: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if m := _AREA_LINE_RE.match(line):
            found[m.group(1)] = m.group(2).strip()
    return found


def _write_areas(directory: Path, areas: dict[str, str]) -> None:
    lines = [
        "# Areas",
        "",
        "People keep this list with `decide.py area add`, `rename` and `remove`. Each decision names one of these.",
        "",
        *(f"- {name}: {what}" for name, what in areas.items()),
    ]
    directory.mkdir(parents=True, exist_ok=True)
    (directory / AREAS_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _validate_area_name(name: Any, cap: int) -> str:
    clean = _require_text("area", name, cap, single_line=True)
    if not _SLUG_RE.fullmatch(clean):
        raise Refusal("INVALID_AREA", f"area {clean!r} must be lowercase ASCII letters, digits and hyphens.", "Use a short kebab-case name such as 'store'.")
    return clean


def _known_area(name: Any, areas: dict[str, str], cap: int) -> str:
    clean = _require_text("area", name, cap, single_line=True)
    if clean not in areas:
        raise Refusal(
            "UNKNOWN_AREA",
            f"area {clean!r} is not in {AREAS_FILE}; the areas are: {', '.join(areas) or 'none yet'}.",
            'Pick one of the areas, or ask a person to add one with `decide.py area add <name> "<what it covers>"`.',
            {"areas": list(areas)},
        )
    return clean


# ---- MADR Full mechanical renderer & parser ----------------------------------------------


def _escape(block: str) -> str:
    lines = block.split("\n")
    for i, line in enumerate(lines):
        if _HEADING_LIKE.match(line) or (i == 0 and _CHOSEN_LIKE.match(line)):
            lines[i] = "\\" + line
    return "\n".join(lines)


def _unescape(block: str) -> str:
    lines = block.split("\n")
    for i, line in enumerate(lines):
        if _HEADING_ESCAPED.match(line) or (i == 0 and _CHOSEN_ESCAPED.match(line)):
            lines[i] = line[1:]
    return "\n".join(lines)


def render_madr(
    *,
    did: str,
    status: str,
    date: str,
    makers: str,
    subject: str,
    context: str | None,
    drivers: list[str],
    text: str,
    candidates: list[dict[str, Any]],
    consequences: list[str],
    area: str | None = None,
) -> str:
    # A file written before areas has no area line, and keeps none until it is given an area.
    lines = [
        "---",
        f"status: {status}",
        f"date: {date}",
        f"decision-makers: {makers}",
        *([f"area: {area}"] if area else []),
        "---",
        "",
        f"# {did}: {subject}",
        "",
        "## Context and Problem Statement",
        "",
        _escape(context if context else subject),
    ]
    if drivers:
        lines.extend(["", "## Decision Drivers", ""])
        for d in drivers:
            lines.append(f"* {d}")
    if candidates:
        lines.extend(["", "## Considered Options", ""])
        for c in candidates:
            lines.append(f"* {c['text']}")
    lines.extend(["", "## Decision Outcome", ""])
    chosen = next((c for c in candidates if c["status"] == "chosen"), None)
    if chosen:
        clause = f", because {chosen['why']}." if chosen.get("why") else "."
        lines.extend([f'Chosen option: "{chosen["text"]}"{clause}', ""])
    lines.append(_escape(text))
    if consequences:
        lines.extend(["", "### Consequences", ""])
        for item in consequences:
            lines.append(f"* {item}")
    if candidates:
        lines.extend(["", "## Pros and Cons of the Options"])
        for c in candidates:
            lines.extend(["", f"### {c['text']}", "", f"* Status: {c['status']}"])
            if c.get("why"):
                prefix = "Good, because" if c["status"] == "chosen" else "Bad, because"
                lines.append(f"* {prefix} {c['why']}")
            if c.get("reopen"):
                lines.append(f"* Reopen: {c['reopen']}")
    return "\n".join(lines) + "\n"


def parse_madr(content: str, *, did: str, slug: str, path: str) -> dict[str, Any]:
    """Parse a MADR file back into the compact IR: exactly for a file decide wrote, and for one people
    edited, the options, the chosen one and the reasons the IR can hold."""
    status, date, makers, area = "accepted", "", "", None
    body = content
    if content.startswith("---\n"):
        end = content.find("\n---\n", 4)
        if end != -1:
            for line in content[4:end].splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    k, v = k.strip(), v.strip()
                    if k == "status":
                        status = v
                    elif k == "date":
                        date = v
                    elif k == "decision-makers":
                        makers = v
                    elif k == "area":
                        area = v or None
            body = content[end + 5 :].lstrip("\n")

    subject = ""
    sections: dict[str, str] = {}
    current_sec: str | None = None
    buf: list[str] = []
    for line in body.splitlines():
        if line.startswith("# ") and not subject:
            heading = line[2:].strip()
            subject = _TITLE_ID_RE.sub("", heading, count=1)
            continue
        if line.startswith("## "):
            if current_sec is not None:
                sections[current_sec] = "\n".join(buf).strip()
            current_sec = line[3:].strip()
            buf = []
            continue
        if current_sec is not None:
            buf.append(line)
    if current_sec is not None:
        sections[current_sec] = "\n".join(buf).strip()

    context = _unescape(sections.get("Context and Problem Statement", ""))
    drivers = [line[2:].strip() for line in sections.get("Decision Drivers", "").splitlines() if line.startswith("* ")]

    outcome_raw = sections.get("Decision Outcome", "")
    if "\n### Consequences\n" in outcome_raw:
        outcome_part, cons_part = outcome_raw.split("\n### Consequences\n", 1)
    elif outcome_raw.startswith("### Consequences\n"):
        outcome_part, cons_part = "", outcome_raw[len("### Consequences\n") :]
    else:
        outcome_part, cons_part = outcome_raw, ""
    outcome_lines = outcome_part.strip().splitlines()
    chosen_line = None
    if outcome_lines and outcome_lines[0].startswith("Chosen option: "):
        chosen_line = outcome_lines[0].strip()
        outcome_lines = outcome_lines[1:]
        if outcome_lines and not outcome_lines[0].strip():
            outcome_lines = outcome_lines[1:]
    text = _unescape("\n".join(outcome_lines).strip())
    consequences = [line[2:].strip() for line in cons_part.splitlines() if line.startswith("* ")]

    # The options: Considered Options gives the list and its order, Pros and Cons the details.
    def option(text: str) -> dict[str, Any]:
        return by_text.setdefault(text, {"text": text, "status": "open", "good": [], "bad": []})

    by_text: dict[str, dict[str, Any]] = {}
    for line in sections.get("Considered Options", "").splitlines():
        if line.startswith("* ") and line[2:].strip():
            option(line[2:].strip())
    for blk in re.split(r"(?m)^### ", sections.get("Pros and Cons of the Options", ""))[1:]:
        blk_lines = blk.strip().splitlines()
        if not blk_lines:
            continue
        citem = option(blk_lines[0].strip())
        for bl in blk_lines[1:]:
            if bl.startswith("* Status: "):
                citem["status"] = bl[len("* Status: ") :].strip()
            elif bl.startswith("* Good, because "):
                citem["good"].append(bl[len("* Good, because ") :].strip())
            elif bl.startswith("* Bad, because "):
                citem["bad"].append(bl[len("* Bad, because ") :].strip())
            elif bl.startswith("* Reopen: "):
                citem["reopen"] = bl[len("* Reopen: ") :].strip()
    # A file people wrote names the chosen option only in the outcome line.
    if chosen_line and not any(c["status"] == "chosen" for c in by_text.values()):
        name = next((t for t in by_text if chosen_line.startswith(f'Chosen option: "{t}"')), None)
        if name is None and (m := _CHOSEN_RE.match(chosen_line)):
            name = m.group(1)
        if name is not None and (citem := option(name))["status"] == "open":
            citem["status"] = "chosen"
            rest = chosen_line[len(f'Chosen option: "{name}"') :]
            if rest.startswith(", because ") and not citem["good"]:
                citem["good"].append(rest[len(", because ") :].rstrip(".").strip())
    candidates: list[dict[str, Any]] = []
    for c in by_text.values():
        item: dict[str, Any] = {"text": c["text"], "status": c["status"]}
        # decide writes a chosen option's reason as Good and any other option's as Bad.
        why = "; ".join(c["good"] if c["status"] == "chosen" else c["bad"])
        if why:
            item["why"] = why
        if c.get("reopen"):
            item["reopen"] = c["reopen"]
        candidates.append(item)

    out: dict[str, Any] = {
        "id": did,
        "slug": slug,
        "path": path,
        "status": status,
        "date": date,
        "decision_makers": makers,
        "area": area,
        "subject": subject,
        "context": context,
        "text": text,
        "drivers": drivers,
        "candidates": candidates,
        "consequences": consequences,
    }
    return out


def _render_record(rec: dict[str, Any], *, area: str | None = None) -> str:
    """The file decide writes for a parsed record, with its area replaced when one is given."""
    return render_madr(
        did=rec["id"],
        status=rec["status"],
        date=rec["date"],
        makers=rec["decision_makers"],
        subject=rec["subject"],
        context=rec["context"] if rec["context"] != rec["subject"] else None,
        drivers=rec["drivers"],
        text=rec["text"],
        candidates=rec["candidates"],
        consequences=rec["consequences"],
        area=area or rec["area"],
    )


def _refuse_hand_edits(original: str, rec: dict[str, Any]) -> None:
    """An update rewrites the whole file from what decide can carry. A file decide would not write
    the same way holds a person's edit that the rewrite would lose, so the update stops there."""
    again = _render_record(rec)
    have = original.replace("\r\n", "\n").rstrip("\n").split("\n")
    want = again.rstrip("\n").split("\n")
    if have == want:
        return
    n = next((i for i, (a, b) in enumerate(zip(have, want)) if a != b), min(len(have), len(want)))
    while n < len(have) - 1 and not have[n].strip():
        n += 1
    line = have[n] if n < len(have) else "(the end of the file)"
    raise Refusal(
        "HAND_EDITED",
        f"{rec['id']} holds an edit decide does not write, first at line {n + 1}: {line[:120]!r}. "
        "An update rewrites the whole file and would lose it.",
        "Ask a person to fold the edit into the decision's text or context in Git, or to remove it; then update again.",
    )


def decision_brief(rec: dict[str, Any]) -> dict[str, Any]:
    """The compact key points of one decision for an agent."""
    out: dict[str, Any] = {
        "id": rec["id"],
        "status": rec["status"],
        "subject": rec["subject"],
        "text": rec["text"],
    }
    chosen = next((c["text"] for c in rec["candidates"] if c.get("status") == "chosen"), None)
    if chosen:
        out["chosen"] = chosen
    alts = [c for c in rec["candidates"] if c.get("status") in ("rejected", "deferred", "open")]
    if alts:
        out["alternatives"] = alts
    if rec.get("consequences"):
        out["consequences"] = rec["consequences"]
    return out


# ---- operations --------------------------------------------------------------------------


def write_decision(
    *,
    subject: Any,
    text: Any,
    context: Any = None,
    drivers: Any = None,
    slug: Any = None,
    id: Any = None,
    status: Any = None,
    candidates: Any = None,
    consequences: Any = None,
    area: Any = None,
    directory: str | Path | None = None,
    budgets: dict[str, int] | None = None,
    date: str | None = None,
    makers: str | None = None,
) -> dict[str, Any]:
    b = {**DECIDE_BUDGETS, **(budgets or {})}
    clean_subject = _require_text("subject", subject, b["subject"], single_line=True)
    clean_context = _require_text("context", context, b["context"]) if context is not None else None
    clean_text = _require_text("text", text, b["text"])
    clean_status = _validate_status(status)
    clean_drivers = _validate_strings("drivers", drivers, b["driver"], b["drivers_max"])
    clean_candidates = _validate_candidates(candidates, b)
    clean_consequences = _validate_strings("consequences", consequences, b["consequence"], b["consequences_max"])
    maker_list = [makers] if makers else [_maker()]

    target_dir = Path(directory) if directory is not None else decisions_dir()
    existing = _scan_existing(target_dir)
    areas = read_areas(target_dir)
    clean_area = _known_area(area, areas, b["area"]) if area is not None else None

    old_path: Path | None = None
    if id is not None:
        num, old_slug, old_path = _the_file(existing, id, target_dir, "omit id to create a new decision")
        clean_slug = _validate_slug(slug, b["slug"]) if slug is not None else old_slug
        original = old_path.read_text(encoding="utf-8")
        prev = parse_madr(original, did=f"D-{num:03d}", slug=old_slug, path=str(old_path))
        _refuse_hand_edits(original, prev)
        # What the call leaves out stays as the file has it.
        if context is None and prev["context"] and prev["context"] != prev["subject"]:
            clean_context = prev["context"]
        if status is None:
            clean_status = prev["status"]
        if drivers is None:
            clean_drivers = prev["drivers"]
        if candidates is None:
            clean_candidates = prev["candidates"]
        if consequences is None:
            clean_consequences = prev["consequences"]
        if area is None:
            clean_area = prev["area"]
        if not makers:
            had = [x.strip() for x in prev["decision_makers"].split(",") if x.strip()]
            maker_list = had + [x for x in maker_list if x not in had]
        updated = True
    else:
        clean_slug = _validate_slug(slug, b["slug"])
        clean_area = _known_area(area, areas, b["area"])
        num = max(existing, default=0) + 1
        updated = False

    did = f"D-{num:03d}"
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{did}-{clean_slug}.md"
    markdown = render_madr(
        did=did,
        status=clean_status,
        date=date or _today(),
        makers=", ".join(maker_list),
        subject=clean_subject,
        context=clean_context,
        drivers=clean_drivers,
        text=clean_text,
        candidates=clean_candidates,
        consequences=clean_consequences,
        area=clean_area,
    )
    path.write_text(markdown, encoding="utf-8")
    if old_path is not None and old_path != path and old_path.exists():
        old_path.unlink()
    write_index(target_dir)
    return {"result": "ok", "id": did, "path": _cite(path, _cite_base()), "updated": updated}


def _records(directory: Path, existing: dict[int, list[tuple[str, Path]]], cite: Any) -> list[dict[str, Any]]:
    """Every decision file parsed, in number order; a number two branches took gives two records."""
    out = []
    for num in sorted(existing):
        for slug, path in existing[num]:
            rec = parse_madr(path.read_text(encoding="utf-8"), did=f"D-{num:03d}", slug=slug, path=cite(path))
            rec["shared_number"] = len(existing[num]) > 1
            out.append(rec)
    return out


def read_decisions(
    *,
    id: Any = None,
    area: Any = None,
    directory: str | Path | None = None,
) -> dict[str, Any]:
    target_dir = Path(directory) if directory is not None else decisions_dir()
    existing = _scan_existing(target_dir)
    if id is not None:
        num, slug, path = _the_file(existing, id, target_dir, "omit id to list the decisions in force")
        rec = parse_madr(path.read_text(encoding="utf-8"), did=f"D-{num:03d}", slug=slug, path=_cite(path, _cite_base()))
        return {"result": "ok", "decision": rec}

    areas = read_areas(target_dir)
    wanted = _known_area(area, areas, DECIDE_BUDGETS["area"]) if area is not None else None
    base = _cite_base()
    recs = _records(target_dir, existing, lambda path: _cite(path, base))
    items = []
    for rec in recs:
        if rec["status"] not in IN_FORCE or (wanted and rec["area"] != wanted):
            continue
        if wanted:
            item = decision_brief(rec)
        else:
            item = {"id": rec["id"], **({"area": rec["area"]} if rec["area"] else {}), "status": rec["status"], "subject": rec["subject"]}
        if rec["shared_number"]:
            item["path"] = rec["path"]
        items.append(item)
    out: dict[str, Any] = {"result": "ok"}
    if wanted is None:
        out["areas"] = [{"name": name, "covers": what} for name, what in areas.items()]
    out["decisions"] = items
    duplicates: dict[str, list[str]] = {}
    for rec in recs:
        if rec["shared_number"]:
            duplicates.setdefault(rec["id"], []).append(rec["path"])
    if duplicates:
        out["duplicates"] = duplicates
    return out


# ---- the index people read ---------------------------------------------------------------


def render_index(directory: Path) -> str:
    """Group decisions by area and list reopen criteria for decisions in force."""
    areas = read_areas(directory)
    recs = _records(directory, _scan_existing(directory), lambda path: path.name)
    lines = [
        "# Decisions",
        "",
        f"Generated by pstr-decide from the decision files and {AREAS_FILE}; do not edit it. After a merge conflict here, run `decide.py index`.",
        "",
    ]

    def entry(rec: dict[str, Any], *, show_accepted: bool) -> str:
        status = "" if rec["status"] == "accepted" and not show_accepted else f" ({rec['status']})"
        return f"- [{rec['id']}]({rec['path']}) {rec['subject']}{status}"

    def section(title: str, covers: str, group: list[dict[str, Any]]) -> None:
        live = [r for r in group if r["status"] in IN_FORCE]
        rest = [r for r in group if r["status"] not in IN_FORCE]
        lines.extend([f"## {title}", "", covers, ""])
        lines.extend([entry(r, show_accepted=False) for r in live] or ["No decision in force."])
        if rest:
            lines.extend(["", f"<details><summary>No longer in force ({len(rest)})</summary>", ""])
            lines.extend(entry(r, show_accepted=True) for r in rest)
            lines.extend(["", "</details>"])
        lines.append("")

    for name, covers in areas.items():
        section(name, covers, [r for r in recs if r["area"] == name])
    stray = [r for r in recs if r["area"] not in areas]
    if stray:
        section("Without an area", f"Written before areas, or naming an area that is not in {AREAS_FILE}.", stray)

    reopen_entries = []
    for rec in recs:
        if rec["status"] not in IN_FORCE:
            continue
        criteria = []
        for candidate in rec["candidates"]:
            criterion = candidate.get("reopen")
            if criterion and criterion.casefold() != "never" and candidate["status"] != "chosen":
                criteria.append(f"  - {candidate['text']} — {criterion}")
        if criteria:
            reopen_entries.extend([entry(rec, show_accepted=False), *criteria])
    if reopen_entries:
        lines.extend(["## Reopen criteria", "", *reopen_entries])

    return "\n".join(lines).rstrip("\n") + "\n"


def write_index(directory: Path) -> dict[str, Any]:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / INDEX_FILE
    path.write_text(render_index(directory), encoding="utf-8")
    return {"result": "ok", "path": _cite(path, _cite_base())}


# ---- what people do to areas (decide.py area ...) -----------------------------------------


def area_list(directory: Path) -> dict[str, Any]:
    areas = read_areas(directory)
    recs = _records(directory, _scan_existing(directory), lambda path: path.name)
    listed = []
    for name, covers in areas.items():
        mine = [r for r in recs if r["area"] == name]
        listed.append({"name": name, "covers": covers, "in_force": sum(r["status"] in IN_FORCE for r in mine), "all": len(mine)})
    out: dict[str, Any] = {"result": "ok", "areas": listed}
    stray = [r["id"] for r in recs if r["area"] not in areas]
    if stray:
        out["without_area"] = stray
    return out


def area_add(name: Any, covers: Any, directory: Path) -> dict[str, Any]:
    clean = _validate_area_name(name, DECIDE_BUDGETS["area"])
    what = _require_text("covers", covers, DECIDE_BUDGETS["area_description"], single_line=True)
    areas = read_areas(directory)
    if clean in areas:
        raise Refusal("AREA_EXISTS", f"area {clean!r} is already in {AREAS_FILE}: {areas[clean]}", "Use it, or pick another name.")
    _write_areas(directory, {**areas, clean: what})
    write_index(directory)
    return {"result": "ok", "area": clean}


def area_rename(old: Any, new: Any, directory: Path) -> dict[str, Any]:
    areas = read_areas(directory)
    old = _known_area(old, areas, DECIDE_BUDGETS["area"])
    new = _validate_area_name(new, DECIDE_BUDGETS["area"])
    if new in areas:
        raise Refusal("AREA_EXISTS", f"area {new!r} is already in {AREAS_FILE}.", "Pick a name not in the list.")
    moving = []
    for num, files in _scan_existing(directory).items():
        for slug, path in files:
            original = path.read_text(encoding="utf-8")
            rec = parse_madr(original, did=f"D-{num:03d}", slug=slug, path=path.name)
            if rec["area"] == old:
                moving.append((path, original, rec))
    edited = []
    for path, original, rec in moving:
        try:
            _refuse_hand_edits(original, rec)
        except Refusal:
            edited.append(path.name)
    if edited:
        raise Refusal(
            "HAND_EDITED",
            f"{', '.join(edited)} hold edits decide does not write, so renaming {old!r} would lose them. Nothing was changed.",
            "Ask a person to fold those edits into the decisions' text or context, or remove them; then rename again.",
        )
    # Renaming files an existing decision elsewhere; its date and decision-makers stay.
    for path, _, rec in moving:
        path.write_text(_render_record(rec, area=new), encoding="utf-8")
    _write_areas(directory, {(new if name == old else name): what for name, what in areas.items()})
    write_index(directory)
    return {"result": "ok", "area": new, "moved": sorted(rec["id"] for _, _, rec in moving)}


def area_remove(name: Any, directory: Path) -> dict[str, Any]:
    areas = read_areas(directory)
    clean = _known_area(name, areas, DECIDE_BUDGETS["area"])
    users = [r["id"] for r in _records(directory, _scan_existing(directory), lambda path: path.name) if r["area"] == clean]
    if users:
        raise Refusal(
            "AREA_IN_USE",
            f"area {clean!r} is the area of {', '.join(users)}.",
            "Rename the area, or give those decisions another area first.",
            {"decisions": users},
        )
    _write_areas(directory, {n: w for n, w in areas.items() if n != clean})
    write_index(directory)
    return {"result": "ok", "removed": clean}


# ---- zero-dependency MCP stdio server ----------------------------------------------------

DECIDE_SCHEMA: dict[str, Any] = {
    "name": "decide",
    "description": DECIDE_DESCRIPTION,
    "inputSchema": {
        "type": "object",
        "properties": {
            "subject": {"type": "string", "description": "Short one-line title of the problem and solution (max 200 chars)."},
            "context": {"type": "string", "description": "Context and problem statement in 1-3 sentences (max 600 chars)."},
            "text": {"type": "string", "description": "Decision outcome: what is decided and its limits (max 1500 chars)."},
            "slug": {"type": "string", "description": "Kebab-case filename slug (required when creating, optional when updating)."},
            "id": {"type": "string", "description": "Existing decision id (such as D-001) when updating a decision in place."},
            "area": {
                "type": "string",
                "description": "The part of the project the decision belongs to, one of the areas decisions lists (required when creating). People keep that list.",
            },
            "status": {
                "type": "string",
                "description": "Decision status: accepted (the default for a new decision), proposed, rejected, deprecated, or 'superseded by D-NNN'.",
            },
            "drivers": {
                "type": "array",
                "description": "Optional list of decision drivers or constraints (up to 6 strings, max 250 chars each).",
                "items": {"type": "string"},
            },
            "candidates": {
                "type": "array",
                "description": "Optional list of considered options (0..8). Rejected or deferred options require why and reopen.",
                "items": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string"},
                        "status": {"type": "string", "enum": list(CANDIDATE_STATUS)},
                        "why": {"type": "string"},
                        "reopen": {"type": "string"},
                    },
                    "required": ["text"],
                },
            },
            "consequences": {
                "type": "array",
                "description": "Optional list of consequences (up to 6 strings, max 250 chars each).",
                "items": {"type": "string"},
            },
        },
        "required": ["subject", "text"],
    },
}

DECISIONS_SCHEMA: dict[str, Any] = {
    "name": "decisions",
    "description": DECISIONS_DESCRIPTION,
    "inputSchema": {
        "type": "object",
        "properties": {
            "id": {"type": "string", "description": "A decision id (such as D-001) for that decision in full."},
            "area": {"type": "string", "description": "An area, for the key points of its decisions in force."},
        },
    },
}


def call_tool(name: str, arguments: dict[str, Any], directory: str | Path | None = None) -> dict[str, Any]:
    try:
        if name == "decide":
            return write_decision(
                subject=arguments.get("subject"),
                context=arguments.get("context"),
                text=arguments.get("text"),
                drivers=arguments.get("drivers"),
                slug=arguments.get("slug"),
                id=arguments.get("id"),
                status=arguments.get("status"),
                candidates=arguments.get("candidates"),
                consequences=arguments.get("consequences"),
                area=arguments.get("area"),
                directory=directory,
            )
        if name == "decisions":
            return read_decisions(id=arguments.get("id"), area=arguments.get("area"), directory=directory)
        raise Refusal("UNKNOWN_TOOL", f"unknown tool {name!r}.", "Use decide or decisions.")
    except Refusal as r:
        return r.to_dict()


def _rpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def handle_rpc(msg: Any, directory: str | Path | None = None) -> dict[str, Any] | None:
    if not isinstance(msg, dict):
        return _rpc_error(None, -32600, "a request is one JSON object; batches are not supported.")
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}
    if req_id is None:
        return None
    if not isinstance(params, dict):
        return _rpc_error(req_id, -32602, "params must be an object.")
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": params.get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "pstr-decide", "version": VERSION},
                "instructions": DECIDE_TRIGGER,
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": [DECIDE_SCHEMA, DECISIONS_SCHEMA]}}
    if method == "tools/call":
        name = params.get("name")
        if name not in ("decide", "decisions"):
            return _rpc_error(req_id, -32602, f"unknown tool {name!r}")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            return _rpc_error(req_id, -32602, "arguments must be an object.")
        try:
            out, failed = call_tool(name, arguments, directory=directory), False
        except Exception as e:  # noqa: BLE001 -- an unreadable file, a failed write: say so, keep serving
            out, failed = {"result": "error", "message": f"{type(e).__name__}: {e}"}, True
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}], "isError": failed},
        }
    return _rpc_error(req_id, -32601, f"method not found: {method}")


def _utf8_stdio() -> None:
    # MCP stdio is UTF-8 whatever the locale says, and so is what the commands print.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def serve_stdio(directory: str | Path | None = None) -> int:
    _utf8_stdio()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        try:
            resp = handle_rpc(msg, directory=directory)
        except Exception as e:  # noqa: BLE001 -- one bad request must not end the server
            req_id = msg.get("id") if isinstance(msg, dict) else None
            resp = _rpc_error(req_id, -32603, f"{type(e).__name__}: {e}") if req_id is not None else None
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="pstr-decide",
        description="Local MCP server for structured design decisions in docs/decisions/. With no command it serves MCP on stdio.",
    )
    p.add_argument("--dir", default=None, help="decisions directory (default: $PSTR_DECISIONS_DIR or <repo>/docs/decisions)")
    p.add_argument("--version", action="version", version=f"pstr-decide {VERSION}")
    sub = p.add_subparsers(dest="cmd")
    a = sub.add_parser("area", help="the areas people keep: list, add, rename, remove")
    acts = a.add_subparsers(dest="action", required=True)
    acts.add_parser("list", help="each area, what it covers, and its decisions in force and in all")
    add = acts.add_parser("add", help="add an area")
    add.add_argument("name", help="kebab-case, such as store")
    add.add_argument("covers", help="one line: the part of the project it covers")
    ren = acts.add_parser("rename", help="rename an area and move its decisions with it")
    ren.add_argument("old")
    ren.add_argument("new")
    rem = acts.add_parser("remove", help="remove an area no decision names")
    rem.add_argument("name")
    sub.add_parser("index", help=f"regenerate {INDEX_FILE} from the decision files and {AREAS_FILE}")
    args = p.parse_args(argv)
    if args.cmd is None:
        return serve_stdio(directory=args.dir)
    _utf8_stdio()
    directory = Path(args.dir) if args.dir else decisions_dir()
    try:
        if args.cmd == "index":
            out = write_index(directory)
        elif args.action == "list":
            out = area_list(directory)
        elif args.action == "add":
            out = area_add(args.name, args.covers, directory)
        elif args.action == "rename":
            out = area_rename(args.old, args.new, directory)
        else:
            out = area_remove(args.name, directory)
    except Refusal as r:
        print(json.dumps(r.to_dict(), ensure_ascii=False, indent=2), file=sys.stderr)
        return 2
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
