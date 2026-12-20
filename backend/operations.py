from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import and_, extract, func, select
from datetime import UTC, date, datetime, time

from backend.auth import CurrentUser, Db
from backend.models import Comment, Ticket, TicketAuditEvent, User, BackgroundJob

router = APIRouter(prefix="/api/v1/operations", tags=["operations"])


class OperationsSummary(BaseModel):
    open_by_status: dict[str, int]
    open_by_priority: dict[str, int]


@router.get("/summary", response_model=OperationsSummary)
def get_operations_summary(user: CurrentUser, db: Db):
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    open_by_status = {"open": 0, "in_progress": 0}
    open_by_priority = {"low": 0, "normal": 0, "high": 0, "urgent": 0}
    rows = db.execute(
        select(Ticket.status, Ticket.priority, func.count())
        .where(
            Ticket.organisation_id == user.organisation_id,
            Ticket.status.in_(tuple(open_by_status)),
        )
        .group_by(Ticket.status, Ticket.priority)
    )

    for status, priority, count in rows:
        open_by_status[status] += count
        open_by_priority[priority] += count

    return OperationsSummary(
        open_by_status=open_by_status,
        open_by_priority=open_by_priority,
    )


class OperationsDurations(BaseModel):
    start_date: date
    end_date: date
    ticket_count: int
    first_reply_median_seconds: float | None
    without_first_reply: int
    resolution_median_seconds: float | None
    without_resolution: int


@router.get("/durations", response_model=OperationsDurations)
def get_operations_durations(
    user: CurrentUser,
    db: Db,
    start_date: date,
    end_date: date,
):
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    if start_date > end_date:
        raise HTTPException(
            status_code=422, detail="Start date must be on or before end date"
        )

    start = datetime.combine(start_date, time.min, tzinfo=UTC)
    end = datetime.combine(end_date, time.max, tzinfo=UTC)

    first_reply = (
        select(func.min(Comment.created_at))
        .select_from(Comment)
        .join(
            User,
            and_(
                User.id == Comment.author_id,
                User.organisation_id == Comment.organisation_id,
            ),
        )
        .where(
            Comment.organisation_id == Ticket.organisation_id,
            Comment.ticket_id == Ticket.id,
            Comment.is_internal.is_(False),
            func.coalesce(Comment.author_role, User.role) == "agent",
            Comment.created_at >= Ticket.created_at,
        )
        .correlate(Ticket)
        .scalar_subquery()
    )
    first_resolution = (
        select(func.min(TicketAuditEvent.created_at))
        .where(
            TicketAuditEvent.organisation_id == Ticket.organisation_id,
            TicketAuditEvent.ticket_id == Ticket.id,
            TicketAuditEvent.changes["status"]["after"].as_string() == "resolved",
            TicketAuditEvent.created_at >= Ticket.created_at,
        )
        .correlate(Ticket)
        .scalar_subquery()
    )

    durations = (
        select(
            extract("epoch", first_reply - Ticket.created_at).label("reply_seconds"),
            extract("epoch", first_resolution - Ticket.created_at).label(
                "resolution_seconds"
            ),
        )
        .where(
            Ticket.organisation_id == user.organisation_id,
            Ticket.created_at >= start,
            Ticket.created_at <= end,
        )
        .subquery()
    )

    row = (
        db.execute(
            select(
                func.count().label("ticket_count"),
                func.percentile_cont(0.5)
                .within_group(durations.c.reply_seconds)
                .label("first_reply_median_seconds"),
                (func.count() - func.count(durations.c.reply_seconds)).label(
                    "without_first_reply"
                ),
                func.percentile_cont(0.5)
                .within_group(durations.c.resolution_seconds)
                .label("resolution_median_seconds"),
                (func.count() - func.count(durations.c.resolution_seconds)).label(
                    "without_resolution"
                ),
            )
        )
        .mappings()
        .one()
    )

    return OperationsDurations(start_date=start_date, end_date=end_date, **row)


class OperationsQueueMetrics(BaseModel):
    queued: int
    failed: int
    oldest_queued_age_seconds: float | None


@router.get("/queue", response_model=OperationsQueueMetrics)
def get_operations_queue(user: CurrentUser, db: Db):
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    queued = BackgroundJob.state == "queued"
    oldest_queued = func.min(BackgroundJob.created_at).filter(queued)

    row = (
        db.execute(
            select(
                func.count().filter(queued).label("queued"),
                func.count().filter(BackgroundJob.state == "failed").label("failed"),
                extract("epoch", func.now() - oldest_queued).label(
                    "oldest_queued_age_seconds"
                ),
            ).where(BackgroundJob.organisation_id == user.organisation_id)
        )
        .mappings()
        .one()
    )

    return OperationsQueueMetrics(**row)
