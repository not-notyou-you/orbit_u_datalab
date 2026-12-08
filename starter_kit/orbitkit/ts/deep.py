"""LSTM and 1D-CNN for the time-series task.

Both read the same inputs as the conventional models: a sequence of L history
steps plus the target-date features, joined before the output head.

- LSTM: recurrent layers; the last hidden state summarises the history.
- 1D-CNN: causal dilated convolutions over the history, then average and max
  pooling over time.

Light tuning: ``n_configs`` random configurations (lookback included), each
trained with several seeds and scored on the mean validation MAE of the total
area, because on small series the seed alone moves the result a lot. The best
configuration is retrained with all seeds and the seeds' predictions are
averaged (an ensemble).
"""

from __future__ import annotations

import time

import numpy as np
import pandas as pd

from .. import dl
from ..runtime import seed_everything
from .data import TSData

SPACES = {
    "LSTM": {"hidden": [16, 32, 64], "layers": [1, 2], "dropout": [0.1, 0.2, 0.3],
             "lr": [3e-4, 1e-3, 2e-3], "wd": [1e-4, 1e-3, 1e-2]},
    "1D-CNN": {"filters": [16, 32, 64], "layers": [1, 2, 3], "kernel": [2, 3], "dropout": [0.1, 0.2, 0.3],
               "lr": [3e-4, 1e-3, 2e-3], "wd": [1e-4, 1e-3, 1e-2]},
}


def _nets():
    t = dl.torch()
    nn, F = t.nn, t.nn.functional

    class LSTMNet(nn.Module):
        def __init__(self, fs, fe, hidden=32, layers=1, dropout=0.2, **_):
            super().__init__()
            self.lstm = nn.LSTM(fs, hidden, num_layers=layers, batch_first=True,
                                dropout=dropout if layers > 1 else 0.0)
            self.head = nn.Sequential(nn.Linear(hidden + fe, hidden), nn.ReLU(), nn.Dropout(dropout),
                                      nn.Linear(hidden, 1))

        def forward(self, xs, xe):
            out, _ = self.lstm(xs)
            return self.head(t.cat([out[:, -1], xe], dim=1)).squeeze(1)

    class CNN1DNet(nn.Module):
        def __init__(self, fs, fe, filters=32, layers=2, kernel=3, dropout=0.2, **_):
            super().__init__()
            self.kernel = kernel
            self.dilations = [2 ** i for i in range(layers)]
            self.convs = nn.ModuleList()
            c = fs
            for d in self.dilations:
                self.convs.append(nn.Conv1d(c, filters, kernel, dilation=d))
                c = filters
            self.drop = nn.Dropout(dropout)
            self.head = nn.Sequential(nn.Linear(2 * filters + fe, filters), nn.ReLU(), nn.Dropout(dropout),
                                      nn.Linear(filters, 1))

        def forward(self, xs, xe):
            h = xs.transpose(1, 2)
            for conv, d in zip(self.convs, self.dilations):
                h = self.drop(F.relu(conv(F.pad(h, ((self.kernel - 1) * d, 0)))))
            pooled = t.cat([h.mean(dim=2), h.amax(dim=2)], dim=1)
            return self.head(t.cat([pooled, xe], dim=1)).squeeze(1)

    return {"LSTM": LSTMNet, "1D-CNN": CNN1DNet}


def predict(model, xs, xe, device: str, batch: int = 4096) -> np.ndarray:
    t = dl.torch()
    model.eval()
    out = []
    with t.no_grad():
        for i in range(0, len(xs), batch):
            out.append(model(t.tensor(xs[i:i + batch], device=device),
                             t.tensor(xe[i:i + batch], device=device)).float().cpu().numpy())
    return np.concatenate(out) if out else np.zeros(0)


def train(T: TSData, name: str, cfg: dict, ds: dict, seed: int, preset: dict, device: str):
    """Returns (model, history DataFrame, best epoch, best validation MAE km2, seconds)."""
    t = dl.torch()
    seed_everything(seed)
    hp = {k: v for k, v in cfg.items() if k != "L"}
    model = _nets()[name](ds["xs"].shape[2], ds["xe"].shape[1], **hp).to(device)
    opt = t.optim.AdamW(model.parameters(), lr=float(cfg["lr"]), weight_decay=float(cfg["wd"]))
    m = ds["m_tr"]
    xs, xe = t.tensor(ds["xs"][m], device=device), t.tensor(ds["xe"][m], device=device)
    y = t.tensor((ds["y"][m] - ds["y_mu"]) / ds["y_sd"], device=device)
    w = t.tensor(ds["w"][m], dtype=t.float32, device=device)
    n = len(y)
    batch = n if n <= 512 else 256
    stopper = dl.EarlyStopping(int(preset["patience"]))
    gen = t.Generator().manual_seed(seed)
    hist = []
    t0 = time.time()
    for ep in range(int(preset["max_epochs"])):
        model.train()
        perm = t.randperm(n, generator=gen).to(device)
        loss_sum = 0.0
        for i in range(0, n, batch):
            b = perm[i:i + batch]
            opt.zero_grad()
            loss = (w[b] * (model(xs[b], xe[b]) - y[b]) ** 2).mean()
            loss.backward()
            t.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            loss_sum += loss.item() * len(b)
        p_va = predict(model, ds["xs"][ds["m_va"]], ds["xe"][ds["m_va"]], device) * ds["y_sd"] + ds["y_mu"]
        p_tr = predict(model, ds["xs"][m], ds["xe"][m], device) * ds["y_sd"] + ds["y_mu"]
        mae_va = T.mae_total(p_va, ds, ds["m_va"])
        mae_tr = T.mae_total(p_tr, ds, m)
        hist.append({"epoch": ep + 1, "train_loss": loss_sum / n, "train_mae_km2": mae_tr, "val_mae_km2": mae_va})
        if stopper.step(mae_va, model, ep + 1):
            break
    stopper.restore(model)
    return model, pd.DataFrame(hist), stopper.best_epoch, stopper.best, time.time() - t0


def predict_frac(model, ds: dict, mask, device: str) -> np.ndarray:
    return predict(model, ds["xs"][mask], ds["xe"][mask], device) * ds["y_sd"] + ds["y_mu"]


def tune(T: TSData, name: str, preset: dict, device: str, seed: int, strategy: str | None = None,
         verbose: bool = True) -> tuple[dict, pd.DataFrame]:
    space = dict(SPACES[name], L=list(T.lookbacks))
    rows = []
    configs = dl.sample_configs(space, int(preset["n_configs_dl"]), seed)
    for i, cfg in enumerate(configs):
        ds = T.dataset(strategy, cfg["L"])
        runs = [train(T, name, cfg, ds, s, preset, device) for s in preset["seeds_tuning"]]
        maes = [r[3] for r in runs]
        rows.append({**cfg, "best_epoch_mean": float(np.mean([r[2] for r in runs])), "val_mae_km2": float(np.mean(maes)),
                     "val_mae_sd": float(np.std(maes)), "seconds": float(np.sum([r[4] for r in runs]))})
        if verbose:
            print(f"{name} configuration {i + 1}/{len(configs)}: validation MAE {np.mean(maes):,.3f} "
                  f"+- {np.std(maes):,.3f} km2 | {cfg}")
    tab = pd.DataFrame(rows).sort_values("val_mae_km2").reset_index(drop=True)
    best = {k: tab.loc[0, k] for k in space}
    best = {k: (int(v) if k in ("hidden", "layers", "filters", "kernel", "L") else float(v)) for k, v in best.items()}
    if verbose:
        print(f">> best {name} configuration: {best}")
    return best, tab


def train_seeds(T: TSData, name: str, cfg: dict, preset: dict, device: str, strategy: str | None = None,
                verbose: bool = True) -> dict:
    """Train the configuration with every seed; ensemble = mean of the seeds' totals."""
    ds = T.dataset(strategy, cfg["L"])
    runs = []
    for seed in preset["seeds"]:
        model, hist, ep, mae_v, secs = train(T, name, cfg, ds, seed, preset, device)
        val = T.totals(predict_frac(model, ds, ds["m_va"], device), ds, ds["m_va"])
        test = T.totals(predict_frac(model, ds, ds["m_te"], device), ds, ds["m_te"])
        runs.append({"seed": seed, "model": model, "history": hist.assign(seed=seed), "best_epoch": ep, "seconds": secs,
                     "val": val, "test": test})
        if verbose:
            mt = np.mean(np.abs(test.values - T.y_total[test.index]))
            print(f"{name} seed {seed}: best epoch {ep:3d} | validation MAE {mae_v:,.3f} | test MAE {mt:,.3f} km2 | "
                  f"{secs:.1f} s")
    val = pd.concat([r["val"] for r in runs], axis=1).mean(axis=1)
    test = pd.concat([r["test"] for r in runs], axis=1).mean(axis=1)
    seeds = pd.concat([pd.DataFrame({"seed": r["seed"], "split": sp, "pos": s.index, "y_pred": s.values})
                       for r in runs for sp, s in (("val", r["val"]), ("test", r["test"]))], ignore_index=True)
    return {"cfg": cfg, "ds": ds, "runs": runs, "val": val, "test": test, "seeds": seeds,
            "curves": pd.concat([r["history"] for r in runs], ignore_index=True),
            "seconds": float(np.mean([r["seconds"] for r in runs])), "parameters": dl.n_parameters(runs[0]["model"])}


def ensemble_predictor(result: dict, device: str):
    """predict(xs, xe) -> water fraction, averaged over the seeds."""
    ds = result["ds"]

    def f(xs, xe):
        return np.mean([predict(r["model"], xs, xe, device) for r in result["runs"]], axis=0) * ds["y_sd"] + ds["y_mu"]
    return f
