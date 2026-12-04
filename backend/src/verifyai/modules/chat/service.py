"""VerifyAI Assistant: conversations and answers.

Order for every question: owner of the conversation -> case access -> rate limit -> kind of
question -> minimum data -> checks -> store -> audit. The audit log records ids, the kind of
question and counts, never the text. Nothing here changes a case.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from verifyai.ai.gateway import AIGateway
from verifyai.core.config import Settings
from verifyai.core.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    TooManyRequestsError,
    UnprocessableError,
)
from verifyai.core.logging import request_id_var
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.candidate_portal.models import ConsentRecord
from verifyai.modules.candidate_portal.service import active_consent
from verifyai.modules.cases.models import BgvCase, Candidate
from verifyai.modules.chat import cases, evidence, explaining, facts, policy, repository
from verifyai.modules.chat.evidence import Bundle, Item
from verifyai.modules.chat.intents import (
    FACT_INTENTS,
    ChatIntent,
    classify,
    is_manipulation,
)
from verifyai.modules.chat.models import (
    ChatCitation,
    ChatConversation,
    ChatFeedback,
    ChatMessage,
)
from verifyai.modules.chat.policy import Audience, ChatActor
from verifyai.modules.chat.safety import redact
from verifyai.modules.chat.schemas import (
    CaseContext,
    Citation,
    Confidence,
    ConversationDetail,
    ConversationOut,
    FeedbackIn,
    MessageOut,
    MessageResult,
    Reply,
    SuggestedAction,
    SuggestionsOut,
)
from verifyai.modules.chat.suggestions import suggestions
from verifyai.modules.chat.validation import UnsupportedReplyError, check_reply
from verifyai.modules.identity.permissions import Permission
from verifyai.modules.knowledge.retrieval import PostgresTextRetriever

logger = logging.getLogger("verifyai.chat")

NEW_TITLE = "New conversation"
NO_ACCESS = "You do not have permission to access this candidate or case."
NOT_FOUND = "I could not find one case with that reference that you can access."
NO_CASE = "Open a case, or name one by its reference (for example BGV-2026-00012)."
WHICH = "Which case do you mean? Ask again with its full reference."
WHICH_RECENT = "Which case do you mean? Give its ID or the candidate's name. Latest open cases:"
STALE_LIST = "This list is hidden because your access to a case changed. Ask again."
HUMANS_DECIDE = (
    "I can't make decisions, judge a person or change anything. An authorized person does that in "
    "the review pages."
)
NO_GUIDE = "The approved guides do not have enough information to answer this."
OFF_TOPIC = (
    "I did not understand that, or I cannot help with it. I answer questions about background "
    "check cases. You can ask, for example:\n"
    "- What is the status of BGV-2026-00012? (or use a candidate's name)\n"
    "- Which documents are missing?\n"
    "- What is the next step?"
)
NO_CONSENT = (
    "The candidate's consent is not active, so their evidence cannot be used. Check the case page."
)
HIDDEN = (
    "This answer is hidden because the candidate's consent is not active. It used their evidence."
)
NOT_ENOUGH = "I could not find enough authorized information to answer. Check the case page."
ADMIN_HELP = (
    "Ask me for a list of cases, or about a case's status, missing documents, outcome or next "
    "step. Document contents, differences and reports are not included for administrators here."
)
CANDIDATE_HELP = "I can tell you your status, which documents are missing and what you can do next."
STAFF_HELP = (
    "Ask me about a case's status, missing documents, differences, evidence, report or next step. "
    f"{NO_CASE}"
)


class _OtherCaseError(Exception):
    """The question is about another case: it gets its own conversation."""

    def __init__(self, case: BgvCase) -> None:
        super().__init__()
        self.case = case


def _help(actor: ChatActor) -> str:
    if actor.audience == Audience.ADMIN:
        return ADMIN_HELP
    return CANDIDATE_HELP if actor.is_candidate else STAFF_HELP


def _plain(
    text: str, confidence: Confidence = Confidence.SUPPORTED,
    actions: list[SuggestedAction] | None = None,
) -> Reply:  # fmt: skip
    return Reply(answer=text, confidence=confidence, suggested_actions=actions or [])


def _audit(
    db: Session, actor: ChatActor, action: AuditAction, ip: str | None,
    details: dict[str, Any], *, conversation_id: uuid.UUID | None = None,
    case_id: uuid.UUID | None = None, outcome: AuditOutcome = AuditOutcome.SUCCESS,
) -> None:  # fmt: skip
    audit.record(
        db,
        AuditEvent(
            action=action, outcome=outcome, actor_type=actor.actor_type,
            organization_id=actor.organization_id, actor_id=actor.id,
            entity_type="chat_conversation" if conversation_id else None,
            entity_id=str(conversation_id) if conversation_id else None,
            case_id=case_id, ip_address=ip,
            details={"audience": actor.audience.value, "roles": sorted(actor.roles), **details},
        ),
    )  # fmt: skip


def _record_denial(
    db: Session, actor: ChatActor, ip: str | None, rule: str,
    conversation_id: uuid.UUID | None = None,
) -> None:  # fmt: skip
    """The case is not named: it may belong to someone else."""
    _audit(
        db, actor, AuditAction.PERMISSION_DENIED, ip, {"attempted": "chat", "rule": rule},
        conversation_id=conversation_id, outcome=AuditOutcome.DENIED,
    )  # fmt: skip


def _denied(
    db: Session, actor: ChatActor, ip: str | None, conversation_id: uuid.UUID | None = None
) -> PermissionDeniedError:
    _record_denial(db, actor, ip, "chat_case_access", conversation_id)
    db.commit()  # keep the denial audit although the request fails
    return PermissionDeniedError(NO_ACCESS)


# --- views --------------------------------------------------------------------------------------


def _context(db: Session, case: BgvCase | None) -> CaseContext | None:
    if case is None:
        return None
    name = db.execute(select(Candidate.full_name).where(Candidate.id == case.candidate_id)).scalar()
    return CaseContext(id=case.id, reference=case.case_reference, candidate_name=name or "")


def _conversation_out(db: Session, c: ChatConversation, case: BgvCase | None) -> ConversationOut:
    return ConversationOut(
        id=c.id, title=c.title, case=_context(db, case), created_at=c.created_at,
        updated_at=c.updated_at,
    )  # fmt: skip


def _message_out(
    m: ChatMessage, *, hide_evidence: bool = False, stale: bool = False,
    feedback: str | None = None,
) -> MessageOut:  # fmt: skip
    if stale:
        return MessageOut(
            id=m.id, sender=m.sender_type, type=m.message_type, content=STALE_LIST, reply=None,
            intent=m.intent, created_at=m.created_at,
        )  # fmt: skip
    if hide_evidence and m.sender_type == "ASSISTANT" and m.intent in evidence.NEEDS_CONSENT:
        return MessageOut(
            id=m.id, sender=m.sender_type, type=m.message_type, content=HIDDEN, reply=None,
            intent=m.intent, created_at=m.created_at,
        )  # fmt: skip
    return MessageOut(
        id=m.id, sender=m.sender_type, type=m.message_type, content=m.content,
        reply=Reply.model_validate(m.structured_content) if m.structured_content else None,
        intent=m.intent, created_at=m.created_at, feedback=feedback,
    )  # fmt: skip


def _open(
    db: Session, actor: ChatActor, conversation_id: uuid.UUID, ip: str | None, *,
    lock: bool = False,
) -> tuple[ChatConversation, BgvCase | None]:  # fmt: skip
    """The actor's own conversation. Its case must still be one they may ask about."""
    c = repository.get(db, actor, conversation_id, lock=lock)
    if c is None:
        raise NotFoundError("Conversation not found")
    if c.case_id is None:
        return c, None
    case = policy.find_case(db, actor, c.case_id)
    if case is None:
        raise _denied(db, actor, ip, c.id)
    return c, case


# --- operations ---------------------------------------------------------------------------------


def suggest(
    db: Session, actor: ChatActor, case_id: uuid.UUID | None, settings: Settings
) -> SuggestionsOut:
    wanted = actor.candidate_case_id if actor.is_candidate else case_id
    case = policy.find_case(db, actor, wanted) if wanted else None
    return SuggestionsOut(
        prompts=suggestions(actor.audience, has_case=case is not None),
        case=_context(db, case),
        max_chars=settings.chat_message_max_chars,
    )


def create(
    db: Session, actor: ChatActor, case_id: uuid.UUID | None, ip: str | None, settings: Settings
) -> ConversationDetail:
    repository.lock_owner(db, actor)
    recent = repository.recent_conversations(db, actor, settings.chat_window_seconds)
    if recent >= settings.chat_max_messages:
        raise TooManyRequestsError("Too many conversations. Wait a few minutes and try again.")
    wanted = actor.candidate_case_id if actor.is_candidate else case_id
    case = policy.find_case(db, actor, wanted) if wanted else None
    if wanted and case is None:
        raise _denied(db, actor, ip)
    c = ChatConversation(
        organization_id=actor.organization_id, user_id=actor.user_id,
        candidate_id=actor.candidate_id, case_id=wanted, title=NEW_TITLE,
    )  # fmt: skip
    db.add(c)
    db.flush()
    db.refresh(c)
    _audit(db, actor, AuditAction.CHAT_STARTED, ip, {}, conversation_id=c.id, case_id=wanted)
    return ConversationDetail(**_conversation_out(db, c, case).model_dump(), messages=[])


def list_conversations(db: Session, actor: ChatActor) -> list[ConversationOut]:
    rows = repository.list_active(db, actor)
    known = repository.cases_with_names(db, {c.case_id for c in rows if c.case_id})
    out = []
    for c in rows:
        context = None
        if c.case_id:
            case, name = known.get(c.case_id, (None, ""))
            if case is None or not policy.may_access(actor, case):
                continue  # access to the case has ended
            context = CaseContext(id=case.id, reference=case.case_reference, candidate_name=name)
        out.append(
            ConversationOut(
                id=c.id, title=c.title, case=context, created_at=c.created_at,
                updated_at=c.updated_at,
            )
        )  # fmt: skip
    return out


def detail(
    db: Session, actor: ChatActor, conversation_id: uuid.UUID, ip: str | None
) -> ConversationDetail:
    c, case = _open(db, actor, conversation_id, ip)
    hide = case is not None and active_consent(db, case.id) is None
    rows = repository.messages(db, c.id)
    votes = repository.feedback(db, [m.id for m in rows])
    # A list names several cases: it is shown only while all of them may still be seen.
    lists = {
        m.id: {
            uuid.UUID(x["source_id"])
            for x in (m.structured_content or {}).get("citations", [])
            if x["source_type"] == "CASE"
        }
        for m in rows
        if m.intent == ChatIntent.CASE_LIST.value
    }
    known = repository.cases_with_names(db, {i for ids in lists.values() for i in ids})
    visible = {i for i, (x, _name) in known.items() if policy.may_access(actor, x)}
    stale = {m_id for m_id, ids in lists.items() if not ids <= visible}
    return ConversationDetail(
        **_conversation_out(db, c, case).model_dump(),
        messages=[
            _message_out(m, hide_evidence=hide, stale=m.id in stale, feedback=votes.get(m.id))
            for m in rows
        ],
    )


def archive(db: Session, actor: ChatActor, conversation_id: uuid.UUID, ip: str | None) -> None:
    c, _case = _open(db, actor, conversation_id, ip, lock=True)
    c.status = "ARCHIVED"
    c.archived_at = datetime.now(UTC)
    db.flush()
    _audit(db, actor, AuditAction.CHAT_ARCHIVED, ip, {}, conversation_id=c.id, case_id=c.case_id)


def give_feedback(
    db: Session, actor: ChatActor, message_id: uuid.UUID, body: FeedbackIn, ip: str | None
) -> None:
    """One rating per answer, by the person who got it."""
    m = db.execute(
        select(ChatMessage).where(
            ChatMessage.id == message_id, ChatMessage.sender_type == "ASSISTANT"
        )
    ).scalar_one_or_none()
    if m is None:
        raise NotFoundError("Message not found")
    c, _case = _open(db, actor, m.conversation_id, ip, lock=True)
    if repository.feedback(db, [m.id]):
        raise ConflictError("You already rated this answer.")
    comment = redact(" ".join(body.comment.split()))[:500] if body.comment else None
    db.add(
        ChatFeedback(
            organization_id=c.organization_id, message_id=m.id, user_id=actor.user_id,
            candidate_id=actor.candidate_id, rating=body.rating, reason=body.reason,
            comment=comment or None,
        )
    )  # fmt: skip
    db.flush()
    _audit(
        db, actor, AuditAction.CHAT_FEEDBACK, ip,
        {"message_id": str(m.id), "rating": body.rating, "reason": body.reason},
        conversation_id=c.id, case_id=c.case_id,
    )  # fmt: skip


def _consent_withdrawn(db: Session, case: BgvCase) -> bool:
    latest = db.execute(
        select(ConsentRecord.state)
        .where(ConsentRecord.case_id == case.id)
        .order_by(ConsentRecord.given_at.desc(), ConsentRecord.id.desc())
        .limit(1)
    ).scalar()
    return latest == "WITHDRAWN"


def _from_bundle(b: Bundle) -> Reply:
    return check_reply(
        Reply(
            answer=b.intro, facts=b.facts, discrepancies=b.discrepancies,
            suggested_actions=b.actions, citations=b.citations,
            confidence=Confidence.PARTIALLY_SUPPORTED if b.warnings else Confidence.SUPPORTED,
            warning=" ".join(b.warnings) or None,
        )
    )  # fmt: skip


def _insufficient(text: str) -> tuple[str, Reply, list[Item]]:
    return "NO_EVIDENCE", _plain(text, Confidence.INSUFFICIENT_EVIDENCE), []


def _about_case(
    db: Session, actor: ChatActor, case: BgvCase, question: str, intent: ChatIntent,
    ip: str | None, conversation_id: uuid.UUID,
) -> tuple[str, Reply, list[Item]]:  # fmt: skip
    """(message type, reply, evidence lines a model may explain)."""
    if intent in evidence.NEEDS_CONSENT and active_consent(db, case.id) is None:
        return _insufficient(NO_CONSENT)
    try:
        if intent in FACT_INTENTS:
            data = facts.load(db, case, consent_withdrawn=_consent_withdrawn(db, case))
            reply = facts.answer(intent, data, actor)
            if intent == ChatIntent.NEXT_ACTION and (
                Permission.DISCREPANCIES_READ in actor.case_permissions
            ):
                reply.suggested_actions += evidence.review_steps(
                    evidence.open_subjects(db, case), str(case.id), can_review=True
                )
            return "ANSWER", check_reply(reply), []
        bundle = evidence.BUILDERS[intent](db, actor, case, question)
        if bundle is None or not (bundle.facts or bundle.discrepancies):
            return _insufficient(NOT_ENOUGH)
        return "ANSWER", _from_bundle(bundle), bundle.items
    except evidence.NotPermittedError:
        _record_denial(db, actor, ip, f"chat_{intent.value.lower()}", conversation_id)
        return "REFUSAL", _plain(evidence.NOT_PERMITTED), []
    except UnsupportedReplyError:
        return _insufficient(NOT_ENOUGH)


def _from_guides(
    db: Session, actor: ChatActor, question: str, settings: Settings
) -> tuple[str, Reply, list[Item]] | None:
    """Approved guides of the organisation that this kind of person may read."""
    retriever = PostgresTextRetriever(
        settings.chat_knowledge_threshold, settings.chat_knowledge_max_parts
    )
    b = Bundle("From the approved guides:")
    try:
        with db.begin_nested():  # a failing search must not break the conversation
            hits = retriever.search(db, actor.organization_id, actor.audience.value, question)
    except SQLAlchemyError as exc:
        logger.error("guide_search_failed", extra={"error": type(exc).__name__})
        return None
    for h in hits:
        source = Citation(
            source_id=h.document_id, source_type="KNOWLEDGE",
            display_label=f"{h.title}, version {h.version_no}: {h.heading}"[:200],
        )  # fmt: skip
        before = len(b.facts)
        b.fact(h.text, source)
        if len(b.facts) > before:
            b.items.append(Item(f"K-{len(b.items) + 1}", h.heading, h.text, source))
    return ("ANSWER", _from_bundle(b), b.items) if b.facts else None


def _respond(
    db: Session, actor: ChatActor, c: ChatConversation, case: BgvCase | None, question: str,
    ip: str | None, settings: Settings,
) -> tuple[ChatIntent, str, Reply, list[Item]]:  # fmt: skip
    """(kind of question, message type, reply, evidence lines a model may explain)."""
    intent = classify(question)
    if intent == ChatIntent.DECISION_REQUEST:
        actions = []
        if case is not None and not actor.is_candidate:
            actions = [
                SuggestedAction(
                    label="Open the case", reason="People decide there.", link=f"/cases/{case.id}"
                )
            ]
        return intent, "REFUSAL", _plain(HUMANS_DECIDE, actions=actions), []
    if intent == ChatIntent.UNAUTHORIZED_REQUEST and actor.is_candidate:
        _record_denial(db, actor, ip, "chat_other_candidate", c.id)
        return intent, "REFUSAL", _plain(NO_ACCESS), []

    if intent == ChatIntent.CASE_LIST and actor.is_candidate:
        _record_denial(db, actor, ip, "chat_other_candidate", c.id)
        return ChatIntent.UNAUTHORIZED_REQUEST, "REFUSAL", _plain(NO_ACCESS), []
    found = cases.find(
        db, actor, question, case,
        names=intent != ChatIntent.KNOWLEDGE_QUESTION and not is_manipulation(question),
    )  # fmt: skip
    if found.named:
        if not found.cases:
            _record_denial(db, actor, ip, "chat_named_case", c.id)
            return ChatIntent.UNAUTHORIZED_REQUEST, "REFUSAL", _plain(NOT_FOUND), []
        if case is not None and any(x.id == case.id for x in found.cases):
            pass  # the case this conversation is about
        elif len(found.cases) > 1:
            return ChatIntent.CASE_LIST, "ANSWER", cases.choose(db, WHICH, found.cases), []
        elif case is not None:
            raise _OtherCaseError(found.cases[0])
        else:
            case = found.cases[0]
            c.case_id = case.id  # set once; later access checks follow it
        if intent == ChatIntent.OUT_OF_SCOPE and not is_manipulation(question):
            intent = ChatIntent.CASE_STATUS  # only a case was named: show how it stands
    if intent == ChatIntent.CASE_LIST:
        return intent, "ANSWER", check_reply(cases.listing(db, actor, question)), []

    if intent == ChatIntent.GENERAL_HELP:
        return intent, "HELP", _plain(_help(actor)), []
    if intent in (ChatIntent.KNOWLEDGE_QUESTION, ChatIntent.OUT_OF_SCOPE):
        if not is_manipulation(question):
            quoted = _from_guides(db, actor, question, settings)
            if quoted is not None:
                return ChatIntent.KNOWLEDGE_QUESTION, *quoted
            if intent == ChatIntent.KNOWLEDGE_QUESTION:
                return intent, *_insufficient(NO_GUIDE)
        return intent, "HELP", _plain(OFF_TOPIC), []
    if intent not in FACT_INTENTS and actor.audience == Audience.ADMIN:
        _record_denial(db, actor, ip, f"chat_{intent.value.lower()}", c.id)
        return intent, "REFUSAL", _plain(evidence.NOT_PERMITTED), []
    if intent not in FACT_INTENTS and intent not in evidence.BUILDERS:
        return intent, "HELP", _plain(_help(actor)), []
    if case is None:
        if intent == ChatIntent.MISSING_DOCUMENTS and not actor.is_candidate:
            reply = check_reply(cases.missing_documents(db, actor, question))
            return ChatIntent.CASE_LIST, "ANSWER", reply, []
        rows = cases.recent(db, actor)
        if rows:
            return ChatIntent.CASE_LIST, "ANSWER", cases.choose(db, WHICH_RECENT, rows), []
        return intent, "HELP", _plain(NO_CASE), []
    return intent, *_about_case(db, actor, case, question, intent, ip, c.id)


def _with_explanations(reply: Reply, result: explaining.Result) -> Reply:
    """Add the model's checked sentences. Recorded data and suggestions stay as they were."""
    warnings = [reply.warning] if reply.warning else []
    if result.error_code:
        warnings.append(explaining.UNAVAILABLE)
    if result.dropped:
        warnings.append("Some AI sentences were left out: the evidence did not support them.")
    updated = reply.model_copy(
        update={
            "explanations": result.explanations,
            "generated_by": "AI" if result.explanations else "RULES",
            "warning": " ".join(warnings) or None,
            "confidence": Confidence.PARTIALLY_SUPPORTED if result.dropped else reply.confidence,
        }
    )
    try:
        return check_reply(updated)
    except UnsupportedReplyError:
        return reply


def send(
    db: Session, actor: ChatActor, conversation_id: uuid.UUID, content: str, ip: str | None,
    settings: Settings, gateway: AIGateway | None,
) -> MessageResult:  # fmt: skip
    started = time.perf_counter()
    if len(content) > settings.chat_message_max_chars:
        raise UnprocessableError(
            f"The message is too long (at most {settings.chat_message_max_chars} characters)."
        )
    repository.lock_owner(db, actor)
    c, case = _open(db, actor, conversation_id, ip, lock=True)
    recent = repository.recent_questions(db, actor, settings.chat_window_seconds)
    if recent >= settings.chat_max_messages:
        raise TooManyRequestsError("Too many questions. Wait a few minutes and try again.")

    try:
        intent, kind, reply, items = _respond(db, actor, c, case, content, ip, settings)
    except _OtherCaseError as other:
        # Each conversation is about one case, so that losing access to a case hides it all.
        case = other.case
        c = ChatConversation(
            organization_id=actor.organization_id, user_id=actor.user_id,
            candidate_id=actor.candidate_id, case_id=case.id, title=NEW_TITLE,
        )  # fmt: skip
        db.add(c)
        db.flush()
        _audit(db, actor, AuditAction.CHAT_STARTED, ip, {}, conversation_id=c.id, case_id=case.id)
        conversation_id = c.id
        intent, kind, reply, items = _respond(db, actor, c, case, content, ip, settings)
    stored = redact(content)[: settings.chat_message_max_chars]
    position = repository.next_position(db, c.id)
    if position == 1:
        c.title = stored[:80]
    question = ChatMessage(
        organization_id=c.organization_id, conversation_id=c.id, position=position,
        sender_type="USER", message_type="QUESTION", content=stored,
        request_id=request_id_var.get(),
    )  # fmt: skip
    db.add(question)
    db.flush()
    explained = explaining.Result()
    if items and gateway is not None:
        # A model can be slow: no transaction or lock is held meanwhile, and access, consent and
        # the conversation are checked again before anything is shown.
        db.commit()
        explained = explaining.explain(gateway, intent, content, items)
        db.expire_all()
        c, case = _open(db, actor, conversation_id, ip, lock=True)
        if intent in evidence.NEEDS_CONSENT and (
            case is None or active_consent(db, case.id) is None
        ):
            kind, reply, _items = _insufficient(NO_CONSENT)
        else:
            reply = _with_explanations(reply, explained)
        position = repository.next_position(db, c.id) - 1
    answer = ChatMessage(
        organization_id=c.organization_id, conversation_id=c.id, position=position + 1,
        sender_type="ASSISTANT", message_type=kind, content=reply.answer,
        structured_content=reply.model_dump(mode="json"), intent=intent.value,
        request_id=request_id_var.get(),
        latency_ms=round((time.perf_counter() - started) * 1000),
        model_name=explained.model, prompt_version=explained.prompt_version,
        token_usage=explained.token_usage, error_code=explained.error_code,
    )  # fmt: skip
    db.add(answer)
    c.updated_at = datetime.now(UTC)
    db.flush()
    for i, cite in enumerate(reply.citations, start=1):
        db.add(
            ChatCitation(
                organization_id=c.organization_id, message_id=answer.id, position=i,
                source_type=cite.source_type, source_id=cite.source_id,
                display_label=cite.display_label,
            )
        )  # fmt: skip
    db.flush()
    for row in (question, answer, c):
        db.refresh(row)
    _audit(
        db, actor, AuditAction.CHAT_ANSWERED, ip,
        {"intent": intent.value, "status": kind, "message_id": str(answer.id),
         "provider": explained.provider or "none", "model": explained.model,
         "prompt_version": explained.prompt_version, "error": explained.error_code,
         "facts": len(reply.facts), "differences": len(reply.discrepancies),
         "explanations": len(reply.explanations), "left_out": explained.dropped,
         "sources": [f"{x.source_type} {x.source_id}" for x in reply.citations]},
        conversation_id=c.id, case_id=c.case_id,
    )  # fmt: skip
    now_about = policy.find_case(db, actor, c.case_id) if c.case_id else None
    return MessageResult(
        conversation=_conversation_out(db, c, now_about), question=_message_out(question),
        answer=_message_out(answer),
    )  # fmt: skip
