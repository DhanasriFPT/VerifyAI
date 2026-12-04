"""Engine/session management and tenant context for PostgreSQL row-level security.

Every transaction runs with ``app.org_id`` / ``app.user_id`` set via ``set_config(..., true)``
(transaction-local). RLS policies read ``app.org_id``; when it is unset, tenant tables return
no rows (fail closed).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

from fastapi import Depends, Request
from sqlalchemy import Connection, Engine, create_engine, event, text
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker

ORG_KEY = "org_id"
USER_KEY = "user_id"


def build_engine(url: str) -> Engine:
    return create_engine(
        # Error texts must not quote values (names, chat messages, ...) in a log.
        url, pool_pre_ping=True, pool_size=5, max_overflow=10, hide_parameters=True
    )


def build_sessionmaker(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


_SET_CONTEXT = text(
    "SELECT set_config('app.org_id', :org, true), set_config('app.user_id', :usr, true)"
)


def _context_params(session: Session) -> dict[str, str]:
    org = session.info.get(ORG_KEY)
    user = session.info.get(USER_KEY)
    return {"org": str(org) if org else "", "usr": str(user) if user else ""}


@event.listens_for(Session, "after_begin")
def _on_begin(session: Session, transaction: SessionTransaction, connection: Connection) -> None:
    # Re-apply tenant context at the start of every transaction (set_config is tx-local).
    if session.info.get(ORG_KEY) is not None:
        connection.execute(_SET_CONTEXT, _context_params(session))


def set_tenant_context(
    session: Session, org_id: uuid.UUID | None, user_id: uuid.UUID | None
) -> None:
    session.info[ORG_KEY] = org_id
    session.info[USER_KEY] = user_id
    session.execute(_SET_CONTEXT, _context_params(session))


def get_db(request: Request) -> Iterator[Session]:
    """One session and one transaction per request; commit on success, rollback on error."""
    factory: sessionmaker[Session] = request.app.state.sessionmaker
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def commit_before_response(db: Session = Depends(get_db)) -> Iterator[None]:
    """Commit the request's session before the response is sent.

    FastAPI runs the teardown of request-scoped dependencies (get_db's commit) after the
    response has gone out, so a caller - Zoho in particular - could be told "done" for a change
    that is then not saved. Declared with scope="function", this teardown runs first, on the
    same (cached) session; when the endpoint raises, nothing is committed here."""
    yield
    db.commit()
