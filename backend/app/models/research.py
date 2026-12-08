
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field


ResearchSection = Literal[
    "overview",
    "products_services",
    "business_model_customers",
    "founders_leadership",
    "funding_financials",
    "recent_news",
    "competitors",
    "risks_red_flags",
]


class ResearchQuestion(BaseModel):
    section: ResearchSection
    objective: str
    search_queries: list[str] = Field(default_factory=list)
    priority: int = Field(ge=1, le=5)
    required: bool = True
    recency_days: int | None = None
    preferred_sources: list[str] = Field(default_factory=list)


class ResearchPlan(BaseModel):
    company_name: str
    company_website: str | None = None
    country: str | None = None
    questions: list[ResearchQuestion]
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    version: str = "1.0"

