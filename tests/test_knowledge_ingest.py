from hashlib import sha256

import pytest

from backend.knowledge_ingest import MAX_DOCUMENT_BYTES, prepare_document


def test_prepare_document_hashes_original_bytes():
    content = b"# Login\n\nReset your password.\n{* include.md *}\n"

    digest, chunks = prepare_document(content)

    assert digest == sha256(content).hexdigest()
    assert len(chunks) == 1
    assert chunks[0].text == "# Login Reset your password."
    assert (chunks[0].start_word, chunks[0].end_word) == (0, 5)


def test_prepare_document_overlaps_chunks_without_repeating_the_tail():
    words = [f"word{i}" for i in range(181)]

    _, chunks = prepare_document(" ".join(words).encode("utf-8"))

    assert [(chunk.start_word, chunk.end_word) for chunk in chunks] == [
        (0, 180),
        (140, 181),
    ]
    assert chunks[0].text.split()[-40:] == chunks[1].text.split()[:40]
    assert chunks[1].text.split()[-1] == "word180"


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b" \n\t", "no searchable text"),
        (b"{* include.md *}\n/// note\n", "no searchable text"),
        (b"\xff", "must be UTF-8"),
        (b"x" * (MAX_DOCUMENT_BYTES + 1), "exceeds 1 MiB"),
    ],
)
def test_prepare_document_rejects_invalid_input(content, message):
    with pytest.raises(ValueError, match=message):
        prepare_document(content)
