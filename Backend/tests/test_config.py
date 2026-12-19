"""Production refuses to start with development shortcuts."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings

SAFE = {
    "app_env": "production",
    "auth_disabled": False,
    "auth0_domain": "example.auth0.com",
    "auth0_audience": "crm-api",
    "app_secret_key": "0123456789abcdef" * 4,
    "public_app_url": "https://crm.example.com",
}


def test_safe_production_settings_are_accepted() -> None:
    assert Settings(**SAFE).is_production


@pytest.mark.parametrize(
    ("unsafe", "problem"),
    [
        ({"auth_disabled": True}, "AUTH_DISABLED"),
        ({"auth0_domain": ""}, "AUTH0_DOMAIN"),
        ({"app_secret_key": Settings.model_fields["app_secret_key"].default}, "APP_SECRET_KEY"),
        ({"app_secret_key": ""}, "APP_SECRET_KEY"),
        ({"public_app_url": "http://localhost:5173"}, "PUBLIC_APP_URL"),
    ],
)
def test_unsafe_production_settings_are_refused(unsafe, problem) -> None:
    with pytest.raises(ValidationError, match=problem):
        Settings(**{**SAFE, **unsafe})
