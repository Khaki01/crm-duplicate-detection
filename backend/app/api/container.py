from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.session import create_engine, create_sessionmaker
from app.services.applications import ApplicationProcessor
from app.services.contracts import ContractValidator
from app.services.reviews import ReviewService
from app.services.runs import RunService
from app.services.scenarios import ScenarioCatalog


@dataclass
class Container:
    engine: AsyncEngine
    sessionmaker: async_sessionmaker[AsyncSession]
    scenarios: ScenarioCatalog
    processor: ApplicationProcessor
    runs: RunService
    reviews: ReviewService

    @classmethod
    def build(cls, settings: Settings) -> "Container":
        engine = create_engine(settings.database_url)
        sessionmaker = create_sessionmaker(engine)
        validator = ContractValidator(settings.schemas_dir)
        scenarios = ScenarioCatalog.from_file(settings.mock_path)
        processor = ApplicationProcessor(validator, settings.default_phone_region)
        runs = RunService(
            sessionmaker, processor, scenarios, validator, settings.default_phone_region
        )
        return cls(engine, sessionmaker, scenarios, processor, runs, ReviewService())


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


ContainerDep = Annotated[Container, Depends(get_container)]


async def get_session(container: ContainerDep) -> AsyncIterator[AsyncSession]:
    async with container.sessionmaker() as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]
