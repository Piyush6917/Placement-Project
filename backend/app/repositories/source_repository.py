
from datetime import datetime, timezone
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.models.entities import Source
from app.services.date_metadata import parse_source_date


class SourceRepository:

    def save_source(
        self,
        db: Session,
        run_id: str,
        source_data: dict,
        source_type: str = "web",
        trust_score: float | None = None,
    ) -> Source:
        """
        Save or update a webpage source for a research run.

        Existing sources are identified by run_id and URL.
        Failed retrieval attempts are also stored for traceability.
        """

        original_url = source_data.get("url")

        if not original_url:
            raise ValueError("Source URL is required.")

        final_url = source_data.get("final_url")
        url = final_url or original_url

        parsed_url = urlparse(url)
        domain = parsed_url.hostname

        source = (
            db.query(Source)
            .filter(
                Source.run_id == run_id,
                Source.url == url,
            )
            .first()
        )

        if source is None:
            source = Source(
                run_id=run_id,
                url=url,
                source_type=source_type,
            )
            db.add(source)

        source.title = source_data.get("title")
        source.domain = domain
        source.trust_score = trust_score
        source.content = source_data.get("content")
        source.content_hash = source_data.get("content_hash")

        source.retrieval_status = source_data.get(
            "retrieval_status", "failed"
        )

        source.fetched_at = datetime.now(timezone.utc)

        published_at = parse_source_date(source_data.get("published_at"))
        if published_at is not None:
            source.published_at = published_at

        last_updated_at = parse_source_date(
            source_data.get("last_updated_at")
        )
        if last_updated_at is not None:
            source.last_updated_at = last_updated_at

        db.flush()

        return source

    def get_source_by_id(
        self,
        db: Session,
        source_id: int,
    ) -> Source | None:
        return (
            db.query(Source)
            .filter(Source.id == source_id)
            .first()
        )

    def get_sources_by_run(
        self,
        db: Session,
        run_id: str,
    ) -> list[Source]:
        return (
            db.query(Source)
            .filter(Source.run_id == run_id)
            .order_by(Source.id.asc())
            .all()
        )

    def get_successful_sources(
        self,
        db: Session,
        run_id: str,
    ) -> list[Source]:
        return (
            db.query(Source)
            .filter(
                Source.run_id == run_id,
                Source.retrieval_status == "success",
            )
            .order_by(Source.id.asc())
            .all()
        )

    def count_sources(
        self,
        db: Session,
        run_id: str,
    ) -> int:
        return (
            db.query(Source)
            .filter(Source.run_id == run_id)
            .count()
        )
