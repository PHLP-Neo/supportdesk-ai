import json
from collections import Counter, defaultdict
from pathlib import Path


SAMPLE_PATH = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "raw"
    / "nlbse2023"
    / "training_sample.json"
)


def normalise(text):
    return " ".join(text.casefold().split())


with open(SAMPLE_PATH, encoding="utf-8") as file:
    data = json.load(file)

rows = data["records"]

id_counts = Counter()
text_groups = defaultdict(list)
blank_titles = 0
blank_bodies = 0
both_blank = 0

for row in rows:
    title = normalise(row["title"])
    body = normalise(row["body"])

    id_counts[row["id"]] += 1
    text_groups[(title, body)].append(row)

    if not title:
        blank_titles += 1
    if not body:
        blank_bodies += 1
    if not title and not body:
        both_blank += 1

repeated_ids = sum(count - 1 for count in id_counts.values())

duplicate_groups = [group for group in text_groups.values() if len(group) > 1]

conflicting_groups = [
    group for group in duplicate_groups if len({row["labels"] for row in group}) > 1
]

print(f"Sample records: {len(rows):,}")
print(f"Blank titles: {blank_titles}")
print(f"Blank bodies: {blank_bodies}")
print(f"Both blank: {both_blank}")
print(f"Repeated ID occurrences: {repeated_ids}")
print(f"Duplicate text groups: {len(duplicate_groups)}")
print(f"Conflicting-label text groups: {len(conflicting_groups)}")

print("\nOne title per category:")
for category in sorted({row["labels"] for row in rows}):
    example = next(row for row in rows if row["labels"] == category)
    print(f"{category}: {example['title'][:150]}")


print("\nConflicting text groups:")

for number, group in enumerate(conflicting_groups, start=1):
    print(f"\nGroup {number}")

    for row in group:
        print(f"ID: {row['id']} | Label: {row['labels']}")
        print(f"Title: {row['title']!r}")
        print(f"Body preview: {row['body'][:300]!r}")

id_groups = defaultdict(list)

for row in rows:
    id_groups[row["id"]].append(row)

print("\nRepeated issue IDs:")

for issue_id, group in id_groups.items():
    if len(group) > 1:
        print(f"\nID: {issue_id}")

        for row in group:
            print(f"Label: {row['labels']} | Title: {row['title']!r}")


##------------------------------------

# Exclude every issue involved in a conflicting text group.
excluded_ids = {row["id"] for group in conflicting_groups for row in group}

# Also exclude issues whose ID appears with different labels.
for issue_id, group in id_groups.items():
    labels = {row["labels"] for row in group}

    if len(labels) > 1:
        excluded_ids.add(issue_id)

cleaned_rows = []
seen_ids = set()
seen_texts = set()

conflict_removals = 0
duplicate_removals = 0

for row in rows:
    if row["id"] in excluded_ids:
        conflict_removals += 1
        continue

    text_key = (
        normalise(row["title"]),
        normalise(row["body"]),
    )

    if row["id"] in seen_ids or text_key in seen_texts:
        duplicate_removals += 1
        continue

    seen_ids.add(row["id"])
    seen_texts.add(text_key)
    cleaned_rows.append(row)

cleaned_data = {
    **data,
    "original_sample_size": len(rows),
    "sample_size": len(cleaned_rows),
    "records": cleaned_rows,
    "cleaning": {
        "version": 1,
        "policy": (
            "Exclude conflicting IDs and text groups; "
            "keep first remaining representative per ID/text; "
            "retain title-only records."
        ),
        "conflict_removals": conflict_removals,
        "duplicate_removals": duplicate_removals,
    },
}

output_path = SAMPLE_PATH.with_name("cleaned_training_sample.json")

with open(output_path, "w", encoding="utf-8") as file:
    json.dump(cleaned_data, file, ensure_ascii=False, indent=2)

print("\nCleaning results:")
print(f"Removed conflicting records: {conflict_removals}")
print(f"Removed duplicate records: {duplicate_removals}")
print(f"Remaining records: {len(cleaned_rows)}")
print("Remaining category counts:")
print(dict(Counter(row["labels"] for row in cleaned_rows)))
