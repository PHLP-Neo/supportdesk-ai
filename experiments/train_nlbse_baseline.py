import json
from collections import Counter
from pathlib import Path

import joblib
import sklearn
from sklearn.dummy import DummyClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, f1_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.metrics import confusion_matrix

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "raw" / "nlbse2023"

with open(DATA_DIR / "cleaned_training_sample.json", encoding="utf-8") as file:
    data = json.load(file)

rows = data["records"]
labels = [row["labels"] for row in rows]

train_rows, dev_rows = train_test_split(
    rows,
    test_size=0.2,
    random_state=42,
    stratify=labels,
)

X_train = [f"{row['title']}\n\n{row['body']}" for row in train_rows]
X_dev = [f"{row['title']}\n\n{row['body']}" for row in dev_rows]

y_train = [row["labels"] for row in train_rows]
y_dev = [row["labels"] for row in dev_rows]

print(f"Training records: {len(train_rows):,}")
print(f"Development records: {len(dev_rows):,}")
print("Training categories:", dict(Counter(y_train)))
print("Development categories:", dict(Counter(y_dev)))

# The majority baseline ignores the actual text.
baseline = DummyClassifier(strategy="most_frequent")
baseline.fit([[0] for _ in train_rows], y_train)
baseline_predictions = baseline.predict([[0] for _ in dev_rows])

# The pipeline learns text features and then a classifier.
model = Pipeline(
    [
        (
            "tfidf",
            TfidfVectorizer(
                max_features=20_000,
                ngram_range=(1, 2),
                min_df=2,
                sublinear_tf=True,
            ),
        ),
        (
            "classifier",
            LogisticRegression(max_iter=1000),
        ),
    ]
)

print("\nTraining TF-IDF + logistic regression...", flush=True)
model.fit(X_train, y_train)

artifact_path = DATA_DIR.parents[1] / "models" / "nlbse-tfidf-v1.joblib"
artifact_path.parent.mkdir(parents=True, exist_ok=True)

joblib.dump(
    {
        "model_version": "nlbse-tfidf-v1",
        "sklearn_version": sklearn.__version__,
        "model": model,
    },
    artifact_path,
    compress=3,
)
print(f"Model saved to: {artifact_path}")

model_predictions = model.predict(X_dev)

results = {}

for name, predictions in [
    ("majority_baseline", baseline_predictions),
    ("tfidf_logistic_regression", model_predictions),
]:
    accuracy = accuracy_score(y_dev, predictions)
    macro_f1 = f1_score(y_dev, predictions, average="macro")

    print(f"\n{name}")
    print(f"Accuracy: {accuracy:.3f}")
    print(f"Macro-F1: {macro_f1:.3f}")
    print(classification_report(y_dev, predictions, digits=3, zero_division=0))

    results[name] = {
        "accuracy": float(accuracy),
        "macro_f1": float(macro_f1),
    }

output = {
    "sklearn_version": sklearn.__version__,
    "archive_sha256": data["archive_sha256"],
    "cleaning": data["cleaning"],
    "split_seed": 42,
    "development_fraction": 0.2,
    "train_ids": [row["id"] for row in train_rows],
    "metrics": results,
    "development_predictions": [
        {
            "id": row["id"],
            "actual": actual,
            "majority_prediction": str(baseline_prediction),
            "model_prediction": str(model_prediction),
        }
        for row, actual, baseline_prediction, model_prediction in zip(
            dev_rows, y_dev, baseline_predictions, model_predictions
        )
    ],
}

output_path = DATA_DIR / "baseline_results.json"

with open(output_path, "w", encoding="utf-8") as file:
    json.dump(output, file, ensure_ascii=False, indent=2)

print(f"\nResults saved to: {output_path}")


##--------------------------------------------------

label_order = ["bug", "documentation", "feature", "question"]

matrix = confusion_matrix(
    y_dev,
    model_predictions,
    labels=label_order,
)

print("\nConfusion matrix: actual category -> predicted counts")

for actual, counts in zip(label_order, matrix):
    print(f"{actual}: {dict(zip(label_order, counts.tolist()))}")

print("\nExamples of missed documentation and questions:")

for category in ["documentation", "question"]:
    shown = 0

    for row, actual, predicted in zip(dev_rows, y_dev, model_predictions):
        if actual == category and predicted != actual:
            print(f"\nActual: {actual} | Predicted: {predicted}")
            print(f"Title: {row['title']}")
            print(f"Body preview: {row['body'][:300]}")
            shown += 1

            if shown == 3:
                break
