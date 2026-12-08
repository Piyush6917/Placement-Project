
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.agents.identity_resolver import CompanyIdentityResolver
from app.models.identity import IdentityResolution

router = APIRouter(prefix="/api/v1", tags=["Research"])


class IdentityRequest(BaseModel):
    company_name: str = Field(min_length=1, max_length=200)
    website: str | None = None
    country: str | None = None


@router.post(
    "/identity/resolve",
    response_model=IdentityResolution,
)
def resolve_identity(request: IdentityRequest):
    try:
        resolver = CompanyIdentityResolver()

        return resolver.resolve(
            company_name=request.company_name,
            website=request.website,
            country=request.country,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail="Company identity resolution failed.",
        ) from exc
