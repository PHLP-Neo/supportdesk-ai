import csv
import io
from collections import Counter
from pathlib import Path

DATA_PATH = (
    Path(__file__).resolve().parents[1] / "data" / "raw" / "banking77" / "train.csv"
)

csv_text = DATA_PATH.read_text(encoding="utf-8")

rows = list(csv.DictReader(io.StringIO(csv_text)))

category_counts = Counter(row["category"] for row in rows)

normalised_texts = [" ".join(row["text"].casefold().split()) for row in rows]

blank_count = sum(not text for text in normalised_texts)
duplicate_count = len(normalised_texts) - len(set(normalised_texts))

print(f"Training records: {len(rows)}")
print(f"Categories: {len(category_counts)}")
print(f"Blank texts: {blank_count}")
print(f"Repeated normalised texts: {duplicate_count}")
print(f"Smallest category: {min(category_counts.values())}")
print(f"Largest category: {max(category_counts.values())}")

print("\nRecords per category:")
for category, count in sorted(category_counts.items()):
    print(f"{category}: {count}")

SELECTED_CATEGORIES = {
    "card_payment_fee_charged",
    "card_payment_not_recognised",
    "declined_card_payment",
    "pending_card_payment",
    "cash_withdrawal_charge",
    "cash_withdrawal_not_recognised",
    "declined_cash_withdrawal",
    "pending_cash_withdrawal",
}

selected_rows = [row for row in rows if row["category"] in SELECTED_CATEGORIES]

seen = {}
duplicates = []
conflicts = []

for row in selected_rows:
    text = " ".join(row["text"].casefold().split())
    category = row["category"]

    if text in seen:
        duplicates.append(text)

        if seen[text] != category:
            conflicts.append((text, seen[text], category))
    else:
        seen[text] = category

print("\nSelected subset:")
print(f"Records: {len(selected_rows)}")
print(f"Unique normalised texts: {len(seen)}")
print(f"Repeated texts: {len(duplicates)}")
print(f"Conflicting labels: {len(conflicts)}")

for conflict in conflicts:
    print(conflict)
