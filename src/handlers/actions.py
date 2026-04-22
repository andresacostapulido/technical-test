"""
Action handlers — each calls the mock orchestrator or notification service.
All handlers are async and return a dict with execution metadata.
"""
import logging
import os
from typing import Any

import httpx

from src.models.schemas import Action

logger = logging.getLogger(__name__)

ORCHESTRATOR_URL = os.getenv("ORCHESTRATOR_URL", "http://mock-orchestrator:8001")
NOTIFY_URL = os.getenv("NOTIFY_URL", "http://mock-notifier:8002")


async def _post(url: str, payload: dict[str, Any]) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        return resp.json()


async def execute(action: Action, event_id: str, project_id: str, environment_id: str) -> dict[str, Any]:
    ctx = {"event_id": event_id, "project_id": project_id, "environment_id": environment_id}

    match action:
        case Action.rollback:
            result = await _post(f"{ORCHESTRATOR_URL}/rollback", ctx)
        case Action.restart:
            result = await _post(f"{ORCHESTRATOR_URL}/restart", ctx)
        case Action.scale_up:
            result = await _post(f"{ORCHESTRATOR_URL}/scale_up", ctx)
        case Action.notify_human:
            result = await _post(f"{NOTIFY_URL}/notify", {**ctx, "message": "Manual intervention required"})
        case Action.no_action:
            result = {"status": "no_action", "message": "Event logged, no action taken"}
        case _:
            raise ValueError(f"Unknown action: {action}")

    logger.info("action_executed", extra={"action": action, **ctx, "result": result})
    return result
