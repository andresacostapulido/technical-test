"""
Tests covering:
1. Payload validation
2. safe_to_auto constraint logic
3. Action handler dispatch (mocked HTTP)
"""
import json
import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch, MagicMock

from src.models.schemas import Action, DecisionOut, EventPayload, Severity
from src.services.reasoning import _apply_constraints


# ── Fixtures ──────────────────────────────────────────────────────────────────

def make_payload(**kwargs) -> EventPayload:
    defaults = dict(
        project_id="payments-api",
        environment_id="dev",
        severity=Severity.high,
        signal="P99 latency spiked",
        context={"cpu": "80%"},
        timestamp=datetime.now(timezone.utc),
    )
    defaults.update(kwargs)
    return EventPayload(**defaults)


def make_decision(**kwargs) -> DecisionOut:
    defaults = dict(
        action=Action.restart,
        confidence=0.9,
        reasoning="High latency after deploy",
        safe_to_auto=True,
    )
    defaults.update(kwargs)
    return DecisionOut(**defaults)


# ── 1. Payload validation ─────────────────────────────────────────────────────

class TestPayloadValidation:
    def test_valid_payload(self):
        p = make_payload()
        assert p.project_id == "payments-api"

    def test_invalid_severity(self):
        with pytest.raises(Exception):
            make_payload(severity="extreme")

    def test_empty_project_id(self):
        with pytest.raises(Exception):
            make_payload(project_id="   ")

    def test_empty_signal(self):
        with pytest.raises(Exception):
            make_payload(signal="")

    def test_missing_required_field(self):
        with pytest.raises(Exception):
            EventPayload(project_id="x", environment_id="dev", severity="high", signal="s", context={})


# ── 2. safe_to_auto constraints ───────────────────────────────────────────────

class TestConstraints:
    def test_critical_forces_safe_to_auto_false(self):
        payload = make_payload(severity=Severity.critical)
        decision = make_decision(safe_to_auto=True)
        result = _apply_constraints(decision, payload)
        assert result.safe_to_auto is False

    def test_low_confidence_forces_false(self):
        payload = make_payload()
        decision = make_decision(confidence=0.5, safe_to_auto=True)
        result = _apply_constraints(decision, payload)
        assert result.safe_to_auto is False

    def test_confidence_exactly_07_is_allowed(self):
        payload = make_payload(environment_id="dev")
        decision = make_decision(confidence=0.7, action=Action.restart, safe_to_auto=True)
        result = _apply_constraints(decision, payload)
        assert result.safe_to_auto is True

    def test_prod_rollback_forces_false(self):
        payload = make_payload(environment_id="prod")
        decision = make_decision(action=Action.rollback, safe_to_auto=True)
        result = _apply_constraints(decision, payload)
        assert result.safe_to_auto is False

    def test_prod_scale_up_forces_false(self):
        payload = make_payload(environment_id="prod")
        decision = make_decision(action=Action.scale_up, safe_to_auto=True)
        result = _apply_constraints(decision, payload)
        assert result.safe_to_auto is False

    def test_prod_restart_allowed(self):
        payload = make_payload(environment_id="prod")
        decision = make_decision(action=Action.restart, confidence=0.9, safe_to_auto=True)
        result = _apply_constraints(decision, payload)
        assert result.safe_to_auto is True

    def test_non_prod_rollback_allowed(self):
        payload = make_payload(environment_id="dev")
        decision = make_decision(action=Action.rollback, confidence=0.9, safe_to_auto=True)
        result = _apply_constraints(decision, payload)
        assert result.safe_to_auto is True


# ── 3. Action handler dispatch ────────────────────────────────────────────────

class TestActionHandlers:
    @pytest.mark.asyncio
    async def test_rollback_calls_orchestrator(self):
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {"status": "ok"}

        with patch("src.handlers.actions.httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__.return_value.post = AsyncMock(return_value=mock_resp)
            from src.handlers.actions import execute
            result = await execute(Action.rollback, "evt-1", "payments-api", "dev")

        assert result["status"] == "ok"

    @pytest.mark.asyncio
    async def test_no_action_returns_without_http(self):
        from src.handlers.actions import execute
        result = await execute(Action.no_action, "evt-2", "payments-api", "dev")
        assert result["status"] == "no_action"

    @pytest.mark.asyncio
    async def test_notify_human_calls_notifier(self):
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {"status": "sent"}

        with patch("src.handlers.actions.httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__.return_value.post = AsyncMock(return_value=mock_resp)
            from src.handlers.actions import execute
            result = await execute(Action.notify_human, "evt-3", "payments-api", "prod")

        assert result["status"] == "sent"
