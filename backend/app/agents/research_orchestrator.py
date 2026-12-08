
import logging
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.agents.identity_resolver import CompanyIdentityResolver
from app.agents.research_executor import ResearchExecutor
from app.agents.research_planner import ResearchPlanner
from app.core.config import get_settings
from app.models.entities import Company, ResearchRun, Source
from app.models.research import ResearchPlan
from app.services.claim_verification_service import (
    ClaimVerificationService,
)
from app.services.conflict_detection_service import (
    ConflictDetectionService,
)
from app.services.report_generation_service import (
    ReportGenerationService,
)
from app.services.research_run_service import ResearchRunService
from app.services.telemetry_service import record_trace, record_usage
from app.services.usage_costing import (
    estimate_gemini_cost,
    estimate_tavily_cost,
)

logger = logging.getLogger(__name__)


class ResearchOrchestrator:
    """
    Coordinates the complete company research workflow.

    Identity -> Planning -> Run creation -> Source collection
    -> Claim verification -> Conflict detection -> Report generation.
    """

    def __init__(self):
        self.settings = get_settings()

        self.identity_resolver = CompanyIdentityResolver()
        self.planner = ResearchPlanner()
        self.run_service = ResearchRunService()
        self.executor = ResearchExecutor()

        self.claim_service = ClaimVerificationService()
        self.conflict_service = ConflictDetectionService()
        self.report_service = ReportGenerationService()

    def _resolve_company(
        self,
        db: Session,
        company_name: str,
        website: str | None,
        country: str | None,
    ) -> tuple[dict[str, Any], Company]:

        resolution = self.identity_resolver.resolve(
            company_name=company_name,
            website=website,
            country=country,
        )

        if resolution.status != "confirmed":
            return {
                "status": resolution.status,
                "reason": resolution.reason,
                "candidates": [
                    candidate.model_dump()
                    for candidate in resolution.candidates
                ],
            }, None

        candidate = resolution.selected_candidate

        canonical_name = candidate.name or company_name
        canonical_website = (
            website or candidate.website
        )
        canonical_country = country or candidate.country

        company = Company(
            canonical_name=canonical_name,
            website=canonical_website,
            country=canonical_country,
            identity_status="confirmed",
            identity_reason=resolution.reason,
        )

        db.add(company)
        db.flush()

        return {
            "status": "confirmed",
            "reason": resolution.reason,
            "confidence": resolution.confidence,
        }, company

    def run(
        self,
        db: Session,
        company_name: str,
        website: str | None = None,
        country: str | None = None,
        budget_usd: float | None = None,
        time_limit_seconds: int | None = None,
    ) -> dict[str, Any]:
        """
        Execute a complete company research workflow.

        The caller owns the SQLAlchemy session.
        """

        orchestration_started = time.monotonic()
        orchestration_started_at = datetime.now(timezone.utc)
        settings = self.settings

        budget = min(
            budget_usd or settings.max_run_cost_usd,
            settings.max_run_cost_usd,
        )

        time_limit = min(
            time_limit_seconds or settings.max_run_time_seconds,
            settings.max_run_time_seconds,
        )

        try:
            # Stage 1: Company identity resolution.
            identity_started = time.monotonic()
            identity, company = self._resolve_company(
                db=db,
                company_name=company_name,
                website=website,
                country=country,
            )
            identity_duration = time.monotonic() - identity_started

            if identity["status"] != "confirmed":
                db.commit()

                return {
                    "status": identity["status"],
                    "identity": identity,
                    "message": (
                        "Research stopped because company identity "
                        "was not confirmed."
                    ),
                    "execution_metrics": {
                        "identity_resolution_seconds": round(
                            identity_duration, 3
                        ),
                        "planning_seconds": None,
                        "total_orchestration_seconds": round(
                            time.monotonic() - orchestration_started, 3
                        ),
                    },
                }

            # Stage 2: Create research plan.
            planning_started = time.monotonic()
            plan = self.planner.create_plan(
                company_name=company.canonical_name,
                website=company.website,
                country=company.country,
            )
            planning_duration = time.monotonic() - planning_started

            # Stage 3: Create research run.
            run = self.run_service.create_run(
                db=db,
                company_name=company.canonical_name,
                website=company.website,
                country=company.country,
                company_id=company.id,
                budget_usd=budget,
                time_limit_seconds=time_limit,
                research_plan=plan.model_dump(mode="json"),
            )

            db.commit()
            db.refresh(run)

            run_id = run.id
            run.orchestration_started_at = orchestration_started_at
            db.commit()
            db.refresh(run)

            # Identity providers run before a ResearchRun exists, so persist
            # their measured usage once the run foreign key is available.
            for event in self.identity_resolver.telemetry_events:
                self._record_identity_event(db, run_id, event)
            record_trace(
                db,
                run_id=run_id,
                step_name="identity_resolution",
                event_type="completed",
                tool_name="identity_resolver",
                input_data={"request_count": len(
                    self.identity_resolver.telemetry_events
                )},
                output_summary="Company identity resolution completed.",
                duration_ms=int(identity_duration * 1000),
            )
            record_trace(
                db,
                run_id=run_id,
                step_name="planning",
                event_type="completed",
                tool_name="research_planner",
                input_data={"section_count": len(plan.questions)},
                output_summary="Research plan generated.",
                duration_ms=int(planning_duration * 1000),
            )

            # Stage 4: Collect webpages.
            execution_started = time.monotonic()
            execution = self.executor.execute(
                db=db,
                run_id=run_id,
            )
            execution_duration = time.monotonic() - execution_started

            db.refresh(run)

            # Stage 5: Extract and verify claims.
            checkpoint = dict(run.checkpoint or {})
            source_sections = checkpoint.get(
                "source_sections", {}
            )

            sources = (
                db.query(Source)
                .filter(Source.run_id == run_id)
                .all()
            )

            claim_results = []
            claim_metrics: dict[str, int] = {
                "total_extracted": 0,
                "exact_duplicates_removed": 0,
                "claims_saved": 0,
                "supported": 0,
                "contradicted": 0,
                "insufficient": 0,
                "unverified": 0,
            }
            claim_stage_started = time.monotonic()

            for source in sources:
                section = source_sections.get(str(source.id))

                if not section:
                    continue

                if source.retrieval_status != "success":
                    continue

                try:
                    result = self.claim_service.process_source(
                        db=db,
                        run_id=run_id,
                        source_id=source.id,
                        section=section,
                    )

                    db.commit()
                    claim_results.append(result)
                    claim_metrics["total_extracted"] += int(
                        result.get("claims_extracted", 0)
                    )
                    claim_metrics["exact_duplicates_removed"] += int(
                        result.get("exact_duplicates_removed", 0)
                    )
                    claim_metrics["claims_saved"] += int(
                        result.get("claims_saved", 0)
                    )
                    for status in (
                        "supported",
                        "contradicted",
                        "insufficient",
                        "unverified",
                    ):
                        claim_metrics[status] += int(result.get(status, 0))

                    checkpoint["claim_metrics"] = dict(claim_metrics)
                    run.checkpoint = checkpoint
                    db.commit()

                except Exception as exc:
                    db.rollback()

                    logger.exception(
                        "Claim verification failed for source %s",
                        source.id,
                    )

                    claim_results.append({
                        "source_id": source.id,
                        "error": str(exc)[:500],
                    })

            claim_duration = time.monotonic() - claim_stage_started
            record_trace(
                db,
                run_id=run_id,
                step_name="claim_verification",
                event_type="completed",
                tool_name="claim_verification",
                input_data={"sources_processed": len(claim_results)},
                output_summary="Claim verification stage completed.",
                duration_ms=int(claim_duration * 1000),
            )
            checkpoint["claim_metrics"] = dict(claim_metrics)
            run.checkpoint = checkpoint
            db.commit()

            # Stage 6: Detect conflicts.
            conflict_started = time.monotonic()
            conflicts = self.conflict_service.detect_conflicts(
                db=db,
                run_id=run_id,
            )
            conflict_duration = time.monotonic() - conflict_started

            # Stage 7: Generate Markdown and JSON.
            stage_durations = {
                "identity_resolution": round(identity_duration, 3),
                "planning": round(planning_duration, 3),
                "source_collection": round(execution_duration, 3),
                "claim_verification": round(claim_duration, 3),
                "conflict_detection": round(conflict_duration, 3),
            }
            before_report_duration = time.monotonic() - orchestration_started
            report_started = time.monotonic()
            report = self.report_service.generate_report(
                db=db,
                run_id=run_id,
                conflicts=conflicts,
                orchestration_metrics={
                    "duration_before_report_seconds": before_report_duration,
                    "stage_durations_seconds": stage_durations,
                },
            )
            report_duration = time.monotonic() - report_started
            stage_durations["report_generation"] = round(report_duration, 3)
            total_duration = time.monotonic() - orchestration_started
            report_json = report["json"]
            report_json["summary"]["stage_durations_seconds"] = stage_durations
            report_json["summary"]["execution_duration_seconds"] = round(
                total_duration, 3
            )
            report_json["research_run"]["orchestration_started_at"] = (
                orchestration_started_at.isoformat()
            )
            orchestration_completed_at = datetime.now(timezone.utc)
            report_json["research_run"]["orchestration_completed_at"] = (
                orchestration_completed_at.isoformat()
            )
            report["markdown"] = self.report_service.render_markdown(report_json)
            report["json"] = report_json

            record_trace(
                db,
                run_id=run_id,
                step_name="report_generation",
                event_type="completed",
                tool_name="report_generation",
                input_data={"section_count": len(report_json.get("sections", {}))},
                output_summary="Structured Markdown and JSON reports generated.",
                duration_ms=int(report_duration * 1000),
            )

            record_trace(
                db,
                run_id=run_id,
                step_name="orchestration",
                event_type="completed",
                tool_name="research_orchestrator",
                input_data={"stage_count": len(stage_durations)},
                output_summary="End-to-end orchestration completed.",
                duration_ms=int(total_duration * 1000),
            )
            try:
                with db.begin_nested():
                    run.orchestration_completed_at = orchestration_completed_at
                    db.flush()
                db.commit()
            except Exception:
                db.rollback()
                logger.warning(
                    "Could not persist orchestration completion metadata for run %s",
                    run_id,
                    exc_info=True,
                )

            return {
                "status": execution["status"],
                "identity": identity,
                "run_id": run_id,
                "execution": execution,
                "claim_processing": {
                    "sources_processed": len(claim_results),
                    "results": claim_results,
                },
                "conflicts": conflicts,
                "execution_metrics": {
                    "stage_durations_seconds": stage_durations,
                    "total_orchestration_seconds": round(
                        total_duration, 3
                    ),
                },
                "report": report,
            }

        except Exception:
            db.rollback()
            logger.exception("Company research orchestration failed")
            raise

    def _record_identity_event(
        self,
        db: Session,
        run_id: str,
        event: dict[str, Any],
    ) -> None:
        provider = str(event.get("provider") or "unknown")
        model = event.get("model")
        input_tokens = event.get("input_tokens")
        output_tokens = event.get("output_tokens")
        thought_tokens = event.get("thought_tokens")
        provider_units = event.get("provider_units")
        provider_unit_name = event.get("provider_unit_name")
        cost = None
        cost_basis = None
        if provider == "gemini":
            cost, cost_basis = estimate_gemini_cost(
                model,
                input_tokens,
                output_tokens,
                thought_tokens,
            )
        elif provider == "tavily":
            cost, cost_basis = estimate_tavily_cost(
                provider_units,
                provider_unit_name,
            )

        record_usage(
            db,
            run_id=run_id,
            provider=provider,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            thought_tokens=thought_tokens,
            provider_units=provider_units,
            provider_unit_name=provider_unit_name,
            estimated_cost_usd=cost,
            cost_basis=cost_basis,
        )
        record_trace(
            db,
            run_id=run_id,
            step_name=str(event.get("step_name") or "identity_resolution"),
            event_type=str(event.get("event_type") or "completed"),
            tool_name=event.get("tool_name"),
            input_data={"query": event.get("query")} if event.get("query") else {},
            output_summary="Identity provider request finished.",
            duration_ms=int(event.get("duration_ms") or 0),
            tokens_used=(
                int(input_tokens) + int(output_tokens)
                if input_tokens is not None and output_tokens is not None
                else None
            ),
            estimated_cost_usd=cost,
        )
