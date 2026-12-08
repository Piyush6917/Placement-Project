import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from app.database.migrations import migrate_schema
from app.database.session import Base
from app.models.entities import (
    Claim,
    Company,
    Evidence,
    ResearchRun,
    ResearchTrace,
    Source,
    UsageMetric,
)
from app.services.claim_verification_service import ClaimVerificationService
from app.services.date_metadata import parse_source_date
from app.services.report_generation_service import ReportGenerationService
from app.services.scraping_service import ScrapingService
from app.services.telemetry_service import record_trace, record_usage
from app.services.usage_costing import estimate_gemini_cost


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    migrate_schema(engine)
    with Session(engine, expire_on_commit=False) as session:
        yield session
    engine.dispose()


def add_run(db: Session, run_id: str = "run-1") -> ResearchRun:
    company = Company(
        canonical_name="Example Corporation",
        website="https://example.com",
        country="US",
        identity_status="confirmed",
    )
    db.add(company)
    db.flush()
    run = ResearchRun(
        id=run_id,
        company_id=company.id,
        input_company_name="Example Corporation",
        input_website="https://example.com",
        input_country="US",
        status="completed",
        budget_usd=0.5,
        time_limit_seconds=600,
        checkpoint={},
        is_partial=False,
    )
    db.add(run)
    db.commit()
    return run


def add_source(
    db: Session,
    *,
    run_id: str = "run-1",
    url: str = "https://example.com/article",
    content: str | None = None,
    published_at: datetime | None = None,
) -> Source:
    source = Source(
        run_id=run_id,
        url=url,
        title="Example source",
        domain="example.com",
        content=content or ("A direct statement from Example Corporation. " * 8),
        content_hash="hash",
        retrieval_status="success",
        published_at=published_at,
    )
    db.add(source)
    db.commit()
    return source


def claim_payload(
    statement: str,
    quote: str,
    *,
    status: str = "supported",
    relationship: str = "direct_support",
    company_match: str = "same",
    claim_time_scope: str = "current",
    source_time_scope: str = "current",
    qualifiers_preserved: bool = True,
) -> dict:
    return {
        "statement": statement,
        "evidence_quote": quote,
        "verification_status": status,
        "semantic_relationship": relationship,
        "company_match": company_match,
        "claim_time_scope": claim_time_scope,
        "source_time_scope": source_time_scope,
        "qualifiers_preserved": qualifiers_preserved,
        "reason": "The quoted passage states the same fact and preserves its scope.",
    }


def mock_claim_service(payloads: list[dict] | str) -> ClaimVerificationService:
    settings = SimpleNamespace(
        gemini_api_key="unit-test-key",
        gemini_model="gemini-3.5-flash-lite",
    )
    with patch(
        "app.services.claim_verification_service.get_settings",
        return_value=settings,
    ):
        service = ClaimVerificationService()
    output = payloads if isinstance(payloads, str) else json.dumps({"claims": payloads})
    service.client = SimpleNamespace(
        interactions=SimpleNamespace(
            create=MagicMock(return_value=SimpleNamespace(
                output_text=output,
                usage=SimpleNamespace(
                    total_input_tokens=80,
                    total_output_tokens=50,
                    total_thought_tokens=0,
                ),
            ))
        )
    )
    return service


def test_quote_presence_alone_does_not_establish_support(db_session):
    add_run(db_session)
    quote = "Example Corporation discusses a related product launch."
    source = add_source(db_session, content=(quote + " ") * 5)
    service = mock_claim_service([claim_payload(
        "Example Corporation launched a product in 2025.",
        quote,
        relationship="partial_support",
    )])

    service.process_source(db_session, "run-1", source.id, "overview")
    db_session.commit()

    claim = db_session.query(Claim).one()
    assert claim.verification_status == "insufficient"
    assert claim.final_included is False
    assert claim.confidence is None
    assert db_session.query(Evidence).one().evidence_text == quote


def test_direct_support_is_included_without_uncalibrated_confidence(db_session):
    add_run(db_session)
    quote = "Example Corporation was founded in 1998."
    source = add_source(db_session, content=(quote + " ") * 8)
    service = mock_claim_service([claim_payload(
        "Example Corporation was founded in 1998.", quote,
    )])

    service.process_source(db_session, "run-1", source.id, "overview")
    db_session.commit()

    claim = db_session.query(Claim).one()
    assert claim.verification_status == "supported"
    assert claim.final_included is True
    assert claim.confidence is None
    assert claim.verification_details["quote_present"] is True
    assert claim.verification_details["confidence_status"] == "withheld_until_calibrated"


def test_contradiction_is_preserved_as_a_review_finding(db_session):
    add_run(db_session)
    quote = "The company reported a loss of 4 million dollars in 2024."
    source = add_source(db_session, content=(quote + " ") * 6)
    service = mock_claim_service([claim_payload(
        "The company reported a profit of 4 million dollars in 2024.",
        quote,
        status="contradicted",
        relationship="contradiction",
    )])

    service.process_source(db_session, "run-1", source.id, "funding_financials")
    db_session.commit()

    claim = db_session.query(Claim).one()
    evidence = db_session.query(Evidence).one()
    assert claim.verification_status == "contradicted"
    assert claim.final_included is False
    assert evidence.relationship_type == "contradicts"


def test_contradiction_with_unpreserved_qualifiers_fails_closed(db_session):
    add_run(db_session)
    quote = "The company reported a loss of 4 million dollars in 2024."
    source = add_source(db_session, content=(quote + " ") * 6)
    service = mock_claim_service([claim_payload(
        "The company reported a profit of 4 million dollars in 2024.",
        quote,
        status="contradicted",
        relationship="contradiction",
        qualifiers_preserved=False,
    )])

    service.process_source(db_session, "run-1", source.id, "funding_financials")
    db_session.commit()

    claim = db_session.query(Claim).one()
    assert claim.verification_status == "insufficient"
    assert claim.final_included is False


def test_insufficient_assessment_is_never_included(db_session):
    add_run(db_session)
    quote = "Example Corporation held an event for customers."
    source = add_source(db_session, content=(quote + " ") * 8)
    service = mock_claim_service([claim_payload(
        "Example Corporation has 20 million customers.",
        quote,
        status="insufficient",
        relationship="unrelated",
    )])

    service.process_source(db_session, "run-1", source.id, "overview")
    db_session.commit()

    claim = db_session.query(Claim).one()
    assert claim.verification_status == "insufficient"
    assert claim.final_included is False


def test_malformed_gemini_output_fails_closed_and_records_unknown_usage(db_session):
    add_run(db_session)
    source = add_source(db_session)
    service = mock_claim_service("not json")
    service.client.interactions.create.return_value.usage = None

    result = service.process_source(db_session, "run-1", source.id, "overview")
    db_session.commit()

    assert result["error"] == "model_response_unavailable_or_malformed"
    assert db_session.query(Claim).count() == 0
    usage = db_session.query(UsageMetric).one()
    assert usage.request_count == 1
    assert usage.usage_available is False
    assert usage.cost_available is False
    trace = db_session.query(ResearchTrace).filter_by(
        step_name=f"claim_verification:{source.id}"
    ).one()
    assert trace.event_type == "failed"
    assert trace.tokens_available is False


def test_historical_source_can_support_a_historical_claim(db_session):
    add_run(db_session)
    quote = "Example Corporation was founded in 1998."
    source = add_source(
        db_session,
        content=(quote + " ") * 8,
        published_at=datetime(1999, 1, 1, tzinfo=timezone.utc),
    )
    service = mock_claim_service([claim_payload(
        "Example Corporation was founded in 1998.",
        quote,
        claim_time_scope="historical",
        source_time_scope="historical",
    )])

    service.process_source(db_session, "run-1", source.id, "overview")
    db_session.commit()

    claim = db_session.query(Claim).one()
    assert claim.verification_status == "supported"
    assert claim.final_included is True


def test_current_claim_from_undated_source_is_insufficient(db_session):
    add_run(db_session)
    quote = "Example Corporation has 80,000 employees."
    source = add_source(db_session, content=(quote + " ") * 8)
    service = mock_claim_service([claim_payload(
        "Example Corporation currently has 80,000 employees.",
        quote,
        source_time_scope="undated",
    )])

    service.process_source(db_session, "run-1", source.id, "overview")
    db_session.commit()

    assert db_session.query(Claim).one().verification_status == "insufficient"


def test_source_dates_are_extracted_only_from_explicit_metadata():
    scraper = ScrapingService()
    html = """
    <html><head>
      <meta property="article:published_time" content="2024-02-03T10:00:00Z">
      <script type="application/ld+json">
        {"dateModified":"2025-02-01T00:00:00Z"}
      </script>
    </head><body>Article</body></html>
    """
    published, updated = scraper._extract_date_metadata(
        html,
        {"last-modified": "Wed, 05 Feb 2025 00:00:00 GMT"},
    )
    assert published == "2024-02-03T10:00:00+00:00"
    assert updated == "2025-02-01T00:00:00+00:00"
    assert scraper._extract_date_metadata("<html><body>No dates</body></html>", {}) == (
        None,
        None,
    )
    assert parse_source_date("not a real date") is None


def test_future_dated_source_is_marked_uncertain():
    source = SimpleNamespace(
        published_at=datetime(2100, 1, 1, tzinfo=timezone.utc),
        last_updated_at=None,
    )
    assert ReportGenerationService.date_status(source) == "future_dated"


def test_duplicate_claims_merge_sections_and_all_evidence(db_session):
    add_run(db_session)
    quote = "Example Corporation was founded in 1998."
    source1 = add_source(
        db_session,
        url="https://example.com/one",
        content=(quote + " ") * 8,
    )
    source2 = add_source(
        db_session,
        url="https://another.example.com/two",
        content=(quote + " ") * 8,
    )
    statement = "Example Corporation was founded in 1998."
    service = mock_claim_service([
        claim_payload(statement, quote),
        claim_payload(statement, quote),
    ])

    first = service.process_source(db_session, "run-1", source1.id, "overview")
    db_session.commit()
    second = service.process_source(
        db_session, "run-1", source2.id, "products_services"
    )
    db_session.commit()

    assert first["claims_saved"] == 1
    assert second["claims_saved"] == 0
    # One extracted row merges with the earlier source and the repeated row
    # in this response is removed as a second exact duplicate.
    assert second["exact_duplicates_removed"] == 2
    assert db_session.query(Claim).count() == 1
    claim = db_session.query(Claim).one()
    assert set(claim.sections) == {"overview", "products_services"}
    assert db_session.query(Evidence).filter_by(claim_id=claim.id).count() == 2


def test_different_reporting_periods_are_not_deduplicated(db_session):
    add_run(db_session)
    quote1 = "Revenue was 10 billion dollars in fiscal year 2024."
    quote2 = "Revenue was 12 billion dollars in fiscal year 2025."
    source = add_source(db_session, content=(quote1 + " " + quote2 + " ") * 5)
    service = mock_claim_service([
        claim_payload(
            "Revenue was 10 billion dollars in fiscal year 2024.", quote1,
            claim_time_scope="historical", source_time_scope="historical",
        ),
        claim_payload(
            "Revenue was 12 billion dollars in fiscal year 2025.", quote2,
            claim_time_scope="historical", source_time_scope="historical",
        ),
    ])

    service.process_source(db_session, "run-1", source.id, "funding_financials")
    db_session.commit()

    assert db_session.query(Claim).count() == 2


def test_usage_metadata_is_null_when_missing_and_recorded_when_available(db_session):
    add_run(db_session)
    record_usage(db_session, run_id="run-1", provider="gemini", model="unknown")
    input_tokens, output_tokens, thought_tokens = (120, 55, 4)
    cost, basis = estimate_gemini_cost(
        "gemini-3.5-flash-lite", input_tokens, output_tokens, thought_tokens
    )
    record_usage(
        db_session,
        run_id="run-1",
        provider="gemini",
        model="gemini-3.5-flash-lite",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        thought_tokens=thought_tokens,
        estimated_cost_usd=cost,
        cost_basis=basis,
    )
    db_session.commit()

    rows = db_session.query(UsageMetric).order_by(UsageMetric.id).all()
    assert rows[0].usage_available is False
    assert rows[0].cost_available is False
    assert rows[1].usage_available is True
    assert rows[1].thought_usage_available is True
    assert rows[1].input_tokens == 120
    assert rows[1].output_tokens == 55
    assert rows[1].thought_tokens == 4
    assert rows[1].estimated_cost_usd == pytest.approx(cost)
    assert rows[1].cost_available is True
    assert cost is not None
    assert estimate_gemini_cost("unlisted-model", 1, 1, 0) == (None, None)


def test_telemetry_failure_does_not_stop_claim_persistence(db_session):
    add_run(db_session)
    quote = "Example Corporation was founded in 1998."
    source = add_source(db_session, content=(quote + " ") * 8)
    service = mock_claim_service([claim_payload(
        "Example Corporation was founded in 1998.", quote,
    )])

    with (
        patch("app.services.claim_verification_service.record_trace", return_value=False),
        patch("app.services.claim_verification_service.record_usage", return_value=False),
    ):
        service.process_source(db_session, "run-1", source.id, "overview")
    db_session.commit()

    assert db_session.query(Claim).count() == 1
    assert db_session.query(Claim).one().verification_status == "supported"


def test_report_remains_compatible_and_includes_review_findings(db_session):
    run = add_run(db_session)
    run.checkpoint = {"claim_metrics": {
        "total_extracted": 3,
        "exact_duplicates_removed": 0,
    }}
    source = add_source(
        db_session,
        content="Evidence quote with a current publication date. " * 6,
        published_at=datetime.now(timezone.utc),
    )
    supported = Claim(
        run_id="run-1", section="overview", sections=["overview"],
        statement="Example Corporation publishes updates.",
        normalized_statement="example corporation publishes updates.",
        verification_status="supported", final_included=True, confidence=None,
        verification_details={"reason": "Direct evidence."},
    )
    contradicted = Claim(
        run_id="run-1", section="overview", sections=["overview"],
        statement="Example Corporation has no product.",
        normalized_statement="example corporation has no product.",
        verification_status="contradicted", final_included=False, confidence=None,
        verification_details={"reason": "Source states a product exists."},
    )
    unverified = Claim(
        run_id="run-1", section="overview", sections=["overview"],
        statement="Example Corporation has 100 employees.",
        normalized_statement="example corporation has 100 employees.",
        verification_status="unverified", final_included=False, confidence=None,
        verification_details={"reason": "Source date is missing."},
    )
    db_session.add_all([supported, contradicted, unverified])
    db_session.flush()
    db_session.add_all([
        Evidence(
            claim_id=supported.id, source_id=source.id,
            evidence_text="Evidence quote with a current publication date.",
            relationship_type="supports",
        ),
        Evidence(
            claim_id=contradicted.id, source_id=source.id,
            evidence_text="Source states a different fact.",
            relationship_type="contradicts",
        ),
        Evidence(
            claim_id=unverified.id, source_id=source.id,
            evidence_text="", relationship_type="unverified",
        ),
    ])
    db_session.commit()

    report = ReportGenerationService().generate_report(db_session, "run-1")
    report_json = report["json"]

    assert set(report_json["sections"]) == {
        "overview", "products_services", "business_model_customers",
        "founders_leadership", "funding_financials", "recent_news",
        "competitors", "risks_red_flags",
    }
    overview = report_json["sections"]["overview"]
    assert len(overview["claims"]) == 1
    assert {finding["verification_status"] for finding in overview["findings"]} == {
        "contradicted", "unverified",
    }
    assert overview["claims"][0]["confidence"] is None
    assert report_json["sources"][0]["published_at"] is not None
    assert report_json["summary"]["total_claims_extracted"] == 3
    assert report_json["summary"]["contradicted_claims"] == 1
    assert report_json["summary"]["unverified_claims"] == 1
    assert report_json["summary"]["estimated_cost_usd"] is None
    assert report_json["summary"]["execution_duration_seconds"] is None
    assert report_json["summary"]["confidence_policy"]["numerical_confidence"] is None
    assert report_json["summary"]["confidence_policy"]["status"] == "withheld_until_calibrated"
    assert "Findings requiring review" in report["markdown"]
    assert "Unique claims" in report["markdown"]


def test_background_job_contract_still_completes_and_fails_cleanly():
    from app.services import background_job_service as jobs

    db = MagicMock()
    with (
        patch.object(jobs, "SessionLocal", return_value=db),
        patch.object(jobs, "ResearchOrchestrator") as orchestrator_class,
    ):
        orchestrator_class.return_value.run.return_value = {
            "status": "completed",
            "run_id": "run-1",
            "report": {"json": {"summary": {}}, "markdown": "report"},
        }
        jobs.create_job("job-ok", {"company_name": "Example"})
        jobs.execute_orchestration_job("job-ok", {"company_name": "Example"})
        completed = jobs.get_job("job-ok")
        assert completed["status"] == "completed"
        assert completed["stage"] == "completed"
        assert completed["run_id"] == "run-1"
        assert completed["result"]["report"]["markdown"] == "report"
        assert completed["started_at"] is not None
        assert completed["completed_at"] is not None

    db = MagicMock()
    with (
        patch.object(jobs, "SessionLocal", return_value=db),
        patch.object(jobs, "ResearchOrchestrator") as orchestrator_class,
    ):
        orchestrator_class.return_value.run.side_effect = RuntimeError("failed")
        jobs.create_job("job-failed", {"company_name": "Example"})
        jobs.execute_orchestration_job("job-failed", {"company_name": "Example"})
        failed = jobs.get_job("job-failed")
        assert failed["status"] == "failed"
        assert failed["stage"] == "failed"
        assert failed["error"] == "failed"


def test_additive_migration_is_safe_and_idempotent():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE research_runs (id TEXT PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE sources (id INTEGER PRIMARY KEY)"))
        connection.execute(text(
            "CREATE TABLE claims (id INTEGER PRIMARY KEY, run_id TEXT, "
            "section TEXT, statement TEXT, verification_status TEXT, "
            "confidence FLOAT, final_included BOOLEAN)"
        ))
        connection.execute(text(
            "CREATE TABLE evidence (id INTEGER PRIMARY KEY, claim_id INTEGER, "
            "relationship_type TEXT)"
        ))
        connection.execute(text("CREATE TABLE usage_metrics (id INTEGER PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE research_traces (id INTEGER PRIMARY KEY)"))
        connection.execute(text(
            "INSERT INTO claims (id, run_id, section, statement) "
            "VALUES (1, 'r1', 'overview', '  Example Corporation   founded 1998.  ')"
        ))
        connection.execute(text(
            "UPDATE claims SET verification_status='supported', confidence=1.0, "
            "final_included=1 WHERE id=1"
        ))
        connection.execute(text(
            "INSERT INTO evidence (id, claim_id, relationship_type) "
            "VALUES (1, 1, 'supports')"
        ))

    migrate_schema(engine)
    migrate_schema(engine)
    columns = {
        item["name"] for item in inspect(engine).get_columns("claims")
    }
    assert {"normalized_statement", "sections", "verification_details"} <= columns
    with engine.connect() as connection:
        row = connection.execute(text(
            "SELECT normalized_statement, sections, verification_status, "
            "confidence, final_included, verification_details "
            "FROM claims WHERE id=1"
        )).one()
        evidence = connection.execute(text(
            "SELECT relationship_type FROM evidence WHERE claim_id=1"
        )).scalar_one()
    assert row.normalized_statement == "example corporation founded 1998."
    assert json.loads(row.sections) == ["overview"]
    assert row.verification_status == "unverified"
    assert row.confidence is None
    assert row.final_included == 0
    legacy_details = json.loads(row.verification_details)
    assert legacy_details["legacy_verification_status"] == "supported"
    assert legacy_details["legacy_model_confidence"] == 1.0
    assert evidence == "unverified"
    assert "orchestration_started_at" in {
        item["name"] for item in inspect(engine).get_columns("research_runs")
    }
    engine.dispose()
