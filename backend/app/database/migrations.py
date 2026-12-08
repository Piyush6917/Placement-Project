"""Small, idempotent additive migrations for the SQLite application DB."""

import json
import logging

from sqlalchemy import Engine, inspect, text

from app.services.claim_deduplication import normalize_claim

logger = logging.getLogger(__name__)

_ADDITIVE_COLUMNS = {
    "research_runs": {
        "orchestration_started_at": "DATETIME",
        "orchestration_completed_at": "DATETIME",
    },
    "sources": {
        "last_updated_at": "DATETIME",
    },
    "claims": {
        "normalized_statement": "TEXT",
        "sections": "JSON",
        "verification_details": "JSON",
    },
    "usage_metrics": {
        "usage_available": "BOOLEAN NOT NULL DEFAULT 0",
        "input_tokens_available": "BOOLEAN NOT NULL DEFAULT 0",
        "output_tokens_available": "BOOLEAN NOT NULL DEFAULT 0",
        "thought_usage_available": "BOOLEAN NOT NULL DEFAULT 0",
        "cost_available": "BOOLEAN NOT NULL DEFAULT 0",
        "thought_tokens": "INTEGER NOT NULL DEFAULT 0",
        "provider_units": "FLOAT",
        "provider_unit_name": "VARCHAR(50)",
        "cost_basis": "TEXT",
    },
    "research_traces": {
        "tokens_available": "BOOLEAN NOT NULL DEFAULT 0",
        "cost_available": "BOOLEAN NOT NULL DEFAULT 0",
        "duration_available": "BOOLEAN NOT NULL DEFAULT 0",
    },
}


def migrate_schema(engine: Engine) -> None:
    """Add nullable or safely-defaulted columns without rebuilding tables."""

    with engine.begin() as connection:
        existing_tables = set(inspect(connection).get_table_names())

        for table, columns in _ADDITIVE_COLUMNS.items():
            if table not in existing_tables:
                continue

            current_columns = {
                item["name"]
                for item in inspect(connection).get_columns(table)
            }

            for column, declaration in columns.items():
                if column in current_columns:
                    continue

                connection.exec_driver_sql(
                    f"ALTER TABLE {table} ADD COLUMN {column} {declaration}"
                )

        if "claims" in existing_tables:
            claim_columns = {
                item["name"] for item in inspect(connection).get_columns("claims")
            }
            rows = connection.execute(text(
                "SELECT id, statement, section, normalized_statement, sections "
                "FROM claims WHERE normalized_statement IS NULL OR sections IS NULL"
            )).mappings().all()

            for row in rows:
                sections = row["sections"]
                if isinstance(sections, str):
                    try:
                        sections = json.loads(sections)
                    except (TypeError, json.JSONDecodeError):
                        sections = None

                if not isinstance(sections, list) or not sections:
                    sections = [row["section"]] if row["section"] else []

                connection.execute(
                    text(
                        "UPDATE claims SET normalized_statement = :normalized, "
                        "sections = :sections WHERE id = :claim_id"
                    ),
                    {
                        "normalized": row["normalized_statement"]
                        or normalize_claim(row["statement"] or ""),
                        "sections": json.dumps(sections),
                        "claim_id": row["id"],
                    },
                )

            indexes = {
                item["name"]
                for item in inspect(connection).get_indexes("claims")
            }
            if "ix_claims_run_normalized_statement" not in indexes:
                connection.exec_driver_sql(
                    "CREATE INDEX ix_claims_run_normalized_statement "
                    "ON claims (run_id, normalized_statement)"
                )

            legacy_columns = {
                "verification_status",
                "confidence",
                "final_included",
                "verification_details",
            }
            if legacy_columns <= claim_columns:
                legacy_claims = connection.execute(text(
                    "SELECT id, verification_status, confidence, "
                    "final_included, verification_details FROM claims"
                )).mappings().all()
                evidence_table_exists = "evidence" in existing_tables
                for row in legacy_claims:
                    details = row["verification_details"]
                    if isinstance(details, str):
                        try:
                            details = json.loads(details)
                        except (TypeError, json.JSONDecodeError):
                            details = None
                    if not isinstance(details, dict):
                        details = {}

                    status = row["verification_status"]
                    is_legacy = details.get("verification_version") != 2
                    if not is_legacy and row["confidence"] is None:
                        continue

                    if is_legacy:
                        details.setdefault("legacy_verification_status", status)
                        details["assessment_schema_valid"] = False
                        details["legacy_assessment"] = (
                            "pre-semantic-verification; review required"
                        )
                        if status == "supported" or status not in {
                            "supported",
                            "contradicted",
                            "insufficient",
                            "unverified",
                        }:
                            details["reason"] = (
                                "The prior system did not store a semantic assessment; "
                                "this claim requires re-verification."
                            )
                            connection.execute(
                                text(
                                    "UPDATE claims SET verification_status = 'unverified', "
                                    "final_included = 0 WHERE id = :claim_id"
                                ),
                                {"claim_id": row["id"]},
                            )
                            if evidence_table_exists:
                                connection.execute(
                                    text(
                                        "UPDATE evidence SET relationship_type = 'unverified' "
                                        "WHERE claim_id = :claim_id "
                                        "AND relationship_type = 'supports'"
                                    ),
                                    {"claim_id": row["id"]},
                                )
                        else:
                            details.setdefault(
                                "reason",
                                "Legacy contradiction/insufficient finding retained for review.",
                            )

                    if row["confidence"] is not None:
                        details["legacy_model_confidence"] = row["confidence"]
                        details["confidence_status"] = "uncalibrated"

                    connection.execute(
                        text(
                            "UPDATE claims SET confidence = NULL, "
                            "verification_details = :details WHERE id = :claim_id"
                        ),
                        {
                            "details": json.dumps(details),
                            "claim_id": row["id"],
                        },
                    )

    logger.info("Database additive migrations are up to date")
