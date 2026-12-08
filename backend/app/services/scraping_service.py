
import hashlib
import ipaddress
import json
import logging
import socket
from collections.abc import Mapping
from urllib.parse import urlparse

import httpx
import trafilatura
from bs4 import BeautifulSoup

from app.services.date_metadata import parse_source_date

logger = logging.getLogger(__name__)


class ScrapingService:

    MAX_CONTENT_LENGTH = 50_000
    TIMEOUT_SECONDS = 20
    MAX_REDIRECTS = 5

    USER_AGENT = (
        "Mozilla/5.0 (compatible; CompanyResearchBot/1.0)"
    )

    def _validate_url(self, url: str) -> bool:
        """
        Validate URLs and block localhost/private IP destinations.
        """

        try:
            parsed = urlparse(url)

            if parsed.scheme not in {"http", "https"}:
                return False

            if not parsed.hostname:
                return False

            if parsed.username or parsed.password:
                return False

            hostname = parsed.hostname.lower()

            if (
                hostname == "localhost"
                or hostname.endswith(".localhost")
            ):
                return False

            # Block private, loopback, reserved and local IP addresses.
            try:
                ip = ipaddress.ip_address(hostname)

                if (
                    ip.is_private
                    or ip.is_loopback
                    or ip.is_link_local
                    or ip.is_reserved
                    or ip.is_multicast
                    or ip.is_unspecified
                ):
                    return False

            except ValueError:
                # Hostname is not an IP literal.
                # Resolve it and reject private/local addresses.
                try:
                    addresses = socket.getaddrinfo(
                        hostname,
                        parsed.port or (
                            443 if parsed.scheme == "https" else 80
                        ),
                        type=socket.SOCK_STREAM,
                    )

                    for address in addresses:
                        resolved_ip = ipaddress.ip_address(
                            address[4][0]
                        )

                        if (
                            resolved_ip.is_private
                            or resolved_ip.is_loopback
                            or resolved_ip.is_link_local
                            or resolved_ip.is_reserved
                            or resolved_ip.is_multicast
                            or resolved_ip.is_unspecified
                        ):
                            return False

                except socket.gaierror:
                    return False

            return True

        except Exception:
            return False

    def _extract_title(self, html: str) -> str | None:
        """
        Extract the HTML page title.
        """

        try:
            soup = BeautifulSoup(html, "html.parser")

            if soup.title:
                return soup.title.get_text(strip=True)

            return None
        except Exception:
            logger.exception("Failed to extract webpage title")
            return None

    def _extract_date_metadata(
        self,
        html: str,
        headers: Mapping[str, str],
    ) -> tuple[str | None, str | None]:
        """Read dates only from explicit page metadata or HTTP headers."""

        try:
            soup = BeautifulSoup(html, "html.parser")
        except Exception:
            return None, None

        published_keys = {
            "article:published-time",
            "og:published-time",
            "datepublished",
            "publishdate",
            "date",
        }
        updated_keys = {
            "article:modified-time",
            "og:updated-time",
            "datemodified",
            "last-modified",
            "lastmodified",
        }

        def normalized_key(value: str | None) -> str:
            return (value or "").strip().casefold().replace("_", "-")

        published_values: list[object] = []
        updated_values: list[object] = []

        for meta in soup.find_all("meta"):
            key = normalized_key(
                meta.get("property") or meta.get("name") or meta.get("itemprop")
            )
            value = meta.get("content")
            if key in published_keys and value:
                published_values.append(value)
            elif key in updated_keys and value:
                updated_values.append(value)

        for element in soup.find_all(attrs={"itemprop": True}):
            key = normalized_key(element.get("itemprop"))
            value = element.get("datetime") or element.get("content")
            if key == "datepublished" and value:
                published_values.append(value)
            elif key == "datemodified" and value:
                updated_values.append(value)

        def collect_json_ld(value: object) -> None:
            if isinstance(value, dict):
                for key, item in value.items():
                    normalized = normalized_key(str(key))
                    if normalized == "datepublished":
                        published_values.append(item)
                    elif normalized == "datemodified":
                        updated_values.append(item)
                    collect_json_ld(item)
            elif isinstance(value, list):
                for item in value:
                    collect_json_ld(item)

        for script in soup.find_all(
            "script", attrs={"type": "application/ld+json"}
        ):
            try:
                collect_json_ld(json.loads(script.get_text() or ""))
            except (TypeError, json.JSONDecodeError):
                continue

        for value in published_values:
            parsed = parse_source_date(value)
            if parsed is not None:
                published = parsed.isoformat()
                break
        else:
            published = None

        header_updated = headers.get("last-modified")
        if header_updated:
            updated_values.append(header_updated)

        for value in updated_values:
            parsed = parse_source_date(value)
            if parsed is not None:
                updated = parsed.isoformat()
                break
        else:
            updated = None

        return published, updated

    def fetch_and_extract(self, url: str) -> dict:
        """
        Fetch a webpage and extract its readable content.

        Returns a dictionary containing:
        - original URL
        - final URL after redirects
        - page title
        - extracted content
        - content hash
        - retrieval status
        - error information
        """

        result = {
            "url": url,
            "final_url": None,
            "title": None,
            "content": None,
            "content_hash": None,
            "published_at": None,
            "last_updated_at": None,
            "retrieval_status": "failed",
            "error": None,
        }

        # Validate original URL.
        if not self._validate_url(url):
            result["error"] = "URL is invalid or blocked."
            return result

        try:
            with httpx.Client(
                timeout=self.TIMEOUT_SECONDS,
                follow_redirects=True,
                max_redirects=self.MAX_REDIRECTS,
                headers={
                    "User-Agent": self.USER_AGENT
                },
            ) as client:

                response = client.get(url)

                # Raise exception for HTTP errors.
                response.raise_for_status()

                final_url = str(response.url)

                # Validate the final URL after redirects.
                if not self._validate_url(final_url):
                    result["error"] = (
                        "Redirected to a blocked URL."
                    )
                    return result

                content_type = response.headers.get(
                    "content-type", ""
                ).lower()

                if (
                    "text/html" not in content_type
                    and "text/plain" not in content_type
                ):
                    result["retrieval_status"] = (
                        "unsupported_content"
                    )
                    result["error"] = (
                        f"Unsupported content type: {content_type}"
                    )
                    return result

                html = response.text

                published_at, last_updated_at = self._extract_date_metadata(
                    html,
                    response.headers,
                )
                result["published_at"] = published_at
                result["last_updated_at"] = last_updated_at

                # Extract actual page title.
                page_title = self._extract_title(html)

                # Extract readable webpage content.
                extracted = trafilatura.extract(
                    html,
                    include_comments=False,
                    include_tables=True,
                    favor_precision=True,
                )

                if (
                    not extracted
                    or len(extracted.strip()) < 200
                ):
                    result["retrieval_status"] = (
                        "insufficient_content"
                    )
                    result["error"] = (
                        "Page contained insufficient extractable text."
                    )
                    return result

                # Limit stored content size.
                content = extracted[:self.MAX_CONTENT_LENGTH]

                # Generate SHA-256 content fingerprint.
                content_hash = hashlib.sha256(
                    content.encode("utf-8")
                ).hexdigest()

                result.update({
                    "final_url": final_url,
                    "title": page_title,
                    "content": content,
                    "content_hash": content_hash,
                    "published_at": published_at,
                    "last_updated_at": last_updated_at,
                    "retrieval_status": "success",
                    "error": None,
                })

                return result

        except httpx.TimeoutException:
            result["retrieval_status"] = "timeout"
            result["error"] = "Page request timed out."

        except httpx.HTTPStatusError as exc:
            result["retrieval_status"] = "http_error"
            result["error"] = (
                f"HTTP {exc.response.status_code}"
            )

        except httpx.TooManyRedirects:
            result["retrieval_status"] = "redirect_error"
            result["error"] = "Too many redirects."

        except httpx.RequestError as exc:
            result["retrieval_status"] = "request_error"
            result["error"] = str(exc)

        except Exception:
            logger.exception(
                "Unexpected webpage extraction error"
            )
            result["retrieval_status"] = "extraction_error"
            result["error"] = (
                "Unexpected extraction failure."
            )

        return result
