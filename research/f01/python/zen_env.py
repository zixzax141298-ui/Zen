from __future__ import annotations

import itertools
from contextlib import contextmanager
from typing import Any, Iterator, Optional


class ZenRuntimeError(Exception):
    pass


_storage_ids = itertools.count(1)


class Storage:
    """Unit kepemilikan mutasi. Bisa dibagi oleh banyak Environment."""
    __slots__ = ("uid", "values", "constants", "__weakref__")

    def __init__(self) -> None:
        self.uid: int = next(_storage_ids)
        self.values: dict[str, Any] = {}
        self.constants: set[str] = set()


# (storage uid, values mapping, constants set, name,
#  existed, previous value, was constant)
_Entry = tuple[
    int, dict[str, Any], set[str], str, bool, Any, bool
]


class _Layer:
    __slots__ = ("entries", "seen")

    def __init__(self) -> None:
        self.entries: list[_Entry] = []
        self.seen: set[tuple[int, str]] = set()


class MutationJournal:
    """Jurnal mutasi dengan savepoint bersarang.

    - Entri menyimpan backing mappings, bukan Environment atau Storage.
    - Per lapisan, hanya nilai tertua per (storage.uid, nama) yang disimpan.
    - Backing mappings tetap hidup sampai transaksi selesai agar rollback
      tetap benar ketika Environment dan Storage sudah tidak terjangkau.
    """

    def __init__(self) -> None:
        self._layers: list[_Layer] = []

    # ---- status ----
    @property
    def active(self) -> bool:
        return bool(self._layers)

    @property
    def depth(self) -> int:
        return len(self._layers)

    def entry_count(self) -> int:
        return sum(len(layer.entries) for layer in self._layers)

    # ---- siklus transaksi ----
    def begin(self, *, allow_nested: bool = True) -> None:
        if self._layers and not allow_nested:
            raise ZenRuntimeError("A mutation transaction is already active")
        self._layers.append(_Layer())

    def record(self, storage: Storage, name: str) -> None:
        if not self._layers:
            return
        layer = self._layers[-1]
        key = (storage.uid, name)
        if key in layer.seen:
            return
        layer.seen.add(key)
        layer.entries.append((
            storage.uid,
            storage.values,
            storage.constants,
            name,
            name in storage.values,
            storage.values.get(name),
            name in storage.constants,
        ))

    def commit(self) -> None:
        if not self._layers:
            raise ZenRuntimeError("No mutation transaction is active")
        inner = self._layers.pop()
        if not self._layers:
            return  # lapisan terluar: buang entri, mutasi sudah berlaku
        parent = self._layers[-1]
        # Nilai tertua menang: kunci yang sudah dicatat induk tidak ditimpa.
        for entry in inner.entries:
            uid, _, _, name = entry[:4]
            key = (uid, name)
            if key in parent.seen:
                continue
            parent.seen.add(key)
            parent.entries.append(entry)

    def rollback(self) -> None:
        if not self._layers:
            raise ZenRuntimeError("No mutation transaction is active")
        layer = self._layers.pop()
        # Pastikan lapisan lain tidak ikut mencatat tulisan pemulihan.
        saved_layers, self._layers = self._layers, []
        failures: list[Exception] = []
        try:
            for (
                uid, values, constants, name,
                existed, prev, was_const
            ) in reversed(layer.entries):
                try:
                    if existed:
                        values[name] = prev
                    else:
                        values.pop(name, None)
                    if was_const:
                        constants.add(name)
                    else:
                        constants.discard(name)
                except Exception as exc:
                    failures.append(exc)
        finally:
            self._layers = saved_layers
        if failures:
            raise ZenRuntimeError(
                f"Rollback finished with {len(failures)} restore failure(s)"
            ) from failures[0]

    @contextmanager
    def transaction(self, *, allow_nested: bool = True) -> Iterator[None]:
        self.begin(allow_nested=allow_nested)
        try:
            yield
        except BaseException:
            self.rollback()
            raise
        else:
            self.commit()


class Environment:
    __slots__ = ("storage", "parent", "journal", "__weakref__")

    def __init__(
        self,
        parent: Optional[Environment] = None,
        journal: Optional[MutationJournal] = None,
        storage: Optional[Storage] = None,
    ) -> None:
        self.parent = parent
        if journal is not None:
            self.journal = journal
        elif parent is not None:
            self.journal = parent.journal
        else:
            self.journal = MutationJournal()
        self.storage = storage if storage is not None else Storage()

    # ---- pembuatan scope ----
    def child(self) -> Environment:
        """Scope anak dengan storage sendiri."""
        return Environment(parent=self)

    def alias(self) -> Environment:
        """Environment baru yang berbagi storage yang sama."""
        return Environment(
            parent=self.parent, journal=self.journal, storage=self.storage
        )

    # ---- pencarian ----
    def _resolve(self, name: str) -> Optional[Storage]:
        env: Optional[Environment] = self
        while env is not None:
            if name in env.storage.values:
                return env.storage
            env = env.parent
        return None

    def has(self, name: str) -> bool:
        return self._resolve(name) is not None

    def get(self, name: str) -> Any:
        s = self._resolve(name)
        if s is None:
            raise ZenRuntimeError(f"Undefined name '{name}'")
        return s.values[name]

    def is_constant(self, name: str) -> bool:
        s = self._resolve(name)
        return s is not None and name in s.constants

    # ---- mutasi: selalu record dulu, baru ubah ----
    def define(self, name: str, value: Any, *, constant: bool = False) -> None:
        s = self.storage
        if name in s.constants:
            raise ZenRuntimeError(f"Cannot redefine constant '{name}'")
        self.journal.record(s, name)
        s.values[name] = value
        if constant:
            s.constants.add(name)

    def assign(self, name: str, value: Any) -> None:
        s = self._resolve(name)
        if s is None:
            raise ZenRuntimeError(f"Undefined name '{name}'")
        if name in s.constants:
            raise ZenRuntimeError(f"Cannot assign to constant '{name}'")
        self.journal.record(s, name)
        s.values[name] = value

    def delete(self, name: str) -> None:
        s = self.storage
        if name not in s.values:
            raise ZenRuntimeError(f"Undefined name '{name}'")
        if name in s.constants:
            raise ZenRuntimeError(f"Cannot delete constant '{name}'")
        self.journal.record(s, name)
        del s.values[name]
