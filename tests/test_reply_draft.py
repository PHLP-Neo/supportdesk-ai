import pytest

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
