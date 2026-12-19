"""Select the configured messaging providers."""

from __future__ import annotations

from pydantic import SecretStr

from app.core.config import get_settings
from app.providers.messaging.base import EmailProvider, SmsProvider
from app.providers.messaging.resend import ResendEmailProvider
from app.providers.messaging.stub import StubEmailProvider, StubSmsProvider
from app.providers.messaging.twilio import TwilioSmsProvider


class ProviderNotConfiguredError(RuntimeError):
    """A real provider was selected without the settings it needs."""


def _required(value: SecretStr | str | None, name: str) -> str:
    raw = value.get_secret_value() if isinstance(value, SecretStr) else value
    if not raw or not raw.strip():
        raise ProviderNotConfiguredError(f"{name} is not configured.")
    return raw.strip()


def get_email_provider() -> EmailProvider:
    settings = get_settings()
    if settings.email_provider == "resend":
        return ResendEmailProvider(
            api_key=_required(settings.resend_api_key, "RESEND_API_KEY"),
            from_email=_required(settings.email_from, "EMAIL_FROM"),
            redirect_to=settings.email_redirect_to,
        )
    return StubEmailProvider()


def get_sms_provider() -> SmsProvider:
    settings = get_settings()
    if settings.sms_provider == "twilio":
        return TwilioSmsProvider(
            account_sid=_required(settings.twilio_account_sid, "TWILIO_ACCOUNT_SID"),
            auth_token=_required(settings.twilio_auth_token, "TWILIO_AUTH_TOKEN"),
            from_number=_required(settings.twilio_phone_number, "TWILIO_PHONE_NUMBER"),
        )
    return StubSmsProvider()
