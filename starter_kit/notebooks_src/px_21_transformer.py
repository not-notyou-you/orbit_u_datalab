# Orbit-U Starter Kit: pixel map, notebook 21

# %% [markdown]
# # PX 21 · Temporal Transformer
#
# Each frame is embedded with a small convolution; then for every pixel, the sequence of its frame
# embeddings goes through self-attention, with a learnt summary token that is classified. Good at
# temporal patterns: how a pixel changed over the last scenes and how rain relates to it.
#
# Training on random patches (patches with water are drawn more often, flipped at random), with a
# class-weighted cross-entropy plus Dice loss on valid land pixels only. Every few epochs the shared
# validation pool is scored; the weights with the best validation PR-AUC are kept. Trained from
# scratch: no pretrained weights.
# %%
import sys
from pathlib import Path

for _p in [Path.cwd(), *Path.cwd().parents]:
    if (_p / "orbitkit").is_dir():
        sys.path.insert(0, str(_p))
        break
else:
    raise RuntimeError("Run this notebook from inside the starter kit folder (the one that contains orbitkit/).")

from orbitkit import dl, nb, px
from orbitkit.px import deep as D, evaluate as E
from orbitkit.runtime import preset

S = nb.session("px-transformer")
P = px.get(S)
pr = preset(S.cfg, "px")
seed = int(S.cfg.get("run.seed"))
device = dl.setup(S.cfg)

# %%
model, hist, secs = D.train("Transformer", P, pr, device, seed)
E.plot_curves({"Transformer": {"curves": hist}})
hist.round(4).tail()

# %%
px.save_model(S, "Transformer", model)
px.save_result(S, P, "Transformer", "deep learning", D.prob_fn(P, model, device, pr),
               {"parameters": dl.n_parameters(model), "train_s": secs, "best_epoch": int(hist["best_epoch"].iloc[0]),
                "epochs": int(pr["epochs"]), "seq_len": P.seq_len, "patch": P.patch},
               fit_scenes=int(pr["fit_train_scenes"]), history=hist)
