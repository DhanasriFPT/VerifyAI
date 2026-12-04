"""Last check of every factual reply before it is stored and shown."""

from __future__ import annotations

from verifyai.ai.language_policy import find_violations
from verifyai.modules.chat.schemas import Reply


class UnsupportedReplyError(Exception):
    pass


def check_reply(reply: Reply) -> Reply:
    """Every fact must point to a source the reply cites, and the wording must stay neutral."""
    sources = {(c.source_type, c.source_id) for c in reply.citations}
    if any((f.source_type, f.source_id) not in sources for f in reply.facts):
        raise UnsupportedReplyError("a fact has no cited source")
    if any((d.source_type, d.source_id) not in sources for d in reply.discrepancies):
        raise UnsupportedReplyError("a difference has no cited source")
    ids = {c.source_id for c in reply.citations}
    if any(not ids.issuperset(e.source_ids) for e in reply.explanations):
        raise UnsupportedReplyError("an explanation has no cited source")
    prose = [reply.answer, *(f.text for f in reply.facts)]
    prose += [f"{a.label} {a.reason}" for a in reply.suggested_actions]
    prose += [d.explanation for d in reply.discrepancies]
    prose += [e.text for e in reply.explanations]
    if any(find_violations(t) for t in prose):
        raise UnsupportedReplyError("wording is not allowed")
    return reply
