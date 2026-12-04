"""From a guide's text to searchable parts.

A guide is plain text with ``## `` headings. Each heading starts a new part; a long section is
split between sentences. Starter guides are Markdown files with a short header.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from verifyai.ai.language_policy import find_violations

STARTER_DIR = Path(__file__).parent / "starter"
MAX_CHUNK = 450
AUDIENCES = ("CANDIDATE", "HR", "ANALYST", "AUDITOR", "ADMIN")


class GuideError(ValueError):
    """A message that is safe to show."""


@dataclass(frozen=True)
class Guide:
    key: str
    title: str
    category: str
    audiences: tuple[str, ...]
    body: str

    @property
    def sha256(self) -> str:
        content = [self.title, self.category, sorted(self.audiences), self.body]
        return hashlib.sha256(json.dumps(content).encode()).hexdigest()


@dataclass(frozen=True)
class Part:
    heading: str
    text: str


def make_key(title: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:80]
    if not key:
        raise GuideError("The title needs letters or digits.")
    return key


def _split(text: str) -> list[str]:
    out, current = [], ""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        for piece in [sentence[i : i + MAX_CHUNK] for i in range(0, len(sentence), MAX_CHUNK)]:
            if current and len(current) + 1 + len(piece) > MAX_CHUNK:
                out.append(current)
                current = ""
            current = f"{current} {piece}".strip()
    return [*out, current] if current else out


def parts(guide: Guide) -> list[Part]:
    out: list[Part] = []
    heading, lines = guide.title, list[str]()

    def flush() -> None:
        out.extend(Part(heading, t) for t in _split(" ".join(" ".join(lines).split())))
        lines.clear()

    for line in guide.body.splitlines():
        if line.startswith("## "):
            flush()
            heading = line[3:].strip()[:160]
        else:
            lines.append(line.lstrip("-* "))
    flush()
    return out


def check(guide: Guide) -> None:
    if not guide.audiences or not set(guide.audiences) <= set(AUDIENCES):
        raise GuideError("Choose who may read the guide.")
    if not parts(guide):
        raise GuideError("The guide is empty.")
    for text in (guide.title, guide.category, guide.body):
        found = find_violations(text)
        if found:
            words = ", ".join(sorted({v.match for v in found}))
            raise GuideError(f"Use neutral wording. Not allowed here: {words}.")


def read_starter(path: Path) -> Guide:
    head, _, body = path.read_text(encoding="utf-8").replace("\r\n", "\n").partition("\n\n")
    meta = dict(line.split(": ", 1) for line in head.splitlines())
    guide = Guide(
        key=path.stem,
        title=meta["title"],
        category=meta["category"],
        audiences=tuple(a.strip() for a in meta["audiences"].split(",")),
        body=body.strip(),
    )
    check(guide)
    return guide


def starter_guides() -> list[Guide]:
    return [read_starter(p) for p in sorted(STARTER_DIR.glob("*.md"))]
