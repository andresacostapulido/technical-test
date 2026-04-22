"""Mock platform orchestrator — simulates rollback, restart, scale_up."""
import logging
from fastapi import FastAPI
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("mock-orchestrator")

app = FastAPI(title="Mock Orchestrator")


class ActionRequest(BaseModel):
    event_id: str
    project_id: str
    environment_id: str


@app.post("/rollback")
def rollback(req: ActionRequest):
    logger.info(f"ROLLBACK triggered for {req.project_id}/{req.environment_id}")
    return {"status": "ok", "action": "rollback", "event_id": req.event_id}


@app.post("/restart")
def restart(req: ActionRequest):
    logger.info(f"RESTART triggered for {req.project_id}/{req.environment_id}")
    return {"status": "ok", "action": "restart", "event_id": req.event_id}


@app.post("/scale_up")
def scale_up(req: ActionRequest):
    logger.info(f"SCALE_UP triggered for {req.project_id}/{req.environment_id}")
    return {"status": "ok", "action": "scale_up", "event_id": req.event_id}


@app.get("/health")
def health():
    return {"status": "ok"}
