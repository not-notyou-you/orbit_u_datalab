# etl/keyed_lock.py
"""Kunci thread per kunci (per dataset, per tanggal, ...), bukan satu kunci global.

Dibutuhkan sejak handler API berjalan di threadpool (handler `def`, bukan
`async def`): dua permintaan untuk objek yang SAMA -- mis. dua klik "Report"
untuk dataset 31, atau "Merge" dan "Delete" untuk tanggal yang sama -- kini
benar-benar bisa berjalan bersamaan. Sebelumnya mereka berurutan hanya karena
event loop terblokir, yang sekaligus membekukan seluruh server.

Permintaan untuk kunci BERBEDA tetap paralel. Entri kunci dibuang begitu tidak
ada yang memegang atau menunggunya, jadi dict-nya tidak tumbuh tanpa batas.
"""

from __future__ import annotations

import threading
from collections.abc import Hashable, Iterator
from contextlib import contextmanager


class KeyedLocks:
    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._locks: dict[Hashable, threading.Lock] = {}
        self._users: dict[Hashable, int] = {}

    @contextmanager
    def hold(self, key: Hashable) -> Iterator[None]:
        with self._guard:
            lock = self._locks.setdefault(key, threading.Lock())
            self._users[key] = self._users.get(key, 0) + 1
        try:
            with lock:
                yield
        finally:
            with self._guard:
                self._users[key] -= 1
                if self._users[key] == 0:
                    del self._users[key]
                    del self._locks[key]

    def __len__(self) -> int:
        with self._guard:
            return len(self._locks)
