from fastapi import APIRouter, HTTPException, Response
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator

from backend.auth import CurrentUser, Db
from backend.config import settings
from backend.jobs import JobStatus
from backend.knowledge_ingest import MAX_DOCUMENT_BYTES
from backend.models import BackgroundJob, Organisation
from backend.knowledge_publish import publish_knowledge
from backend.retire_knowledge import retire_document

router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])


class KnowledgeImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_version: str = Field(min_length=1, max_length=100)
    source_key: str = Field(min_length=1, max_length=300)
    title: str = Field(min_length=1, max_length=200)
    source_url: AnyHttpUrl
    content: str = Field(min_length=1, max_length=MAX_DOCUMENT_BYTES)

    @field_validator("product_version", "source_key", "title")
    @classmethod
    def strip_metadata(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Must not be blank")
        return value.strip()

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("Provide non-empty text without null characters")
        if len(value.encode("utf-8")) > MAX_DOCUMENT_BYTES:
            raise ValueError("Document exceeds 1 MiB")
        return value


@router.post("/import/jobs", response_model=JobStatus, status_code=202)
def queue_knowledge_import(request: KnowledgeImportRequest, user: CurrentUser, db: Db):
    if not settings.document_jobs_enabled:
        raise HTTPException(status_code=404, detail="Document jobs unavailable")
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    organisation = db.get(Organisation, user.organisation_id)
    if organisation is None or organisation.demo_expires_at is not None:
        raise HTTPException(status_code=403, detail="Permanent organisation required")

    job = BackgroundJob(
        organisation_id=user.organisation_id,
        requested_by_id=user.id,
        kind="knowledge.ingest",
        payload=request.model_dump(mode="json"),
    )
    db.add(job)
    db.flush()
    response = JobStatus.model_validate(job)
    db.commit()
    return response


class KnowledgePublicationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    product_version: str = Field(min_length=1, max_length=100)


class KnowledgePublicationResponse(BaseModel):
    publication_id: int
    product_version: str


@router.post(
    "/publications", response_model=KnowledgePublicationResponse, status_code=201
)
def publish_organisation_knowledge(
    request: KnowledgePublicationRequest, user: CurrentUser, db: Db
):
    if not settings.document_jobs_enabled:
        raise HTTPException(status_code=404, detail="Document jobs unavailable")
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    try:
        publication = publish_knowledge(
            db,
            organisation_id=user.organisation_id,
            product_version=request.product_version,
        )
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error

    response = KnowledgePublicationResponse(
        publication_id=publication.id,
        product_version=request.product_version,
    )
    db.commit()
    return response


class KnowledgeRetirementRequest(KnowledgePublicationRequest):
    source_key: str = Field(min_length=1, max_length=300)


@router.post("/documents/retire", status_code=204)
def retire_organisation_document(
    request: KnowledgeRetirementRequest, user: CurrentUser, db: Db
) -> Response:
    if not settings.document_jobs_enabled:
        raise HTTPException(status_code=404, detail="Document jobs unavailable")
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    organisation = db.get(Organisation, user.organisation_id)
    if organisation is None or organisation.demo_expires_at is not None:
        raise HTTPException(status_code=403, detail="Permanent organisation required")

    if not retire_document(
        db,
        organisation_id=user.organisation_id,
        product_version=request.product_version,
        source_key=request.source_key,
    ):
        raise HTTPException(status_code=404, detail="Active knowledge source not found")

    db.commit()
    return Response(status_code=204)


@router.get("/status")
def knowledge_jobs_status(user: CurrentUser) -> dict[str, bool]:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return {"enabled": settings.document_jobs_enabled}
