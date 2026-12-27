"""FastAPI application for the AnswerTriage review workbench."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, config, db, service
from .schemas import PolicyPayload, ReviewPayload


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.ensure_seeded()
    yield


app = FastAPI(
    title="AnswerTriage API",
    version=__version__,
    description="Offline-first review workbench for UQLM confidence scores.",
    lifespan=lifespan,
)


def _connect():
    connection = db.connect()
    db.init_db(connection)
    return connection


def _not_found(error: service.NotFoundError) -> HTTPException:
    return HTTPException(status_code=404, detail=str(error))


@app.get("/api/health")
def health() -> dict:
    connection = _connect()
    try:
        run = service.active_run(connection)
        count = connection.execute("SELECT COUNT(*) AS n FROM items WHERE run_id = ?", (run["id"],)).fetchone()["n"]
        return {"status": "ok", "version": __version__, "run_id": run["id"], "items": count}
    except service.NotFoundError as error:
        raise _not_found(error) from error
    finally:
        connection.close()


@app.get("/api/overview")
def get_overview() -> dict:
    connection = _connect()
    try:
        return service.overview(connection)
    except service.NotFoundError as error:
        raise _not_found(error) from error
    finally:
        connection.close()


@app.get("/api/items")
def get_items(
    status: Literal["all", "pending", "reviewed"] = "all",
    tier: Literal["all", "attention", "auto_accept", "review", "hold"] = "all",
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    connection = _connect()
    try:
        return service.list_items(connection, status=status, tier=tier, query=q, limit=limit, offset=offset)
    except service.NotFoundError as error:
        raise _not_found(error) from error
    finally:
        connection.close()


@app.get("/api/items/{item_id}")
def get_item(item_id: int) -> dict:
    connection = _connect()
    try:
        return service.get_item(connection, item_id)
    except service.NotFoundError as error:
        raise _not_found(error) from error
    finally:
        connection.close()


@app.post("/api/items/{item_id}/review")
def submit_review(item_id: int, payload: ReviewPayload) -> dict:
    connection = _connect()
    try:
        return service.save_review(
            connection,
            item_id,
            decision=payload.decision,
            corrected_answer=payload.corrected_answer,
            note=payload.note,
            reviewer=payload.reviewer,
        )
    except service.NotFoundError as error:
        raise _not_found(error) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    finally:
        connection.close()


@app.post("/api/policy/simulate")
def simulate_policy(payload: PolicyPayload) -> dict:
    connection = _connect()
    try:
        return service.simulate_policy(connection, payload.accept_budget, payload.quarantine_budget)
    except service.NotFoundError as error:
        raise _not_found(error) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    finally:
        connection.close()


@app.post("/api/policy/apply")
def apply_policy(payload: PolicyPayload) -> dict:
    connection = _connect()
    try:
        return service.apply_policy(connection, payload.accept_budget, payload.quarantine_budget)
    except service.NotFoundError as error:
        raise _not_found(error) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    finally:
        connection.close()


if config.STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(config.STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    index_file = config.STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=503, detail="The frontend has not been built.")
    return FileResponse(index_file)
