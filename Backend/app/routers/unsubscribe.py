"""Public unsubscribe page.

Opening the link only shows a button, because mail scanners open links on their own. Mail
clients use the POST request directly for one-click unsubscribe (RFC 8058).
"""

from html import escape

from fastapi import APIRouter, status
from fastapi.responses import HTMLResponse

from app.ai.compliance import read_unsubscribe_token
from app.core.db import tenant_session
from app.models import Contact, Team
from app.services.consent import record_consent

router = APIRouter(prefix="/unsubscribe", tags=["unsubscribe"], include_in_schema=False)

_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{title}</title>
<style>
body {{ font: 16px/1.5 system-ui, sans-serif; color: #111827; background: #f8fafc; margin: 0; }}
main {{ max-width: 28rem; margin: 15vh auto 0; padding: 2rem; background: #fff; border-radius: 12px; }}
button {{ font: inherit; padding: .6rem 1.2rem; border: 0; border-radius: 8px; color: #fff; background: #0f766e; }}
</style>
</head>
<body><main><h1>{title}</h1>{content}</main></body>
</html>"""


def _page(title: str, content: str, *, status_code: int = status.HTTP_200_OK) -> HTMLResponse:
    return HTMLResponse(_PAGE.format(title=escape(title), content=content), status_code=status_code)


def _invalid() -> HTMLResponse:
    return _page(
        "This link is not valid",
        "<p>Please use the unsubscribe link from the most recent email you received.</p>",
        status_code=status.HTTP_400_BAD_REQUEST,
    )


@router.get("")
async def confirm(token: str = "") -> HTMLResponse:
    """Ask for confirmation."""
    ids = read_unsubscribe_token(token)
    if ids is None:
        return _invalid()
    async with tenant_session(ids[0]) as db:
        team = await db.get(Team, ids[0])
    sender = escape(team.name) if team else "this sender"
    return _page(
        "Unsubscribe",
        f'<p>Stop receiving email from {sender}?</p><form method="post"><button>Unsubscribe</button></form>',
    )


@router.post("")
async def unsubscribe(token: str = "") -> HTMLResponse:
    """Withdraw email consent. Doing it twice is fine."""
    ids = read_unsubscribe_token(token)
    if ids is None:
        return _invalid()
    team_id, contact_id = ids
    async with tenant_session(team_id) as db:
        contact = await db.get(Contact, contact_id)
        if contact is not None and contact.team_id == team_id and contact.consent_email:
            await record_consent(db, contact, channel="email", granted=False, source="unsubscribe_link")
            await db.commit()
    return _page("You are unsubscribed", "<p>You will not receive any more email from this sender.</p>")
