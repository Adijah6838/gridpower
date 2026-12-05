import os
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

URL = os.getenv("DATABASE_URL", "postgresql+asyncpg://gridpower:gridpower@localhost:55434/gridpower")
engine = create_async_engine(URL, pool_pre_ping=True, pool_size=10)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_db():
    async with SessionLocal() as s:
        yield s