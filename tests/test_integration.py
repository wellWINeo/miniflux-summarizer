import json
import tempfile
from functools import partial
from unittest.mock import MagicMock, patch

import httpx
from openai import OpenAI

from miniflux_summarizer.cli import main


def test_full_pipeline_category_source():
    config_data = {
        "miniflux": {"base_url": "https://r.example.com", "api_key": "k"},
        "llm": {"model": "m", "base_url": "https://api.example.com/v1", "api_key": "k"},
        "agents": {
            "daily": {
                "sources": [{"kind": "category", "id": 10}],
                "target_feed_id": 42,
                "prompt": "Summarize",
                "history_lookback": "-1d",
                "ignore": [{"type": "generated_digests"}],
            },
            "weekly": {
                "sources": [{"kind": "feed", "id": 42}],
                "target_feed_id": 43,
                "prompt": "Weekly",
            },
            "monthly": {
                "sources": [{"kind": "feed", "id": 43}],
                "target_feed_id": 42,
                "prompt": "Monthly",
            }
        },
    }

    f = tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False)
    json.dump(config_data, f)
    f.close()

    with (
        patch("miniflux_summarizer.client.miniflux") as mock_mf,
        patch("miniflux_summarizer.digest.generate_summary", return_value="## Summary\nDone"),
        patch("miniflux_summarizer.client.httpx.post") as mock_post,
        patch("sys.argv", ["miniflux-summarizer", "--config", f.name, "--agent", "daily", "--from=-1d"]),
    ):
        mock_client = MagicMock()
        mock_mf.Client.return_value = mock_client
        mock_client.get_category_entries.return_value = {
            "entries": [
                {
                    "id": 1,
                    "title": "Article 1",
                    "url": "https://example.com/1",
                    "content": "<p>Content</p>",
                    "feed": {"id": 1, "category": {"id": 10}},
                },
                {
                    "id": 2,
                    "title": "Daily Digest",
                    "url": "https://example.com/daily",
                    "content": "<p>Digest content</p>",
                    "feed": {"id": 42, "category": {"id": 1}},
                },
                {
                    "id": 3,
                    "title": "Weekly Digest",
                    "url": "https://example.com/weekly",
                    "content": "<p>Digest content</p>",
                    "feed": {"id": 43, "category": {"id": 1}},
                },
            ],
        }
        mock_client.get_feed_entries.side_effect = [
            {"entries": []},
            {"entries": []},
        ]

        mock_response = MagicMock()
        mock_response.json.return_value = {"id": 100}
        mock_response.raise_for_status = MagicMock()
        mock_post.return_value = mock_response

        main()

        mock_post.assert_called_once()
        call_args = mock_post.call_args
        assert "/v1/feeds/42/entries/import" in call_args[0][0]
        body = call_args[1]["json"]
        assert "daily Digest" in body["title"]
        assert body["external_id"].startswith("miniflux-summarizer:daily:default:")
        assert "<h2" in body["content"]
        assert "Daily Digest" not in body["content"]
        assert "Weekly Digest" not in body["content"]

        assert mock_client.get_feed_entries.call_count == 2


def test_full_pipeline_feed_source(tmp_path):
    config_data = {
        "miniflux": {"base_url": "https://r.example.com", "api_key": "k"},
        "llm": {
            "model": "m",
            "base_url": "https://api.example.com/v1",
            "api_key": "k",
            "timeout_seconds": 12.5,
            "max_attempts": 1,
        },
        "agents": {
            "weekly": {
                "sources": [{"kind": "feed", "id": 42}],
                "target_feed_id": 43,
                "prompt": "Newsletter",
            }
        },
    }

    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config_data))

    def complete(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": "## Newsletter"}}]})

    with (
        httpx.Client(transport=httpx.MockTransport(complete)) as http_client,
        patch("miniflux_summarizer.llm.OpenAI", wraps=partial(OpenAI, http_client=http_client)) as sdk_constructor,
        patch("miniflux_summarizer.client.miniflux") as mock_mf,
        patch("miniflux_summarizer.client.httpx.post") as mock_post,
        patch("sys.argv", ["miniflux-summarizer", "--config", str(config_path), "--agent", "weekly", "--from=-7d"]),
    ):
        mock_client = MagicMock()
        mock_mf.Client.return_value = mock_client
        mock_client.get_feed_entries.return_value = {
            "entries": [
                {
                    "id": 10,
                    "title": "Daily Digest",
                    "url": "https://example.com/d1",
                    "content": "<p>Digest content</p>",
                    "feed": {"id": 42, "category": {"id": 1}},
                },
            ],
            "total": 1,
        }

        mock_response = MagicMock()
        mock_response.json.return_value = {"id": 200}
        mock_response.raise_for_status = MagicMock()
        mock_post.return_value = mock_response

        main()

        options = sdk_constructor.call_args.kwargs
        assert (options.get("timeout"), options.get("max_retries")) == (12.5, 0)
        mock_client.get_feed_entries.assert_called_once()
        call_args = mock_post.call_args
        assert "/v1/feeds/43/entries/import" in call_args[0][0]
        body = call_args[1]["json"]
        assert "<h2" in body["content"]


def test_full_pipeline_with_filtering():
    config_data = {
        "miniflux": {"base_url": "https://r.example.com", "api_key": "k"},
        "llm": {"model": "m", "base_url": "https://api.example.com/v1", "api_key": "k"},
        "agents": {
            "daily": {
                "sources": [{"kind": "category", "id": 10}],
                "target_feed_id": 42,
                "prompt": "Summarize",
                "ignore": [
                    {"type": "subject", "value": "Sponsored"},
                ],
            }
        },
    }

    f = tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False)
    json.dump(config_data, f)
    f.close()

    with (
        patch("miniflux_summarizer.client.miniflux") as mock_mf,
        patch("miniflux_summarizer.digest.generate_summary", return_value="Summary") as mock_llm,
        patch("miniflux_summarizer.client.httpx.post") as mock_post,
        patch("sys.argv", ["miniflux-summarizer", "--config", f.name, "--agent", "daily", "--from=-1d"]),
    ):
        mock_client = MagicMock()
        mock_mf.Client.return_value = mock_client
        mock_client.get_category_entries.return_value = {
            "entries": [
                {
                    "id": 1,
                    "title": "Sponsored: Buy stuff",
                    "url": "https://example.com/1",
                    "content": "<p>Ad</p>",
                    "feed": {"id": 1, "category": {"id": 10}},
                },
                {
                    "id": 2,
                    "title": "Real Article",
                    "url": "https://example.com/2",
                    "content": "<p>Content</p>",
                    "feed": {"id": 1, "category": {"id": 10}},
                },
            ],
        }
        mock_client.get_feed_entries.return_value = {
            "entries": [],
            "total": 0,
        }

        mock_response = MagicMock()
        mock_response.json.return_value = {"id": 100}
        mock_response.raise_for_status = MagicMock()
        mock_post.return_value = mock_response

        main()

        mock_llm.assert_called_once()
        entries_text = mock_llm.call_args[1]["entries_text"]
        assert "Sponsored: Buy stuff" not in entries_text
        assert "Real Article" in entries_text
