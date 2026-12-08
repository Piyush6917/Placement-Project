
import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models.entities import (
    Claim,
    Evidence,
    ResearchRun,
    Source,
    UsageMetric,
)
from app.services.claim_deduplication import (
    find_near_duplicate_pairs,
    normalize_claim,
)


class ReportGenerationService:
    """Generates Markdown and JSON reports from stored evidence."""

    SECTIONS = [
        ("overview", "Company Overview"),
        ("products_services", "Products and Services"),
        ("business_model_customers", "Business Model and Customers"),
        ("founders_leadership", "Founders and Leadership"),
        ("funding_financials", "Funding and Financials"),
        ("recent_news", "Recent News"),
        ("competitors", "Competitors"),
        ("risks_red_flags", "Risks and Red Flags"),
    ]

    def generate_report(
        self,
        db: Session,
        run_id: str,
        conflicts: list[dict[str, Any]] | None = None,
        orchestration_metrics: dict[str, Any] | None = None,
    ) -> dict[str, Any]:

        started_at = time.monotonic()

        run = (
            db.query(ResearchRun)
            .filter(ResearchRun.id == run_id)
            .first()
        )

        if run is None:
            raise ValueError("Research run not found.")

        claims = (
            db.query(Claim)
            .filter(Claim.run_id == run_id)
            .order_by(Claim.id.asc())
            .all()
        )

        sources = (
            db.query(Source)
            .filter(Source.run_id == run_id)
            .order_by(Source.id.asc())
            .all()
        )

        source_lookup = {
            source.id: source
            for source in sources
        }

        claim_ids = [claim.id for claim in claims]

        # Load all evidence at once instead of querying per claim.
        evidence_records = []

        if claim_ids:
            evidence_records = (
                db.query(Evidence)
                .filter(Evidence.claim_id.in_(claim_ids))
                .all()
            )

        evidence_by_claim: dict[int, list[dict[str, Any]]] = {}

        for evidence in evidence_records:
            source = source_lookup.get(evidence.source_id)

            if source is None:
                continue

            if not source.url:
                continue

            evidence_by_claim.setdefault(
                evidence.claim_id, []
            ).append({
                "source_id": source.id,
                "title": source.title,
                "url": source.url,
                "evidence": evidence.evidence_text,
                "relationship_type": evidence.relationship_type,
                "retrieval_status": source.retrieval_status,
                "published_at": (
                    source.published_at.isoformat()
                    if source.published_at else None
                ),
                "last_updated_at": (
                    source.last_updated_at.isoformat()
                    if source.last_updated_at else None
                ),
                "fetched_at": (
                    source.fetched_at.isoformat()
                    if source.fetched_at else None
                ),
            })

        claim_groups: dict[tuple[str, str], dict[str, Any]] = {}
        for claim in claims:
            normalized = claim.normalized_statement or normalize_claim(
                claim.statement
            )
            key = (normalized, claim.verification_status)
            group = claim_groups.setdefault(key, {
                "claim_id": claim.id,
                "statement": claim.statement,
                "verification_status": claim.verification_status,
                "confidence": None,
                "verification": claim.verification_details,
                "sections": set(),
                "citations": [],
                "final_included": False,
            })
            group["sections"].update(claim.sections or [claim.section])
            group["final_included"] = (
                group["final_included"] or claim.final_included
            )
            for citation in evidence_by_claim.get(claim.id, []):
                citation_key = (
                    citation["url"],
                    citation["evidence"],
                    citation["relationship_type"],
                )
                existing_citations = {
                    (item["url"], item["evidence"], item["relationship_type"])
                    for item in group["citations"]
                }
                if citation_key not in existing_citations:
                    group["citations"].append(citation)

        grouped_claims = list(claim_groups.values())
        by_section: dict[str, list[dict[str, Any]]] = {
            key: [] for key, _ in self.SECTIONS
        }
        for group in grouped_claims:
            for section_key in group["sections"]:
                if section_key in by_section:
                    by_section[section_key].append(group)

        sections = {}

        for section_key, section_title in self.SECTIONS:
            included_claims = []
            findings = []

            for claim in by_section[section_key]:
                citations = claim["citations"]
                if (
                    claim["verification_status"] != "supported"
                    or not claim["final_included"]
                    or not any(item["evidence"] for item in citations)
                ):
                    finding = {
                        "claim_id": claim["claim_id"],
                        "statement": claim["statement"],
                        "verification_status": claim["verification_status"],
                        "confidence": None,
                        "verification": claim["verification"],
                        "citations": citations,
                    }
                    findings.append(finding)
                    continue

                # Never publish a supported claim without a source citation.
                if not citations:
                    continue

                included_claims.append({
                    "claim_id": claim["claim_id"],
                    "statement": claim["statement"],
                    "verification_status": claim["verification_status"],
                    "confidence": None,
                    "verification": claim["verification"],
                    "sections": sorted(claim["sections"]),
                    "citations": citations,
                })

            sections[section_key] = {
                "title": section_title,
                "status": (
                    "available"
                    if included_claims or findings
                    else "information_not_found"
                ),
                "claims": included_claims,
                "findings": findings,
            }

        conflict_results = conflicts or []
        conflict_detection: dict[str, Any] = {
            "complete": True,
            "status": "completed",
            "claims_compared": None,
            "batches_processed": None,
            "failed_batches": [],
        }

        # Support both the list format and the full conflict result.
        if isinstance(conflict_results, dict):
            conflict_detection = {
                "complete": bool(conflict_results.get(
                    "complete",
                    conflict_results.get("status") != "incomplete",
                )),
                "status": conflict_results.get("status", "completed"),
                "claims_compared": conflict_results.get("claims_compared"),
                "batches_processed": conflict_results.get("batches_processed"),
                "failed_batches": conflict_results.get("failed_batches", []),
            }
            conflict_results = conflict_results.get(
                "conflicts", []
            )

        included_count = sum(
            1 for claim in grouped_claims
            if claim["verification_status"] == "supported"
            and claim["final_included"]
            and any(item["evidence"] for item in claim["citations"])
        )

        missing_information = [
            {
                "section": key,
                "section_title": value["title"],
                "reason": (
                    (
                        "No supported claims with valid source evidence were available; "
                        "unverified or contradictory findings may still require review."
                    )
                ),
            }
            for key, value in sections.items()
            if value["status"] == "information_not_found"
        ]

        report_json = {
            "company": {
                "name": run.input_company_name,
                "website": run.input_website,
                "country": run.input_country,
            },
            "research_run": {
                "run_id": run.id,
                "status": run.status,
                "is_partial": run.is_partial,
                "generated_at": datetime.now(
                    timezone.utc
                ).isoformat(),
            },
            "sections": sections,
            "conflicts": conflict_results,
            "conflict_detection": conflict_detection,
            "sources": [
                {
                    "source_id": source.id,
                    "title": source.title,
                    "url": source.url,
                    "retrieval_status": source.retrieval_status,
                    "domain": source.domain,
                    "published_at": (
                        source.published_at.isoformat()
                        if source.published_at else None
                    ),
                    "last_updated_at": (
                        source.last_updated_at.isoformat()
                        if source.last_updated_at else None
                    ),
                    "fetched_at": (
                        source.fetched_at.isoformat()
                        if source.fetched_at else None
                    ),
                    "date_status": self.date_status(source),
                }
                for source in sources
            ],
            "missing_information": missing_information,
            "summary": {
                "total_sources": len(sources),
                "successful_sources": sum(
                    1
                    for source in sources
                    if source.retrieval_status == "success"
                ),
                "total_claims": len(claims),
                "included_claims": included_count,
                "stored_claim_records": len(claims),
                "unique_claims": len({key[0] for key in claim_groups}),
                "verified_supported_claims": sum(
                    1 for claim in grouped_claims
                    if claim["verification_status"] == "supported"
                    and claim["final_included"]
                ),
                "contradicted_claims": sum(
                    1 for claim in grouped_claims
                    if claim["verification_status"] == "contradicted"
                ),
                "insufficient_claims": sum(
                    1 for claim in grouped_claims
                    if claim["verification_status"] == "insufficient"
                ),
                "unverified_claims": sum(
                    1 for claim in grouped_claims
                    if claim["verification_status"] == "unverified"
                ),
                "total_claims_extracted": (
                    (run.checkpoint or {}).get("claim_metrics", {}).get(
                        "total_extracted"
                    )
                ),
                "exact_duplicates_removed": (
                    (run.checkpoint or {}).get("claim_metrics", {}).get(
                        "exact_duplicates_removed",
                        max(0, len(claims) - len(claim_groups)),
                    )
                ),
                "near_duplicate_candidates": len(
                    find_near_duplicate_pairs([
                        (claim["claim_id"], claim["statement"])
                        for claim in grouped_claims
                    ])
                ),
                "sources_with_known_publication_dates": sum(
                    1 for source in sources if source.published_at is not None
                ),
                "sources_with_unknown_publication_dates": sum(
                    1 for source in sources if source.published_at is None
                ),
                "total_conflicts": len(conflict_results),
                "conflict_detection_complete": conflict_detection["complete"],
                "missing_sections": len(missing_information),
                "confidence_policy": {
                    "status": "withheld_until_calibrated",
                    "numerical_confidence": None,
                    "explanation": (
                        "No calibrated claim-confidence probability is available. "
                        "Verification status is based on quote presence, semantic "
                        "relationship, company match, time scope, and qualifier "
                        "preservation. Quote presence alone is not proof of support."
                    ),
                },
                "claims_without_citations_excluded": sum(
                    1
                    for claim in claims
                    if (
                        claim.final_included
                        and claim.verification_status == "supported"
                        and not any(
                            citation["evidence"]
                            for citation in evidence_by_claim.get(claim.id, [])
                        )
                    )
                ),
                "execution_duration_seconds": None,
                "stage_durations_seconds": {},
                "estimated_cost_usd": None,
                "estimated_cost_by_provider_usd": {},
                "provider_usage": {},
            },
        }

        usage_rows = (
            db.query(UsageMetric)
            .filter(UsageMetric.run_id == run_id)
            .all()
        )
        costs_by_provider: dict[str, float | None] = {}
        for provider in {metric.provider for metric in usage_rows}:
            provider_rows = [
                metric for metric in usage_rows if metric.provider == provider
            ]
            if all(metric.cost_available for metric in provider_rows):
                costs_by_provider[provider] = sum(
                    metric.estimated_cost_usd for metric in provider_rows
                )
            else:
                costs_by_provider[provider] = None
            input_complete = all(
                metric.input_tokens_available for metric in provider_rows
            )
            output_complete = all(
                metric.output_tokens_available for metric in provider_rows
            )
            provider_units_complete = all(
                metric.provider_units is not None for metric in provider_rows
            )
            report_json["summary"]["provider_usage"][provider] = {
                "request_count": sum(
                    metric.request_count for metric in provider_rows
                ),
                "requests_with_usage": sum(
                    1 for metric in provider_rows if metric.usage_available
                ),
                "requests_without_usage": sum(
                    1 for metric in provider_rows if not metric.usage_available
                ),
                "input_tokens": (
                    sum(metric.input_tokens for metric in provider_rows)
                    if input_complete and provider == "gemini" else None
                ),
                "output_tokens": (
                    sum(metric.output_tokens for metric in provider_rows)
                    if output_complete and provider == "gemini" else None
                ),
                "thought_tokens": (
                    sum(metric.thought_tokens for metric in provider_rows)
                    if (
                        output_complete
                        and provider == "gemini"
                        and all(metric.thought_usage_available for metric in provider_rows)
                    ) else None
                ),
                "provider_units": (
                    sum(metric.provider_units or 0 for metric in provider_rows)
                    if provider_units_complete else None
                ),
                "provider_unit_name": (
                    provider_rows[0].provider_unit_name
                    if provider_units_complete else None
                ),
            }
        report_json["summary"]["estimated_cost_by_provider_usd"] = costs_by_provider
        if usage_rows and all(metric.cost_available for metric in usage_rows):
            report_json["summary"]["estimated_cost_usd"] = sum(
                metric.estimated_cost_usd for metric in usage_rows
            )

        if orchestration_metrics:
            stage_durations = dict(
                orchestration_metrics.get("stage_durations_seconds", {})
            )
            stage_durations["report_generation"] = 0.0
            report_json["summary"]["stage_durations_seconds"] = stage_durations
            report_json["summary"]["execution_duration_seconds"] = (
                orchestration_metrics.get("duration_before_report_seconds")
            )

        markdown = self._generate_markdown(report_json)
        generation_time = time.monotonic() - started_at
        report_json["summary"]["stage_durations_seconds"][
            "report_generation"
        ] = round(generation_time, 3)
        if orchestration_metrics:
            before_report = orchestration_metrics.get(
                "duration_before_report_seconds"
            )
            if before_report is not None:
                report_json["summary"]["execution_duration_seconds"] = round(
                    before_report + generation_time, 3
                )
        markdown = self._generate_markdown(report_json)

        return {
            "markdown": markdown,
            "json": report_json,
            "generation_time_seconds": round(
                time.monotonic() - started_at, 3
            ),
        }

    @staticmethod
    def date_status(source: Source) -> str:
        source_date = source.last_updated_at or source.published_at
        if source_date is None:
            return "undated"
        now = datetime.now(timezone.utc)
        if source_date.tzinfo is None:
            source_date = source_date.replace(tzinfo=timezone.utc)
        age = now - source_date
        if age < -timedelta(days=1):
            return "future_dated"
        return "current" if age.days <= 365 else "historical"

    def _generate_markdown(
        self,
        report: dict[str, Any],
    ) -> str:

        company = report["company"]
        run = report["research_run"]
        summary = report["summary"]

        lines = [
            f"# Company Intelligence Report: {company['name']}",
            "",
            f"- **Website:** {company['website'] or 'Not available'}",
            f"- **Country:** {company['country'] or 'Not available'}",
            f"- **Research Run:** `{run['run_id']}`",
            f"- **Status:** {run['status']}",
            f"- **Partial Report:** {'Yes' if run['is_partial'] else 'No'}",
            "",
            "---",
            "",
            "## Executive Summary",
            "",
            (
                f"This report contains {summary['included_claims']} "
                f"citation-backed claims from "
                f"{summary['successful_sources']} successfully "
                "retrieved sources."
            ),
            "",
        ]

        for section_key, section_title in self.SECTIONS:

            section = report["sections"][section_key]

            lines.extend([
                f"## {section_title}",
                "",
            ])

            if not section["claims"] and not section.get("findings"):
                lines.extend([
                    "*Information not found or no citation-backed "
                    "claims available.*",
                    "",
                ])

            for claim in section["claims"]:

                lines.append(
                    f"- {claim['statement']}"
                )

                for citation in claim["citations"]:
                    title = (
                        citation["title"]
                        or citation["url"]
                    )

                    lines.append(
                        f"  - Evidence: {citation['evidence']}"
                    )

                    lines.append(
                        f"  - Source: [{title}]({citation['url']})"
                    )

                lines.append("")

            if section.get("findings"):
                lines.extend(["### Findings requiring review", ""])
                for finding in section["findings"]:
                    lines.append(
                        f"- **{finding['verification_status']}** — "
                        f"{finding['statement']}"
                    )
                    verification = finding.get("verification") or {}
                    if verification.get("reason"):
                        lines.append(
                            f"  - Assessment: {verification['reason']}"
                        )
                    for citation in finding.get("citations", []):
                        if citation.get("evidence"):
                            lines.append(
                                f"  - Evidence: {citation['evidence']}"
                            )
                        lines.append(
                            f"  - Source: [{citation.get('title') or citation['url']}]"
                            f"({citation['url']})"
                        )
                    lines.append("")

        lines.extend([
            "## Conflicts and Discrepancies",
            "",
        ])

        if not report.get("conflict_detection", {}).get("complete", True):
            lines.extend([
                "**Conflict detection was incomplete.** Some claim batches were not analyzed; discovered conflicts are listed below, and the absence of additional conflicts is not established.",
                "",
            ])

        if not report["conflicts"]:
            if report.get("conflict_detection", {}).get("complete", True):
                lines.extend([
                    "No conflicts were identified in the comparisons "
                    "performed. This does not establish that no conflicts exist.",
                    "",
                ])
            else:
                lines.extend([
                    "No conflicts were confirmed in the batches that completed. "
                    "Conflict detection did not finish, so other conflicts may exist.",
                    "",
                ])
        else:
            for conflict in report["conflicts"]:

                lines.extend([
                    f"### {conflict.get('topic', 'Unspecified conflict')}",
                    "",
                    f"**Severity:** {conflict.get('severity', 'unknown')}",
                    "",
                    conflict.get("explanation", ""),
                    "",
                ])

                for claim in conflict.get("claims", []):

                    lines.append(
                        f"- Claim: {claim.get('statement', '')}"
                    )

                    for evidence in claim.get("evidence", []):
                        lines.append(
                            f"  - Evidence: {evidence.get('evidence_text', '')}"
                        )

                        lines.append(
                            f"  - Source: {evidence.get('url', 'Unavailable')}"
                        )

                lines.append("")

        lines.extend([
            "## Research Limitations",
            "",
            f"- Sources retrieved: {summary['total_sources']}.",
            f"- Successful sources: {summary['successful_sources']}.",
            (
                "- Claims extracted: "
                + (
                    str(summary["total_claims_extracted"])
                    if summary["total_claims_extracted"] is not None
                    else "Unavailable."
                )
            ),
            f"- Stored claim records: {summary['stored_claim_records']}.",
            f"- Unique claims: {summary['unique_claims']}.",
            f"- Included claims: {summary['included_claims']}.",
            f"- Contradicted claims: {summary['contradicted_claims']}.",
            f"- Insufficient claims: {summary['insufficient_claims']}.",
            f"- Unverified claims: {summary['unverified_claims']}.",
            f"- Exact duplicates removed: {summary['exact_duplicates_removed']}.",
            f"- Near-duplicate candidates: {summary['near_duplicate_candidates']}.",
            f"- Sources with publication dates: {summary['sources_with_known_publication_dates']}.",
            f"- Sources without publication dates: {summary['sources_with_unknown_publication_dates']}.",
            f"- Missing sections: {summary['missing_sections']}.",
            "- Numerical claim confidence: withheld until a calibration dataset exists; quote presence alone does not establish support.",
            (
                "- End-to-end execution duration: "
                + (
                    f"{summary['execution_duration_seconds']} seconds."
                    if summary["execution_duration_seconds"] is not None
                    else "Unavailable."
                )
            ),
            (
                "- Estimated API cost: "
                + (
                    f"${summary['estimated_cost_usd']:.6f}."
                    if summary["estimated_cost_usd"] is not None
                    else "Unavailable from provider usage."
                )
            ),
            (
                f"- Claims excluded because citations were missing: "
                f"{summary['claims_without_citations_excluded']}."
            ),
            "- No information found does not mean that a risk or fact "
            "does not exist.",
            "",
        ])

        if run["is_partial"]:
            lines.extend([
                "**Partial report:** Research did not complete all planned "
                "steps. Missing information may reflect incomplete research.",
                "",
            ])

        lines.extend([
            "---",
            "",
            "*Generated by Company Intelligence Agent.*",
        ])

        return "\n".join(lines)

    def render_markdown(self, report: dict[str, Any]) -> str:
        """Render the existing report shape after runtime metrics are added."""

        return self._generate_markdown(report)

    @staticmethod
    def export_json(report: dict[str, Any]) -> str:
        return json.dumps(
            report,
            indent=2,
            ensure_ascii=False,
        )
