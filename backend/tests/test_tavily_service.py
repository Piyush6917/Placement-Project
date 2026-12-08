
from unittest.mock import MagicMock, patch

import pytest

from app.services.tavily_service import TavilySearchService


@patch("app.services.tavily_service.TavilyClient")
def test_tavily_search_returns_normalized_results(mock_client_class):
    mock_client = MagicMock()

    mock_client.search.return_value = {
        "results": [
            {
                "title": "Example Company",
                "url": "https://example.com",
                "content": "Example company description",
                "score": 0.95,
                "published_date": None,
            }
        ]
    }

    mock_client_class.return_value = mock_client

    with patch(
        "app.services.tavily_service.get_settings"
    ) as mock_settings:

        mock_settings.return_value.tavily_api_key = "test-key"

        service = TavilySearchService()
        results = service.search("Example Company", max_results=5)

    assert len(results) == 1
    assert results[0]["title"] == "Example Company"
    assert results[0]["url"] == "https://example.com"

    mock_client.search.assert_called_once()


@patch("app.services.tavily_service.get_settings")
def test_tavily_requires_api_key(mock_settings):
    mock_settings.return_value.tavily_api_key = ""

    try:
        TavilySearchService()
        assert False, "Expected missing API key error"
    except ValueError as exc:
        assert "TAVILY_API_KEY" in str(exc)


@patch("app.services.tavily_service.TavilyClient")
def test_tavily_request_usage_duration_and_empty_query_are_measured(mock_client_class):
    mock_client = MagicMock()
    mock_client.search.return_value = {
        "results": [],
        "usage": {"credits_used": 2},
    }
    mock_client_class.return_value = mock_client

    with patch("app.services.tavily_service.get_settings") as mock_settings:
        mock_settings.return_value.tavily_api_key = "test-key"
        service = TavilySearchService()
        assert service.search("Example query") == []

        assert service.last_request_metrics["request_count"] == 1
        assert service.last_request_metrics["duration_ms"] >= 0
        assert service.last_request_metrics["provider_units"] == 2

        with pytest.raises(ValueError):
            service.search(" ")

    assert service.last_request_metrics["request_count"] == 0
    mock_client.search.assert_called_once()
