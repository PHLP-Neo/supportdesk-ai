from functools import lru_cache
from pathlib import Path


class ClassifierUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=1)
def load_classifier(path: Path):
    try:
        import joblib
        import sklearn
    except ImportError as exc:
        raise ClassifierUnavailable("Classifier dependencies are missing") from exc

    try:
        artifact = joblib.load(path)
    except OSError as exc:
        raise ClassifierUnavailable("Classifier artifact could not be read") from exc

    if artifact["sklearn_version"] != sklearn.__version__:
        raise ClassifierUnavailable("Classifier scikit-learn version does not match")

    return artifact


def suggest_category(path: Path, title: str, description: str) -> tuple[str, str]:
    artifact = load_classifier(path)
    text = f"{title}\n\n{description}"
    category = str(artifact["model"].predict([text])[0])
    return category, artifact["model_version"]
