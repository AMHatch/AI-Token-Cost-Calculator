"""Application entry point.

Architecture: monolith (see README). One FastAPI app wiring together the
pricing, ingestion, calculation, api, and web modules, with the pricing
refresh running as an in-process scheduled job.

Run with:  uvicorn app.main:app --reload
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlmodel import Session

from .db import get_engine, init_db
from .pricing.refresh import start_scheduler
from .pricing.seed import seed_if_empty

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with Session(get_engine()) as session:
        seed_if_empty(session)
    scheduler = start_scheduler()
    yield
    if scheduler:
        scheduler.shutdown(wait=False)


def create_app() -> FastAPI:
    app = FastAPI(title="AI Token Cost Calculator", lifespan=lifespan)

    from .api import routes_calc, routes_ingest, routes_pricing
    from .web import routes as web_routes

    app.include_router(routes_pricing.router)
    app.include_router(routes_calc.router)
    app.include_router(routes_ingest.router)
    app.include_router(web_routes.router)
    return app


app = create_app()
