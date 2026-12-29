import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.container import Container, ContainerDep
from app.api.routes import runs, workspaces
from app.config import Settings, get_settings
from app.errors import CrmError

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(
        level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        container = Container.build(settings)
        app.state.container = container
        interrupted = await container.runs.interrupt_unfinished()
        if interrupted:
            logger.warning("Marked %d unfinished run(s) as interrupted", interrupted)
        yield
        await container.engine.dispose()

    app = FastAPI(
        title="CRM duplicate detection",
        version="1.0.0",
        description="Application intake, duplicate detection and deal merging.",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(CrmError)
    async def crm_error(_: Request, error: CrmError) -> JSONResponse:
        return JSONResponse(status_code=error.status_code, content={"error": error.to_dict()})

    @app.exception_handler(RequestValidationError)
    async def request_error(_: Request, error: RequestValidationError) -> JSONResponse:
        details = [
            {"path": "/" + "/".join(map(str, e["loc"][1:])), "message": e["msg"]}
            for e in error.errors()
        ]
        content = {"code": "validation_failed", "message": "Invalid request", "details": details}
        return JSONResponse(status_code=422, content={"error": content})

    @app.get("/api/health", tags=["health"])
    async def health(container: ContainerDep) -> dict[str, str]:
        async with container.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        return {"status": "ok"}

    app.include_router(runs.router, prefix="/api")
    app.include_router(workspaces.router, prefix="/api")
    return app


app = create_app()
