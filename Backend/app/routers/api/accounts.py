"""Account routes."""

from uuid import UUID

from fastapi import APIRouter, status

from app.models import Account
from app.routers.deps import CurrentUser, Db
from app.schemas.crm import AccountCreate, AccountDetailRead, AccountRead, AccountUpdate
from app.services import accounts

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.get("", response_model=list[AccountRead])
async def get_accounts(db: Db, auth: CurrentUser) -> list[Account]:
    """Return all accounts."""
    return await accounts.list_accounts(db, team_id=auth.team_id)


@router.post("", response_model=AccountRead, status_code=status.HTTP_201_CREATED)
async def post_account(payload: AccountCreate, db: Db, auth: CurrentUser) -> Account:
    """Create an account."""
    return await accounts.create_account(db, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.get("/{account_id}", response_model=AccountDetailRead)
async def get_account(account_id: UUID, db: Db, auth: CurrentUser) -> AccountDetailRead:
    """Return an account with its people, deals and totals."""
    return await accounts.get_account_detail(db, account_id, team_id=auth.team_id)


@router.patch("/{account_id}", response_model=AccountRead)
async def patch_account(account_id: UUID, payload: AccountUpdate, db: Db, auth: CurrentUser) -> Account:
    """Change an account."""
    return await accounts.update_account(db, account_id, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(account_id: UUID, db: Db, auth: CurrentUser) -> None:
    """Delete an account."""
    await accounts.delete_account(db, account_id, team_id=auth.team_id, actor_id=auth.user_id)
