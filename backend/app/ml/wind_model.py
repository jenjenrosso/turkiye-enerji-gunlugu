"""LightGBM empirical wind power curve model with walk-forward validation (Phase 7).

The model learns a plant/region specific mapping from hub-height weather &
availability features to hourly generation (MWh). Alongside the point forecast,
two quantile regressors (α = 0.10 / 0.90) provide an 80 % prediction interval.
Walk-forward (expanding window) validation reports MAE, RMSE, MAPE and interval
coverage per fold and aggregated.
"""

from __future__ import annotations

import logging
import math
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from app.ml.dataset import FEATURE_NAMES

logger = logging.getLogger(__name__)


class ModelNotFittedError(RuntimeError):
    """Raised when prediction is attempted before ``fit``."""


@dataclass
class FoldMetrics:
    fold: int
    train_size: int
    test_size: int
    mae: float
    rmse: float
    mape_pct: float | None
    coverage_80_pct: float
    train_start_utc: str
    train_end_utc: str
    test_start_utc: str
    test_end_utc: str


@dataclass
class WalkForwardResult:
    folds: list[FoldMetrics] = field(default_factory=list)
    aggregate: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"folds": [asdict(fold) for fold in self.folds], "aggregate": dict(self.aggregate)}


def _regression_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> tuple[float, float, float | None]:
    errors = y_pred - y_true
    mae = float(np.mean(np.abs(errors)))
    rmse = float(math.sqrt(np.mean(errors**2)))
    nonzero = np.abs(y_true) > 1e-6
    mape = float(np.mean(np.abs(errors[nonzero]) / np.abs(y_true[nonzero])) * 100.0) if np.any(nonzero) else None
    return mae, rmse, mape


class WindPowerModel:
    """LightGBM regressor + 10/90 quantile models for empirical wind power curves."""

    def __init__(
        self,
        *,
        n_estimators: int = 200,
        learning_rate: float = 0.05,
        num_leaves: int = 31,
        min_child_samples: int = 20,
        random_state: int = 42,
        feature_names: tuple[str, ...] = FEATURE_NAMES,
    ) -> None:
        self.params = {
            "n_estimators": n_estimators,
            "learning_rate": learning_rate,
            "num_leaves": num_leaves,
            "min_child_samples": min_child_samples,
            "random_state": random_state,
            "verbosity": -1,
        }
        self.feature_names = feature_names
        self._regressor: Any = None
        self._lower: Any = None
        self._upper: Any = None
        self._train_mae: float | None = None
        self._interval_pad: float = 0.0

    def _fit_booster(
        self,
        X: np.ndarray,
        y: np.ndarray,
        *,
        objective: str = "regression",
        extra_params: dict[str, Any] | None = None,
    ) -> Any:
        """Train a native LightGBM booster (no scikit-learn dependency)."""
        try:
            import lightgbm as lgb
        except ImportError as exc:  # pragma: no cover - lightgbm is in requirements
            raise RuntimeError("LightGBM paketi gerekli (pip install lightgbm)") from exc
        params: dict[str, Any] = {
            "objective": objective,
            "learning_rate": self.params["learning_rate"],
            "num_leaves": self.params["num_leaves"],
            "min_child_samples": self.params["min_child_samples"],
            "seed": self.params["random_state"],
            "deterministic": True,
            "force_col_wise": True,
            "num_threads": 2,
            "verbosity": -1,
        }
        if extra_params:
            params.update(extra_params)
        dataset = lgb.Dataset(X, label=y, free_raw_data=True)
        return lgb.train(params, dataset, num_boost_round=int(self.params["n_estimators"]))

    @property
    def is_fitted(self) -> bool:
        return self._regressor is not None

    def _train_models(self, X: np.ndarray, y: np.ndarray) -> tuple[Any, Any, Any]:
        regressor = self._fit_booster(X, y)
        min_child = max(5, min(int(self.params["min_child_samples"]), max(5, X.shape[0] // 20)))
        lower = self._fit_booster(X, y, objective="quantile", extra_params={"alpha": 0.1, "min_child_samples": min_child})
        upper = self._fit_booster(X, y, objective="quantile", extra_params={"alpha": 0.9, "min_child_samples": min_child})
        return regressor, lower, upper

    def fit(self, X: np.ndarray, y: np.ndarray) -> "WindPowerModel":
        X = np.asarray(X, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        if X.ndim != 2 or X.shape[0] != y.shape[0]:
            raise ValueError("X (n, features) ve y (n,) boyutları uyuşmuyor.")
        if X.shape[0] < 10:
            raise ValueError("Model eğitimi için en az 10 örnek gerekli.")

        # Split-conformal calibration: hold out the last ~20 % of the training window
        # to measure how far the 10–90 quantile band misses and pad it accordingly.
        n = X.shape[0]
        cal_size = max(5, int(round(n * 0.2))) if n >= 20 else 0
        self._interval_pad = 0.0
        if cal_size and n - cal_size >= 10:
            _, lower_cal_model, upper_cal_model = self._train_models(X[:-cal_size], y[:-cal_size])
            X_cal, y_cal = X[-cal_size:], y[-cal_size:]
            lower_cal = np.asarray(lower_cal_model.predict(X_cal), dtype=np.float64)
            upper_cal = np.asarray(upper_cal_model.predict(X_cal), dtype=np.float64)
            nonconformity = np.maximum(np.maximum(lower_cal - y_cal, y_cal - upper_cal), 0.0)
            level = min(1.0, 0.8 * (1.0 + 1.0 / cal_size))
            self._interval_pad = float(np.quantile(nonconformity, level))

        self._regressor, self._lower, self._upper = self._train_models(X, y)
        fitted = np.asarray(self._regressor.predict(X), dtype=np.float64)
        self._train_mae = float(np.mean(np.abs(fitted - y)))
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        if not self.is_fitted:
            raise ModelNotFittedError("Model henüz eğitilmedi (fit çağrılmadı).")
        X = np.asarray(X, dtype=np.float64)
        if X.ndim == 1:
            X = X.reshape(1, -1)
        return np.maximum(0.0, np.asarray(self._regressor.predict(X), dtype=np.float64))

    def predict_interval(self, X: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Return ``(point, lower_10, upper_90)`` with monotone ordered bounds."""
        point = self.predict(X)
        X_arr = np.asarray(X, dtype=np.float64)
        if X_arr.ndim == 1:
            X_arr = X_arr.reshape(1, -1)
        raw_lower = np.asarray(self._lower.predict(X_arr), dtype=np.float64) - self._interval_pad
        raw_upper = np.asarray(self._upper.predict(X_arr), dtype=np.float64) + self._interval_pad
        lower = np.minimum(np.maximum(0.0, raw_lower), point)
        upper = np.maximum(raw_upper, point)
        return point, lower, upper

    def feature_importance(self) -> dict[str, float]:
        if not self.is_fitted:
            raise ModelNotFittedError("Model henüz eğitilmedi.")
        try:
            importances = np.asarray(self._regressor.feature_importance(importance_type="split"), dtype=np.float64)
        except Exception:  # noqa: BLE001
            return {}
        total = float(np.sum(importances)) or 1.0
        return {name: round(float(value) / total, 4) for name, value in zip(self.feature_names, importances)}

    @property
    def train_mae(self) -> float | None:
        return self._train_mae


def _iso(epoch: float) -> str:
    from datetime import datetime, timezone

    return datetime.fromtimestamp(float(epoch), tz=timezone.utc).isoformat()


def walk_forward_validate(
    X: np.ndarray,
    y: np.ndarray,
    timestamps: np.ndarray,
    *,
    n_splits: int = 3,
    min_train_fraction: float = 0.4,
    model_params: dict[str, Any] | None = None,
) -> WalkForwardResult:
    """Expanding-window time-series validation with 80 % interval coverage."""
    X = np.asarray(X, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    timestamps = np.asarray(timestamps, dtype=np.float64)
    n = len(y)
    if n < 20:
        raise ValueError("Walk-forward doğrulama için en az 20 örnek gerekli.")
    if not 0.1 <= min_train_fraction < 0.9:
        raise ValueError("min_train_fraction 0.1–0.9 arasında olmalı.")
    if n_splits < 1:
        raise ValueError("n_splits en az 1 olmalı.")

    order = np.argsort(timestamps, kind="stable")
    X, y, timestamps = X[order], y[order], timestamps[order]

    initial_train = max(10, int(n * min_train_fraction))
    if initial_train >= n:
        initial_train = n - 1
    test_bounds = np.linspace(initial_train, n, n_splits + 1, dtype=int)
    folds: list[FoldMetrics] = []
    total_test = 0
    weighted = {"mae": 0.0, "rmse": 0.0, "mape_sum": 0.0, "mape_n": 0.0, "coverage": 0.0}

    for fold_index in range(n_splits):
        train_end = int(test_bounds[fold_index])
        test_end = int(test_bounds[fold_index + 1])
        if fold_index == 0:
            train_end = initial_train
        if test_end <= train_end:
            continue
        X_train, y_train = X[:train_end], y[:train_end]
        X_test, y_test = X[train_end:test_end], y[train_end:test_end]
        if len(y_test) == 0:
            continue
        model = WindPowerModel(**(model_params or {}))
        model.fit(X_train, y_train)
        point, lower, upper = model.predict_interval(X_test)
        mae, rmse, mape = _regression_metrics(y_test, point)
        covered = np.mean((y_test >= lower - 1e-9) & (y_test <= upper + 1e-9)) * 100.0
        folds.append(
            FoldMetrics(
                fold=fold_index + 1,
                train_size=int(train_end),
                test_size=int(test_end - train_end),
                mae=round(mae, 4),
                rmse=round(rmse, 4),
                mape_pct=round(mape, 2) if mape is not None else None,
                coverage_80_pct=round(float(covered), 2),
                train_start_utc=_iso(timestamps[0]),
                train_end_utc=_iso(timestamps[train_end - 1]),
                test_start_utc=_iso(timestamps[train_end]),
                test_end_utc=_iso(timestamps[test_end - 1]),
            )
        )
        size = int(test_end - train_end)
        total_test += size
        weighted["mae"] += mae * size
        weighted["rmse"] += (rmse**2) * size
        weighted["coverage"] += float(covered) * size
        if mape is not None:
            weighted["mape_sum"] += mape * size
            weighted["mape_n"] += size

    if not folds or total_test == 0:
        raise ValueError("Walk-forward doğrulama için yeterli veri bölünemedi.")

    aggregate = {
        "n_samples": int(n),
        "n_folds": len(folds),
        "total_test_samples": total_test,
        "mae": round(weighted["mae"] / total_test, 4),
        "rmse": round(math.sqrt(weighted["rmse"] / total_test), 4),
        "mape_pct": round(weighted["mape_sum"] / weighted["mape_n"], 2) if weighted["mape_n"] else None,
        "coverage_80_pct": round(weighted["coverage"] / total_test, 2),
        "model": "LightGBM (regression + 0.10/0.90 quantile)",
        "features": list(FEATURE_NAMES),
    }
    return WalkForwardResult(folds=folds, aggregate=aggregate)


__all__ = [
    "FoldMetrics",
    "ModelNotFittedError",
    "WalkForwardResult",
    "WindPowerModel",
    "walk_forward_validate",
]
