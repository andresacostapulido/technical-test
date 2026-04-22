import json
import logging
import os
from typing import Any

import httpx

from src.models.schemas import Action, DecisionOut, EventPayload, Severity

logger = logging.getLogger(__name__)

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama3-8b-8192")
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

PROD_ENVS = {"prod", "production", "prd"}


def _apply_constraints(decision: DecisionOut, payload: EventPayload) -> DecisionOut:
    """Apply business rules that override LLM output."""
    safe = decision.safe_to_auto

    if payload.severity == Severity.critical:
        safe = False

    if decision.confidence < 0.7:
        safe = False

    if payload.environment_id.lower() in PROD_ENVS and decision.action in (
        Action.rollback,
        Action.scale_up,
    ):
        safe = False

    return decision.model_copy(update={"safe_to_auto": safe})


def _build_prompt(payload: EventPayload, history: list[dict[str, Any]]) -> str:
    history_block = ""
    if history:
        history_block = "\n\nWorkload history (most recent first):\n" + json.dumps(
            history, indent=2, default=str
        )

    return f"""You are Warden, an autonomous remediation engine for an Internal Developer Platform.

Analyze the following degradation event and return a JSON decision.

Event:
- project_id: {payload.project_id}
- environment_id: {payload.environment_id}
- severity: {payload.severity}
- signal: {payload.signal}
- context: {json.dumps(payload.context, default=str)}
- timestamp: {payload.timestamp}{history_block}

Respond ONLY with a valid JSON object with these fields:
{{
  "action": "<rollback|restart|scale_up|notify_human|no_action>",
  "confidence": <float 0.0-1.0>,
  "reasoning": "<explanation>",
  "safe_to_auto": <true|false>
}}"""


async def reason(payload: EventPayload, history: list[dict[str, Any]] | None = None) -> DecisionOut:
    prompt = _build_prompt(payload, history or [])

    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            GROQ_URL,
            headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
            json={
                "model": GROQ_MODEL,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.2,
            },
        )
        resp.raise_for_status()

    raw = resp.json()["choices"][0]["message"]["content"]

    # Strip markdown code fences if present
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]

    data = json.loads(raw)
    decision = DecisionOut(**data)

    decision = _apply_constraints(decision, payload)

    logger.info(
        "llm_decision",
        extra={
            "project_id": payload.project_id,
            "action": decision.action,
            "confidence": decision.confidence,
            "safe_to_auto": decision.safe_to_auto,
        },
    )
    return decision
