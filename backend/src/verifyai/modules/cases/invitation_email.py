# ruff: noqa: E501  (inline-styled HTML email markup)
"""The candidate invitation email.

Contains only the candidate's name, the organization's name, the single-use link and the expiry.
No case reference, identifiers (UAN, government ID), documents or other BGV information.
"""

from __future__ import annotations

from datetime import datetime
from html import escape

from verifyai.core.notifications import OutboundMessage

SUBJECT = "Action Required: Complete Your Preliminary Background Verification"
KIND = "case_invitation"

STEPS = (
    "Review the privacy notice.",
    "Provide consent.",
    "Enter your employment and education information.",
    "Upload the requested supporting documents.",
    "Review and submit your information.",
)
BOUNDARY = (
    "This application performs an AI-assisted preliminary review of candidate-provided "
    "information and documents. It does not replace authoritative verification by employers, "
    "universities, government authorities or approved BGV providers."
)
NOT_EXPECTED = (
    "If you were not expecting this request, do not use the link and contact the recruiting "
    "organization."
)


def format_expiry(expires_at: datetime) -> str:
    return f"{expires_at:%d %B %Y, %H:%M} UTC"


def invitation_message(
    *, to: str, candidate_name: str, organization_name: str, link: str, expires_at: datetime
) -> OutboundMessage:
    expiry = format_expiry(expires_at)
    steps = "\n".join(f"{i}. {s}" for i, s in enumerate(STEPS, start=1))
    body = (
        f"Hello {candidate_name},\n\n"
        f"{organization_name} has invited you to complete the preliminary background "
        "verification process.\n\n"
        "Please use the secure link below to continue:\n\n"
        f"Start Background Verification: {link}\n\n"
        f"You will be asked to:\n\n{steps}\n\n"
        f"{BOUNDARY}\n\n"
        f"Invitation expires:\n{expiry}\n\n"
        "This link is personal and can be used once. Do not forward it.\n\n"
        f"{NOT_EXPECTED}\n\n"
        "Regards,\nVerifyAI\n"
    )
    e_name, e_org, e_link = escape(candidate_name), escape(organization_name), escape(link, True)
    items = "".join(f'<li style="margin:0 0 4px">{escape(s)}</li>' for s in STEPS)
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{escape(SUBJECT)}</title></head>
<body style="margin:0;padding:0;background:#F5F7FA;font-family:Inter,Segoe UI,Arial,sans-serif;color:#1F2933">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F5F7FA;padding:24px 0">
<tr><td align="center">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="max-width:600px;width:100%;background:#FFFFFF;border:1px solid #D9E2EC;border-radius:8px">
<tr><td style="background:#0F3057;color:#FFFFFF;padding:16px 24px;font-size:18px;font-weight:600;border-radius:8px 8px 0 0">VerifyAI</td></tr>
<tr><td style="padding:24px;font-size:15px;line-height:1.6">
<p style="margin:0 0 16px">Hello {e_name},</p>
<p style="margin:0 0 16px">{e_org} has invited you to complete the preliminary background verification process.</p>
<p style="margin:0 0 16px">Please use the secure link below to continue:</p>
<p style="margin:0 0 24px"><a href="{e_link}" style="display:inline-block;background:#0F4C81;color:#FFFFFF;text-decoration:none;font-weight:600;padding:12px 20px;border-radius:6px">Start Background Verification</a></p>
<p style="margin:0 0 8px">You will be asked to:</p>
<ol style="margin:0 0 16px;padding-left:20px">{items}</ol>
<p style="margin:0 0 16px;padding:12px;background:#F5F7FA;border-left:3px solid #00798C;color:#52606D;font-size:14px">{escape(BOUNDARY)}</p>
<p style="margin:0 0 16px"><strong>Invitation expires:</strong><br>{escape(expiry)}</p>
<p style="margin:0 0 16px;color:#52606D;font-size:14px">This link is personal and can be used once. Do not forward it.</p>
<p style="margin:0 0 16px;color:#52606D;font-size:14px">{escape(NOT_EXPECTED)}</p>
<p style="margin:0">Regards,<br>VerifyAI</p>
<p style="margin:16px 0 0;color:#52606D;font-size:12px;word-break:break-all">If the button does not work, copy this link into your browser: {e_link}</p>
</td></tr></table>
</td></tr></table>
</body></html>
"""
    return OutboundMessage(kind=KIND, to=to, subject=SUBJECT, body=body, html=html)
