from pydantic import BaseModel, field_validator
from typing import Any, Optional
from datetime import datetime
from enum import Enum


class Severity(str, Enum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class Action(str, Enum):
    rollback = "rollback"
    restart = "restart"
    scale_up = "scale_up"
    notify_human = "notify_human"
    no_action = "no_action"


class ApprovalStatus(str, Enum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"


# --- Inbound ---

class EventPayload(BaseModel):
    project_id: str
    environment_id: str
    severity: Severity
    signal: str
    context: dict[str, Any]
    timestamp: datetime

    @field_validator("project_id", "environment_id", "signal")
    @classmethod
    def not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("field cannot be empty")
        return v


# --- Internal DB rows (returned via API) ---

class DecisionOut(BaseModel):
    action: Action
    confidence: float
    reasoning: str
    safe_to_auto: bool


class EventOut(BaseModel):
    id: str
    project_id: str
    environment_id: str
    severity: Severity
    signal: str
    context: dict[str, Any]
    timestamp: datetime
    status: str  # pending | executed | awaiting_approval
    decision: Optional[DecisionOut] = None
    created_at: datetime


class ApprovalOut(BaseModel):
    id: str
    event_id: str
    action: Action
    status: ApprovalStatus
    created_at: datetime
    resolved_at: Optional[datetime] = None
    feedback: Optional[str] = None
