import hmac
import json
import os
import sqlite3
from contextlib import closing

from starlette.concurrency import run_in_threadpool
from fastapi import FastAPI, Header, HTTPException, Request

app = FastAPI()
secret = os.environ["RESOLUTION_WEBHOOK_SECRET"].encode()
database_path = os.environ["MOCK_WEBHOOK_DB"]


def record_event(event_id: int) -> bool:
    with closing(sqlite3.connect(database_path)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS received_events (event_id INTEGER PRIMARY KEY)"
        )
        result = db.execute(
            "INSERT INTO received_events (event_id) VALUES (?) "
            "ON CONFLICT (event_id) DO NOTHING",
            (event_id,),
        )
        return result.rowcount == 1


@app.post("/webhooks/ticket-resolved")
async def receive(request: Request, x_supportdesk_signature: str = Header("")):
    body = await request.body()
    expected = "sha256=" + hmac.digest(secret, body, "sha256").hex()
    if not hmac.compare_digest(x_supportdesk_signature, expected):
        raise HTTPException(status_code=401, detail="Invalid signature")

    event_id = json.loads(body)["event_id"]
    applied = await run_in_threadpool(record_event, event_id)
    print(f"Verified event {event_id}, applied={applied}", flush=True)
    return {"applied": applied}
