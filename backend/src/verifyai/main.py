"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI

from verifyai import __version__
from verifyai.ai.factory import build_ai_provider, build_chat_provider
from verifyai.ai.gateway import AIGateway
from verifyai.ai.mock import MockAIProvider
from verifyai.core.config import Settings, get_settings
from verifyai.core.errors import register_error_handlers
from verifyai.core.logging import configure_logging
from verifyai.core.middleware import RequestContextMiddleware
from verifyai.core.notifications import build_notifier
from verifyai.core.rate_limit import SlidingWindowLimiter
from verifyai.db.session import build_engine, build_sessionmaker
from verifyai.modules.agents.registry import build_registry
from verifyai.modules.agents.router import router as agents_router
from verifyai.modules.assistant.answering import (
    register_mock_handlers as register_assistant_handlers,
)
from verifyai.modules.assistant.router import router as assistant_router
from verifyai.modules.audit.router import router as audit_router
from verifyai.modules.candidate_portal.deps import current_candidate
from verifyai.modules.candidate_portal.router import public_router as candidate_public_router
from verifyai.modules.candidate_portal.router import router as candidate_router
from verifyai.modules.candidates.router import router as candidates_router
from verifyai.modules.cases.management_router import router as cases_router
from verifyai.modules.cases.router import router as dashboard_router
from verifyai.modules.chat.admin_router import router as chat_admin_router
from verifyai.modules.chat.candidate_router import router as candidate_chat_router
from verifyai.modules.chat.router import router as chat_router
from verifyai.modules.discrepancies.explanations import (
    register_mock_handlers as register_explanation_handlers,
)
from verifyai.modules.discrepancies.review_router import router as review_router
from verifyai.modules.discrepancies.router import router as discrepancies_router
from verifyai.modules.documents.router import router as documents_router
from verifyai.modules.documents.scanning import build_scanner
from verifyai.modules.documents.storage import build_storage
from verifyai.modules.health.router import router as health_router
from verifyai.modules.identity.deps import current_principal
from verifyai.modules.identity.router import router as auth_router
from verifyai.modules.integrations.router import COMMIT_FIRST, zoho_webhook
from verifyai.modules.integrations.router import router as integrations_router
from verifyai.modules.integrations.router import webhook_router as zoho_webhook_router
from verifyai.modules.integrations.service import TokenCache as ZohoTokenCache
from verifyai.modules.intelligence.analysis import DocumentAnalyzer
from verifyai.modules.intelligence.mock_handlers import register_mock_handlers
from verifyai.modules.intelligence.ocr import CompositeOcrEngine, build_image_ocr
from verifyai.modules.intelligence.router import router as intelligence_router
from verifyai.modules.knowledge.router import router as knowledge_router
from verifyai.modules.reports.router import router as reports_router
from verifyai.modules.screening.router import router as screening_router
from verifyai.modules.templates.router import router as templates_router
from verifyai.modules.users.router import router as users_router
from verifyai.modules.worklists.router import router as worklists_router

API_PREFIX = "/api/v1"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)
    engine = build_engine(settings.database_url.get_secret_value())

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    is_prod = settings.environment == "production"
    app = FastAPI(
        title="VerifyAI API",
        version=__version__,
        description=(
            "AI-assisted preliminary background verification. Outputs are preliminary and "
            "evidence-linked; they are not authoritative verification or hiring decisions."
        ),
        lifespan=lifespan,
        docs_url=None if is_prod else f"{API_PREFIX}/docs",
        redoc_url=None,
        openapi_url=None if is_prod else f"{API_PREFIX}/openapi.json",
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = build_sessionmaker(engine)
    app.state.login_ip_limiter = SlidingWindowLimiter(
        settings.login_ip_max_attempts, settings.login_ip_window_seconds
    )
    app.state.registration_limiter = SlidingWindowLimiter(
        settings.registration_ip_max_attempts, settings.registration_ip_window_seconds
    )
    app.state.account_token_limiter = SlidingWindowLimiter(
        settings.account_token_ip_max_attempts, settings.account_token_ip_window_seconds
    )
    provider = build_ai_provider(settings)
    if isinstance(provider, MockAIProvider):
        register_mock_handlers(provider)  # deterministic document-intelligence handlers
        register_explanation_handlers(provider)  # deterministic discrepancy explanations
        register_assistant_handlers(provider)  # deterministic grounded case answers
    app.state.ai_gateway = AIGateway(provider)
    chat_provider = build_chat_provider(settings)
    app.state.chat_gateway = AIGateway(chat_provider) if chat_provider else None
    app.state.agent_registry = build_registry()
    app.state.document_analyzer = DocumentAnalyzer(
        app.state.ai_gateway,
        CompositeOcrEngine(image=build_image_ocr(settings.image_ocr, settings.tesseract_path)),
    )
    app.state.notifier = build_notifier(settings)
    app.state.assistant_limiter = SlidingWindowLimiter(
        settings.assistant_max_questions, settings.assistant_window_seconds
    )
    app.state.chat_ip_limiter = SlidingWindowLimiter(
        settings.chat_ip_max_requests, settings.chat_window_seconds
    )
    app.state.invitation_ip_limiter = SlidingWindowLimiter(
        settings.invitation_accept_ip_max_attempts, settings.invitation_accept_ip_window_seconds
    )
    app.state.malware_scanner = build_scanner(settings)
    app.state.document_storage = build_storage(settings)
    # Zoho People: access tokens live only in this process; tests replace the HTTP transport.
    app.state.zoho_tokens = ZohoTokenCache()
    app.state.zoho_transport = None
    app.state.zoho_webhook_limiter = SlidingWindowLimiter(
        settings.zoho_webhook_max_requests, settings.zoho_webhook_window_seconds
    )
    app.state.zoho_preview_limiter = SlidingWindowLimiter(
        settings.zoho_preview_max_requests, settings.zoho_preview_window_seconds
    )

    app.add_middleware(RequestContextMiddleware, hsts=settings.cookie_secure)
    register_error_handlers(app)

    api = APIRouter(prefix=API_PREFIX)
    # Public surface is an explicit allowlist (see PUBLIC_ROUTES). /auth/logout and /auth/me
    # declare their own session dependency.
    for r in (health_router, auth_router, candidate_public_router, zoho_webhook_router):
        api.include_router(r)
    # Default-deny: everything else requires an authenticated staff session (and CSRF on
    # unsafe methods) before any route-level permission check runs.
    protected = APIRouter(dependencies=[Depends(current_principal)])
    for r in (
        dashboard_router, candidates_router, cases_router, documents_router,
        intelligence_router, discrepancies_router, review_router, reports_router,
        screening_router, templates_router, worklists_router, assistant_router, users_router,
        audit_router, integrations_router, agents_router, chat_router,
        knowledge_router, chat_admin_router,
    ):  # fmt: skip
        protected.include_router(r)
    api.include_router(protected)
    # Candidate portal: separate, case-scoped candidate sessions (never staff sessions).
    candidate = APIRouter(dependencies=[Depends(current_candidate)])
    candidate.include_router(candidate_router)
    candidate.include_router(candidate_chat_router)
    api.include_router(candidate)
    app.include_router(api)
    # The webhook path named in the Zoho integration specification, as an alias of the same
    # public endpoint (outside /api/v1; secret header, rate and size limits all apply).
    app.add_api_route(
        "/api/integrations/zoho/webhook",
        zoho_webhook,
        methods=["POST"],
        include_in_schema=False,
        dependencies=COMMIT_FIRST,
    )
    return app


# Routes reachable without a session. Guarded by tests/integration/test_route_guard.py.
PUBLIC_ROUTES = frozenset(
    {
        ("GET", f"{API_PREFIX}/health"),
        ("GET", f"{API_PREFIX}/health/ready"),
        ("POST", f"{API_PREFIX}/auth/login"),
        # Organization self-registration (first user becomes the organization ADMIN).
        ("POST", f"{API_PREFIX}/auth/register-organization"),
        # Always answers the same way; emails a single-use reset link to active staff accounts.
        ("POST", f"{API_PREFIX}/auth/password/forgot"),
        # Single-use, expiring tokens in the request body (password reset / staff invitation).
        ("POST", f"{API_PREFIX}/auth/password/reset"),
        ("POST", f"{API_PREFIX}/auth/invitations/accept"),
        # Takes the single-use invitation token in the body and starts a candidate session.
        ("POST", f"{API_PREFIX}/candidate/invitations/accept"),
        # Checks a candidate link without using it (token in the body; rate-limited per IP).
        ("POST", f"{API_PREFIX}/candidate/invitations/status"),
        # Zoho People webhook: per-organisation secret header, rate- and size-limited per IP.
        ("POST", f"{API_PREFIX}/integrations/zoho/webhook"),
    }
)


# Run with: uvicorn verifyai.main:create_app --factory --app-dir src
