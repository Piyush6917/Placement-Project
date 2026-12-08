
import logging
import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.entities import (
    Claim,
    Evidence,
    ResearchRun,
    ResearchTrace,
    Source,
)
from app.models.identity import IdentityResolution
from app.models.research import ResearchPlan, ResearchSection
from app.agents.identity_resolver import CompanyIdentityResolver
from app.agents.research_planner import ResearchPlanner
from app.core.config import get_settings
from app.services.research_run_service import ResearchRunService
from app.services.claim_verification_service import ClaimVerificationService
from app.services.report_generation_service import ReportGenerationService
from app.services.background_job_service import (
    create_job,
    get_job,
    execute_orchestration_job,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["Research"])


# ---------------------------------------------------------
# Request models
# ---------------------------------------------------------

class IdentityRequest(BaseModel):
    company_name: str = Field(min_length=1, max_length=200)
    website: str | None = None
    country: str | None = None


class ResearchPlanRequest(BaseModel):
    company_name: str = Field(min_length=1, max_length=200)
    website: str | None = None
    country: str | None = None


class ResearchRunRequest(BaseModel):
    company_name: str = Field(min_length=1, max_length=200)
    website: str | None = None
    country: str | None = None
    budget_usd: float | None = Field(default=None, gt=0)
    time_limit_seconds: int | None = Field(default=None, gt=0)


class ClaimExtractionRequest(BaseModel):
    source_id: int = Field(gt=0)
    section: ResearchSection


class ResearchOrchestrationRequest(BaseModel):
    company_name: str = Field(min_length=1, max_length=200)
    website: str | None = None
    country: str | None = None
    budget_usd: float | None = Field(default=None, gt=0)
    time_limit_seconds: int | None = Field(default=None, gt=0)


# ---------------------------------------------------------
# Serialization
# ---------------------------------------------------------

def serialize_run(run: ResearchRun) -> dict[str, Any]:
    return {
        "run_id": run.id,
        "company_id": run.company_id,
        "company_name": run.input_company_name,
        "website": run.input_website,
        "country": run.input_country,
        "status": run.status,
        "budget_usd": run.budget_usd,
        "time_limit_seconds": run.time_limit_seconds,
        "is_partial": run.is_partial,
        "error_message": run.error_message,
        "checkpoint": run.checkpoint or {},
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "created_at": run.created_at.isoformat() if run.created_at else None,
    }


def get_existing_run(db: Session, run_id: str) -> ResearchRun:
    run = (
        db.query(ResearchRun)
        .filter(ResearchRun.id == run_id)
        .first()
    )

    if run is None:
        raise HTTPException(status_code=404, detail="Research run not found.")

    return run


# ---------------------------------------------------------
# Identity resolution
# ---------------------------------------------------------

@router.post("/identity/resolve", response_model=IdentityResolution)
def resolve_identity(request: IdentityRequest):
    try:
        resolver = CompanyIdentityResolver()
        return resolver.resolve(
            company_name=request.company_name,
            website=request.website,
            country=request.country,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Identity resolution failed")
        raise HTTPException(
            status_code=502,
            detail="Company identity resolution failed.",
        ) from exc


# ---------------------------------------------------------
# Research planning
# ---------------------------------------------------------

@router.post("/research/plan", response_model=ResearchPlan)
def create_research_plan(request: ResearchPlanRequest):
    try:
        planner = ResearchPlanner()
        return planner.create_plan(
            company_name=request.company_name,
            website=request.website,
            country=request.country,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Research planning failed")
        raise HTTPException(
            status_code=500,
            detail="Research plan creation failed.",
        ) from exc


# ---------------------------------------------------------
# Research run creation
# ---------------------------------------------------------

@router.post("/research/runs")
def create_research_run(
    request: ResearchRunRequest,
    db: Session = Depends(get_db),
):
    settings = get_settings()

    budget = min(
        request.budget_usd or settings.max_run_cost_usd,
        settings.max_run_cost_usd,
    )
    time_limit = min(
        request.time_limit_seconds or settings.max_run_time_seconds,
        settings.max_run_time_seconds,
    )

    try:
        plan = ResearchPlanner().create_plan(
            company_name=request.company_name,
            website=request.website,
            country=request.country,
        )

        run = ResearchRunService().create_run(
            db=db,
            company_name=request.company_name,
            website=request.website,
            country=request.country,
            budget_usd=budget,
            time_limit_seconds=time_limit,
            research_plan=plan.model_dump(mode="json"),
        )

        db.commit()
        db.refresh(run)

        return {
            "message": "Research run created successfully.",
            "run": serialize_run(run),
            "plan": plan.model_dump(mode="json"),
        }

    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        db.rollback()
        logger.exception("Research run creation failed")
        raise HTTPException(
            status_code=500,
            detail="Research run creation failed.",
        ) from exc


# ---------------------------------------------------------
# Execute and resume an existing run
# ---------------------------------------------------------

@router.post("/research/runs/{run_id}/execute")
def execute_research_run(
    run_id: str,
    db: Session = Depends(get_db),
):
    from app.agents.research_executor import ResearchExecutor

    get_existing_run(db, run_id)

    try:
        return ResearchExecutor().execute(db=db, run_id=run_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        db.rollback()
        logger.exception("Research execution failed for %s", run_id)
        raise HTTPException(
            status_code=502,
            detail="Research execution failed.",
        ) from exc


@router.post("/research/runs/{run_id}/resume")
def resume_research_run(
    run_id: str,
    db: Session = Depends(get_db),
):
    from app.agents.research_executor import ResearchExecutor

    try:
        run = ResearchRunService().get_resumable_run(
            db=db,
            run_id=run_id,
        )

        if run.status != "paused":
            raise HTTPException(
                status_code=400,
                detail="Only paused runs can currently be resumed.",
            )

        return ResearchExecutor().execute(db=db, run_id=run_id)

    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        db.rollback()
        logger.exception("Research resumption failed for %s", run_id)
        raise HTTPException(
            status_code=502,
            detail="Research run resumption failed.",
        ) from exc


# ---------------------------------------------------------
# Run status
# ---------------------------------------------------------

@router.get("/research/runs/{run_id}")
def get_research_run(
    run_id: str,
    db: Session = Depends(get_db),
):
    return serialize_run(get_existing_run(db, run_id))


# ---------------------------------------------------------
# Sources
# ---------------------------------------------------------

@router.get("/research/runs/{run_id}/sources")
def get_research_sources(
    run_id: str,
    include_content: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    get_existing_run(db, run_id)

    sources = (
        db.query(Source)
        .filter(Source.run_id == run_id)
        .order_by(Source.id.asc())
        .all()
    )

    results = []

    for source in sources:
        item = {
            "id": source.id,
            "url": source.url,
            "title": source.title,
            "domain": source.domain,
            "source_type": source.source_type,
            "trust_score": source.trust_score,
            "retrieval_status": source.retrieval_status,
            "content_hash": source.content_hash,
            "content_length": len(source.content or ""),
            "published_at": (
                source.published_at.isoformat()
                if source.published_at else None
            ),
            "last_updated_at": (
                source.last_updated_at.isoformat()
                if source.last_updated_at else None
            ),
            "date_status": ReportGenerationService.date_status(source),
            "fetched_at": (
                source.fetched_at.isoformat()
                if source.fetched_at else None
            ),
        }

        if include_content:
            item["content"] = source.content

        results.append(item)

    return {
        "run_id": run_id,
        "total_sources": len(results),
        "sources": results,
    }


# ---------------------------------------------------------
# Execution traces
# ---------------------------------------------------------

@router.get("/research/runs/{run_id}/traces")
def get_research_traces(
    run_id: str,
    db: Session = Depends(get_db),
):
    get_existing_run(db, run_id)

    traces = (
        db.query(ResearchTrace)
        .filter(ResearchTrace.run_id == run_id)
        .order_by(ResearchTrace.id.asc())
        .all()
    )

    return {
        "run_id": run_id,
        "total_traces": len(traces),
        "traces": [
            {
                "id": trace.id,
                "step_name": trace.step_name,
                "event_type": trace.event_type,
                "tool_name": trace.tool_name,
                "input_data": trace.input_data,
                "output_summary": trace.output_summary,
                "tokens_used": (
                    trace.tokens_used if trace.tokens_available else None
                ),
                "tokens_available": trace.tokens_available,
                "estimated_cost_usd": (
                    trace.estimated_cost_usd if trace.cost_available else None
                ),
                "cost_available": trace.cost_available,
                "duration_ms": (
                    trace.duration_ms if trace.duration_available else None
                ),
                "duration_available": trace.duration_available,
                "created_at": (
                    trace.created_at.isoformat()
                    if trace.created_at else None
                ),
            }
            for trace in traces
        ],
    }


# ---------------------------------------------------------
# Claim extraction and retrieval
# ---------------------------------------------------------

@router.post("/research/runs/{run_id}/extract-claims")
def extract_claims(
    run_id: str,
    request: ClaimExtractionRequest,
    db: Session = Depends(get_db),
):
    get_existing_run(db, run_id)

    try:
        result = ClaimVerificationService().process_source(
            db=db,
            run_id=run_id,
            source_id=request.source_id,
            section=request.section,
        )
        db.commit()

        return {
            "message": "Claim extraction and verification completed.",
            "run_id": run_id,
            **result,
        }

    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        db.rollback()
        logger.exception("Claim extraction failed for run %s", run_id)
        raise HTTPException(
            status_code=502,
            detail="Claim extraction or verification failed.",
        ) from exc


@router.get("/research/runs/{run_id}/claims")
def get_research_claims(
    run_id: str,
    db: Session = Depends(get_db),
):
    get_existing_run(db, run_id)

    claims = (
        db.query(Claim)
        .filter(Claim.run_id == run_id)
        .order_by(Claim.id.asc())
        .all()
    )

    results = []

    for claim in claims:
        evidence_records = (
            db.query(Evidence)
            .filter(Evidence.claim_id == claim.id)
            .all()
        )

        results.append({
            "claim_id": claim.id,
            "section": claim.section,
            "statement": claim.statement,
            "verification_status": claim.verification_status,
            "confidence": claim.confidence,
            "verification": claim.verification_details,
            "sections": claim.sections or [claim.section],
            "final_included": claim.final_included,
            "evidence": [
                {
                    "source_id": evidence.source_id,
                    "evidence_text": evidence.evidence_text,
                    "relationship_type": evidence.relationship_type,
                    "relevance_score": evidence.relevance_score,
                }
                for evidence in evidence_records
            ],
        })

    return {
        "run_id": run_id,
        "total_claims": len(results),
        "claims": results,
    }


# ---------------------------------------------------------
# Persistent report library
# ---------------------------------------------------------

@router.get("/research/reports")
def list_research_reports(
    db: Session = Depends(get_db),
):
    """List research runs with persisted evidence, newest first."""
    claim_counts = (
        db.query(Claim.run_id, func.count(Claim.id).label("claims_count"))
        .group_by(Claim.run_id)
        .subquery()
    )
    source_counts = (
        db.query(Source.run_id, func.count(Source.id).label("sources_count"))
        .group_by(Source.run_id)
        .subquery()
    )

    rows = (
        db.query(
            ResearchRun,
            func.coalesce(claim_counts.c.claims_count, 0),
            func.coalesce(source_counts.c.sources_count, 0),
        )
        .outerjoin(claim_counts, claim_counts.c.run_id == ResearchRun.id)
        .outerjoin(source_counts, source_counts.c.run_id == ResearchRun.id)
        .filter(
            (claim_counts.c.claims_count.isnot(None))
            | (source_counts.c.sources_count.isnot(None))
        )
        .order_by(ResearchRun.created_at.desc(), ResearchRun.id.desc())
        .all()
    )

    return {
        "total_reports": len(rows),
        "reports": [
            {
                "run_id": run.id,
                "company_name": run.input_company_name,
                "website": run.input_website,
                "country": run.input_country,
                "status": run.status,
                "is_partial": run.is_partial,
                "claims_count": int(claims_count),
                "sources_count": int(sources_count),
                "created_at": run.created_at.isoformat() if run.created_at else None,
                "completed_at": run.completed_at.isoformat() if run.completed_at else None,
            }
            for run, claims_count, sources_count in rows
        ],
    }


@router.get("/research/reports/{run_id}")
def get_persistent_research_report(
    run_id: str,
    db: Session = Depends(get_db),
):
    """Rebuild a report using saved database records only; no providers are called."""
    run = get_existing_run(db, run_id)

    # Conflict findings currently exist only in the original orchestration
    # response, not in a persisted table/checkpoint. Never infer "no conflicts"
    # when rebuilding a historical report.
    historical_conflicts = {
        "complete": False,
        "status": "unavailable_for_historical_reconstruction",
        "claims_compared": None,
        "batches_processed": None,
        "failed_batches": [],
        "conflicts": [],
    }

    report = ReportGenerationService().generate_report(
        db=db,
        run_id=run_id,
        conflicts=historical_conflicts,
    )
    report_json = report["json"]

    # Preserve the original run date instead of making an old report appear
    # newly researched every time it is reopened.
    report_json["research_run"]["generated_at"] = (
        run.completed_at or run.created_at
    ).isoformat() if (run.completed_at or run.created_at) else None

    report["json"] = report_json
    report["markdown"] = ReportGenerationService().render_markdown(report_json)

    return {
        "run_id": run_id,
        "status": run.status,
        "report": report,
    }


# ---------------------------------------------------------
# Background orchestration
# ---------------------------------------------------------

@router.post("/research/orchestrate", status_code=202)
def orchestrate_research(
    request: ResearchOrchestrationRequest,
    background_tasks: BackgroundTasks,
):
    settings = get_settings()

    payload = request.model_dump()

    payload["budget_usd"] = min(
        request.budget_usd or settings.max_run_cost_usd,
        settings.max_run_cost_usd,
    )
    payload["time_limit_seconds"] = min(
        request.time_limit_seconds or settings.max_run_time_seconds,
        settings.max_run_time_seconds,
    )

    job_id = str(uuid.uuid4())

    create_job(job_id, payload)

    background_tasks.add_task(
        execute_orchestration_job,
        job_id,
        payload,
    )

    return {
        "message": "Research job accepted.",
        "job_id": job_id,
        "status": "queued",
        "status_url": f"/api/v1/research/jobs/{job_id}",
    }


@router.get("/research/jobs/{job_id}")
def get_research_job(job_id: str):
    job = get_job(job_id)

    if job is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "Research job not found. The backend may have restarted, "
                "or the job ID may be invalid."
            ),
        )

    return job
