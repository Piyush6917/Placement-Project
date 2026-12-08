import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database.session import Base
from app.models.entities import Claim, ResearchRun
from app.services.conflict_detection_service import ConflictDetectionService
from app.services.report_generation_service import ReportGenerationService


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    with Session(engine, expire_on_commit=False) as session:
        session.add(ResearchRun(
            id="run-1",
            input_company_name="Example Corporation",
            status="completed",
            budget_usd=0.5,
            time_limit_seconds=600,
            checkpoint={},
            is_partial=False,
        ))
        session.commit()
        yield session
    engine.dispose()


def make_service(*outputs: str) -> ConflictDetectionService:
    service = ConflictDetectionService.__new__(ConflictDetectionService)
    service.model = "test-model"
    service.client = SimpleNamespace(
        interactions=SimpleNamespace(
            create=MagicMock(side_effect=[
                SimpleNamespace(output_text=output, usage=None)
                for output in outputs
            ])
        )
    )
    return service


def call_comparison(service: ConflictDetectionService, db=None):
    return service._compare_claims(
        db=db or MagicMock(),
        run_id="run-1",
        batch_index=1,
        claims=[{"id": 1, "statement": "Claim one"}, {"id": 2, "statement": "Claim two"}],
    )


def test_parse_json_accepts_fences_and_surrounding_text():
    parsed = ConflictDetectionService._parse_json(
        'Analysis follows:\n```json\n{"conflicts": []}\n```\nEnd.'
    )
    assert parsed == {"conflicts": []}


@pytest.mark.parametrize("output", [
    "not valid JSON",
    '{"conflicts": []}\n{"conflicts": []}',
])
def test_parse_json_rejects_malformed_and_multiple_objects(output):
    with pytest.raises(ValueError):
        ConflictDetectionService._parse_json(output)


def test_schema_valid_response_is_accepted_without_retry():
    service = make_service(json.dumps({
        "conflicts": [{
            "claim_ids": [1, 2],
            "topic": "Headcount",
            "explanation": "The values conflict.",
            "severity": "high",
        }]
    }))
    with (
        patch("app.services.conflict_detection_service.record_usage"),
        patch("app.services.conflict_detection_service.record_trace"),
    ):
        conflicts = call_comparison(service)

    assert len(conflicts) == 1
    assert conflicts[0]["claim_ids"] == [1, 2]
    assert conflicts[0]["severity"] == "high"
    assert service.client.interactions.create.call_count == 1


def test_malformed_response_retries_once_and_can_succeed():
    service = make_service(
        '{"conflicts": "not a list"}',
        '{"conflicts": [{"claim_ids": [1, 2], "severity": "medium"}]}',
    )
    with (
        patch("app.services.conflict_detection_service.record_usage"),
        patch("app.services.conflict_detection_service.record_trace") as trace,
    ):
        conflicts = call_comparison(service)

    assert conflicts[0]["claim_ids"] == [1, 2]
    assert service.client.interactions.create.call_count == 2
    assert trace.call_count == 2


def test_retry_failure_raises_after_exactly_two_requests():
    service = make_service("malformed", "still malformed")
    with (
        patch("app.services.conflict_detection_service.record_usage"),
        patch("app.services.conflict_detection_service.record_trace"),
        pytest.raises(ValueError, match="after one retry"),
    ):
        call_comparison(service)

    assert service.client.interactions.create.call_count == 2


def test_failed_batch_preserves_prior_conflicts_and_report_is_incomplete(db_session):
    claims = [
        Claim(
            run_id="run-1",
            section="overview",
            statement=f"Example fact {index}",
            verification_status="supported",
            final_included=True,
        )
        for index in range(4)
    ]
    db_session.add_all(claims)
    db_session.commit()
    claim_ids = [claim.id for claim in claims]

    service = ConflictDetectionService.__new__(ConflictDetectionService)
    service.BATCH_SIZE = 2
    service.MAX_CLAIMS = 60
    first_batch_conflict = [{
        "claim_ids": claim_ids[:2],
        "topic": "Headcount",
        "explanation": "The claims conflict.",
        "severity": "medium",
    }]
    service._compare_claims = MagicMock(
        side_effect=[first_batch_conflict, ValueError("invalid response")]
    )

    with patch("app.services.conflict_detection_service.record_trace"):
        detected = service.detect_conflicts(db_session, "run-1")

    assert detected["complete"] is False
    assert detected["status"] == "incomplete"
    assert detected["failed_batches"] == [2]
    assert detected["total_conflicts"] == 1

    report = ReportGenerationService().generate_report(
        db_session,
        "run-1",
        conflicts=detected,
    )
    report_json = report["json"]
    assert len(report_json["conflicts"]) == 1
    assert report_json["conflict_detection"]["complete"] is False
    assert report_json["summary"]["conflict_detection_complete"] is False
    assert "Conflict detection was incomplete" in report["markdown"]
    assert "No conflicts were identified" not in report["markdown"]
