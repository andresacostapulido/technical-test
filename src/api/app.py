"""
Warden FastAPI application.
Endpoints:
  POST /events              — ingest degradation event
  GET  /events              — list all events
  GET  /events/{id}         — event detail + decision
  GET  /approvals           — pending approvals
  POST /approvals/{id}/approve
  POST /approvals/{id}/reject
  GET  /health
"""
import json
import logging
import uuid
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse

from src.handlers.actions import execute
from src.models.database import get_conn, init_db
from src.models.schemas import (
    Action,
    ApprovalOut,
    ApprovalStatus,
    EventOut,
    EventPayload,
    Severity,
)
from src.services.reasoning import reason

logging.basicConfig(
    level=logging.INFO,
    format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"%(extra_fields)s}',
)

# Simpler JSON logger
import logging


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        base = {
            "time": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for k, v in record.__dict__.items():
            if k not in logging.LogRecord.__dict__ and not k.startswith("_"):
                base[k] = v
        return json.dumps(base, default=str)


handler = logging.StreamHandler()
handler.setFormatter(JsonFormatter())
logging.root.handlers = [handler]
logging.root.setLevel(logging.INFO)

logger = logging.getLogger("warden")

app = FastAPI(title="Warden")


@app.on_event("startup")
def startup():
    init_db()


# ── helpers ──────────────────────────────────────────────────────────────────

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_history(project_id: str, environment_id: str, limit: int = 5) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT signal, decision, status FROM events
               WHERE project_id=? AND environment_id=?
               ORDER BY created_at DESC LIMIT ?""",
            (project_id, environment_id, limit),
        ).fetchall()
    history = []
    for r in rows:
        entry = {"signal": r["signal"], "status": r["status"]}
        if r["decision"]:
            entry["decision"] = json.loads(r["decision"])
        history.append(entry)
    return history


# ── routes ────────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/events", status_code=202)
async def ingest_event(payload: EventPayload):
    event_id = str(uuid.uuid4())
    now = _now()

    logger.info("event_received", extra={"event_id": event_id, "project_id": payload.project_id, "severity": payload.severity})

    # Fetch workload history for context
    history = _get_history(payload.project_id, payload.environment_id)

    # Reason
    try:
        decision = await reason(payload, history)
    except Exception as exc:
        logger.error("reasoning_failed", extra={"event_id": event_id, "error": str(exc)})
        raise HTTPException(status_code=502, detail=f"LLM reasoning failed: {exc}")

    decision_json = decision.model_dump_json()

    if decision.safe_to_auto:
        # Execute immediately
        try:
            await execute(decision.action, event_id, payload.project_id, payload.environment_id)
            status = "executed"
        except Exception as exc:
            logger.error("action_failed", extra={"event_id": event_id, "action": decision.action, "error": str(exc)})
            status = "action_failed"
    else:
        # Create approval request
        status = "awaiting_approval"
        approval_id = str(uuid.uuid4())
        with get_conn() as conn:
            conn.execute(
                "INSERT INTO approvals(id,event_id,action,status,created_at) VALUES(?,?,?,?,?)",
                (approval_id, event_id, decision.action, ApprovalStatus.pending, now),
            )
        # Notify on-call
        try:
            await execute(Action.notify_human, event_id, payload.project_id, payload.environment_id)
        except Exception:
            pass  # notification failure is non-fatal

    with get_conn() as conn:
        conn.execute(
            """INSERT INTO events(id,project_id,environment_id,severity,signal,context,timestamp,status,decision,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                event_id,
                payload.project_id,
                payload.environment_id,
                payload.severity,
                payload.signal,
                json.dumps(payload.context),
                payload.timestamp.isoformat(),
                status,
                decision_json,
                now,
            ),
        )

    return {"event_id": event_id, "status": status, "decision": decision.model_dump()}


@app.get("/events", response_model=list[EventOut])
def list_events():
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM events ORDER BY created_at DESC").fetchall()
    return [_row_to_event(r) for r in rows]


@app.get("/events/{event_id}", response_model=EventOut)
def get_event(event_id: str):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Event not found")
    return _row_to_event(row)


@app.get("/approvals", response_model=list[ApprovalOut])
def list_approvals():
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM approvals WHERE status=? ORDER BY created_at DESC",
            (ApprovalStatus.pending,),
        ).fetchall()
    return [_row_to_approval(r) for r in rows]


@app.post("/approvals/{approval_id}/approve", response_model=ApprovalOut)
async def approve(approval_id: str):
    approval = _get_approval_or_404(approval_id)
    if approval["status"] != ApprovalStatus.pending:
        raise HTTPException(status_code=409, detail="Approval already resolved")

    event = _get_event_row(approval["event_id"])
    try:
        await execute(
            Action(approval["action"]),
            approval["event_id"],
            event["project_id"],
            event["environment_id"],
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Action execution failed: {exc}")

    now = _now()
    with get_conn() as conn:
        conn.execute(
            "UPDATE approvals SET status=?,resolved_at=?,feedback=? WHERE id=?",
            (ApprovalStatus.approved, now, "approved_by_human", approval_id),
        )
        conn.execute("UPDATE events SET status='executed' WHERE id=?", (approval["event_id"],))

    logger.info("approval_approved", extra={"approval_id": approval_id, "action": approval["action"]})
    return _row_to_approval(_get_approval_or_404(approval_id))


@app.post("/approvals/{approval_id}/reject", response_model=ApprovalOut)
def reject(approval_id: str):
    approval = _get_approval_or_404(approval_id)
    if approval["status"] != ApprovalStatus.pending:
        raise HTTPException(status_code=409, detail="Approval already resolved")

    now = _now()
    with get_conn() as conn:
        conn.execute(
            "UPDATE approvals SET status=?,resolved_at=?,feedback=? WHERE id=?",
            (ApprovalStatus.rejected, now, "rejected_by_human", approval_id),
        )
        conn.execute("UPDATE events SET status='rejected' WHERE id=?", (approval["event_id"],))

    logger.info("approval_rejected", extra={"approval_id": approval_id})
    return _row_to_approval(_get_approval_or_404(approval_id))


# ── row mappers ───────────────────────────────────────────────────────────────

def _row_to_event(r) -> EventOut:
    from src.models.schemas import DecisionOut
    decision = DecisionOut(**json.loads(r["decision"])) if r["decision"] else None
    return EventOut(
        id=r["id"],
        project_id=r["project_id"],
        environment_id=r["environment_id"],
        severity=Severity(r["severity"]),
        signal=r["signal"],
        context=json.loads(r["context"]),
        timestamp=datetime.fromisoformat(r["timestamp"]),
        status=r["status"],
        decision=decision,
        created_at=datetime.fromisoformat(r["created_at"]),
    )


def _row_to_approval(r) -> ApprovalOut:
    return ApprovalOut(
        id=r["id"],
        event_id=r["event_id"],
        action=Action(r["action"]),
        status=ApprovalStatus(r["status"]),
        created_at=datetime.fromisoformat(r["created_at"]),
        resolved_at=datetime.fromisoformat(r["resolved_at"]) if r["resolved_at"] else None,
        feedback=r["feedback"],
    )


def _get_approval_or_404(approval_id: str):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Approval not found")
    return row


def _get_event_row(event_id: str):
    with get_conn() as conn:
        return conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
