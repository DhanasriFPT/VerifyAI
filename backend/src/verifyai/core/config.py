"""Application settings, loaded from environment variables (prefix ``VERIFYAI_``)."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VERIFYAI_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    log_json: bool = True

    database_url: SecretStr
    migration_database_url: SecretStr | None = None

    session_cookie_name: str = "verifyai_session"
    csrf_cookie_name: str = "verifyai_csrf"
    csrf_header_name: str = "X-CSRF-Token"
    cookie_secure: bool = True
    session_idle_timeout_minutes: int = Field(default=30, ge=5, le=240)
    session_absolute_timeout_hours: int = Field(default=8, ge=1, le=24)

    login_max_failures: int = Field(default=5, ge=3, le=20)
    login_lockout_minutes: int = Field(default=15, ge=1, le=1440)
    login_ip_max_attempts: int = Field(default=20, ge=5)
    login_ip_window_seconds: int = Field(default=300, ge=60)

    # Organization self-registration, staff invitations and password reset.
    registration_ip_max_attempts: int = Field(default=10, ge=1)
    registration_ip_window_seconds: int = Field(default=3600, ge=60)
    staff_invitation_ttl_hours: int = Field(default=72, ge=1, le=336)
    password_reset_ttl_minutes: int = Field(default=30, ge=5, le=240)
    # Shared by forgot-password, reset-password and invitation acceptance (per client IP).
    account_token_ip_max_attempts: int = Field(default=10, ge=1)
    account_token_ip_window_seconds: int = Field(default=900, ge=60)

    ai_provider: Literal["mock", "real"] = "mock"

    # Candidate invitations
    public_app_url: str = "http://127.0.0.1:5173"
    # How long a candidate invitation link stays valid (emailed and manually shared links).
    # VERIFYAI_CANDIDATE_INVITE_EXPIRY_HOURS (preferred) or VERIFYAI_INVITATION_TTL_HOURS.
    invitation_ttl_hours: int = Field(
        default=168,
        ge=1,
        le=720,
        validation_alias=AliasChoices(
            "VERIFYAI_CANDIDATE_INVITE_EXPIRY_HOURS",
            "VERIFYAI_INVITATION_TTL_HOURS",
            "invitation_ttl_hours",
        ),
    )
    # "file" writes messages to a local dev mailbox; "memory" is for tests; "smtp" delivers email
    # (the only option allowed in production).
    notifier: Literal["file", "memory", "smtp"] = "file"
    dev_mailbox_dir: str = "storage/dev-mailbox"
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str | None = None
    smtp_timeout_seconds: float = Field(default=30, gt=0, le=300)

    # Candidate portal sessions (separate cookies from staff sessions, scoped to one case).
    candidate_session_cookie_name: str = "verifyai_candidate_session"
    candidate_csrf_cookie_name: str = "verifyai_candidate_csrf"
    candidate_session_idle_timeout_minutes: int = Field(default=30, ge=5, le=240)
    candidate_session_absolute_timeout_hours: int = Field(default=12, ge=1, le=72)
    invitation_accept_ip_max_attempts: int = Field(default=20, ge=5)
    invitation_accept_ip_window_seconds: int = Field(default=300, ge=60)

    # Candidate documents. Files are AES-256-GCM encrypted before they reach storage; the key is
    # 32 random bytes, URL-safe base64 encoded (python -m verifyai.cli generate-document-key).
    document_storage_dir: str = "storage/documents"
    document_encryption_key: SecretStr | None = None
    document_max_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=25 * 1024 * 1024)
    # PDFs with more pages are rejected at upload (also bounds the screening work per file).
    document_max_pages: int = Field(default=50, ge=1, le=500)
    # Optional local ExifTool for richer metadata (used only if found on PATH).
    exiftool_path: str = "exiftool"
    # Local folder of trusted signer/CA certificates (.pem/.crt/.cer/.der) for PDF signature
    # validation. Empty = nothing trusted. Never a government or online trust service.
    signature_trust_store_dir: str | None = None
    # Pages of a scan or photo examined by the experimental image-forensics screening.
    forensics_max_pages: int = Field(default=3, ge=1, le=20)
    documents_per_case_limit: int = Field(default=40, ge=1, le=200)
    versions_per_document_limit: int = Field(default=10, ge=1, le=50)
    # "dev" is a signature scanner for development/tests only (detects the EICAR test file).
    # "clamd" streams every upload to a ClamAV daemon (the only option allowed in production).
    malware_scanner: Literal["dev", "clamd"] = "dev"
    clamd_host: str = "127.0.0.1"
    clamd_port: int = Field(default=3310, ge=1, le=65535)
    clamd_timeout_seconds: float = Field(default=60, gt=0, le=600)

    # Image OCR for photos, scans and scanned PDFs: "rapidocr" (local, default) or "none".
    image_ocr: Literal["rapidocr", "tesseract", "none"] = "rapidocr"
    # Used when image_ocr = "tesseract" (a locally installed Tesseract program).
    tesseract_path: str = "tesseract"

    # Document intelligence: process a case in the API process right after the candidate submits.
    # Set false when a separate worker runs `python -m verifyai.cli process-documents`.
    process_documents_inline: bool = True
    # Run the AI agents without a click: after the documents are read (early results, marked as
    # such) and again after every comparison. False: staff start the agents themselves.
    auto_ai_analysis: bool = True
    # Also accept the clearly read values, compare them and write a draft report without a click
    # (needs auto_ai_analysis). A person still approves the report.
    auto_draft_report: bool = True
    # Case assistant: questions per user per window (in-process limiter, see core.rate_limit).
    assistant_max_questions: int = Field(default=30, ge=1, le=1000)
    assistant_window_seconds: int = Field(default=300, ge=10)

    # VerifyAI Assistant (chat): on/off, questions per person per window (counted in the
    # database), requests per source IP per window (in-process), and the longest message.
    chat_enabled: bool = True
    chat_max_messages: int = Field(default=30, ge=1, le=1000)
    chat_window_seconds: int = Field(default=300, ge=10, le=86400)
    chat_ip_max_requests: int = Field(default=300, ge=1, le=10000)
    chat_message_max_chars: int = Field(default=1000, ge=50, le=4000)
    # Guides: share of the question's words a part must contain, and how many parts are quoted.
    chat_knowledge_threshold: float = Field(default=0.6, gt=0, le=1)
    chat_knowledge_max_parts: int = Field(default=3, ge=1, le=10)
    # Explanations in the chat: "rules" (no model, default) or "ollama" (a free local model that
    # must be installed separately; on this machine unless remote use is explicitly allowed).
    chat_ai_provider: Literal["rules", "ollama"] = "rules"
    chat_ollama_url: str = "http://127.0.0.1:11434"
    chat_ollama_model: str | None = None
    chat_ollama_allow_remote: bool = False
    chat_ai_timeout_seconds: float = Field(default=60, gt=0, le=300)
    chat_ai_max_output_tokens: int = Field(default=800, ge=50, le=4000)
    chat_ai_max_concurrent: int = Field(default=1, ge=1, le=16)

    # Zoho People integration (OAuth 2.0). Optional: the integration stays "Not configured"
    # until the client id, secret and redirect URI are set. Both ZOHO_* and VERIFYAI_ZOHO_*
    # names are accepted. Secrets are never logged or returned by the API.
    zoho_client_id: str | None = Field(
        default=None, validation_alias=AliasChoices("ZOHO_CLIENT_ID", "VERIFYAI_ZOHO_CLIENT_ID")
    )
    zoho_client_secret: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("ZOHO_CLIENT_SECRET", "VERIFYAI_ZOHO_CLIENT_SECRET"),
    )
    # Must exactly match the redirect URI registered in the Zoho API Console. It points to the
    # VerifyAI web app page /integrations/zoho/callback (not the API), e.g.
    # http://127.0.0.1:5193/integrations/zoho/callback.
    zoho_redirect_uri: str | None = Field(
        default=None,
        validation_alias=AliasChoices("ZOHO_REDIRECT_URI", "VERIFYAI_ZOHO_REDIRECT_URI"),
    )
    # Optional pre-issued refresh token (e.g. from a Zoho "Self Client"). An administrator can
    # connect with it instead of the browser consent flow; it is read from the environment on
    # every use and never copied into the database.
    zoho_refresh_token: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("ZOHO_REFRESH_TOKEN", "VERIFYAI_ZOHO_REFRESH_TOKEN"),
    )
    # Zoho People API host for the account's data centre (people.zoho.com, people.zoho.in, ...).
    zoho_api_base_url: str = Field(
        default="https://people.zoho.com",
        validation_alias=AliasChoices("ZOHO_API_BASE_URL", "VERIFYAI_ZOHO_API_BASE_URL"),
    )
    # Zoho Accounts (OAuth) server for the data centre (accounts.zoho.com, accounts.zoho.in, ...).
    zoho_accounts_url: str = Field(
        default="https://accounts.zoho.com",
        validation_alias=AliasChoices("ZOHO_ACCOUNTS_URL", "VERIFYAI_ZOHO_ACCOUNTS_URL"),
    )
    # Least privilege: reading employee records. Sending the BGV status back to Zoho (status
    # sync) also needs ZOHOPEOPLE.forms.UPDATE and a reconnect, e.g.
    # ZOHO_SCOPES="ZOHOPEOPLE.forms.READ,ZOHOPEOPLE.forms.UPDATE".
    zoho_scopes: str = Field(
        default="ZOHOPEOPLE.forms.READ",
        validation_alias=AliasChoices("ZOHO_SCOPES", "VERIFYAI_ZOHO_SCOPES"),
    )
    zoho_timeout_seconds: float = Field(default=20, gt=0, le=120)
    # Employee previews per user per window (Zoho allows 400 API calls per minute in total).
    zoho_preview_max_requests: int = Field(default=60, ge=1, le=1000)
    zoho_preview_window_seconds: int = Field(default=300, ge=10)
    # Zoho webhooks (public endpoint): requests per source IP per window, and the largest body.
    zoho_webhook_max_requests: int = Field(default=120, ge=1, le=10000)
    zoho_webhook_window_seconds: int = Field(default=60, ge=10)
    zoho_webhook_max_body_bytes: int = Field(default=16384, ge=1024, le=262144)

    @model_validator(mode="after")
    def _production_guards(self) -> Settings:
        if self.environment != "production":
            return self
        if not self.cookie_secure:
            raise ValueError("VERIFYAI_COOKIE_SECURE must be true in production")
        if self.malware_scanner != "clamd":
            raise ValueError("VERIFYAI_MALWARE_SCANNER must be 'clamd' in production")
        if self.notifier != "smtp":
            raise ValueError("VERIFYAI_NOTIFIER must be 'smtp' in production")
        if not self.smtp_host or not self.smtp_from:
            raise ValueError("VERIFYAI_SMTP_HOST and VERIFYAI_SMTP_FROM are required in production")
        if self.smtp_security == "none":
            raise ValueError("VERIFYAI_SMTP_SECURITY must be 'starttls' or 'ssl' in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # values come from the environment / backend/.env
