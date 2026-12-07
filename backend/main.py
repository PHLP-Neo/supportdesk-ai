from fastapi import FastAPI, HTTPException

app = FastAPI()

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/")
def root():
    return {
        "name": "SupportDesk AI",
        "version": "0.1.0"
    }


@app.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: int):
    if ticket_id <= 0:
        raise HTTPException(
            status_code=400,
            detail="Ticket ID must be positive",
        )

    return {"ticket_id": ticket_id}

@app.post("tickets", status_code=201)
def create_ticket(ticket: TicketCreate):
    return ticket