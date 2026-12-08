
import logging
import threading
from datetime import datetime, timezone
from typing import Any

from app.database.session import SessionLocal
from app.agents.research_orchestrator import ResearchOrchestrator

logger = logging.getLogger(__name__)

_jobs: dict[str, dict[str, Any]] = {}
_jobs_lock = threading.Lock()


def create_job(job_id: str, payload: dict[str, Any]) -> None:
    with _jobs_lock:
        _jobs[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "stage": "queued",
            "message": "Research job is waiting to start.",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "started_at": None,
            "completed_at": None,
            "run_id": None,
            "result": None,
            "error": None,
        }


def get_job(job_id: str) -> dict[str, Any] | None:
    with _jobs_lock:
        job = _jobs.get(job_id)
        return dict(job) if job else None


def _update_job(job_id: str, **updates: Any) -> None:
    with _jobs_lock:
        if job_id in _jobs:
            _jobs[job_id].update(updates)


def execute_orchestration_job(
    job_id: str,
    payload: dict[str, Any],
) -> None:
    _update_job(
        job_id,
        status="running",
        stage="researching",
        message="Company research is running.",
        started_at=datetime.now(timezone.utc).isoformat(),
    )

    db = SessionLocal()

    try:
        orchestrator = ResearchOrchestrator()

        result = orchestrator.run(
            db=db,
            company_name=payload["company_name"],
            website=payload.get("website"),
            country=payload.get("country"),
            budget_usd=payload.get("budget_usd"),
            time_limit_seconds=payload.get("time_limit_seconds"),
        )

        run_id = None

        if isinstance(result, dict):
            run_id = result.get("run_id")

            if not run_id and isinstance(result.get("run"), dict):
                run_id = result["run"].get("run_id") or result["run"].get("id")

        _update_job(
            job_id,
            status="completed",
            stage="completed",
            message="Research orchestration finished.",
            completed_at=datetime.now(timezone.utc).isoformat(),
            run_id=run_id,
            result=result,
        )

    except Exception as exc:
        logger.exception("Background research job %s failed", job_id)

        _update_job(
            job_id,
            status="failed",
            stage="failed",
            message="Research orchestration failed.",
            completed_at=datetime.now(timezone.utc).isoformat(),
            error=str(exc),
        )

    finally:
        db.close()
