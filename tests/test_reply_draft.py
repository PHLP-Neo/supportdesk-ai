import pytest
import json

from io import BytesIO
from urllib.error import URLError

from pydantic import SecretStr

from backend import reply_draft as draft_module
from backend.knowledge_search import KnowledgeHit
from backend.reply_draft import InvalidDraftResponse, draft_reply

from http.client import IncompleteRead, RemoteDisconnected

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
    configured_draft_provider,
    monkeypatch,
):
    model_text = '{"status":"draft","draft":"Raise HTTPException.","source_ids":[3]}'

    def fake_urlopen(request, timeout):
        assert request.full_url == "https://api.openai.com/v1/responses"
        assert request.get_method() == "POST"
        assert request.get_header("Authorization") == "Bearer test-key"
        assert timeout == 20

        body = json.loads(request.data)
        assert body == {
            "model": "test-model",
            "input": "Synthetic test prompt",
            "text": {"format": {"type": "json_object"}},
            "max_output_tokens": 500,
            "store": False,
        }

        return BytesIO(
            json.dumps(
                {
                    "status": "completed",
                    "output": [
                        {
                            "type": "message",
                            "content": [{"type": "output_text", "text": model_text}],
                        }
                    ],
                }
            ).encode("utf-8")
        )

    monkeypatch.setattr(draft_module, "urlopen", fake_urlopen)

    assert draft_module.generate_draft_text("Synthetic test prompt") == model_text


@pytest.mark.parametrize(
    "body",
    [
        b"not JSON",
        b'{"status":"completed","output":null}',
    ],
)
def test_adapter_rejects_malformed_provider_response(
    configured_draft_provider,
    monkeypatch,
    body,
):
    monkeypatch.setattr(
        draft_module,
        "urlopen",
        lambda request, timeout: BytesIO(body),
    )

    with pytest.raises(InvalidDraftResponse):
        draft_module.generate_draft_text("Synthetic test prompt")


@pytest.mark.parametrize("failure", [URLError, RemoteDisconnected])
def test_adapter_translates_network_failure(
    configured_draft_provider,
    monkeypatch,
    failure,
):
    def unavailable(request, timeout):
        raise failure("simulated outage")

    monkeypatch.setattr(draft_module, "urlopen", unavailable)

    with pytest.raises(draft_module.DraftProviderUnavailable):
        draft_module.generate_draft_text("Synthetic test prompt")


def test_adapter_handles_truncated_response(configured_draft_provider, monkeypatch):
    class TruncatedResponse(BytesIO):
        def read(self, *args, **kwargs):
            raise IncompleteRead(b"partial", 1110)

    monkeypatch.setattr(
        draft_module,
        "urlopen",
        lambda request, timeout: TruncatedResponse(),
    )

    with pytest.raises(draft_module.DraftProviderUnavailable):
        draft_module.generate_draft_text("Synthetic test prompt")
