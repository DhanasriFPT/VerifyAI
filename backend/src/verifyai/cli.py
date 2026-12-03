"""Developer CLI.

    python -m verifyai.cli seed-dev     # create synthetic demo tenants and staff users (idempotent)
    python -m verifyai.cli generate-document-key   # print a new document encryption key
    python -m verifyai.cli process-documents       # analyse all cases queued for processing
    python -m verifyai.cli seed-demo-scenarios     # synthetic Candidates A, B and C, end to end
    python -m verifyai.cli seed-demo-reports       # 12 synthetic DEMO/TEST cases with reports
    python -m verifyai.cli seed-demo-invite-links  # candidate links: active/expired/revoked/used
    python -m verifyai.cli screen-documents        # screen documents that have no screening yet
    python -m verifyai.cli seed-demo-screening     # synthetic cases showing screening indicators
    python -m verifyai.cli export-demo-documents   # write the demo documents to a folder

Seeding uses the migration (schema-owner) connection and only ever inserts missing rows; it never
updates or deletes existing data. All seeded data is synthetic.
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from verifyai.core.security import MIN_PASSWORD_LENGTH, hash_password
from verifyai.db.session import set_tenant_context
from verifyai.modules.audit import service as audit
from verifyai.modules.audit.service import ActorType, AuditAction, AuditEvent, AuditOutcome
from verifyai.modules.cases.codes import next_code
from verifyai.modules.cases.domain import CaseStatus, EvidenceType, PreliminaryOutcome
from verifyai.modules.cases.models import BgvCase, Candidate, VerificationRequirement
from verifyai.modules.documents.models import CandidateDocument
from verifyai.modules.identity.models import Organization, Role, User, UserRole
from verifyai.modules.identity.permissions import RoleCode


@dataclass(frozen=True)
class SeedUser:
    email: str
    full_name: str
    roles: tuple[RoleCode, ...]


@dataclass(frozen=True)
class SeedOrg:
    slug: str
    name: str
    users: tuple[SeedUser, ...]


def _org(slug: str, label: str) -> SeedOrg:
    domain = f"{slug}.example.com"
    return SeedOrg(
        slug=slug,
        name=f"{label} (Synthetic Demo)",
        users=(
            SeedUser(f"admin@{domain}", f"{label} Admin", (RoleCode.ADMIN,)),
            SeedUser(f"hr@{domain}", f"{label} HR Recruiter", (RoleCode.HR_RECRUITER,)),
            SeedUser(f"analyst@{domain}", f"{label} BGV Analyst", (RoleCode.BGV_ANALYST,)),
            SeedUser(f"auditor@{domain}", f"{label} Auditor", (RoleCode.AUDITOR,)),
        ),
    )


DEMO_ORGS = (_org("demo-a", "Demo Tenant A"), _org("demo-b", "Demo Tenant B"))


@dataclass(frozen=True)
class SeedCase:
    name: str  # fictional
    status: CaseStatus
    outcome: PreliminaryOutcome | None = None
    assigned: bool = False
    days_in_status: int = 1


_S, _O = CaseStatus, PreliminaryOutcome
# One case per dashboard bucket so every metric and queue has synthetic data to show.
DEMO_CASES: dict[str, tuple[SeedCase, ...]] = {
    "demo-a": (
        # Status-only sample cases (no documents). The requirements document's demo candidates,
        # Ananya Rao and Rahul Mehta, are created end to end by `seed-demo-scenarios`.
        SeedCase("Anika Sen", _S.PRELIMINARY_REVIEW_COMPLETED, _O.NO_MISMATCH_DETECTED, True, 9),
        SeedCase("Ravi Kapoor", _S.ANALYST_REVIEW, _O.REVIEW_REQUIRED, True, 4),
        SeedCase("Priya Nair", _S.CONSENT_PENDING, days_in_status=2),
        SeedCase("Arjun Iyer", _S.INVITED, days_in_status=1),
        SeedCase("Kavya Reddy", _S.DOCUMENTS_PENDING, days_in_status=3),
        SeedCase("Rohan Das", _S.INFORMATION_PENDING, days_in_status=2),
        SeedCase("Meera Pillai", _S.AI_PROCESSING, days_in_status=0),
        SeedCase("Vikram Joshi", _S.EXTRACTION_REVIEW, days_in_status=2),
        SeedCase("Sneha Kulkarni", _S.PRELIMINARY_REVIEW, _O.REVIEW_REQUIRED, days_in_status=5),
        SeedCase("Aditya Bose", _S.CLARIFICATION_REQUIRED, _O.REVIEW_REQUIRED, True, 3),
        SeedCase(
            "Farah Khan", _S.READY_FOR_AUTHORITATIVE_VERIFICATION, _O.NO_MISMATCH_DETECTED, True, 6
        ),
        SeedCase("Nikhil Verma", _S.PRELIMINARY_REVIEW, _O.INCOMPLETE, True, 1),
        SeedCase("Ishaan Gupta", _S.CANCELLED, days_in_status=12),
    ),
    "demo-b": (
        SeedCase("Tara Menon", _S.ANALYST_REVIEW, _O.REVIEW_REQUIRED, True, 2),
        SeedCase("Dev Malhotra", _S.DOCUMENTS_PENDING, days_in_status=1),
        SeedCase("Leela Shah", _S.PRELIMINARY_REVIEW_COMPLETED, _O.NO_MISMATCH_DETECTED, True, 7),
    ),
}


def _env(key: str) -> str | None:
    if os.environ.get(key):
        return os.environ[key]
    env_file = Path.cwd() / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith(f"{key}="):
                return line.split("=", 1)[1].strip()
    return None


def seed_dev(migration_url: str, password: str) -> list[str]:
    created: list[str] = []
    engine = create_engine(migration_url)
    pw_hash = hash_password(password)
    with Session(engine) as db:
        roles = {r.code: r.id for r in db.execute(select(Role)).scalars()}
        for spec in DEMO_ORGS:
            org = db.execute(
                select(Organization).where(Organization.slug == spec.slug)
            ).scalar_one_or_none()
            if org is None:
                org = Organization(slug=spec.slug, name=spec.name)
                db.add(org)
                db.flush()
                created.append(f"organization {spec.slug}")
            set_tenant_context(db, org.id, None)
            for su in spec.users:
                exists = db.execute(select(User.id).where(User.email == su.email)).first()
                if exists:
                    continue
                user = User(
                    organization_id=org.id,
                    email=su.email,
                    full_name=su.full_name,
                    password_hash=pw_hash,
                )
                db.add(user)
                db.flush()
                for role in su.roles:
                    db.add(UserRole(organization_id=org.id, user_id=user.id, role_id=roles[role]))
                audit.record(
                    db,
                    AuditEvent(
                        action=AuditAction.SEED_CREATED,
                        outcome=AuditOutcome.SUCCESS,
                        actor_type=ActorType.SYSTEM,
                        organization_id=org.id,
                        entity_type="user",
                        entity_id=str(user.id),
                        details={"roles": [r.value for r in su.roles], "synthetic": True},
                    ),
                )
                created.append(f"user {su.email}")
            created += _correct_spec_name_shells(db, org)
            created += _correct_superseded_demo_cases(db, org)
            created += _seed_cases(db, org, spec)
            db.commit()
    engine.dispose()
    return created


# Earlier seeds gave two status-only sample cases the names of the requirements document's demo
# candidates, so those names showed outcomes with no evidence behind them. Renamed in place (only
# exact, document-less seeded shells; nothing is deleted).
SHELL_RENAMES = (("Ananya Rao", "Anika Sen"), ("Rahul Mehta", "Ravi Kapoor"))


def _shell_email(name: str) -> str:
    first, last = name.lower().split(" ", 1)
    return f"{first}.{last.replace(' ', '')}@synthetic-candidate.example.com"


def _correct_spec_name_shells(db: Session, org: Organization) -> list[str]:
    corrected: list[str] = []
    for old, new in SHELL_RENAMES:
        cand = db.execute(
            select(Candidate).where(
                Candidate.organization_id == org.id,
                Candidate.full_name == old,
                Candidate.email == _shell_email(old),
            )
        ).scalar_one_or_none()
        if cand is None:
            continue
        case_ids = list(
            db.execute(select(BgvCase.id).where(BgvCase.candidate_id == cand.id)).scalars()
        )
        has_documents = db.execute(
            select(CandidateDocument.id).where(CandidateDocument.case_id.in_(case_ids)).limit(1)
        ).first()
        if has_documents:
            continue  # not a seeded shell
        cand.full_name, cand.email = new, _shell_email(new)
        db.flush()
        audit.record(
            db,
            AuditEvent(
                action=AuditAction.SEED_CORRECTED,
                outcome=AuditOutcome.SUCCESS,
                actor_type=ActorType.SYSTEM,
                organization_id=org.id,
                entity_type="candidate",
                entity_id=str(cand.id),
                details={"synthetic": True, "correction": "renamed_status_only_sample_case"},
            ),
        )
        corrected.append(f"renamed sample candidate {old} -> {new}")
    return corrected


# Demo cases from earlier scenario versions (their stored documents cannot be replaced). Renamed so
# the requirements document's candidate name belongs only to the current scenario's case.
SUPERSEDED_DEMO_CASES = (
    ("Ananya Rao", "ananya.rao.demo@synthetic-candidate.example.com", "Demo A (earlier version)"),
)


def _correct_superseded_demo_cases(db: Session, org: Organization) -> list[str]:
    corrected: list[str] = []
    for old_name, email, new_name in SUPERSEDED_DEMO_CASES:
        cand = db.execute(
            select(Candidate).where(
                Candidate.organization_id == org.id,
                Candidate.full_name == old_name,
                Candidate.email == email,
            )
        ).scalar_one_or_none()
        if cand is None:
            continue
        cand.full_name = new_name
        db.flush()
        audit.record(
            db,
            AuditEvent(
                action=AuditAction.SEED_CORRECTED,
                outcome=AuditOutcome.SUCCESS,
                actor_type=ActorType.SYSTEM,
                organization_id=org.id,
                entity_type="candidate",
                entity_id=str(cand.id),
                details={"synthetic": True, "correction": "renamed_superseded_demo_case"},
            ),
        )
        corrected.append(f"renamed superseded demo candidate {old_name} -> {new_name}")
    return corrected


def _seed_cases(db: Session, org: Organization, spec: SeedOrg) -> list[str]:
    """Insert missing synthetic candidates/cases; never updates or deletes existing rows."""
    created: list[str] = []
    analyst_email = next(u.email for u in spec.users if RoleCode.BGV_ANALYST in u.roles)
    analyst_id = db.execute(select(User.id).where(User.email == analyst_email)).scalar_one()
    hr_email = next(u.email for u in spec.users if RoleCode.HR_RECRUITER in u.roles)
    hr_id = db.execute(select(User.id).where(User.email == hr_email)).scalar_one()
    prefix = spec.slug.split("-")[-1].upper()
    now = datetime.now(UTC)
    for i, sc in enumerate(DEMO_CASES[spec.slug], start=1):
        reference = f"BGV-{prefix}-{i:04d}"
        exists = db.execute(
            select(BgvCase.id).where(
                BgvCase.organization_id == org.id, BgvCase.case_reference == reference
            )
        ).first()
        if exists:
            continue
        first, last = sc.name.lower().split(" ", 1)
        candidate = Candidate(
            organization_id=org.id,
            candidate_code=next_code(
                db, org.id, Candidate.candidate_code, Candidate.organization_id, "CAND-"
            ),
            full_name=sc.name,
            email=f"{first}.{last.replace(' ', '')}@synthetic-candidate.example.com",
            position="QA Engineer (synthetic)",
            department="Quality Engineering",
            location="Bengaluru",
        )
        db.add(candidate)
        db.flush()
        case = BgvCase(
            organization_id=org.id,
            candidate_id=candidate.id,
            case_reference=reference,
            status=sc.status.value,
            preliminary_outcome=sc.outcome.value if sc.outcome else None,
            assigned_analyst_id=analyst_id if sc.assigned else None,
            assigned_hr_id=hr_id,
            due_date=(now + timedelta(days=10 - sc.days_in_status)).date(),
            status_changed_at=now - timedelta(days=sc.days_in_status),
            cancelled_at=(
                now - timedelta(days=sc.days_in_status)
                if sc.status == CaseStatus.CANCELLED
                else None
            ),
            cancellation_reason=(
                "Synthetic demo: position withdrawn" if sc.status == CaseStatus.CANCELLED else None
            ),
        )
        db.add(case)
        db.flush()
        audit.record(
            db,
            AuditEvent(
                action=AuditAction.SEED_CREATED,
                outcome=AuditOutcome.SUCCESS,
                actor_type=ActorType.SYSTEM,
                organization_id=org.id,
                entity_type="bgv_case",
                entity_id=str(case.id),
                case_id=case.id,
                details={"synthetic": True, "status": sc.status.value},
            ),
        )
        created.append(f"case {reference}")
    created += _seed_requirements(db, org)
    return created


DEMO_REQUIREMENTS = (
    EvidenceType.IDENTITY_DOCUMENT,
    EvidenceType.EXPERIENCE_LETTER,
    EvidenceType.DEGREE_CERTIFICATE,
)


def _seed_requirements(db: Session, org: Organization) -> list[str]:
    """Give synthetic cases without any requirement rows a default evidence set (insert-only)."""
    created: list[str] = []
    cases = db.execute(
        select(BgvCase).where(
            BgvCase.organization_id == org.id,
            ~select(VerificationRequirement.id)
            .where(VerificationRequirement.case_id == BgvCase.id)
            .exists(),
        )
    ).scalars()
    for case in cases:
        for etype in DEMO_REQUIREMENTS:
            db.add(
                VerificationRequirement(
                    organization_id=org.id, case_id=case.id, document_type=etype.value
                )
            )
        created.append(f"requirements {case.case_reference}")
    db.flush()
    return created


def _seed_demo_reports() -> int:
    """Development only: refuses unless VERIFYAI_ENVIRONMENT is explicitly "development"."""
    environment = (_env("VERIFYAI_ENVIRONMENT") or "").lower()
    if environment != "development":
        print(
            "Refusing to seed demo reports: VERIFYAI_ENVIRONMENT must be 'development'. "
            "This command never runs in production.",
            file=sys.stderr,
        )
        return 2
    password = _env("VERIFYAI_SEED_PASSWORD")
    if not password:
        print("Set VERIFYAI_SEED_PASSWORD and run seed-dev first.", file=sys.stderr)
        return 2
    from verifyai.core.config import get_settings
    from verifyai.demo.report_scenarios import REPORT_SCENARIOS, check, run_all_reports

    failed = False
    for s, r in zip(REPORT_SCENARIOS, run_all_reports(get_settings(), password), strict=True):
        if r.skipped:
            print(f"{s.key} {s.name}: already present (skipped)")
            continue
        problems = check(s, r)
        failed |= bool(problems)
        print(
            f"{s.key} {s.name}: {r.case_reference} status={r.status} outcome={r.outcome} "
            f"findings={r.codes} report={r.report}"
            + (f"  UNEXPECTED: {'; '.join(problems)}" if problems else "")
        )
    return 1 if failed else 0


def _seed_demo_invite_links() -> int:
    """Development only. Prints the demo links so they can be opened locally; the raw tokens are
    never written to the application log or the audit trail."""
    if (_env("VERIFYAI_ENVIRONMENT") or "").lower() != "development":
        print(
            "Refusing to seed demo links: VERIFYAI_ENVIRONMENT must be 'development'.",
            file=sys.stderr,
        )
        return 2
    password = _env("VERIFYAI_SEED_PASSWORD")
    migration_url = _env("VERIFYAI_MIGRATION_DATABASE_URL")
    if not password or not migration_url:
        print(
            "Set VERIFYAI_SEED_PASSWORD and VERIFYAI_MIGRATION_DATABASE_URL and run seed-dev "
            "first.",
            file=sys.stderr,
        )
        return 2
    from verifyai.core.config import get_settings
    from verifyai.demo.invite_links import run_link_scenarios

    print("DEVELOPMENT ONLY - synthetic DEMO/TEST candidate links (do not share):")
    failed = False
    for r in run_link_scenarios(get_settings(), password, migration_url):
        if r.skipped:
            print(f"{r.key} {r.name} ({r.state}): already present (skipped)")
            continue
        ok = r.link_status == r.state
        failed |= not ok
        print(
            f"{r.key} {r.name}: {r.case_reference} expected={r.state} hr_view={r.link_status} "
            f"candidate_check={r.candidate_check}{'' if ok else '  UNEXPECTED'}\n    {r.url}"
        )
    return 1 if failed else 0


def _screen_documents(rescreen_all: bool) -> int:
    """Screens current documents with the schema-owner connection (all tenants), setting each
    document's tenant context. Only inserts new screening runs."""
    url = _env("VERIFYAI_MIGRATION_DATABASE_URL")
    if not url:
        print("Set VERIFYAI_MIGRATION_DATABASE_URL.", file=sys.stderr)
        return 2
    from verifyai.core.config import get_settings
    from verifyai.modules.documents.storage import build_storage
    from verifyai.modules.screening.domain import RunTrigger
    from verifyai.modules.screening.models import DocumentScreeningRun
    from verifyai.modules.screening.service import read_and_screen, screening_options

    settings = get_settings()
    storage = build_storage(settings)
    engine = create_engine(url)
    counts: dict[str, int] = {}
    with Session(engine) as db:
        docs = list(db.execute(
            select(CandidateDocument).where(CandidateDocument.removed_at.is_(None))
        ).scalars())  # fmt: skip
        for doc in docs:
            if (
                not rescreen_all
                and db.execute(
                    select(DocumentScreeningRun.id).where(
                        DocumentScreeningRun.document_id == doc.id
                    )
                ).first()
            ):
                continue
            set_tenant_context(db, doc.organization_id, None)
            run = read_and_screen(db, storage, doc, RunTrigger.BACKFILL,
                                  **screening_options(settings),)  # fmt: skip
            db.commit()
            if run is not None:
                counts[run.overall_result] = counts.get(run.overall_result, 0) + 1
    engine.dispose()
    print(f"Screened {sum(counts.values())} documents:")
    for result, n in sorted(counts.items()):
        print(f"  {result}: {n}")
    return 0


def _seed_demo_screening() -> int:
    if (_env("VERIFYAI_ENVIRONMENT") or "").lower() != "development":
        print("Refusing: VERIFYAI_ENVIRONMENT must be 'development'.", file=sys.stderr)
        return 2
    password = _env("VERIFYAI_SEED_PASSWORD")
    if not password:
        print("Set VERIFYAI_SEED_PASSWORD and run seed-dev first.", file=sys.stderr)
        return 2
    from verifyai.core.config import get_settings
    from verifyai.demo.screening_scenarios import run_screening_scenarios

    for r in run_screening_scenarios(get_settings(), password):
        if r.skipped:
            print(f"{r.key} {r.candidate}: already present (skipped)")
        else:
            print(
                f"{r.key} {r.candidate}: {r.case_reference} status={r.status} outcome={r.outcome}"
            )
    return 0


def show_dev_mailbox(directory: Path, to: str | None, limit: int) -> int:
    """Print the newest captured messages. Local developer use only: the output contains the
    single-use links, exactly as the email would."""
    import json

    files = sorted(directory.glob("*.json"), reverse=True) if directory.is_dir() else []
    shown = 0
    print("Email mode: DEVELOPMENT - these messages were captured locally, not delivered.")
    for path in files:
        msg = json.loads(path.read_text(encoding="utf-8"))
        if to and msg.get("to", "").lower() != to.strip().lower():
            continue
        eml = path.with_suffix(".eml")
        print()
        print(f"{msg.get('created_at')}  {msg.get('kind')}  to {msg.get('to')}")
        print(f"  Subject: {msg.get('subject')}")
        print(f"  Open in a mail client: {eml if eml.exists() else '(no .eml for this message)'}")
        for line in str(msg.get("body", "")).splitlines():
            if "/candidate/invitation/" in line:
                print(f"  {line.strip()}")
        shown += 1
        if shown >= limit:
            break
    if not shown:
        print(f"No captured messages in {directory}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="verifyai")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed-dev", help="Create synthetic demo tenants and users (idempotent)")
    sub.add_parser(
        "generate-document-key",
        help="Print a new VERIFYAI_DOCUMENT_ENCRYPTION_KEY value (store it as a secret)",
    )
    sub.add_parser(
        "process-documents", help="Run document intelligence for every queued case (worker)"
    )
    waiting = sub.add_parser(
        "auto-review-waiting",
        help="Continue the cases that wait in extraction review automatically, up to a draft "
        "report (needs consent; decisions people already made are kept)",
    )
    waiting.add_argument("--dry-run", action="store_true", help="Only list how many there are")
    export = sub.add_parser(
        "export-demo-documents",
        help="Write the synthetic demo documents (PDFs, photos, scans) to a folder for uploading",
    )
    export.add_argument("--out", default="storage/demo-documents", help="Output folder")
    sub.add_parser(
        "seed-demo-scenarios",
        help="Run synthetic Candidate A (no mismatch) and B (review required) through the app",
    )
    sub.add_parser(
        "seed-demo-reports",
        help="Run 12 synthetic DEMO/TEST cases through the app and generate their reports "
        "(development/demo only; idempotent)",
    )
    sub.add_parser(
        "seed-demo-invite-links",
        help="Create 4 synthetic DEMO/TEST candidate links (active, expired, revoked, used) "
        "through the app (development only; idempotent)",
    )
    screen = sub.add_parser(
        "screen-documents",
        help="Run local document screening for current documents that have no screening run "
        "(e.g. uploaded before screening existed). Creates new runs; never changes old ones.",
    )
    screen.add_argument("--all", action="store_true", help="Screen every current document again")
    sub.add_parser(
        "seed-demo-screening",
        help="Create 2 synthetic DEMO/TEST cases that show screening indicators (development only)",
    )
    mailbox = sub.add_parser(
        "dev-mailbox",
        help="Show emails captured by the development mailbox (they were NOT delivered)",
    )
    mailbox.add_argument("--to", help="Only messages for this recipient")
    mailbox.add_argument("--limit", type=int, default=5, help="How many (newest first)")
    args = parser.parse_args(argv)

    if args.command == "dev-mailbox":
        if (_env("VERIFYAI_ENVIRONMENT") or "development") == "production":
            print("The development mailbox is not available in production.", file=sys.stderr)
            return 2
        return show_dev_mailbox(
            Path(_env("VERIFYAI_DEV_MAILBOX_DIR") or "storage/dev-mailbox"), args.to, args.limit
        )

    if args.command == "process-documents":
        from verifyai.main import create_app
        from verifyai.modules.intelligence.pipeline import ProcessingDeps, run_pending
        from verifyai.modules.screening.service import screening_options

        app = create_app()
        deps = ProcessingDeps(
            app.state.sessionmaker,
            app.state.document_analyzer,
            app.state.document_storage,
            screening_options(app.state.settings),
            app.state.agent_registry if app.state.settings.auto_ai_analysis else None,
            app.state.settings.auto_draft_report,
        )
        print(run_pending(deps))
        return 0

    if args.command == "auto-review-waiting":
        from sqlalchemy import create_engine, text

        from verifyai.db.session import set_tenant_context
        from verifyai.main import create_app
        from verifyai.modules.discrepancies.automatic import process

        app = create_app()
        owner = app.state.settings.migration_database_url
        if owner is None:
            print("VERIFYAI_MIGRATION_DATABASE_URL is required.", file=sys.stderr)
            return 2
        with create_engine(owner.get_secret_value()).connect() as conn:
            rows = conn.execute(
                text("SELECT organization_id, id FROM bgv_cases WHERE status = 'EXTRACTION_REVIEW'")
            ).all()
        print(f"{len(rows)} case(s) waiting in extraction review")
        done = 0
        for org, case in [] if args.dry_run else rows:
            with app.state.sessionmaker() as db:
                set_tenant_context(db, org, None)
                done += process(db, case, app.state.agent_registry)
                db.commit()
        print(f"{done} case(s) continued")
        return 0

    if args.command == "export-demo-documents":
        from verifyai.demo.export import export_demo_documents

        out = Path(args.out).resolve()
        files = export_demo_documents(out)
        print(f"Wrote {len(files)} synthetic files to {out}")
        return 0

    if args.command == "seed-demo-scenarios":
        if (_env("VERIFYAI_ENVIRONMENT") or "development") == "production":
            print("Refusing to create demo scenarios in production.", file=sys.stderr)
            return 2
        password = _env("VERIFYAI_SEED_PASSWORD")
        if not password:
            print("Set VERIFYAI_SEED_PASSWORD and run seed-dev first.", file=sys.stderr)
            return 2
        from verifyai.core.config import get_settings
        from verifyai.demo.scenarios import run_all

        failed = False
        for r in run_all(get_settings(), password):
            if r.skipped:
                print(f"Candidate {r.key}: already present (skipped)")
                continue
            print(f"Candidate {r.key}: {r.case_reference} -> {r.outcome} {r.codes}")
        return 1 if failed else 0

    if args.command == "seed-demo-reports":
        return _seed_demo_reports()

    if args.command == "seed-demo-invite-links":
        return _seed_demo_invite_links()

    if args.command == "screen-documents":
        return _screen_documents(rescreen_all=args.all)

    if args.command == "seed-demo-screening":
        return _seed_demo_screening()

    if args.command == "generate-document-key":
        from verifyai.modules.documents.storage import generate_key

        print(generate_key())
        return 0

    if args.command == "seed-dev":
        if (_env("VERIFYAI_ENVIRONMENT") or "development") == "production":
            print("Refusing to seed demo data in production.", file=sys.stderr)
            return 2
        url = _env("VERIFYAI_MIGRATION_DATABASE_URL")
        password = _env("VERIFYAI_SEED_PASSWORD")
        if not url or not password or len(password) < MIN_PASSWORD_LENGTH:
            print(
                "Set VERIFYAI_MIGRATION_DATABASE_URL and VERIFYAI_SEED_PASSWORD "
                f"(min {MIN_PASSWORD_LENGTH} chars).",
                file=sys.stderr,
            )
            return 2
        created = seed_dev(url, password)
        print("Created:" if created else "Nothing to create (already seeded).")
        for item in created:
            print(f"  - {item}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
