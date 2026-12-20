from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from backend.accounts import router as accounts_router
from backend.auth import router as auth_router
from backend.config import settings
from backend.tickets import router as tickets_router
from backend.attachments import router as attachments_router
from backend.demo_routes import router as demo_router
from backend.invitations import router as invitations_router
from backend.jobs import router as jobs_router
from backend.knowledge_routes import router as knowledge_router
from backend.operations import router as operations_router
from backend.integrations import router as integrations_router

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

app.include_router(accounts_router)

app.include_router(auth_router)

app.include_router(tickets_router)

app.include_router(attachments_router)

@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/")
def root():
    return {
        "name": "SupportDesk AI",
        "version": "0.1.0",
    }
