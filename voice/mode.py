# voice/mode.py
"""
Mode — мода поля TEES.

Структура первична. Контент — метка. Хеш — идентичность.
Порядок детей не важен (множество, не последовательность).
Role (глагол/существительное) — часть идентичности.

Без утечек:
- нет кэшей (кроме встроенных, Python сам чистит);
- нет циклических ссылок (parents — строки, не Mode);
- created — default_factory (не 0.0);
- label — метка, не идентичность (не в hash).
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from typing import List

# Длина хеша (32 hex = 128 бит — достаточно для O(1) в процессе)
HASH_LEN: int = 32

# Длина trace_id (16 hex = 64 бит — достаточно для id)
TRACE_LEN: int = 16

# Базовые роли (расширяемо — role это строка, не enum)
BASE_ROLES = frozenset({
    "noun",       # существительное
    "verb",       # глагол
    "adjective",  # прилагательное
    "router",     # предлог / связка
    "sentence",   # предложение
    "extended",   # фуркация (достроенная мода)
    "unknown",    # по умолчанию
})


@dataclass
class Mode:
    """
    Мода поля TEES.

    Ядро:
        hash: str              # sha256(role + sorted(parents))[:32]
        parents: List[str]     # хеши родителей (сортированы)
        role: str              # verb / noun / adjective / router / ...
        label: str             # метка для человека (не идентичность)
        created: float         # unix timestamp

    Связи (children) — не хранятся. Вычисляются через индекс в Graph.
    """

    hash: str
    parents: List[str] = field(default_factory=list)
    role: str = "unknown"
    content: str = ""          # ← было label, стало content (содержимое: буква/слог/слово)
    created: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        # Сортировка родителей — детерминизм (порядок не важен)
        # Копия списка — чтобы не было алиасов (утечка через shared list)
        self.parents = sorted(self.parents)

        # Валидация role: строка, не пустая
        if not isinstance(self.role, str) or not self.role:
            raise ValueError("role must be a non-empty string")

        # Хеш — если не задан
        if not self.hash:
            self.hash = self._compute_hash()

        # Валидация hash: строка, длина HASH_LEN (или задана явно)
        if not isinstance(self.hash, str) or not self.hash:
            raise ValueError("hash must be a non-empty string")

    def _compute_hash(self) -> str:
        """
        sha256(role | content | sorted(parents))[:HASH_LEN].

        content входит в hash: 'к' ≠ 'о' ≠ 'т' (разные буквы — разные моды).
        'ко' ≠ 'от' (разные слоги — разные моды).
        role входит в hash: 'кот' (noun) ≠ 'кот' (verb).
        parents уже отсортированы в __post_init__.
        """
        payload = self.role + "\x00" + self.content + "\x00" + "|".join(self.parents)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:HASH_LEN]

    @property
    def trace_id(self) -> str:
        """Человекочитаемый id (role + hash[:16])."""
        return f"{self.role}_{self.hash[:TRACE_LEN]}"

    @property
    def is_base_role(self) -> bool:
        """Является ли role одной из базовых (для отладки)."""
        return self.role in BASE_ROLES

    def to_dict(self) -> dict:
        """Сериализация. Без производных (trace_id — property)."""
        return {
            "hash": self.hash,
            "parents": list(self.parents),
            "role": self.role,
            "content": self.content,
            "created": self.created,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Mode":
        """Десериализация. created — fallback time.time()."""
        created = data.get("created")
        if created is None or created == 0.0:
            created = time.time()
        return cls(
            hash=data.get("hash", ""),
            parents=list(data.get("parents", [])),
            role=data.get("role", "unknown"),
            content=data.get("content", ""),
            created=float(created),
        )

    def __repr__(self) -> str:
        """Для отладки. Без утечек (не хранит дополнительных строк)."""
        return (
            f"Mode(role={self.role!r}, hash={self.hash[:8]}..., "
            f"parents={len(self.parents)}, content={self.content!r})"
        )