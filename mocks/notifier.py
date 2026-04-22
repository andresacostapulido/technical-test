"""Mock notification service — simulates Slack/on-call webhook."""
import logging
from fastapi import FastAPI
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("mock-notifier")

app = FastAPI(title="Mock Notifier")


class NotifyRequest(BaseModel):
    event_id: str
    project_id: str
    environment_id: str
    message: str


@app.post("/notify")
def notify(req: NotifyRequest):
    logger.info(f"[NOTIFICATION] {req.project_id}/{req.environment_id}: {req.message} (event={req.event_id})")
    return {"status": "sent", "event_id": req.event_id}


@app.get("/health")
def health():
    return {"status": "ok"}
