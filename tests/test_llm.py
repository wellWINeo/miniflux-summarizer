from functools import partial
from unittest.mock import MagicMock, patch

import httpx
import pytest
from openai import OpenAI

from miniflux_summarizer.llm import generate_summary


@patch("miniflux_summarizer.llm.OpenAI")
def test_generate_summary(MockOpenAI):
    mock_client = MagicMock()
    MockOpenAI.return_value = mock_client
    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content="Summary result"))]
    mock_client.chat.completions.create.return_value = mock_response

    result = generate_summary(
        base_url="https://api.openai.com/v1",
        api_key="sk-test",
        model="gpt-4o",
        system_prompt="You are a summarizer.",
        entries_text="Article 1 content\nArticle 2 content",
    )

    assert result == "Summary result"
    mock_client.chat.completions.create.assert_called_once_with(
        model="gpt-4o",
        messages=[
            {"role": "system", "content": "You are a summarizer."},
            {"role": "user", "content": "Article 1 content\nArticle 2 content"},
        ],
    )


@patch("miniflux_summarizer.llm.OpenAI")
def test_generate_summary_passes_model_and_url(MockOpenAI):
    mock_client = MagicMock()
    MockOpenAI.return_value = mock_client
    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content="ok"))]
    mock_client.chat.completions.create.return_value = mock_response

    generate_summary(
        base_url="https://llm.custom.com/v1",
        api_key="key",
        model="llama3",
        system_prompt="prompt",
        entries_text="text",
    )

    MockOpenAI.assert_called_once_with(
        base_url="https://llm.custom.com/v1",
        api_key="key",
        timeout=60.0,
        max_retries=2,
    )


@pytest.mark.parametrize(
    ("max_attempts", "expected_statuses"),
    [
        pytest.param(1, [503], id="one-attempt-disables-retries"),
        pytest.param(3, [503, 503, 503], id="no-fourth-attempt"),
        pytest.param(3, [429, 200], id="transient-error-then-success"),
        pytest.param(3, [401], id="auth-error-is-not-retried"),
        pytest.param(4, [503, 503, 503, 200], id="four-attempts-allowed"),
    ],
)
def test_generate_summary_sdk_attempts(max_attempts, expected_statuses):
    statuses = iter(expected_statuses)
    observed = []

    def respond(request):
        status = next(statuses, 200)
        observed.append(status)
        if status == 200:
            return httpx.Response(200, json={"choices": [{"message": {"content": "Summary"}}]})
        # Ask the SDK to retry quickly without replacing its retry logic.
        return httpx.Response(status, headers={"Retry-After": "0.001"}, json={"error": {"message": "test error"}})

    with (
        httpx.Client(transport=httpx.MockTransport(respond)) as http_client,
        patch("miniflux_summarizer.llm.OpenAI", wraps=partial(OpenAI, http_client=http_client)),
    ):
        args = ("https://llm.example.com/v1", "test-key", "model", "prompt", "entries")
        if expected_statuses[-1] == 200:
            assert generate_summary(*args, max_attempts=max_attempts) == "Summary"
        else:
            with pytest.raises(RuntimeError, match=f"LLM API call failed:.*{expected_statuses[-1]}"):
                generate_summary(*args, max_attempts=max_attempts)

    assert observed == expected_statuses
