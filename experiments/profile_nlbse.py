import csv
import hashlib
import io
import json
import random
import tarfile
from collections import Counter
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "raw" / "nlbse2023"
ARCHIVE_PATH = DATA_DIR / "train.csv.tar.gz"
SAMPLE_PATH = DATA_DIR / "training_sample.json"

SAMPLE_SIZE = 10_000
RANDOM_SEED = 42

# Issue bodies can exceed Python's default CSV field-size limit.
csv.field_size_limit(10_000_000)


def main():
    rng = random.Random(RANDOM_SEED)
    category_counts = Counter()
    sample = []
    total = 0
    blank_titles = 0
    blank_bodies = 0

    with ARCHIVE_PATH.open("rb") as file:
        archive_hash = hashlib.file_digest(file, "sha256").hexdigest()

    with tarfile.open(ARCHIVE_PATH, mode="r:gz") as archive:
        member = next(member for member in archive if member.isfile())

        if member.name != "nlbse23-issue-classification-train.csv":
            raise ValueError(f"Unexpected archive member: {member.name}")

        with archive.extractfile(member) as binary_file:
            with io.TextIOWrapper(
                binary_file, encoding="utf-8", newline=""
            ) as text_file:
                reader = csv.DictReader(text_file)

                required_fields = {"id", "labels", "title", "body"}
                if not required_fields.issubset(reader.fieldnames or []):
                    raise ValueError(f"Unexpected columns: {reader.fieldnames}")

                for row in reader:
                    total += 1
                    category_counts[row["labels"]] += 1
                    blank_titles += not row["title"].strip()
                    blank_bodies += not row["body"].strip()

                    if len(sample) < SAMPLE_SIZE:
                        sample.append(row)
                    else:
                        position = rng.randrange(total)
                        if position < SAMPLE_SIZE:
                            sample[position] = row

                    if total % 100_000 == 0:
                        print(f"Processed {total:,} records", flush=True)

    sample_counts = Counter(row["labels"] for row in sample)

    result = {
        "source": "NLBSE 2023 training archive",
        "archive_sha256": archive_hash,
        "random_seed": RANDOM_SEED,
        "total_records": total,
        "category_counts": dict(category_counts),
        "sample_size": len(sample),
        "records": sample,
    }

    SAMPLE_PATH.write_text(
        json.dumps(result, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\nTotal records: {total:,}")
    print(f"Blank titles: {blank_titles:,}")
    print(f"Blank bodies: {blank_bodies:,}")

    print("\nFull training counts:")
    for category, count in sorted(category_counts.items()):
        print(f"{category}: {count:,}")

    print("\nSample counts:")
    for category, count in sorted(sample_counts.items()):
        print(f"{category}: {count:,}")

    print(f"\nSample saved to: {SAMPLE_PATH}")
    print(f"Archive SHA-256: {archive_hash}")


if __name__ == "__main__":
    main()
