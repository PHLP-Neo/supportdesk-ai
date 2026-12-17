import hmac
import json
import os

from fastapi import FastAPI, Header, HTTPException, Request

app = FastAPI()
secret = os.environ["RESOLUTION_WEBHOOK_SECRET"].encode()
received_ids: set[int] = set()


@app.post("/webhooks/ticket-resolved")
async def receive(request: Request, x_supportdesk_signature: str = Header("")):
    body = await request.body()
    expected = "sha256=" + hmac.digest(secret, body, "sha256").hex()
    if not hmac.compare_digest(x_supportdesk_signature, expected):
        raise HTTPException(status_code=401, detail="Invalid signature")

    event_id = json.loads(body)["event_id"]
    applied = event_id not in received_ids
    received_ids.add(event_id)
    print(f"Verified event {event_id}, applied={applied}", flush=True)
    return {"applied": applied}