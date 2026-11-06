"""Small, inspectable NumPy classifiers. Arrays use samples x features."""
from dataclasses import dataclass, field
import json
from pathlib import Path

import numpy as np

from .lesson import CLASS_LABELS, TASK_ID, require_current_lesson

FEATURE_NAMES = ("median_bpm", "bpm_trend", "bpm_cv", "bpm_range")


def g(z):
    """Stable sigmoid, including extreme logits."""
    return np.exp(-np.logaddexp(0, -np.asarray(z, dtype=float)))


def cost(y_hat, y):
    p = np.clip(np.asarray(y_hat, dtype=float), 1e-15, 1 - 1e-15)
    return float(-np.mean(np.asarray(y) * np.log(p) + (1 - np.asarray(y)) * np.log1p(-p)))


def inputs(X, features=None):
    X = np.asarray(X, dtype=float)
    if X.ndim == 1:
        X = X.reshape(1, -1)
    if X.ndim != 2 or not X.size or not np.isfinite(X).all():
        raise ValueError("Inputs must be a nonempty, finite samples × features array.")
    if features is not None and X.shape[1] != features:
        raise ValueError(f"Expected {features} features, received {X.shape[1]}.")
    return X


def predict(X_test, weights, biases):
    """Legacy sigmoid-network inference, with an explicit batch dimension."""
    if not len(weights) or len(weights) != len(biases):
        raise ValueError("Train a model before predicting.")
    A = inputs(X_test, weights[0].shape[1]).T
    for W, b in zip(weights, biases):
        A = g(np.asarray(W) @ A + np.asarray(b).reshape(-1, 1))
    return A.T


def loss_and_gradients(X, y, params, l2=0.001):
    """Tanh hidden layer; sigmoid output; BCE computed directly from logits."""
    W1, b1, W2, b2 = params
    h = np.tanh(X @ W1 + b1)
    logits = h @ W2 + b2
    y = np.asarray(y).reshape(-1, 1)
    loss = np.mean(np.logaddexp(0, logits) - y * logits)
    loss += l2 / 2 * (np.sum(W1 * W1) + np.sum(W2 * W2))
    dz = (g(logits) - y) / len(X)
    dh = (dz @ W2.T) * (1 - h * h)
    grads = [X.T @ dh + l2 * W1, dh.sum(0), h.T @ dz + l2 * W2, dz.sum(0)]
    return float(loss), grads


def fit_mlp(X, y, validation=None, seed=7, epochs=1500):
    X = inputs(X)
    rng = np.random.default_rng(seed)
    params = [rng.normal(0, 1 / np.sqrt(X.shape[1]), (X.shape[1], 8)),
              np.zeros(8), rng.normal(0, 1 / np.sqrt(8), (8, 1)), np.zeros(1)]
    first = [np.zeros_like(p) for p in params]
    second = [np.zeros_like(p) for p in params]
    best, best_loss, patience, history = None, float("inf"), 0, []
    for epoch in range(1, epochs + 1):
        loss, gradients = loss_and_gradients(X, y, params)
        if not np.isfinite(loss) or not all(np.isfinite(a).all() for a in gradients):
            raise ValueError("Training produced nonfinite values; check the recordings.")
        history.append(loss)
        for i, gradient in enumerate(gradients):
            first[i] = .9 * first[i] + .1 * gradient
            second[i] = .999 * second[i] + .001 * gradient**2
            params[i] -= .01 * (first[i] / (1 - .9**epoch)) / (np.sqrt(second[i] / (1 - .999**epoch)) + 1e-8)
        if validation is not None:
            val_loss, _ = loss_and_gradients(*validation, params, l2=0)
            if val_loss < best_loss - 1e-5:
                best, best_loss, patience = [p.copy() for p in params], val_loss, 0
            else:
                patience += 1
            if patience >= 80:
                break
    return best if best is not None else params, history


def metrics(y, scores):
    y = np.asarray(y, dtype=int)
    predicted = np.asarray(scores).ravel() >= .5
    confusion = [[int(np.sum((y == a) & (predicted == b))) for b in (0, 1)] for a in (0, 1)]
    recalls = [confusion[i][i] / sum(confusion[i]) for i in (0, 1) if sum(confusion[i])]
    return {"balanced_accuracy": float(np.mean(recalls)), "confusion_matrix": confusion,
            "windows": len(y), "decisive_fraction": float(np.mean((scores < .4) | (scores > .6)))}


@dataclass
class ModelBundle:
    mean: np.ndarray
    scale: np.ndarray
    params: list
    logistic: np.ndarray
    threshold: float
    metadata: dict = field(default_factory=dict)

    def scores(self, X, algorithm="mlp"):
        raw = inputs(X, len(FEATURE_NAMES))
        X = (raw - self.mean) / self.scale
        if algorithm == "threshold":
            return (raw[:, 0] >= self.threshold).astype(float)
        if algorithm == "logistic":
            return g(np.c_[X, np.ones(len(X))] @ self.logistic).ravel()
        if algorithm != "mlp":
            raise ValueError("Choose mlp, logistic, or threshold.")
        W1, b1, W2, b2 = self.params
        return g(np.tanh(X @ W1 + b1) @ W2 + b2).ravel()

    def to_dict(self):
        return {"schema": 1, "features": list(FEATURE_NAMES), "mean": self.mean.tolist(),
                "scale": self.scale.tolist(), "params": [p.tolist() for p in self.params],
                "logistic": self.logistic.tolist(), "threshold": self.threshold, "metadata": self.metadata}

    def save(self, path):
        path = Path(path)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.to_dict(), allow_nan=False), encoding="utf-8")
        temporary.replace(path)

    @classmethod
    def load(cls, path):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("schema") != 1 or data.get("features") != list(FEATURE_NAMES):
            raise ValueError("Unsupported model feature schema.")
        require_current_lesson(data.get("metadata", {}))
        arrays = [np.asarray(data[k], dtype=float) for k in ("mean", "scale", "logistic")]
        params = [np.asarray(p, dtype=float) for p in data["params"]]
        shapes = [(4,), (4,), (5,), (4, 8), (8,), (8, 1), (1,)]
        if [a.shape for a in arrays + params] != shapes or not all(np.isfinite(a).all() for a in arrays + params):
            raise ValueError("Invalid model parameters.")
        if (arrays[1] <= 0).any() or not np.isfinite(data["threshold"]):
            raise ValueError("Invalid model scaling or threshold.")
        return cls(arrays[0], arrays[1], params, arrays[2], float(data["threshold"]), data["metadata"])


def fit_experiment(recordings, source_kind, dataset_version, seed=7):
    """Split complete recording groups BEFORE scaling, training, or evaluation."""
    rng = np.random.default_rng(seed)
    partitions = {"train": [], "validation": [], "test": []}
    for label in (0, 1):
        groups = [r for r in recordings if r["label"] == label and r["features"]]
        if len(groups) < 3:
            raise ValueError("Record at least three valid, separate trials for each class.")
        order = rng.permutation(len(groups))
        partitions["test"].append(groups[order[0]])
        partitions["validation"].append(groups[order[1]])
        partitions["train"].extend(groups[i] for i in order[2:])

    def flatten(group):
        return (np.array([x for r in group for x in r["features"]], dtype=float),
                np.array([r["label"] for r in group for _ in r["features"]]))

    X, y = flatten(partitions["train"])
    Xv, yv = flatten(partitions["validation"])
    mean, scale = X.mean(0), X.std(0)
    scale[scale < 1e-8] = 1
    standardized = (X - mean) / scale
    params, history = fit_mlp(standardized, y, ((Xv - mean) / scale, yv), seed=seed)
    design = np.c_[standardized, np.ones(len(X))]
    logistic = np.zeros(design.shape[1])
    for _ in range(1500):
        penalty = .001 * logistic
        penalty[-1] = 0
        logistic -= .1 * (design.T @ (g(design @ logistic) - y) / len(y) + penalty)
    values = np.unique(X[:, 0])
    candidates = np.r_[values[0] - 1, (values[:-1] + values[1:]) / 2, values[-1] + 1]
    threshold = min(candidates, key=lambda t: -metrics(y, (X[:, 0] >= t).astype(float))["balanced_accuracy"])
    bundle = ModelBundle(mean, scale, params, logistic, float(threshold))
    evaluation = {}
    for name in ("validation", "test"):
        a, b = flatten(partitions[name])
        evaluation[name] = {algorithm: metrics(b, bundle.scores(a, algorithm)) for algorithm in ("threshold", "logistic", "mlp")}
    bundle.metadata = {"task_id": TASK_ID, "class_labels": CLASS_LABELS,
                       "seed": seed, "dataset_version": dataset_version, "source_kind": source_kind,
                       "features": list(FEATURE_NAMES), "window_seconds": 10, "epochs": len(history),
                       "loss": history[::max(1, len(history) // 100)], "evaluation": evaluation,
                       "baseline_bpm": float(np.median(X[y == 0, 0])),
                       "split": {k: [r["id"] for r in v] for k, v in partitions.items()},
                       "scope": "Within-session demonstration; not validated on unseen participants."}
    return bundle
