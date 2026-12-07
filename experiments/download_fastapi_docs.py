import json
import subprocess
from pathlib import Path

COMMIT = "0124309edd2a59c8413716739e267c4f4e6e2d14"
BASE_URL = f"https://raw.githubusercontent.com/fastapi/fastapi/{COMMIT}"

OUTPUT_DIR = Path(__file__).resolve().parents[1] / "data" / "raw" / "fastapi_docs"

PAGES = [
    "first-steps",
    "path-params",
    "query-params",
    "body",
    "handling-errors",
    "response-status-code",
    "testing",
]

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
sources = []

files = {f"{page}.md": f"docs/en/docs/tutorial/{page}.md" for page in PAGES}
files["LICENSE"] = "LICENSE"

for filename, repository_path in files.items():
    url = f"{BASE_URL}/{repository_path}"
    destination = OUTPUT_DIR / filename
    temporary = destination.with_name(destination.name + ".part")

    print(f"Downloading {filename}...", flush=True)

    subprocess.run(
        [
            "curl.exe",
            "--location",
            "--fail",
            "--retry",
            "2",
            "--retry-all-errors",
            "--connect-timeout",
            "15",
            "--max-time",
            "90",
            "--output",
            str(temporary),
            url,
        ],
        check=True,
    )

    temporary.replace(destination)
    sources.append({"file": filename, "source_url": url})

manifest = {
    "repository": "https://github.com/fastapi/fastapi",
    "commit": COMMIT,
    "scope": "Seven English tutorial pages; external snippets not resolved",
    "sources": sources,
}

with open(OUTPUT_DIR / "manifest.json", "w", encoding="utf-8") as file:
    json.dump(manifest, file, indent=2)

print(f"\nDownloaded {len(PAGES)} documentation pages and the licence.")
