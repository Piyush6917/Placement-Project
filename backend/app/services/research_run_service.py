
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models.entities import Company, ResearchRun


class ResearchRunService:

    ACTIVE_STATUSES = {"pending", "running", "paused"}

    def create_run(
        self,
        db: Session,
        company_name: str,
        website: str | None = None,
        country: str | None = None,
        company_id: int | None = None,
        budget_usd: float = 0.50,
        time_limit_seconds: int = 600,
        research_plan: dict[str, Any] | None = None,
    ) -> ResearchRun:
        """
        Create a research run and initialize its checkpoint.
        """

        company_name = company_name.strip()

        if not company_name:
            raise ValueError("Company name cannot be empty.")

        if budget_usd <= 0:
            raise ValueError("Budget must be greater than zero.")

        if time_limit_seconds <= 0:
            raise ValueError("Time limit must be greater than zero.")

        if company_id is not None:
            company = (
                db.query(Company)
                .filter(Company.id == company_id)
                .first()
            )

            if company is None:
                raise ValueError("Company does not exist.")

        checkpoint = {
            "completed_steps": [],
            "failed_steps": [],
            "current_step": None,
            "research_plan": research_plan or {},
            "sources_retrieved": 0,
            "claims_generated": 0,
            "last_updated": datetime.now(timezone.utc).isoformat(),
        }

        run = ResearchRun(
            company_id=company_id,
            input_company_name=company_name,
            input_website=website,
            input_country=country,
            status="pending",
            budget_usd=budget_usd,
            time_limit_seconds=time_limit_seconds,
            checkpoint=checkpoint,
            is_partial=False,
        )

        db.add(run)
        db.flush()

        return run

    def start_run(
        self,
        db: Session,
        run_id: str,
    ) -> ResearchRun:
        """
        Mark a pending or paused research run as running.
        """

        run = self.get_run(db, run_id)

        if run is None:
            raise ValueError("Research run not found.")

        if run.status not in {"pending", "paused"}:
            raise ValueError(
                f"Cannot start a run with status '{run.status}'."
            )

        run.status = "running"

        if run.started_at is None:
            run.started_at = datetime.now(timezone.utc)

        run.error_message = None

        db.flush()
        return run

    def update_checkpoint(
        self,
        db: Session,
        run_id: str,
        completed_step: str | None = None,
        failed_step: str | None = None,
        current_step: str | None = None,
        extra_data: dict[str, Any] | None = None,
    ) -> ResearchRun:
        """
        Persist progress so an interrupted run can resume.
        """

        run = self.get_run(db, run_id)

        if run is None:
            raise ValueError("Research run not found.")

        checkpoint = dict(run.checkpoint or {})

        completed_steps = list(
            checkpoint.get("completed_steps", [])
        )
        failed_steps = list(
            checkpoint.get("failed_steps", [])
        )

        if completed_step:
            if completed_step not in completed_steps:
                completed_steps.append(completed_step)

            if failed_step in failed_steps:
                failed_steps.remove(failed_step)

        if failed_step and failed_step not in failed_steps:
            failed_steps.append(failed_step)

        checkpoint.update({
            "completed_steps": completed_steps,
            "failed_steps": failed_steps,
            "current_step": current_step,
            "last_updated": datetime.now(timezone.utc).isoformat(),
        })

        if extra_data:
            checkpoint.update(extra_data)

        run.checkpoint = checkpoint

        db.flush()
        return run

    def pause_run(
        self,
        db: Session,
        run_id: str,
        reason: str | None = None,
    ) -> ResearchRun:
        run = self.get_run(db, run_id)

        if run is None:
            raise ValueError("Research run not found.")

        if run.status != "running":
            raise ValueError("Only running jobs can be paused.")

        run.status = "paused"
        run.is_partial = True
        run.error_message = reason

        db.flush()
        return run

    def complete_run(
        self,
        db: Session,
        run_id: str,
        is_partial: bool = False,
    ) -> ResearchRun:
        run = self.get_run(db, run_id)

        if run is None:
            raise ValueError("Research run not found.")

        if run.status != "running":
            raise ValueError("Only running jobs can be completed.")

        run.status = "completed"
        run.is_partial = is_partial
        run.completed_at = datetime.now(timezone.utc)

        db.flush()
        return run

    def fail_run(
        self,
        db: Session,
        run_id: str,
        error_message: str,
    ) -> ResearchRun:
        run = self.get_run(db, run_id)

        if run is None:
            raise ValueError("Research run not found.")

        run.status = "failed"
        run.error_message = error_message
        run.completed_at = datetime.now(timezone.utc)

        db.flush()
        return run

    def get_run(
        self,
        db: Session,
        run_id: str,
    ) -> ResearchRun | None:
        return (
            db.query(ResearchRun)
            .filter(ResearchRun.id == run_id)
            .first()
        )

    def get_resumable_run(
        self,
        db: Session,
        run_id: str,
    ) -> ResearchRun:
        """
        Retrieve a paused or interrupted run for resumption.
        """

        run = self.get_run(db, run_id)

        if run is None:
            raise ValueError("Research run not found.")

        if run.status not in {"paused", "failed"}:
            raise ValueError(
                f"Run cannot be resumed from status '{run.status}'."
            )

        return run
