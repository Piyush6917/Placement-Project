
import logging
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.entities import ResearchRun
from app.models.research import ResearchPlan
from app.repositories.source_repository import SourceRepository
from app.services.research_run_service import ResearchRunService
from app.services.scraping_service import ScrapingService
from app.services.tavily_service import TavilySearchService
from app.services.telemetry_service import record_trace, record_usage
from app.services.usage_costing import estimate_tavily_cost

logger = logging.getLogger(__name__)


class ResearchExecutor:
    """
    Executes a research plan with:
    - Limited search results
    - Concurrent webpage scraping
    - Persistent checkpoints
    - Duplicate URL prevention
    - Execution time limits
    - Research traces
    """

    MAX_RESULTS_PER_QUERY = 5
    MAX_PAGES_PER_QUERY = 3
    MAX_SCRAPE_WORKERS = 4

    def __init__(
        self,
        tavily_service: TavilySearchService | None = None,
        scraping_service: ScrapingService | None = None,
        source_repository: SourceRepository | None = None,
        run_service: ResearchRunService | None = None,
    ):
        self.settings = get_settings()

        self.tavily = tavily_service or TavilySearchService()
        self.scraper = scraping_service or ScrapingService()

        self.source_repository = (
            source_repository or SourceRepository()
        )

        self.run_service = run_service or ResearchRunService()
        self._database_persistence_ms = 0

    @staticmethod
    def _checkpoint(run: ResearchRun) -> dict[str, Any]:
        return dict(run.checkpoint or {})

    @staticmethod
    def _query_key(
        section: str,
        index: int,
        query: str,
    ) -> str:
        return f"{section}:{index}:{query}"

    def _save_checkpoint(
        self,
        db: Session,
        run: ResearchRun,
        checkpoint: dict[str, Any],
    ) -> None:
        checkpoint["last_updated"] = (
            datetime.now(timezone.utc).isoformat()
        )

        run.checkpoint = checkpoint

        persistence_started = time.monotonic()
        try:
            db.commit()
            db.refresh(run)
        finally:
            self._database_persistence_ms += int(
                (time.monotonic() - persistence_started) * 1000
            )

    def _record_trace(
        self,
        db: Session,
        run_id: str,
        step_name: str,
        event_type: str,
        tool_name: str | None,
        input_data: dict[str, Any],
        output_summary: str,
        duration_ms: int,
    ) -> None:

        persistence_started = time.monotonic()
        try:
            record_trace(
                db,
                run_id=run_id,
                step_name=step_name,
                event_type=event_type,
                tool_name=tool_name,
                input_data=input_data,
                output_summary=output_summary,
                duration_ms=duration_ms,
            )
        finally:
            self._database_persistence_ms += int(
                (time.monotonic() - persistence_started) * 1000
            )

    def _remaining_time(
        self,
        started_at: float,
        time_limit: int,
    ) -> float:
        return max(
            0,
            time_limit - (time.monotonic() - started_at),
        )

    def _fetch_pages_concurrently(
        self,
        urls: list[str],
        started_at: float,
        time_limit: int,
    ) -> tuple[list[tuple[str, dict[str, Any]]], bool]:

        if not urls:
            return [], False

        remaining = self._remaining_time(
            started_at,
            time_limit,
        )

        if remaining <= 0:
            return [], True

        executor = ThreadPoolExecutor(
            max_workers=self.MAX_SCRAPE_WORKERS
        )

        def fetch_timed(url: str) -> dict[str, Any]:
            fetch_started = time.monotonic()
            try:
                result = self.scraper.fetch_and_extract(url)
            except Exception as exc:
                logger.warning("Page extraction failed for %s", url)
                result = {
                    "url": url,
                    "retrieval_status": "failed",
                    "error": "Page extraction failed.",
                    "content": "",
                    "title": None,
                }
            result["_duration_ms"] = int(
                (time.monotonic() - fetch_started) * 1000
            )
            return result

        futures = {
            executor.submit(fetch_timed, url): url
            for url in urls
        }

        completed, pending = wait(
            futures,
            timeout=remaining,
        )

        results = []

        for future in completed:
            url = futures[future]

            try:
                results.append((url, future.result()))

            except Exception as exc:
                logger.warning(
                    "Page extraction failed for %s: %s",
                    url,
                    exc,
                )

                results.append((
                    url,
                    {
                        "url": url,
                        "retrieval_status": "failed",
                        "error": str(exc)[:500],
                        "content": "",
                        "title": None,
                        "_duration_ms": 0,
                    },
                ))

        timed_out = bool(pending)

        for future in pending:
            future.cancel()

        # Do not block the main research loop waiting for unfinished
        # network requests. Scraper HTTP requests have their own timeout.
        executor.shutdown(
            wait=False,
            cancel_futures=True,
        )

        return results, timed_out

    def execute(
        self,
        db: Session,
        run_id: str,
    ) -> dict[str, Any]:
        """
        Execute or resume a pending/paused research run.
        Completed queries and already processed URLs are skipped.
        """

        run = self.run_service.get_run(db, run_id)

        if run is None:
            raise ValueError("Research run not found.")

        if run.status not in {"pending", "paused"}:
            raise ValueError(
                f"Cannot execute a run with status '{run.status}'."
            )

        checkpoint = self._checkpoint(run)

        plan_data = checkpoint.get("research_plan")

        if not plan_data:
            raise ValueError(
                "Research plan is missing from the run checkpoint."
            )

        plan = ResearchPlan.model_validate(plan_data)

        self.run_service.start_run(db, run_id)

        db.commit()
        db.refresh(run)

        started_at = time.monotonic()

        time_limit = min(
            run.time_limit_seconds,
            self.settings.max_run_time_seconds,
        )

        completed_queries = set(
            checkpoint.get("completed_queries", [])
        )

        failed_queries = list(
            checkpoint.get("failed_queries", [])
        )

        processed_urls = set(
            checkpoint.get("processed_urls", [])
        )

        source_sections = dict(
            checkpoint.get("source_sections", {})
        )

        stats = {
            "queries_attempted": 0,
            "queries_completed": len(completed_queries),
            "search_results": 0,
            "pages_attempted": 0,
            "pages_fetched": 0,
            "pages_failed": 0,
            "sources_saved": 0,
            "search_requests": 0,
            "search_duration_ms": 0,
            "scraping_worker_duration_ms": 0,
            "database_persistence_ms": 0,
        }

        self._database_persistence_ms = 0

        timed_out = False

        total_queries = sum(
            len(question.search_queries)
            for question in plan.questions
        )

        try:
            for question in plan.questions:

                for query_index, query in enumerate(
                    question.search_queries
                ):

                    if self._remaining_time(
                        started_at,
                        time_limit,
                    ) <= 0:
                        timed_out = True
                        break

                    query_key = self._query_key(
                        question.section,
                        query_index,
                        query,
                    )

                    if query_key in completed_queries:
                        continue

                    stats["queries_attempted"] += 1
                    search_accounted = False

                    try:
                        # Search the web.
                        results = self.tavily.search(
                            query=query,
                            max_results=self.MAX_RESULTS_PER_QUERY,
                        )

                        search_metrics = dict(
                            self.tavily.last_request_metrics
                        )
                        search_duration_ms = int(
                            search_metrics.get("duration_ms", 0)
                        )
                        request_count = int(search_metrics.get("request_count", 0))
                        stats["search_requests"] += request_count
                        stats["search_duration_ms"] += search_duration_ms
                        search_cost, cost_basis = estimate_tavily_cost(
                            search_metrics.get("provider_units"),
                            search_metrics.get("provider_unit_name"),
                        )
                        record_usage(
                            db,
                            run_id=run_id,
                            provider="tavily",
                            request_count=request_count,
                            provider_units=search_metrics.get("provider_units"),
                            provider_unit_name=search_metrics.get(
                                "provider_unit_name"
                            ),
                            estimated_cost_usd=search_cost,
                            cost_basis=cost_basis,
                        )

                        stats["search_results"] += len(results)

                        self._record_trace(
                            db=db,
                            run_id=run_id,
                            step_name=f"search:{question.section}",
                            event_type="success",
                            tool_name="tavily_search",
                            input_data={
                                "query": query,
                                "section": question.section,
                            },
                            output_summary=(
                                f"Tavily returned {len(results)} results."
                            ),
                            duration_ms=search_duration_ms,
                        )
                        search_accounted = True

                        # Select unique, unprocessed URLs.
                        urls = []
                        search_results_by_url = {}
                        seen_in_query = set()

                        for result in results:
                            url = result.get("url")

                            if not url:
                                continue

                            if url in seen_in_query:
                                continue

                            if url in processed_urls:
                                continue

                            seen_in_query.add(url)
                            urls.append(url)
                            search_results_by_url[url] = result

                            if len(urls) >= self.MAX_PAGES_PER_QUERY:
                                break

                        # Fetch selected webpages concurrently.
                        stats["pages_attempted"] += len(urls)

                        pages, scrape_timeout = (
                            self._fetch_pages_concurrently(
                                urls=urls,
                                started_at=started_at,
                                time_limit=time_limit,
                            )
                        )

                        if scrape_timeout:
                            timed_out = True

                        # Database operations stay on the main thread.
                        for url, page in pages:
                            page_duration_ms = int(page.pop("_duration_ms", 0))
                            stats["scraping_worker_duration_ms"] += int(
                                page_duration_ms
                            )
                            provider_date = search_results_by_url.get(
                                url, {}
                            ).get("published_date")
                            if not page.get("published_at") and provider_date:
                                page["published_at"] = provider_date

                            processed_urls.add(url)

                            if page.get("retrieval_status") == "success":
                                stats["pages_fetched"] += 1
                            else:
                                stats["pages_failed"] += 1

                            persistence_started = time.monotonic()
                            try:
                                source = self.source_repository.save_source(
                                    db=db,
                                    run_id=run_id,
                                    source_data=page,
                                    source_type="web",
                                    trust_score=None,
                                )
                                db.commit()
                            finally:
                                self._database_persistence_ms += int(
                                    (time.monotonic() - persistence_started) * 1000
                                )

                            stats["sources_saved"] += 1

                            source_sections[str(source.id)] = (
                                question.section
                            )

                            checkpoint["source_sections"] = (
                                source_sections
                            )

                            checkpoint["processed_urls"] = sorted(
                                processed_urls
                            )

                            checkpoint["sources_retrieved"] = len(
                                source_sections
                            )

                            self._save_checkpoint(
                                db,
                                run,
                                checkpoint,
                            )

                            self._record_trace(
                                db=db,
                                run_id=run_id,
                                step_name=f"fetch:{question.section}",
                                event_type=page.get(
                                    "retrieval_status",
                                    "unknown",
                                ),
                                tool_name="webpage_extraction",
                                input_data={
                                    "url": url,
                                    "section": question.section,
                                    "source_id": source.id,
                                },
                                output_summary=(
                                    page.get("error")
                                    or (
                                        "Extracted "
                                        f"{len(page.get('content') or '')} "
                                        "characters."
                                    )
                                ),
                                duration_ms=page_duration_ms,
                            )

                        # Mark the query complete only if all selected
                        # pages finished before the run deadline.
                        if not timed_out:
                            completed_queries.add(query_key)

                            failed_queries = [
                                item
                                for item in failed_queries
                                if item.get("key") != query_key
                            ]

                        else:
                            break

                    except Exception as exc:

                        logger.exception(
                            "Research query failed: %s",
                            query,
                        )

                        failed_queries.append({
                            "key": query_key,
                            "query": query,
                            "section": question.section,
                            "error": str(exc)[:1000],
                        })

                        if not search_accounted:
                            search_metrics = dict(
                                self.tavily.last_request_metrics
                            )
                            search_duration_ms = int(
                                search_metrics.get("duration_ms", 0)
                            )
                            request_count = int(
                                search_metrics.get("request_count", 0)
                            )
                            stats["search_requests"] += request_count
                            stats["search_duration_ms"] += search_duration_ms
                            search_cost, cost_basis = estimate_tavily_cost(
                                search_metrics.get("provider_units"),
                                search_metrics.get("provider_unit_name"),
                            )
                            if request_count:
                                record_usage(
                                    db,
                                    run_id=run_id,
                                    provider="tavily",
                                    request_count=request_count,
                                    provider_units=search_metrics.get("provider_units"),
                                    provider_unit_name=search_metrics.get(
                                        "provider_unit_name"
                                    ),
                                    estimated_cost_usd=search_cost,
                                    cost_basis=cost_basis,
                                )

                            self._record_trace(
                                db=db,
                                run_id=run_id,
                                step_name=f"search:{question.section}",
                                event_type="failed",
                                tool_name="tavily_search",
                                input_data={
                                    "query": query,
                                    "section": question.section,
                                },
                                output_summary=str(exc)[:1000],
                                duration_ms=search_duration_ms,
                            )

                    checkpoint["completed_queries"] = sorted(
                        completed_queries
                    )

                    checkpoint["failed_queries"] = failed_queries
                    checkpoint["processed_urls"] = sorted(
                        processed_urls
                    )
                    checkpoint["source_sections"] = source_sections
                    checkpoint["sources_retrieved"] = len(
                        source_sections
                    )

                    checkpoint["current_step"] = (
                        f"{question.section}:{query_index}"
                    )

                    self._save_checkpoint(
                        db,
                        run,
                        checkpoint,
                    )

                    if timed_out:
                        break

                if timed_out:
                    break

            # Final checkpoint.
            checkpoint["completed_queries"] = sorted(
                completed_queries
            )

            checkpoint["failed_queries"] = failed_queries
            checkpoint["processed_urls"] = sorted(processed_urls)
            checkpoint["source_sections"] = source_sections
            checkpoint["sources_retrieved"] = len(source_sections)
            checkpoint["current_step"] = None

            self._save_checkpoint(
                db,
                run,
                checkpoint,
            )

            elapsed = time.monotonic() - started_at
            self._record_trace(
                db=db,
                run_id=run_id,
                step_name="source_collection",
                event_type="completed",
                tool_name="research_executor",
                input_data={"queries_attempted": stats["queries_attempted"]},
                output_summary="Source collection stage completed.",
                duration_ms=int(elapsed * 1000),
            )

            partial = (
                timed_out
                or bool(failed_queries)
                or len(completed_queries) < total_queries
            )

            if timed_out:
                self.run_service.pause_run(
                    db,
                    run_id,
                    reason=(
                        "Research time limit reached. "
                        "Run can be resumed."
                    ),
                )
            else:
                self.run_service.complete_run(
                    db,
                    run_id,
                    is_partial=partial,
                )

            db.commit()
            db.refresh(run)

            stats["queries_completed"] = len(completed_queries)
            stats["database_persistence_ms"] = self._database_persistence_ms

            return {
                "run_id": run_id,
                "status": run.status,
                "is_partial": run.is_partial,
                "time_limit_seconds": time_limit,
                "elapsed_seconds": round(elapsed, 2),
                "duration_ms": int(elapsed * 1000),
                "stats": stats,
                "completed_queries": len(completed_queries),
                "total_queries": total_queries,
                "failed_queries": len(failed_queries),
                "cost_tracking": {
                    "budget_usd": run.budget_usd,
                    "max_configured_budget_usd": (
                        self.settings.max_run_cost_usd
                    ),
                    "actual_cost_usd": None,
                    "status": (
                        "unavailable_from_current_provider_wrapper"
                    ),
                },
            }

        except Exception as exc:

            db.rollback()

            logger.exception(
                "Research run failed: %s",
                run_id,
            )

            self.run_service.fail_run(
                db,
                run_id,
                str(exc)[:2000],
            )

            db.commit()

            raise
