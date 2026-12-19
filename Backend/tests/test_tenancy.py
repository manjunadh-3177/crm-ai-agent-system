"""Teams cannot see or change each other's data, even when a query forgets the team filter."""

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, delete, select, update
from sqlalchemy.exc import ProgrammingError

from app.core.db import Base, tenant_session
from app.models import AuditLog, Contact, UserRole


async def test_other_teams_records_look_missing(make_workspace) -> None:
    ours, theirs = await make_workspace(), await make_workspace()
    contact = await theirs.add_contact()
    assert await ours.call("GET", "/contacts") == []
    await ours.call("PATCH", f"/contacts/{contact['id']}", json={"first_name": "Eve"}, expect=404)
    await ours.call("DELETE", f"/contacts/{contact['id']}", expect=404)
    await ours.call(
        "POST",
        "/deals",
        json={"name": "Theft", "stage_id": str(ours.stages["Lead"]), "contact_id": contact["id"]},
        expect=404,
    )


async def test_database_enforces_isolation(make_workspace) -> None:
    ours, theirs = await make_workspace(), await make_workspace()
    await ours.add_contact()
    await theirs.add_contact()
    async with tenant_session(ours.team_id) as db:
        teams = set(await db.scalars(select(Contact.team_id)))
        await db.commit()  # The tenant context must survive a commit.
        teams |= set(await db.scalars(select(Contact.team_id)))
        assert teams == {ours.team_id}
        db.add(Contact(team_id=theirs.team_id, first_name="E", last_name="V", email="eve@example.com"))
        with pytest.raises(ProgrammingError, match="row-level security"):
            await db.flush()


@pytest.mark.parametrize("statement", [update(AuditLog).values(action="edited"), delete(AuditLog)])
async def test_audit_log_is_append_only(workspace, statement) -> None:
    async with tenant_session(workspace.team_id) as db:
        with pytest.raises(ProgrammingError, match="permission denied"):
            await db.execute(statement.execution_options(synchronize_session=False))


async def test_roles(make_workspace) -> None:
    rep = await make_workspace(role=UserRole.REP)
    for path in ("/reports/summary", "/agents", "/audit-logs", "/ai/forecast"):
        await rep.call("GET", path, expect=403)
    await rep.call("PATCH", "/team", json={"name": "Mine"}, expect=403)


def test_migrations_match_the_models(database: str) -> None:
    engine = create_engine(database)
    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []
    engine.dispose()


async def test_me_describes_the_signed_in_user(workspace) -> None:
    me = await workspace.call("GET", "/me")
    assert (me["user_id"], me["team_id"], me["role"]) == (str(workspace.user_id), str(workspace.team_id), "admin")
