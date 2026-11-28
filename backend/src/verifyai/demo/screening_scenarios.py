"""Synthetic DEMO/TEST cases that show the document-screening indicators (development only).

* S1 Ritu Malhotra - the experience letter's metadata names an image editor, says it was modified
  before it was created, and the PDF was saved twice. Everything else is plain.
* S2 Kabir Sethi - uploads exactly the same degree-certificate file as S1 (same SHA-256), which
  screening reports as "identical file in another case" for a person to review.
* S3 Neha Kulkarni - digitally signed PDFs (synthetic demo signer): the experience letter is
  signed and unchanged; the relieving letter was changed after signing; the payslip's signed
  bytes were altered (net pay). Signature checks are offline, against the local trust store.
* S4 Arjun Bhatia - "scanned" images: the identity document has a stamp copied to a second
  place; the degree certificate has a clean patch pasted over one line. Image forensics marks
  these areas as experimental indicators for a person to look at.
* S5 Meera Iyer - a "Northwind Analytics (SYNTHETIC)" experience letter compared with the
  organisation's synthetic reference template: the emblem is in a different place and the QR
  code carries a different employee ID; the declared last working day differs from the letter
  (cross-document rule with severity, difference and recommended action).

The seed also adds the synthetic reference template itself (Reference Templates page) through
the API, as a BGV analyst would.

Both run through the real API (HR, candidate, reading, screening, review) via
``report_scenarios.run_report_scenario``. Every document is synthetic and carries the
"DEMO / SYNTHETIC DOCUMENT" banner. Idempotent: existing candidates are skipped.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from verifyai.demo import synthetic_templates as st
from verifyai.demo.report_scenarios import (
    DEMO_LABEL,
    Doc,
    Edu,
    Emp,
    ReportScenario,
    ReportScenarioResult,
    degree,
    experience,
    payslip,
    relieving,
    resume,
    run_report_scenario,
    staff_sessions,
)
from verifyai.demo.scenarios import DemoFile
from verifyai.demo.synthetic_image import to_jpeg, to_png
from verifyai.demo.synthetic_pdf import synthetic_pdf
from verifyai.demo.synthetic_signed import (
    DemoSigner,
    copied_region_scan,
    modify_after_signing,
    pasted_patch_scan,
    sign,
    tamper,
)

PDF = "application/pdf"


def _pdf(doc_type: str, stem: str, lines: list[str], **pdf: Any) -> DemoFile:
    return DemoFile(doc_type, f"screeningdemo-{stem}.pdf", synthetic_pdf([lines], **pdf), PDF)


_S1_NAME = "Ritu Malhotra"
_S1_EDU = Edu(graduation_year=2019, registration_number="DIT/2015/0611")
# The very same bytes are uploaded by both candidates.
SHARED_DEGREE = _pdf("DEGREE_CERTIFICATE", "degree-certificate", degree(_S1_NAME, _S1_EDU))


def _s1() -> ReportScenario:
    e = Emp("Orchid Lane Systems", "OLS-1907", "Business Analyst", "2019-07-01", "2024-05-31")
    edited = _pdf(
        "EXPERIENCE_LETTER", "s1-experience-letter-edited",
        experience(_S1_NAME, "Orchid Lane Systems Pvt Ltd", e),
        info={"Producer": "Adobe Photoshop 25.1 (synthetic)", "Creator": "Adobe Photoshop 25.1",
              "CreationDate": "D:20240605101500+05'30'", "ModDate": "D:20240601090000+05'30'"},
        revisions=2,
    )  # fmt: skip
    return ReportScenario(
        key="S1", name=_S1_NAME, phone="+91 90000 30001", city="Indore", state="Madhya Pradesh",
        position=f"Business Analyst ({DEMO_LABEL})", employments=(e,), education=_S1_EDU,
        documents=(
            Doc(_pdf("RESUME", "s1-resume", resume(_S1_NAME, (e,), _S1_EDU))),
            Doc(edited, "emp0"),
            Doc(SHARED_DEGREE, "edu"),
        ),
        required=("RESUME", "EXPERIENCE_LETTER", "DEGREE_CERTIFICATE"),
        expected_outcome=None, summary="Editing-software and date indicators in metadata",
    )  # fmt: skip


def _s2() -> ReportScenario:
    name = "Kabir Sethi"
    e = Emp("Kestrel Data Labs", "KDL-2002", "Data Analyst", "2020-02-03", "2024-09-30")
    edu = Edu(graduation_year=2019, registration_number="DIT/2015/0612")
    return ReportScenario(
        key="S2", name=name, phone="+91 90000 30002", city="Bhopal", state="Madhya Pradesh",
        position=f"Data Analyst ({DEMO_LABEL})", employments=(e,), education=edu,
        documents=(
            Doc(_pdf("RESUME", "s2-resume", resume(name, (e,), edu))),
            Doc(_pdf("EXPERIENCE_LETTER", "s2-experience-letter",
                     experience(name, "Kestrel Data Labs Pvt Ltd", e)), "emp0"),
            Doc(SHARED_DEGREE, "edu"),  # identical file to S1's certificate
        ),
        required=("RESUME", "EXPERIENCE_LETTER", "DEGREE_CERTIFICATE"),
        expected_outcome=None, summary="Same degree-certificate file as another candidate",
    )  # fmt: skip


def _s3(signer: DemoSigner) -> ReportScenario:
    name, employer = "Neha Kulkarni", "Lotus Grid Technologies Pvt Ltd"
    e = Emp("Lotus Grid Technologies", "LGT-3104", "QA Engineer", "2020-06-01", "2024-08-30")
    edu = Edu(graduation_year=2019, registration_number="DIT/2015/0613")

    def signed(doc_type: str, stem: str, lines: list[str]) -> bytes:
        return sign(synthetic_pdf([lines]), signer, field=f"DemoSignature{stem.title()}")

    letter = signed("EXPERIENCE_LETTER", "letter", experience(name, employer, e))
    relief = modify_after_signing(
        signed("RELIEVING_LETTER", "relief", relieving(name, employer, e))
    )
    slip = tamper(
        signed("PAYSLIP", "slip", payslip(name, employer, e, "August 2024")),
        b"52,800.00",
        b"58,800.00",
    )
    files = (
        DemoFile("EXPERIENCE_LETTER", "screeningdemo-s3-experience-signed.pdf", letter, PDF),
        DemoFile("RELIEVING_LETTER", "screeningdemo-s3-relieving-changed.pdf", relief, PDF),
        DemoFile("PAYSLIP", "screeningdemo-s3-payslip-damaged.pdf", slip, PDF),
    )
    return ReportScenario(
        key="S3", name=name, phone="+91 90000 30003", city="Pune", state="Maharashtra",
        position=f"QA Engineer ({DEMO_LABEL})", employments=(e,), education=edu,
        documents=(Doc(_pdf("RESUME", "s3-resume", resume(name, (e,), edu))),
                   *(Doc(f, "emp0") for f in files)),
        required=("RESUME", "EXPERIENCE_LETTER", "RELIEVING_LETTER", "PAYSLIP"),
        expected_outcome=None, summary="Signed PDFs: valid, changed after signing, damaged",
    )  # fmt: skip


def _s4() -> ReportScenario:
    name = "Arjun Bhatia"
    e = Emp("Harbor Peak Logistics", "HPL-4411", "Operations Analyst", "2021-01-04", "2024-10-31")
    edu = Edu(graduation_year=2020, registration_number="DIT/2016/0714")
    ident = copied_region_scan(
        ["Synthetic Identity Card (DEMO)", f"Name: {name}", "ID Number: DEMO-ID-4411",
         "Date of Birth: 14-02-1998", "Issued by: Synthetic Issuer (not a real authority)"]
    )  # fmt: skip
    cert = pasted_patch_scan(degree(name, edu)[:6], text=f"Year of Passing: {edu.graduation_year}")
    return ReportScenario(
        key="S4", name=name, phone="+91 90000 30004", city="Nagpur", state="Maharashtra",
        position=f"Operations Analyst ({DEMO_LABEL})", employments=(e,), education=edu,
        documents=(
            Doc(_pdf("RESUME", "s4-resume", resume(name, (e,), edu))),
            Doc(DemoFile("IDENTITY_DOCUMENT", "screeningdemo-s4-identity-scan.jpg",
                         to_jpeg(ident, 90), "image/jpeg")),
            Doc(DemoFile("DEGREE_CERTIFICATE", "screeningdemo-s4-degree-scan.png",
                         to_png(cert), "image/png"), "edu"),
        ),
        required=("RESUME", "IDENTITY_DOCUMENT", "DEGREE_CERTIFICATE"),
        expected_outcome=None, summary="Scans with a copied stamp and a pasted patch",
    )  # fmt: skip


TEMPLATE_NAME = "Northwind experience letter (SYNTHETIC)"


def seed_reference_template(analyst: Any) -> str:
    """The synthetic Northwind reference template, created through the API once."""
    import json

    for t in analyst.get("/templates"):
        if t["name"] == TEMPLATE_NAME:
            return "already present"
    sample = st.letterhead_pdf(
        st.experience_lines("Sample Employee", "NW-0001", "Analyst", "01-01-2020", "31-12-2022"),
        qr_text=st.qr_payload("Sample Employee", "NW-0001"),
    )
    meta = {
        "name": TEMPLATE_NAME,
        "document_type": "EXPERIENCE_LETTER",
        "issuer_name": st.ISSUER,
        "source": "SYNTHETIC_DEMO",
        "source_note": "Synthetic sample generated by VerifyAI for demonstrations (DEMO/TEST).",
        "not_from_government_source": True,
        "regions": st.template_regions(),
        "expected_labels": st.EXPECTED_LABELS,
    }
    created = analyst.post(
        "/templates",
        data={"metadata": json.dumps(meta)},
        files={"file": ("northwind-reference-sample.pdf", sample, PDF)},
    )
    return f"created (version {created['version_no']})"


def _s5() -> ReportScenario:
    name = "Meera Iyer"
    e = Emp(st.ISSUER, "NW-5120", "Data Analyst", "2021-08-02", "2024-12-31")
    edu = Edu(graduation_year=2020, registration_number="DIT/2016/0715")
    letter = st.letterhead_pdf(
        st.experience_lines(name, "NW-5120", "Data Analyst", "02-08-2021", "30-06-2024"),
        logo_at=(72, 14),
        qr_text=st.qr_payload(name, "NW-5999"),
    )
    return ReportScenario(
        key="S5",
        name=name,
        phone="+91 90000 30005",
        city="Chennai",
        state="Tamil Nadu",
        position=f"Data Analyst ({DEMO_LABEL})",
        employments=(e,),
        education=edu,
        documents=(
            Doc(_pdf("RESUME", "s5-resume", resume(name, (e,), edu))),
            Doc(
                DemoFile("EXPERIENCE_LETTER", "screeningdemo-s5-northwind-letter.pdf", letter, PDF),
                "emp0",
            ),
            Doc(_pdf("DEGREE_CERTIFICATE", "s5-degree", degree(name, edu)), "edu"),
        ),
        required=("RESUME", "EXPERIENCE_LETTER", "DEGREE_CERTIFICATE"),
        expected_outcome=None,
        summary="Template differences, QR value differs, end date differs from declaration",
    )


def demo_trust_store(settings: Any) -> tuple[DemoSigner, str]:
    """The machine's synthetic demo signer, and the local trust-store folder holding its
    certificate (VERIFYAI_SIGNATURE_TRUST_STORE_DIR, or storage/demo-trust-store)."""
    base = Path(settings.document_storage_dir).parent
    signer = DemoSigner.load_or_create(base / "demo-signing")
    trust = Path(settings.signature_trust_store_dir or base / "demo-trust-store")
    trust.mkdir(parents=True, exist_ok=True)
    cert = trust / "verifyai-demo-signer.pem"
    if not cert.exists() or cert.read_bytes() != signer.cert_pem:
        cert.write_bytes(signer.cert_pem)
    return signer, str(trust)


SCREENING_SCENARIOS = (_s1(), _s2())


def run_screening_scenarios(settings: Any, password: str) -> list[ReportScenarioResult]:
    from verifyai.core.notifications import MemoryNotifier
    from verifyai.main import create_app

    signer, trust_dir = demo_trust_store(settings)
    app = create_app(
        settings.model_copy(
            update={
                "cookie_secure": False,
                "process_documents_inline": True,
                "signature_trust_store_dir": trust_dir,
            }
        )
    )
    app.state.notifier = MemoryNotifier()
    sessions = staff_sessions(app, password)
    print(f"Reference template '{TEMPLATE_NAME}': {seed_reference_template(sessions[1])}")
    scenarios = (*SCREENING_SCENARIOS, _s3(signer), _s4(), _s5())
    return [run_report_scenario(app, s, password, sessions=sessions) for s in scenarios]
