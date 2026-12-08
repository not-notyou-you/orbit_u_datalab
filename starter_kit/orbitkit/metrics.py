"""Metrics for both tasks.

Time series (flooded area per date): MAE, RMSE, MAPE, sMAPE, R2, bias and
skill against persistence (1 - MAE_model / MAE_persistence; > 0 means better
than repeating the last observation).

Pixel map (flooded or not per pixel): PR-AUC (average precision) is the main
score because flooded pixels are rare; F1, recall, precision, specificity,
accuracy, ROC-AUC and IoU complete the picture. Decision thresholds are chosen
on validation data, never on test data.
"""

from __future__ import annotations

import numpy as np


def regression(y, p, y_persistence=None, mape_min: float = 1e-9) -> dict:
    y, p = np.asarray(y, float), np.asarray(p, float)
    e = p - y
    out = {"MAE": float(np.mean(np.abs(e))), "RMSE": float(np.sqrt(np.mean(e ** 2)))}
    m = np.abs(y) > mape_min
    out["MAPE_%"] = float(np.mean(np.abs(e[m]) / np.abs(y[m])) * 100) if m.any() else float("nan")
    den = np.abs(y) + np.abs(p)
    ok = den > 0
    out["sMAPE_%"] = float(np.mean(2 * np.abs(e[ok]) / den[ok]) * 100) if ok.any() else float("nan")
    ss = np.sum((y - y.mean()) ** 2)
    out["R2"] = float(1 - np.sum(e ** 2) / ss) if ss > 0 else float("nan")
    out["Bias"] = float(np.mean(e))
    if y_persistence is not None:
        yp = np.asarray(y_persistence, float)
        mae_p = np.mean(np.abs(yp - y))
        rmse_p = np.sqrt(np.mean((yp - y) ** 2))
        out["Skill_MAE"] = float(1 - out["MAE"] / mae_p) if mae_p > 0 else float("nan")
        out["Skill_RMSE"] = float(1 - out["RMSE"] / rmse_p) if rmse_p > 0 else float("nan")
    return out


def confusion(y, pred) -> tuple[int, int, int, int]:
    y = np.asarray(y).astype(bool)
    pred = np.asarray(pred).astype(bool)
    return (int(np.sum(pred & y)), int(np.sum(pred & ~y)), int(np.sum(~pred & y)), int(np.sum(~pred & ~y)))


def average_precision(y, p) -> float:
    y = np.asarray(y).astype(int)
    if not 0 < y.sum() < len(y):
        return float("nan")
    from sklearn.metrics import average_precision_score
    return float(average_precision_score(y, p))


def classification(y, p, thr: float, full: bool = True) -> dict:
    y = np.asarray(y).astype(int)
    p = np.asarray(p, float)
    tp, fp, fn, tn = confusion(y, p >= thr)
    out = {
        "PR_AUC": average_precision(y, p),
        "F1": 2 * tp / max(2 * tp + fp + fn, 1),
        "Recall": tp / max(tp + fn, 1),
        "Precision": tp / max(tp + fp, 1),
        "Specificity": tn / max(tn + fp, 1),
        "Accuracy": (tp + tn) / max(tp + fp + fn + tn, 1),
    }
    if full:
        ranked = 0 < y.sum() < len(y)
        if ranked:
            from sklearn.metrics import roc_auc_score
            out["ROC_AUC"] = float(roc_auc_score(y, p))
        else:
            out["ROC_AUC"] = float("nan")
        out["IoU"] = tp / max(tp + fp + fn, 1)
        out.update({"TP": tp, "FP": fp, "FN": fn, "TN": tn})
    return out


def best_f1_threshold(y, p) -> tuple[float, float]:
    y = np.asarray(y).astype(int)
    if y.sum() == 0:
        return 0.5, 0.0
    from sklearn.metrics import precision_recall_curve
    pr, rc, th = precision_recall_curve(y, p)
    f1 = 2 * pr[:-1] * rc[:-1] / np.maximum(pr[:-1] + rc[:-1], 1e-9)
    i = int(np.argmax(f1))
    return float(th[i]), float(f1[i])


def f1_at(y, p, thr: float) -> float:
    tp, fp, fn, _ = confusion(y, np.asarray(p) >= thr)
    return 2 * tp / max(2 * tp + fp + fn, 1)


def weighted_bce(y, p, pos_weight: float) -> float:
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    y = np.asarray(y, float)
    return float(np.mean(-(pos_weight * y * np.log(p) + (1 - y) * np.log(1 - p))))
