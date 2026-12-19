"""Adding people, changing roles and removing access."""

import asyncio
from uuid import UUID, uuid4

from fastapi import HTTPException

from app.core import auth
from app.core.config import get_settings
from app.core.db import AsyncSessionLocal, tenant_session
from app.events.ws import broadcast_ws_event, manager
from app.models import UserRole
from app.services import teams


async def _sign_in(email: str) -> auth.AuthContext:
    """Sign in through the real account lookup, as Auth0 would report the address."""
    claims = {"sub": "auth0|test", "email": email, "email_verified": True}
    async with AsyncSessionLocal() as session:
        return await auth._auth_context_from_claims(claims, get_settings(), session, token="", auto_provision=True)


async def _add(workspace, **overrides):
    person = {"email": f"{uuid4().hex}@example.com", "full_name": "Sam Rep", **overrides}
    return await workspace.call("POST", "/users", json=person, expect=201)


async def test_added_person_joins_the_team_and_loses_access_when_removed(workspace) -> None:
    person = await _add(workspace, email=f"{uuid4().hex}@Example.com")
    context = await _sign_in(person["email"])
    assert (context.team_id, context.role) == (workspace.team_id, "rep")

    await workspace.call("PATCH", f"/users/{person['id']}", json={"role": "manager"})
    assert (await _sign_in(person["email"])).role == "manager"

    deal = await workspace.call(
        "POST",
        "/deals",
        json={
            "name": "Owned",
            "stage_id": str(workspace.stages["Lead"]),
            "contact_id": (await workspace.add_contact())["id"],
            "owner_user_id": person["id"],
        },
        expect=201,
    )
    await workspace.call("DELETE", f"/users/{person['id']}", expect=204)
    assert (await workspace.call("GET", f"/deals/{deal['id']}"))["owner_user_id"] is None
    assert (await _sign_in(person["email"])).team_id != workspace.team_id

    actions = {log["action"] for log in await workspace.call("GET", "/audit-logs")}
    assert {"user.added", "user.role_changed", "user.removed"} <= actions


async def test_an_address_has_one_account_across_all_teams(make_workspace) -> None:
    first, second = await make_workspace(), await make_workspace()
    person = await _add(first)
    payload = {"email": person["email"].upper(), "full_name": "Copy"}
    await second.call("POST", "/users", json=payload, expect=409)


async def test_people_of_other_teams_cannot_be_changed(make_workspace) -> None:
    first, second = await make_workspace(), await make_workspace()
    person = await _add(first)
    await second.call("PATCH", f"/users/{person['id']}", json={"role": "admin"}, expect=404)
    await second.call("DELETE", f"/users/{person['id']}", expect=404)


async def test_only_admins_manage_people_and_nobody_changes_themselves(make_workspace) -> None:
    manager_workspace = await make_workspace(role=UserRole.MANAGER)
    payload = {"email": "new@example.com", "full_name": "New"}
    await manager_workspace.call("POST", "/users", json=payload, expect=403)

    workspace = await make_workspace()
    await workspace.call("PATCH", f"/users/{workspace.user_id}", json={"role": "rep"}, expect=409)
    await workspace.call("DELETE", f"/users/{workspace.user_id}", expect=409)


async def test_two_admins_cannot_demote_each_other(workspace) -> None:
    other = await _add(workspace, role="admin")

    async def demote(user_id: str, *, actor_id: str) -> int:
        async with tenant_session(workspace.team_id, actor_id) as db:
            try:
                await teams.change_user_role(
                    db, UUID(user_id), UserRole.REP, team_id=workspace.team_id, actor_id=actor_id
                )
            except HTTPException as exc:
                return exc.status_code
        return 200

    me = str(workspace.user_id)
    statuses = await asyncio.gather(demote(other["id"], actor_id=me), demote(me, actor_id=other["id"]))
    assert sorted(statuses) == [200, 403]
    roles = [user["role"] for user in await workspace.call("GET", "/users")]
    assert roles.count("admin") == 1


async def test_changing_people_closes_live_connections() -> None:
    class Socket:
        closed = False

        async def accept(self) -> None: ...

        async def close(self, code: int) -> None:
            self.closed = True

    team_id, ours, theirs = uuid4(), Socket(), Socket()
    await manager.connect(team_id, ours)
    await manager.connect(uuid4(), theirs)
    await broadcast_ws_event("team.members_changed", {"team_id": str(team_id)})
    assert (ours.closed, theirs.closed) == (True, False)
