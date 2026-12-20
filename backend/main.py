import json
import logging

from time import perf_counter
from uuid import uuid4
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse

from backend.accounts import router as accounts_router
from backend.auth import router as auth_router, Db
from backend.config import settings
from backend.tickets import router as tickets_router
from backend.attachments import router as attachments_router
from backend.demo_routes import router as demo_router
from backend.invitations import router as invitations_router
from backend.jobs import router as jobs_router
from backend.knowledge_routes import router as knowledge_router
from backend.operations import router as operations_router
from backend.integrations import router as integrations_router

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

request_logger = logging.getLogger("uvicorn.error")
app = FastAPI()
app.include_router(demo_router)
app.include_router(invitations_router)
app.include_router(jobs_router)
app.include_router(knowledge_router)
app.include_router(operations_router)
app.include_router(integrations_router)

@app.middleware("http")
async def check_request_origin(request: Request, call_next):
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        origin = request.headers.get("origin")

        if origin not in settings.allowed_origins:
            return JSONResponse(
                status_code=403,
                content={"detail": "Untrusted or missing request origin"},
            )

    return await call_next(request)


@app.middleware("http")
async def log_request(request: Request, call_next):
    request_id = uuid4().hex
    request.state.request_id = request_id
    started = perf_counter()
    status_code = 500

    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        route = request.scope.get("route")
        request_logger.info(
            json.dumps(
                {
                    "event": "http_request",
                    "request_id": request_id,
                    "method": request.method,
                    "route": getattr(route, "path", None),
                    "status": status_code,
                    "duration_ms": round((perf_counter() - started) * 1000, 2),
                }
            )
        )


app.include_router(accounts_router)

app.include_router(auth_router)

app.include_router(tickets_router)

app.include_router(attachments_router)

@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def readiness(db: Db):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Database unavailable") from None
    return {"status": "ready"}


@app.get("/")
def root():
    return {
        "name": "SupportDesk AI",
        "version": "0.1.0",
    }
