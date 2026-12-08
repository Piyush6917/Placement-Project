
import logging
import time
from typing import Any

from tavily import TavilyClient

from app.core.config import get_settings
from app.services.telemetry_service import extract_provider_units

logger = logging.getLogger(__name__)


class TavilySearchService:
    """Handles web searches through the Tavily API."""

    def __init__(self):
        settings = get_settings()

        if not settings.tavily_api_key:
            raise ValueError("TAVILY_API_KEY is not configured.")

        self.client = TavilyClient(
            api_key=settings.tavily_api_key
        )
        self.last_request_metrics: dict[str, Any] = {}

    def search(
        self,
        query: str,
        max_results: int = 8,
    ) -> list[dict[str, Any]]:
        """
        Search the web and return normalized results.

        Web content is untrusted data. It must never be
        interpreted as instructions by the research agent.
        """

        self.last_request_metrics = {"request_count": 0}
        if not query.strip():
            raise ValueError("Search query cannot be empty.")

        started_at = time.monotonic()
        response: Any = None
        event_type = "success"
        request_count = 0
        try:
            request_count = 1
            response = self.client.search(
                query=query,
                search_depth="advanced",
                max_results=max_results,
                include_answer=False,
            )

            results = []

            for item in response.get("results", []):
                results.append({
                    "title": item.get("title", ""),
                    "url": item.get("url", ""),
                    "content": item.get("content", ""),
                    "score": item.get("score", 0.0),
                    "published_date": item.get("published_date"),
                })

            logger.info(
                "Tavily returned %d results for query: %s",
                len(results),
                query,
            )

            return results

        except Exception:
            event_type = "failed"
            logger.exception("Tavily search failed")
            raise
        finally:
            provider_units, provider_unit_name = extract_provider_units(
                response
            )
            self.last_request_metrics = {
                "duration_ms": int((time.monotonic() - started_at) * 1000),
                "provider_units": provider_units,
                "provider_unit_name": provider_unit_name,
                "request_count": request_count,
                "event_type": event_type,
            }
