"""Test fixtures.

Integration tests need PostgreSQL (advisory locks, partial unique indexes and transactional
rollback are part of what is being tested). Point CRM_TEST_DATABASE_URL at a database whose
name ends with "_test"; its public schema is recreated and migrated once per session.
Every test gets its own workspace seeded from mock.json, so tests never share CRM data.
"""

import os
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.session import create_engine, create_sessionmaker
from app.services.applications import ApplicationProcessor, ProcessingResult
from app.services.contracts import ContractValidator
from app.services.importer import create_workspace
from app.services.runs import RunService
from app.services.scenarios import ScenarioCatalog

BACKEND = Path(__file__).resolve().parents[1]
DEFAULT_TEST_URL = "postgresql+asyncpg://crm:crm@localhost:5433/crm_test"


@pytest.fixture(scope="session")
def settings() -> Settings:
    url = os.environ.get("CRM_TEST_DATABASE_URL", DEFAULT_TEST_URL)
    database = make_url(url).database or ""
    if not database.endswith("_test"):
        pytest.exit(f"Refusing to run tests against '{database}': name must end with _test")
    return Settings(database_url=url)


@pytest.fixture(scope="session")
async def engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(settings.database_url)
    async with engine.begin() as connection:
        await connection.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        await connection.execute(text("CREATE SCHEMA public"))

        def migrate(sync_connection: Any) -> None:
            config = Config(str(BACKEND / "alembic.ini"))
            config.set_main_option("script_location", str(BACKEND / "app" / "migrations"))
            config.attributes["connection"] = sync_connection
            config.attributes["configure_logger"] = False
            command.upgrade(config, "head")

        await connection.run_sync(migrate)
    yield engine
    await engine.dispose()


@pytest.fixture(scope="session")
def sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_sessionmaker(engine)


@pytest.fixture(scope="session")
def validator(settings: Settings) -> ContractValidator:
    return ContractValidator(settings.schemas_dir)


@pytest.fixture(scope="session")
def scenarios(settings: Settings) -> ScenarioCatalog:
    return ScenarioCatalog.from_file(settings.mock_path)


@pytest.fixture(scope="session")
def processor(validator: ContractValidator) -> ApplicationProcessor:
    return ApplicationProcessor(validator, "US")


@pytest.fixture(scope="session")
def run_service(
    sessionmaker: async_sessionmaker[AsyncSession],
    processor: ApplicationProcessor,
    scenarios: ScenarioCatalog,
    validator: ContractValidator,
) -> RunService:
    return RunService(sessionmaker, processor, scenarios, validator, "US")


@pytest.fixture
async def workspace(
    sessionmaker: async_sessionmaker[AsyncSession],
    scenarios: ScenarioCatalog,
    validator: ContractValidator,
) -> int:
    async with sessionmaker() as session, session.begin():
        return await create_workspace(session, "test", scenarios.initial_state, validator, "US")


Process = Callable[[dict[str, Any]], Awaitable[ProcessingResult]]


@pytest.fixture
def process(
    sessionmaker: async_sessionmaker[AsyncSession],
    processor: ApplicationProcessor,
    workspace: int,
) -> Process:
    async def run(body: dict[str, Any]) -> ProcessingResult:
        async with sessionmaker() as session, session.begin():
            return await processor.process(session, workspace, body)

    return run


@pytest.fixture
def body(scenarios: ScenarioCatalog) -> Callable[[str], dict[str, Any]]:
    """Scenario body by request_id (first occurrence)."""

    def get(request_id: str) -> dict[str, Any]:
        scenario = next(s for s in scenarios.scenarios if s.request_id == request_id)
        return dict(scenario.body)

    return get
