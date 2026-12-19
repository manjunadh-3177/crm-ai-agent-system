"""Shared fixtures.

Unit tests need nothing. Integration tests need an empty PostgreSQL database whose name ends in
``_test``; they are skipped when it cannot be reached, except in CI.
"""

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

import pytest

os.environ.update(APP_ENV="test", AUTH_DISABLED="true", EMAIL_PROVIDER="stub", SMS_PROVIDER="stub")
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://postgres:postgres@localhost:5432/acufycrm_test")
# Nothing listens here, so jobs run in this process instead of in a worker.
os.environ["REDIS_URL"] = "redis://127.0.0.1:1/0"

from app.core.config import Settings  # noqa: E402

# Never read the developer's .env file: it may hold real API keys.
Settings.model_config["env_file"] = None

import httpx  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine, make_url, text  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402

from app import jobs  # noqa: E402
from app.core import auth  # noqa: E402
from app.core.db import AsyncSessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import DealStage, Team, User, UserRole  # noqa: E402
from app.services.seeding import seed_workspace  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def database() -> Iterator[str]:
    """Recreate the schema with the real migrations."""
    url = os.environ["DATABASE_URL"]
    if not (make_url(url).database or "").endswith("_test"):
        pytest.exit("Refusing to run: DATABASE_URL must name a database that ends in _test.")
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(text("DROP SCHEMA public CASCADE"))
            connection.execute(text("CREATE SCHEMA public"))
    except OperationalError:
        if os.environ.get("CI"):
            raise
        pytest.skip("PostgreSQL is not available.")
    command.upgrade(Config(str(BACKEND_DIR / "alembic.ini")), "head")
    yield url
    engine.dispose()


@dataclass
class Workspace:
    """A team with one admin and an HTTP client signed in as them."""

    team_id: UUID
    user_id: UUID
    stages: dict[str, UUID]
    client: httpx.AsyncClient

    async def call(self, method: str, path: str, *, expect: int = 200, **kwargs):
        """Call the API, wait for background work, and return the JSON body."""
        response = await self.client.request(method, f"/api/v1{path}", **kwargs)
        await finish_jobs()
        assert response.status_code == expect, response.text
        return response.json() if response.content else None

    async def add_contact(self, **overrides):
        payload = {
            "first_name": "Ada",
            "last_name": "Lovelace",
            "email": f"ada-{uuid4().hex[:8]}@example.com",
            "consent_email": True,
        }
        return await self.call("POST", "/contacts", json={**payload, **overrides}, expect=201)


async def finish_jobs() -> None:
    """Wait until in-process background jobs are done."""
    while jobs._inline_tasks:
        await asyncio.wait(set(jobs._inline_tasks), timeout=30)


@pytest.fixture
async def make_workspace(database: str, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator:
    """Create workspaces. Each client is signed in to its own team."""
    contexts: dict[str, auth.AuthContext] = {}
    clients: list[httpx.AsyncClient] = []

    async def resolve(request) -> auth.AuthContext:
        return contexts[request.headers["x-test-user"]]

    monkeypatch.setattr(auth, "resolve_request_auth_context", resolve)

    async def make(*, role: UserRole = UserRole.ADMIN, postal_address: str | None = "1 Test Street") -> Workspace:
        async with AsyncSessionLocal() as session:
            team = Team(name="Test Team", timezone="UTC", postal_address=postal_address)
            session.add(team)
            await session.flush()
            user = User(team_id=team.id, email=f"{uuid4().hex}@example.com", full_name="Test User", role=role)
            session.add(user)
            await session.flush()
            stages: dict[str, DealStage] = await seed_workspace(session, team_id=team.id, owner=user)
            await session.commit()
        contexts[str(user.id)] = auth.AuthContext(
            user_id=str(user.id),
            email=user.email,
            team_id=team.id,
            team_name=team.name,
            role=role.value,
            full_name=user.full_name,
            auth_disabled=True,
        )
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            headers={"x-test-user": str(user.id)},
        )
        clients.append(client)
        return Workspace(team.id, user.id, {name: stage.id for name, stage in stages.items()}, client)

    yield make
    for client in clients:
        await client.aclose()


@pytest.fixture
async def workspace(make_workspace) -> Workspace:
    """One workspace with an admin."""
    return await make_workspace()


@pytest.fixture
async def anonymous() -> AsyncIterator[httpx.AsyncClient]:
    """A client that is not signed in."""
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        yield client
