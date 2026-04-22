# Warden

Autonomous remediation service for an Internal Developer Platform. Receives degradation events via webhook, reasons with an LLM (Groq), and executes or escalates remediation actions.

## Architecture

```
POST /events
     │
     ├─► reasoning engine (Groq LLM + business constraints)
     │
     ├─► safe_to_auto=true  → execute action (mock orchestrator / notifier)
     └─► safe_to_auto=false → create approval request + notify on-call
```

## Stack

- Python 3.12 + FastAPI
- SQLite (persisted in Docker volume)
- Groq API (LLM inference)
- httpx (async HTTP client)

## Prerequisites

- Docker + Docker Compose
- A Groq API key → [console.groq.com](https://console.groq.com) (free tier, no credit card)

## Run

```bash
# 1. Set your Groq API key
export GROQ_API_KEY=your_key_here

# 2. Start everything
docker compose up --build
```

Services:
| Service | URL |
|---|---|
| Warden API | http://localhost:8000 |
| Mock Orchestrator | http://localhost:8001 |
| Mock Notifier | http://localhost:8002 |

API docs: http://localhost:8000/docs

## Usage

### Ingest an event

```bash
curl -X POST http://localhost:8000/events \
  -H "Content-Type: application/json" \
  -d '{
    "project_id": "payments-api",
    "environment_id": "prod",
    "severity": "high",
    "signal": "P99 latency spiked to 4s after the 14:30 deploy",
    "context": {"last_deploy": "v2.3.1", "cpu_usage": "85%", "error_rate": "12%"},
    "timestamp": "2024-04-03T14:45:00Z"
  }'
```

### Manage approvals

```bash
# List pending approvals
curl http://localhost:8000/approvals

# Approve
curl -X POST http://localhost:8000/approvals/{id}/approve

# Reject
curl -X POST http://localhost:8000/approvals/{id}/reject
```

## Run tests

```bash
# Install dependencies locally
pip install -r requirements.txt

# Run tests
pytest tests/ -v
```

Or inside Docker:

```bash
docker compose run --rm warden pytest tests/ -v
```

## Design decisions

- **SQLite** — zero-ops, sufficient for a single-node IDP component. Swap for Postgres by changing `get_conn()`.
- **Business constraints applied after LLM** — the LLM output is always overridden by hard rules (critical severity, low confidence, prod+rollback/scale_up). This ensures safety regardless of LLM behavior.
- **Workload history** — last 5 events for the same `project_id + environment_id` are injected into the LLM prompt before each decision.
- **Feedback loop** — approve/reject actions record `approved_by_human` / `rejected_by_human` in the approval row, which surfaces in future history context.
- **Mocks** — orchestrator and notifier are real FastAPI services, making integration testing straightforward.

## Assumptions

- `environment_id` values considered "production": `prod`, `production`, `prd`.
- `N` for history is hardcoded to 5; configurable via `HISTORY_LIMIT` env var if needed.
- No authentication on the API (out of scope for this exercise).
