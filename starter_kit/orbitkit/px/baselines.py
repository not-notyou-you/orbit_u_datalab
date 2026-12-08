"""Persistence: the water map of the next scene equals the previous one
(gaps in the previous scene filled with the historical frequency). No
parameters; the threshold is fixed at 0.5, not tuned, so the baseline stays
naive."""

from __future__ import annotations

from .data import PXData


def persistence(P: PXData):
    return P.persistence
