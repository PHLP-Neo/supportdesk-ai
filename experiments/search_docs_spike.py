import json
from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

DOCS_DIR = Path(__file__).resolve().parents[1] / "data" / "raw" / "fastapi_docs"


def make_chunks(path, source_url, size=180, overlap=40):
    with open(path, encoding="utf-8") as file:
        lines = file.readlines()

    # Skip external code-include directives and admonition markers.
    prose = [line for line in lines if not line.strip().startswith(("{*", "///"))]

    words = " ".join(prose).split()
    chunks = []

    for start in range(0, len(words), size - overlap):
        end = min(start + size, len(words))

        chunks.append(
            {
                "document": path.name,
                "start_word": start,
                "end_word": end,
                "source_url": source_url,
                "text": " ".join(words[start:end]),
            }
        )

        if end == len(words):
            break

    return chunks


with open(DOCS_DIR / "manifest.json", encoding="utf-8") as file:
    manifest = json.load(file)

chunks = []

for source in manifest["sources"]:
    if source["file"].endswith(".md"):
        chunks.extend(
            make_chunks(
                DOCS_DIR / source["file"],
                source["source_url"],
            )
        )

vectorizer = TfidfVectorizer(stop_words="english")
document_vectors = vectorizer.fit_transform([chunk["text"] for chunk in chunks])

queries = [
    "How do I return an HTTP error?",
    "How do I make a query parameter optional?",
    "How do I test my API without running a server?",
    "HTTPException",
    "optional query parameters",
    "TestClient",
]

print(f"Indexed {len(chunks)} passages from 7 documents.")

for query in queries:
    query_vector = vectorizer.transform([query])
    scores = cosine_similarity(query_vector, document_vectors).ravel()
    ranked_indices = scores.argsort()[::-1]

    print(f"\nQUESTION: {query}")

    if scores[ranked_indices[0]] == 0:
        print("No matching vocabulary.")
        continue

    for rank, index in enumerate(ranked_indices[:3], start=1):
        chunk = chunks[index]

        print(
            f"\n{rank}. {chunk['document']} "
            f"| score={scores[index]:.3f} "
            f"| words {chunk['start_word']}:{chunk['end_word']}"
        )
        print(chunk["text"][:300])
