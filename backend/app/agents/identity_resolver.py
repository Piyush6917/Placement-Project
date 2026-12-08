
import logging
from urllib.parse import urlparse
from typing import Any

from app.models.identity import (
    CompanyCandidate,
    IdentityResolution,
)
from app.services.tavily_service import TavilySearchService
from app.services.gemini_service import GeminiService

logger = logging.getLogger(__name__)


def normalize_domain(value: str | None) -> str | None:
    """Normalize a URL or domain into a hostname."""

    if not value:
        return None

    value = value.strip()

    if not value:
        return None

    if "://" not in value:
        value = "https://" + value

    try:
        hostname = urlparse(value).hostname

        if not hostname:
            return None

        return hostname.lower().removeprefix("www.")

    except ValueError:
        return None


def is_domain_match(
    candidate_domain: str | None,
    requested_domain: str | None,
) -> bool:
    """Check whether a candidate belongs to the requested domain."""

    if not candidate_domain or not requested_domain:
        return False

    return (
        candidate_domain == requested_domain
        or candidate_domain.endswith("." + requested_domain)
    )


class CompanyIdentityResolver:
    """Resolves a company identity using search and LLM comparison."""

    def __init__(self):
        self.search_service = TavilySearchService()
        self.gemini_service = GeminiService()
        self.telemetry_events: list[dict[str, Any]] = []

    def resolve(
        self,
        company_name: str,
        website: str | None = None,
        country: str | None = None,
    ) -> IdentityResolution:

        self.telemetry_events = []
        company_name = company_name.strip()

        if not company_name:
            raise ValueError("Company name cannot be empty.")

        requested_domain = normalize_domain(website)

        if website and not requested_domain:
            raise ValueError("The supplied website is invalid.")

        # --------------------------------------------------
        # 1. Build search queries
        # --------------------------------------------------

        queries = [
            f"{company_name} official company website",
            f"{company_name} company profile products headquarters",
        ]

        if requested_domain:
            queries.insert(
                0,
                f"site:{requested_domain} {company_name} official company",
            )

        if country:
            queries.append(
                f"{company_name} company {country}"
            )

        # --------------------------------------------------
        # 2. Search the web
        # --------------------------------------------------

        raw_results = []

        for query in queries:
            try:
                results = self.search_service.search(
                    query=query,
                    max_results=6,
                )
                raw_results.extend(results)

            except Exception:
                logger.exception(
                    "Search failed for query: %s",
                    query,
                )
            finally:
                self.telemetry_events.append({
                    "provider": "tavily",
                    "tool_name": "tavily_search",
                    "step_name": "identity_search",
                    "query": query,
                    **self.search_service.last_request_metrics,
                })

        # --------------------------------------------------
        # 3. Remove duplicate URLs
        # --------------------------------------------------

        unique_results = {}

        for result in raw_results:
            url = str(result.get("url") or "").strip()

            if url:
                unique_results[url.lower()] = result

        # --------------------------------------------------
        # 4. Extract candidates
        # --------------------------------------------------

        candidates: list[dict[str, Any]] = []

        for result in unique_results.values():

            source_url = str(result.get("url") or "").strip()
            source_domain = normalize_domain(source_url)

            if not source_domain:
                continue

            # Exclude Tavily's own knowledge pages.
            if (
                source_domain == "tavily.com"
                or source_domain.endswith(".tavily.com")
            ):
                continue

            title = str(result.get("title") or "").strip()
            description = str(
                result.get("content") or ""
            ).strip()

            if not title:
                continue

            # Never confuse a source URL with the company's website.
            candidates.append({
                "name": title,
                "website": None,
                "domain": source_domain,
                "description": description[:1200],
                "country": None,
                "source_urls": [source_url],
                "search_score": float(
                    result.get("score") or 0.0
                ),
            })

        # --------------------------------------------------
        # 5. Handle no search results
        # --------------------------------------------------

        if not candidates:
            return IdentityResolution(
                status="not_found",
                requested_name=company_name,
                reason="No usable company search results were found.",
                confidence=0.0,
            )

        # --------------------------------------------------
        # 6. Enforce user-provided domain
        # --------------------------------------------------

        if requested_domain:

            matching = [
                candidate
                for candidate in candidates
                if is_domain_match(
                    candidate["domain"],
                    requested_domain,
                )
            ]

            if not matching:
                return IdentityResolution(
                    status="ambiguous",
                    requested_name=company_name,
                    candidates=[
                        CompanyCandidate(**candidate)
                        for candidate in candidates
                    ],
                    reason=(
                        "No search result was hosted on the "
                        f"provided domain: {requested_domain}. "
                        "Company identity cannot be confirmed."
                    ),
                    confidence=0.0,
                )

            candidates = matching

        # --------------------------------------------------
        # 7. Ask Gemini to compare candidates
        # --------------------------------------------------

        try:
            decision = self.gemini_service.compare_company_candidates(
                requested_name=company_name,
                requested_website=website,
                requested_country=country,
                candidates=candidates,
            )
        finally:
            self.telemetry_events.append({
                "provider": "gemini",
                "tool_name": "gemini_interactions",
                "step_name": "identity_resolution",
                "model": self.gemini_service.model,
                **self.gemini_service.last_request_metrics,
            })

        status = decision["status"]
        index = decision.get("selected_candidate_index")
        confidence = decision["confidence"]
        reason = decision["reason"]

        # --------------------------------------------------
        # 8. Validate Gemini's decision
        # --------------------------------------------------

        if status == "confirmed":

            if index is None or confidence < 0.75:
                status = "ambiguous"
                reason = (
                    "The candidate did not meet the minimum "
                    "identity confidence requirements."
                )

            elif index < 0 or index >= len(candidates):
                status = "ambiguous"
                reason = "Gemini returned an invalid candidate."

            elif not requested_domain:
                # Without a user-provided domain, we do not yet
                # have sufficient official-domain verification.
                status = "ambiguous"
                reason = (
                    "A possible company match was found, but its "
                    "official website has not been independently "
                    "verified. Please provide the company website "
                    "to confirm its identity."
                )

            elif not is_domain_match(
                candidates[index]["domain"],
                requested_domain,
            ):
                status = "ambiguous"
                reason = (
                    "The selected candidate does not match "
                    "the supplied company domain."
                )

        # --------------------------------------------------
        # 9. Build the selected candidate
        # --------------------------------------------------

        selected = None

        if status == "confirmed" and index is not None:

            selected_data = candidates[index].copy()

            # Only the user-supplied, domain-matched website
            # is treated as the company's website.
            selected_data["website"] = website
            selected_data["domain"] = requested_domain

            selected = CompanyCandidate(**selected_data)

        # --------------------------------------------------
        # 10. Return structured result
        # --------------------------------------------------

        return IdentityResolution(
            status=status,
            requested_name=company_name,
            selected_candidate=selected,
            candidates=[
                CompanyCandidate(**candidate)
                for candidate in candidates
            ],
            reason=reason,
            confidence=confidence,
        )
