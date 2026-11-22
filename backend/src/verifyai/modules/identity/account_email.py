# ruff: noqa: E501  (inline-styled HTML email markup)
"""Staff account emails: invitation to activate an account, and password reset.

They contain only the recipient's name, the organization's name, the single-use link and its
expiry. No candidate or BGV case information.
"""

from __future__ import annotations

from datetime import datetime
from html import escape

from verifyai.core.notifications import OutboundMessage
from verifyai.modules.cases.invitation_email import format_expiry

INVITATION_KIND = "staff_invitation"
INVITATION_SUBJECT = "You have been invited to VerifyAI"
RESET_KIND = "password_reset"
RESET_SUBJECT = "Reset your VerifyAI password"

NOT_EXPECTED_INVITE = (
    "If you were not expecting this invitation, do not use the link and contact your "
    "organization's VerifyAI administrator."
)
NOT_EXPECTED_RESET = (
    "If you did not ask to reset your password, you can ignore this email. Your password stays "
    "unchanged."
)


def _html(subject: str, paragraphs: list[str], button: str, link: str, footer: list[str]) -> str:
    e_link = escape(link, True)
    body = "".join(f'<p style="margin:0 0 16px">{p}</p>' for p in paragraphs)
    foot = "".join(
        f'<p style="margin:0 0 16px;color:#52606D;font-size:14px">{escape(f)}</p>' for f in footer
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{escape(subject)}</title></head>
<body style="margin:0;padding:0;background:#F5F7FA;font-family:Inter,Segoe UI,Arial,sans-serif;color:#1F2933">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F5F7FA;padding:24px 0">
<tr><td align="center">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="max-width:600px;width:100%;background:#FFFFFF;border:1px solid #D9E2EC;border-radius:8px">
<tr><td style="background:#0F3057;color:#FFFFFF;padding:16px 24px;font-size:18px;font-weight:600;border-radius:8px 8px 0 0">VerifyAI</td></tr>
<tr><td style="padding:24px;font-size:15px;line-height:1.6">
{body}
<p style="margin:0 0 24px"><a href="{e_link}" style="display:inline-block;background:#0F4C81;color:#FFFFFF;text-decoration:none;font-weight:600;padding:12px 20px;border-radius:6px">{escape(button)}</a></p>
{foot}
<p style="margin:0">Regards,<br>VerifyAI</p>
<p style="margin:16px 0 0;color:#52606D;font-size:12px;word-break:break-all">If the button does not work, copy this link into your browser: {e_link}</p>
</td></tr></table>
</td></tr></table>
</body></html>
"""


def staff_invitation_message(
    *, to: str, full_name: str, organization_name: str, role_label: str, link: str,
    expires_at: datetime,
) -> OutboundMessage:  # fmt: skip
    expiry = format_expiry(expires_at)
    once = "This link is personal and can be used once. Do not forward it."
    body = (
        f"Hello {full_name},\n\n"
        f"An administrator at {organization_name} has invited you to VerifyAI as "
        f"{role_label}.\n\n"
        f"Activate your account and create your password:\n\n{link}\n\n"
        f"This invitation expires: {expiry}\n\n{once}\n\n{NOT_EXPECTED_INVITE}\n\n"
        "Regards,\nVerifyAI\n"
    )
    html = _html(
        INVITATION_SUBJECT,
        [
            f"Hello {escape(full_name)},",
            f"An administrator at {escape(organization_name)} has invited you to VerifyAI as "
            f"<strong>{escape(role_label)}</strong>.",
            "Use the secure link below to activate your account and create your password.",
        ],
        "Activate account",
        link,
        [f"This invitation expires: {expiry}", once, NOT_EXPECTED_INVITE],
    )
    return OutboundMessage(
        kind=INVITATION_KIND, to=to, subject=INVITATION_SUBJECT, body=body, html=html
    )


def password_reset_message(
    *, to: str, full_name: str, link: str, expires_at: datetime
) -> OutboundMessage:
    expiry = format_expiry(expires_at)
    once = "This link can be used once."
    body = (
        f"Hello {full_name},\n\n"
        "We received a request to reset the password for your VerifyAI account.\n\n"
        f"Choose a new password:\n\n{link}\n\n"
        f"This link expires: {expiry}\n\n{once}\n\n{NOT_EXPECTED_RESET}\n\n"
        "Regards,\nVerifyAI\n"
    )
    html = _html(
        RESET_SUBJECT,
        [
            f"Hello {escape(full_name)},",
            "We received a request to reset the password for your VerifyAI account.",
        ],
        "Choose a new password",
        link,
        [f"This link expires: {expiry}", once, NOT_EXPECTED_RESET],
    )
    return OutboundMessage(kind=RESET_KIND, to=to, subject=RESET_SUBJECT, body=body, html=html)
