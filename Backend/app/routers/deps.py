"""Dependencies shared by the routers."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext, get_auth_context, requires_role
from app.core.db import get_db

Db = Annotated[AsyncSession, Depends(get_db)]
CurrentUser = Annotated[AuthContext, Depends(get_auth_context)]
Manager = Annotated[AuthContext, Depends(requires_role("admin", "manager"))]
Admin = Annotated[AuthContext, Depends(requires_role("admin"))]
