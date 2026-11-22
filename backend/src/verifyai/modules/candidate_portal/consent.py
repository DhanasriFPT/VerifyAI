"""Versioned candidate consent notice.

The notice text is defined in code so every version is reviewable in version control. A consent
record stores the notice version, the purpose code and the SHA-256 of the exact notice text the
candidate was shown. Changing any wording requires a new version string.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

PURPOSE_PRELIMINARY_BGV = "PRELIMINARY_BACKGROUND_VERIFICATION"


@dataclass(frozen=True)
class NoticeSection:
    heading: str
    body: str


@dataclass(frozen=True)
class ConsentNotice:
    version: str
    purpose: str
    purpose_label: str
    title: str
    sections: tuple[NoticeSection, ...]
    acknowledgement: str

    @property
    def sha256(self) -> str:
        canonical = json.dumps(
            {
                "version": self.version,
                "purpose": self.purpose,
                "purpose_label": self.purpose_label,
                "title": self.title,
                "sections": [[s.heading, s.body] for s in self.sections],
                "acknowledgement": self.acknowledgement,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


CURRENT_NOTICE = ConsentNotice(
    version="2026-11.1",
    purpose=PURPOSE_PRELIMINARY_BGV,
    purpose_label="Preliminary background verification",
    title="Consent for preliminary background verification",
    sections=(
        NoticeSection(
            "Why we are asking",
            "The organization that invited you uses VerifyAI to collect the information and "
            "documents it needs for a preliminary background verification for your job "
            "application.",
        ),
        NoticeSection(
            "What we collect",
            "Your personal details (name, date of birth, contact details and address), your "
            "employment and education history, and the documents you choose to upload, such as "
            "identity documents, experience or relieving letters, payslips, degree certificates, "
            "marksheets and UAN/EPFO evidence you already hold.",
        ),
        NoticeSection(
            "How it is used",
            "Automated tools, including AI, may read your documents and compare them with the "
            "details you enter. This is a preliminary review only. It does not make hiring "
            "decisions, does not pass or fail you, and is not official verification. Trained "
            "people review every result before anything is reported.",
        ),
        NoticeSection(
            "What we will never ask for",
            "We will never ask for passwords, one-time passwords (OTPs), Aadhaar OTPs, bank PINs "
            "or login details for EPFO, UAN or any government portal. Do not enter them anywhere "
            "in this portal.",
        ),
        NoticeSection(
            "Who can see it",
            "Only authorised people at the inviting organization who work on your verification, "
            "and auditors who check that it was handled correctly. Every access is logged.",
        ),
        NoticeSection(
            "Your choices",
            "You can withdraw your consent at any time from this portal. After you withdraw, no "
            "further information is collected and no further automated processing takes place. "
            "The inviting organization will contact you about next steps. Information already "
            "provided is kept only as required by the organization's retention policy and law.",
        ),
    ),
    acknowledgement=(
        "I have read this notice and I consent to my information and documents being collected "
        "and processed for a preliminary background verification as described above."
    ),
)


def notice_for_version(version: str) -> ConsentNotice | None:
    return CURRENT_NOTICE if version == CURRENT_NOTICE.version else None
