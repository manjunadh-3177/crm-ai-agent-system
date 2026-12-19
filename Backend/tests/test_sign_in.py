"""Sign-in with real signed tokens. Only the download of Auth0's public keys is replaced."""

import time
from types import SimpleNamespace
from uuid import uuid4

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core import auth
from app.core.config import get_settings
from app.main import app

DOMAIN = "example.auth0.com"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
async def api(database: str, monkeypatch: pytest.MonkeyPatch):
    """The API with sign-in switched on."""
    for name, value in {"auth_disabled": False, "auth0_domain": DOMAIN, "auth0_audience": "crm-api"}.items():
        monkeypatch.setattr(get_settings(), name, value)
    keys = SimpleNamespace(get_signing_key_from_jwt=lambda _token: SimpleNamespace(key=KEY.public_key()))
    monkeypatch.setitem(auth._jwks_clients, DOMAIN, keys)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        yield client


def _headers(*, key: rsa.RSAPrivateKey = KEY, **overrides: object) -> dict[str, str]:
    claims = {
        "sub": "auth0|1",
        "iss": f"https://{DOMAIN}/",
        "aud": "crm-api",
        "exp": int(time.time()) + 60,
        "email": f"{uuid4().hex}@example.com",
        "email_verified": True,
        **overrides,
    }
    return {"Authorization": f"Bearer {jwt.encode(claims, key, algorithm='RS256')}"}


async def test_first_sign_in_creates_one_workspace(api) -> None:
    headers = _headers(name="Grace Hopper")
    first = (await api.get("/api/v1/me", headers=headers)).json()
    assert (first["full_name"], first["role"], first["auth_disabled"]) == ("Grace Hopper", "admin", False)
    assert (await api.get("/api/v1/me", headers=headers)).json() == first
    assert len((await api.get("/api/v1/stages", headers=headers)).json()) > 0


@pytest.mark.parametrize(
    ("overrides", "status"),
    [
        ({"key": OTHER_KEY}, 401),
        ({"aud": "another-api"}, 401),
        ({"iss": "https://evil.example.com/"}, 401),
        ({"exp": int(time.time()) - 60}, 401),
        ({"email_verified": False}, 403),
    ],
    ids=["wrong key", "wrong audience", "wrong issuer", "expired", "unverified email"],
)
async def test_bad_tokens_are_rejected(api, overrides, status) -> None:
    assert (await api.get("/api/v1/me", headers=_headers(**overrides))).status_code == status


async def test_unsigned_tokens_are_rejected(api) -> None:
    claims = {"sub": "auth0|1", "iss": f"https://{DOMAIN}/", "aud": "crm-api", "exp": int(time.time()) + 60}
    token = jwt.encode(claims, None, algorithm="none")
    assert (await api.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})).status_code == 401
