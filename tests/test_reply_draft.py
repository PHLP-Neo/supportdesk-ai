import pytest
import httpx
import pytest
import json
import logging

from pydantic import SecretStr

from backend import reply_draft as draft_module
from backend.knowledge_search import KnowledgeHit
from backend.reply_draft import InvalidDraftResponse, draft_reply

HIT = KnowledgeHit(
    publication_id=1,
    revision_id=2,
    chunk_id=3,
    title="Handling errors",
    source_url="https://docs.example.invalid/handling-errors",
    ordinal=0,
    passage="Raise HTTPException to return an HTTP error.",
    score=0.1,
)


def test_draft_returns_citation_from_supplied_evidence():
    result = draft_reply(
        title="Returning an error",
        description="How do I return an HTTP error?",
        hits=[HIT],
        generate=lambda _: (
            '{"status":"draft","draft":"Raise HTTPException.","source_ids":[3]}'
        ),
    )

    assert result.status == "draft"
    assert result.text == "Raise HTTPException."
    assert result.citations == (HIT,)


def test_draft_with_no_evidence_does_not_call_model():
    def fail_if_called(_prompt):
        raise AssertionError("The model should not run without evidence")

    result = draft_reply(
        title="Unknown feature",
        description="What does it do?",
        hits=[],
        generate=fail_if_called,
    )

    assert result.status == "insufficient_evidence"
    assert result.text is None
    assert result.citations == ()


def test_model_can_abstain_even_with_evidence():
    result = draft_reply(
        title="Unknown feature",
        description="What does it do?",
        hits=[HIT],
        generate=lambda _: (
            '{"status":"insufficient_evidence","draft":null,"source_ids":[]}'
        ),
    )

    assert result.status == "insufficient_evidence"
    assert result.text is None
    assert result.citations == ()


@pytest.mark.parametrize(
    ("response", "message"),
    [
        ("not JSON", "invalid draft"),
        (
            '{"status":"draft","draft":"Raise HTTPException.","source_ids":[99]}',
            "outside its evidence",
        ),
        (
            '{"status":"draft","draft":"Raise HTTPException.","source_ids":[]}',
            "at least one citation",
        ),
    ],
)
def test_draft_rejects_invalid_response(response, message):
    with pytest.raises(InvalidDraftResponse, match=message):
        draft_reply(
            title="Returning an error",
            description="How do I return an HTTP error?",
            hits=[HIT],
            generate=lambda _: response,
        )


@pytest.fixture
def configured_draft_provider(monkeypatch):
    monkeypatch.setattr(draft_module.settings, "openai_api_key", SecretStr("test-key"))
    monkeypatch.setattr(draft_module.settings, "draft_model", "test-model")


def test_adapter_sends_bounded_request_and_reads_output(
    configured_draft_provider, monkeypatch, caplog,
):
    model_text = '{"status":"draft","draft":"Raise HTTPException.","source_ids":[3]}'

    def fake_post(url, *, json, headers, timeout):
        assert url == "https://api.openai.com/v1/responses"
        assert headers["Authorization"] == "Bearer test-key"
        assert timeout == 20
        assert json == {
            "model": "test-model",
            "input": "Synthetic test prompt",
            "text": {"format": {"type": "json_object"}},
            "max_output_tokens": 500,
            "store": False,
        }
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "status": "completed",
                "usage": {
                    "input_tokens": 120,
                    "output_tokens": 30,
                    "total_tokens": 150,
                },
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": model_text}],
                    }
                ],
            },
        )

    monkeypatch.setattr(draft_module.httpx, "post", fake_post)

    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        assert draft_module.generate_draft_text("Synthetic test prompt") == model_text

    records = [
        record.getMessage()
        for record in caplog.records
        if record.name == "uvicorn.error"
    ]
    assert len(records) == 1
    event = json.loads(records[0])
    assert event["event"] == "draft_provider_request"
    assert event["outcome"] == "completed"
    assert event["http_status"] == 200
    assert event["input_tokens"] == 120
    assert event["output_tokens"] == 30
    assert event["total_tokens"] == 150
    assert event["duration_ms"] >= 0

    for private_value in ("Synthetic test prompt", "Raise HTTPException.", "test-key"):
        assert private_value not in records[0]


@pytest.mark.parametrize(
    "body",
    [b"not JSON", b'{"status":"completed","output":null}'],
)
def test_adapter_rejects_malformed_provider_response(
    configured_draft_provider,
    monkeypatch,
    body,
):
    def fake_post(url, **kwargs):
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            content=body,
        )

    monkeypatch.setattr(draft_module.httpx, "post", fake_post)

    with pytest.raises(InvalidDraftResponse):
        draft_module.generate_draft_text("Synthetic test prompt")


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("Connection failed"),
        httpx.ReadTimeout("Timed out while reading"),
        httpx.RemoteProtocolError("Server disconnected without a response"),
        httpx.RemoteProtocolError("Response body ended early"),
    ],
)
def test_adapter_translates_network_failure(
    configured_draft_provider, monkeypatch, failure, caplog,
):
    def unavailable(url, **kwargs):
        raise failure

    monkeypatch.setattr(draft_module.httpx, "post", unavailable)

    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        with pytest.raises(draft_module.DraftProviderUnavailable):
            draft_module.generate_draft_text("Synthetic test prompt")

    records = [
        record.getMessage()
        for record in caplog.records
        if record.name == "uvicorn.error"
    ]
    assert len(records) == 1
    event = json.loads(records[0])
    assert event["outcome"] == (
        "timeout" if isinstance(failure, httpx.TimeoutException) else "transport_error"
    )
    assert event["http_status"] is None
    assert "input_tokens" not in event


def test_adapter_translates_provider_http_error(
    configured_draft_provider,
    monkeypatch,
):
    def unavailable(url, **kwargs):
        return httpx.Response(503, request=httpx.Request("POST", url))

    monkeypatch.setattr(draft_module.httpx, "post", unavailable)

    with pytest.raises(draft_module.DraftProviderUnavailable):
        draft_module.generate_draft_text("Synthetic test prompt")
