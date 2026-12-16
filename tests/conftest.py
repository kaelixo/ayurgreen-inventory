import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.core.config import settings
from app.models.base import Base
from app.core.database import get_db, configure_sqlite
from app.core import login_limiter
from app.main import app
from app.services.auth_service import seed_roles_and_permissions, create_user
from app.models.unit import UnitMaster
from app.schemas.auth import UserCreate

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"

@pytest_asyncio.fixture(scope="function")
async def db_session():
    test_engine = create_async_engine(TEST_DATABASE_URL, echo=False)
    configure_sqlite(test_engine)  # Same foreign-key rules as the real database.
    login_limiter.reset()
    
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    TestSession = async_sessionmaker(bind=test_engine, class_=AsyncSession, expire_on_commit=False)

    async with TestSession() as session:
        # Seed roles & permissions
        await seed_roles_and_permissions(session)

        # Seed units
        units_seed = [
            ("PACK", "Pack", "COUNT", 0),
            ("CARTON", "Carton", "COUNT", 0),
            ("KG", "Kilogram", "WEIGHT", 3),
            ("G", "Gram", "WEIGHT", 2),
            ("PCS", "Pieces", "COUNT", 0),
        ]
        for code, name, dim, prec in units_seed:
            session.add(UnitMaster(code=code, name=name, dimension=dim, precision=prec, is_active=True))
        await session.commit()

        # Seed users with different roles
        # 1. Manager
        await create_user(
            session,
            UserCreate(
                username="manager_test",
                password="Password123!",
                full_name="Test Manager",
                role_names=["MANAGER"]
            )
        )
        # 2. Inventory Staff
        await create_user(
            session,
            UserCreate(
                username="staff_test",
                password="Password123!",
                full_name="Test Staff",
                role_names=["INVENTORY_STAFF"]
            )
        )
        # 3. Billing Reader
        await create_user(
            session,
            UserCreate(
                username="reader_test",
                password="Password123!",
                full_name="Test Billing Reader",
                role_names=["BILLING_READER"]
            )
        )

        yield session

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await test_engine.dispose()

@pytest_asyncio.fixture(scope="function")
async def client(db_session: AsyncSession):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    app.dependency_overrides.clear()

async def get_auth_token(client: AsyncClient, username: str, password: str = "Password123!") -> str:
    response = await client.post(
        "/api/v1/auth/login",
        data={"username": username, "password": password}
    )
    assert response.status_code == 200, f"Login failed for {username}: {response.text}"
    return response.json()["access_token"]
