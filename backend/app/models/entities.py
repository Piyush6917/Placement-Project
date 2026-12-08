
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.session import Base


def utc_now():
    return datetime.now(timezone.utc)


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    canonical_name: Mapped[str] = mapped_column(String(300), index=True)
    website: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    country: Mapped[str | None] = mapped_column(String(100), nullable=True)

    identity_status: Mapped[str] = mapped_column(
        String(30), default="unresolved"
    )
    identity_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class ResearchRun(Base):
    __tablename__ = "research_runs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )

    company_id: Mapped[int | None] = mapped_column(
        ForeignKey("companies.id"), nullable=True, index=True
    )

    input_company_name: Mapped[str] = mapped_column(String(300))
    input_website: Mapped[str | None] = mapped_column(
        String(1000), nullable=True
    )
    input_country: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )

    status: Mapped[str] = mapped_column(
        String(30), default="pending", index=True
    )

    budget_usd: Mapped[float] = mapped_column(Float, default=0.50)
    time_limit_seconds: Mapped[int] = mapped_column(Integer, default=600)

    checkpoint: Mapped[dict] = mapped_column(JSON, default=dict)
    is_partial: Mapped[bool] = mapped_column(Boolean, default=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    orchestration_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    orchestration_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class Source(Base):
    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    run_id: Mapped[str] = mapped_column(
        ForeignKey("research_runs.id"), index=True
    )

    url: Mapped[str] = mapped_column(String(2000))
    title: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    domain: Mapped[str | None] = mapped_column(String(300), nullable=True)

    source_type: Mapped[str] = mapped_column(
        String(50), default="web"
    )
    trust_score: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )

    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )

    retrieval_status: Mapped[str] = mapped_column(
        String(30), default="pending"
    )

    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class Claim(Base):
    __tablename__ = "claims"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    run_id: Mapped[str] = mapped_column(
        ForeignKey("research_runs.id"), index=True
    )

    section: Mapped[str] = mapped_column(String(100), index=True)
    statement: Mapped[str] = mapped_column(Text)
    normalized_statement: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    sections: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True
    )
    verification_details: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True
    )

    verification_status: Mapped[str] = mapped_column(
        String(30), default="pending", index=True
    )

    confidence: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )

    final_included: Mapped[bool] = mapped_column(
        Boolean, default=False, index=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class Evidence(Base):
    __tablename__ = "evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    claim_id: Mapped[int] = mapped_column(
        ForeignKey("claims.id"), index=True
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("sources.id"), index=True
    )

    evidence_text: Mapped[str] = mapped_column(Text)

    relationship_type: Mapped[str] = mapped_column(
        String(30), default="supports"
    )

    relevance_score: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class ResearchTrace(Base):
    __tablename__ = "research_traces"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    run_id: Mapped[str] = mapped_column(
        ForeignKey("research_runs.id"), index=True
    )

    step_name: Mapped[str] = mapped_column(String(200))
    event_type: Mapped[str] = mapped_column(String(50))
    tool_name: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )

    input_data: Mapped[dict] = mapped_column(JSON, default=dict)
    output_summary: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    tokens_used: Mapped[int] = mapped_column(Integer, default=0)
    tokens_available: Mapped[bool] = mapped_column(Boolean, default=False)
    estimated_cost_usd: Mapped[float] = mapped_column(
        Float, default=0.0
    )
    cost_available: Mapped[bool] = mapped_column(Boolean, default=False)
    duration_available: Mapped[bool] = mapped_column(Boolean, default=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class UsageMetric(Base):
    __tablename__ = "usage_metrics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    run_id: Mapped[str] = mapped_column(
        ForeignKey("research_runs.id"), index=True
    )

    provider: Mapped[str] = mapped_column(String(50))
    model: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )

    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    thought_tokens: Mapped[int] = mapped_column(Integer, default=0)

    estimated_cost_usd: Mapped[float] = mapped_column(
        Float, default=0.0
    )

    request_count: Mapped[int] = mapped_column(Integer, default=1)

    # Zero-valued legacy fields are not evidence of zero usage. These flags
    # distinguish provider-reported measurements from unavailable metadata.
    usage_available: Mapped[bool] = mapped_column(
        Boolean, default=False
    )
    input_tokens_available: Mapped[bool] = mapped_column(
        Boolean, default=False
    )
    output_tokens_available: Mapped[bool] = mapped_column(
        Boolean, default=False
    )
    thought_usage_available: Mapped[bool] = mapped_column(
        Boolean, default=False
    )
    cost_available: Mapped[bool] = mapped_column(
        Boolean, default=False
    )
    provider_units: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )
    provider_unit_name: Mapped[str | None] = mapped_column(
        String(50), nullable=True
    )
    cost_basis: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
