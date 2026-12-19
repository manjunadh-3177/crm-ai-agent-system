"""The signed-in user, their team and its settings."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, status

from app.core.auth import AuthContext
from app.models import DealStage, Team, User
from app.routers.deps import Admin, CurrentUser, Db
from app.schemas.auth import MeResponse
from app.schemas.crm import DealStageRead, TeamRead, TeamUpdate, UserCreate, UserRead, UserRoleUpdate
from app.services import seeding, teams

router = APIRouter(tags=["workspace"])


@router.get("/me", response_model=MeResponse)
async def get_me(auth: CurrentUser) -> AuthContext:
    """Return the current user and team."""
    return auth


@router.get("/team", response_model=TeamRead)
async def get_team(db: Db, auth: CurrentUser) -> Team:
    """Return the workspace settings."""
    return await teams.get_team(db, team_id=auth.team_id)


@router.patch("/team", response_model=TeamRead)
async def patch_team(payload: TeamUpdate, db: Db, auth: Admin) -> Team:
    """Change the workspace settings."""
    return await teams.update_team(db, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.post("/team/sample-data", status_code=status.HTTP_204_NO_CONTENT)
async def post_sample_data(db: Db, auth: Admin) -> None:
    """Fill an empty workspace with fictional records."""
    if await seeding.has_crm_data(db, team_id=auth.team_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Sample data can only be added to an empty workspace."
        )
    team = await teams.get_team(db, team_id=auth.team_id)
    owner = await db.scalar(teams.user_query(auth.user_id, team_id=auth.team_id))
    if owner is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    await seeding.seed_demo_data(db, team=team, owner=owner)
    await db.commit()


@router.get("/users", response_model=list[UserRead])
async def get_users(db: Db, auth: CurrentUser) -> list[User]:
    """Return the people on the team."""
    return await teams.list_users(db, team_id=auth.team_id)


@router.post("/users", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def post_user(payload: UserCreate, db: Db, auth: Admin) -> User:
    """Add a person to the team."""
    return await teams.add_user(db, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.patch("/users/{user_id}", response_model=UserRead)
async def patch_user(user_id: UUID, payload: UserRoleUpdate, db: Db, auth: Admin) -> User:
    """Change a person's role."""
    return await teams.change_user_role(db, user_id, payload.role, team_id=auth.team_id, actor_id=auth.user_id)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(user_id: UUID, db: Db, auth: Admin) -> None:
    """Remove a person from the team."""
    await teams.remove_user(db, user_id, team_id=auth.team_id, actor_id=auth.user_id)


@router.get("/stages", response_model=list[DealStageRead])
async def get_stages(db: Db, auth: CurrentUser) -> list[DealStage]:
    """Return the pipeline stages in order."""
    return await teams.list_stages(db, team_id=auth.team_id)
