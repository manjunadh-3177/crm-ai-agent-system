"""Turn an approved draft into the exact email or text that is sent."""

from __future__ import annotations

import html
import re

from app.ai.compliance import build_unsubscribe_url
from app.models import Contact, EmailDraft, Team
from app.providers.messaging import EmailContent

SMS_MAX_LENGTH = 320
SMS_OPT_OUT = "Reply STOP to opt out."


def render_email(draft: EmailDraft, *, contact: Contact, team: Team) -> EmailContent:
    """Add the signature and the legally required footer to a draft."""
    unsubscribe_url = build_unsubscribe_url(team_id=team.id, contact_id=contact.id)
    signature = (team.email_signature or f"Best regards,\n{team.name}").strip()
    sender = ", ".join(part for part in (team.name, (team.postal_address or "").strip()) if part)
    body = draft.body.strip()

    text = f"{body}\n\n{signature}\n\n--\n{sender}\nUnsubscribe: {unsubscribe_url}\n"
    main = "".join(_paragraph(block) for block in re.split(r"\n\s*\n", f"{body}\n\n{signature}"))
    markup = (
        '<!doctype html><html><body style="font-family:Arial,sans-serif;font-size:15px;line-height:1.5;color:#1f2937">'
        f"{main}"
        '<hr style="border:none;border-top:1px solid #e5e7eb;margin:24px 0">'
        f'<p style="font-size:12px;color:#6b7280">{html.escape(sender)}<br>'
        f'<a href="{html.escape(unsubscribe_url)}" style="color:#6b7280">Unsubscribe</a></p>'
        "</body></html>"
    )
    return EmailContent(subject=draft.subject.strip(), text=text, html=markup, unsubscribe_url=unsubscribe_url)


def _paragraph(block: str) -> str:
    return f'<p style="margin:0 0 16px">{html.escape(block.strip()).replace(chr(10), "<br>")}</p>'


def render_sms(draft: EmailDraft) -> str:
    """Shorten a draft to a text message that ends with opt-out instructions."""
    message = re.sub(r"\s+", " ", draft.body).strip() or draft.subject.strip()
    limit = SMS_MAX_LENGTH - len(SMS_OPT_OUT) - 1
    if len(message) > limit:
        message = f"{message[: limit - 3].rsplit(' ', 1)[0].rstrip(' ,;:.-')}..."
    return f"{message} {SMS_OPT_OUT}"
