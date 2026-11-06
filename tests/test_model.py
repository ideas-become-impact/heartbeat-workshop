import json

import numpy as np
import pytest

from heartbeat.model import ModelBundle, cost, fit_experiment, g, inputs, loss_and_gradients, predict
from heartbeat.session import Workshop


def test_single_window_matches_batch_and_extremes_are_finite():
    rng = np.random.default_rng(7)
    weights = [rng.normal(size=(30, 29)), rng.normal(size=(15, 30)), rng.normal(size=(1, 15))]
    biases = [np.zeros((30, 1)), np.zeros((15, 1)), np.zeros((1, 1))]
    window = np.linspace(480, 560, 29)
    result = predict(window, weights, biases)
    assert result.shape == (1, 1)
    np.testing.assert_allclose(result[0], predict(np.stack([window, window]), weights, biases)[1])
    with np.errstate(all="raise"):
        # Underflow to zero is benign; use magnitudes avoiding exponential underflow here.
        assert np.isfinite(g(np.array([-100., 100.]))).all()
        assert np.isfinite(cost([[0., 1.]], [[0., 1.]]))
    assert np.isfinite(g(np.array([-1e6, 1e6]))).all()
    with pytest.raises(ValueError):
        inputs([np.nan] * 4)
    with pytest.raises(ValueError):
        predict([1, 2], weights, biases)


def test_backprop_matches_finite_difference():
    rng = np.random.default_rng(3)
    X, y = rng.normal(size=(6, 4)), np.array([0, 1, 1, 0, 0, 1])
    params = [rng.normal(size=(4, 3)) / 4, np.zeros(3), rng.normal(size=(3, 1)) / 3, np.zeros(1)]
    _, gradients = loss_and_gradients(X, y, params)
    epsilon = 1e-6
    for parameter, gradient in zip(params, gradients):
        for index in np.ndindex(parameter.shape):
            original = parameter[index]
            parameter[index] = original + epsilon
            plus, _ = loss_and_gradients(X, y, params)
            parameter[index] = original - epsilon
            minus, _ = loss_and_gradients(X, y, params)
            parameter[index] = original
            assert (plus - minus) / (2 * epsilon) == pytest.approx(gradient[index], abs=1e-7)


def test_group_splits_scaling_and_persistence(tmp_path):
    station = Workshop(tmp_path)
    try:
        station.load_demo()
        model = fit_experiment(station.records, "ppg", 4)
        groups = model.metadata["split"]
        assert not set(groups["train"]) & set(groups["test"])
        assert not set(groups["train"]) & set(groups["validation"])
        assert not set(groups["test"]) & set(groups["validation"])
        X = np.array([f for r in station.records if r["id"] in groups["train"] for f in r["features"]])
        np.testing.assert_allclose(model.mean, X.mean(0))
        altered = [{**r, "features": [[x * 9 for x in f] for f in r["features"]] if r["id"] in groups["test"] else r["features"]} for r in station.records]
        other = fit_experiment(altered, "ppg", 4)
        np.testing.assert_allclose(model.mean, other.mean)
        for first, second in zip(model.params, other.params):
            np.testing.assert_array_equal(first, second)
        path = tmp_path / "model.json"
        model.save(path)
        restored = ModelBundle.load(path)
        for algorithm in ("mlp", "logistic", "threshold"):
            np.testing.assert_array_equal(model.scores(X, algorithm), restored.scores(X, algorithm))
        assert model.metadata["evaluation"]["test"]["mlp"]["balanced_accuracy"] > .8
        # Identical input dimensions do not make a recovery model an exercise model.
        legacy = model.to_dict()
        legacy["metadata"] = {k: v for k, v in legacy["metadata"].items() if k not in ("task_id", "class_labels")}
        legacy_path = tmp_path / "recovery-model.json"
        legacy_path.write_text(json.dumps(legacy))
        with pytest.raises(ValueError, match="cannot be relabeled"):
            ModelBundle.load(legacy_path)
        data = json.loads(path.read_text())
        data["scale"][0] = 0
        path.write_text(json.dumps(data))
        with pytest.raises(ValueError):
            ModelBundle.load(path)
    finally:
        station.close()
