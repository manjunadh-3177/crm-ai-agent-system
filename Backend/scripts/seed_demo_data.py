"""Create the demo workspace that is used when AUTH_DISABLED=true. Safe to run again."""

import asyncio

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import AsyncSessionLocal, engine
from app.models import Team, User, UserRole
from app.services.seeding import seed_demo_data, seed_workspace


async def main() -> None:
    """Seed only an empty, non-production database."""
    if get_settings().is_production:
        print("Skipped: demo data is never added to production.")
        return
    async with AsyncSessionLocal() as session:
        if await session.scalar(select(Team.id).limit(1)) is not None:
            print("Skipped: the database already has a workspace.")
            return
        team = Team(name="Acufy Demo", timezone="America/New_York")
        session.add(team)
        await session.flush()
        owner = User(team_id=team.id, email="demo@example.com", full_name="Morgan Lee", role=UserRole.ADMIN)
        session.add(owner)
        await session.flush()
        await seed_workspace(session, team_id=team.id, owner=owner)
        await seed_demo_data(session, team=team, owner=owner)
        await session.commit()
        print("Created the demo workspace.")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
