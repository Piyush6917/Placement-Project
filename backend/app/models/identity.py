
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl


class CompanyCandidate(BaseModel):
    name: str
    website: str | None = None
    domain: str | None = None
    description: str = ""
    country: str | None = None
    source_urls: list[str] = Field(default_factory=list)
    search_score: float = 0.0


class IdentityResolution(BaseModel):
    status: Literal["confirmed", "ambiguous", "not_found"]
    requested_name: str
    selected_candidate: CompanyCandidate | None = None
    candidates: list[CompanyCandidate] = Field(default_factory=list)
    reason: str
    confidence: float = Field(ge=0.0, le=1.0)
