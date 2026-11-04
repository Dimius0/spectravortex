# voice/emission.py
"""
Emission — акт проявления ответа через vortex.

Пять фаз: ground → excited → collapse → отскок → emission → ground.
Один ответ — одно излучение.

Без утечек:
- field_energy ограничен max_energy (насыщение)
- state всегда возвращается в ground
- size ограничен size_min / size_max
- нет history (не нужно)
- нет циклических ссылок
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional


# Ограничения вихря (физика: упругая твёрдость / топологическая замкнутость)
DEFAULT_SIZE_MIN: float = 0.1
DEFAULT_SIZE_MAX: float = 10.0
DEFAULT_ENERGY_RATE: float = 0.1
DEFAULT_MAX_ENERGY: float = 1000.0  # насыщение (защита от роста)


@dataclass
class Vortex:
    """
    Вихрь: фазы проявления.

    ground → excited → collapse → отскок → emission → ground.

    size — «размер» (сжатие/расширение).
    state — текущая фаза.
    field_energy — накопленная энергия (ограничена max_energy).
    """

    size: float = 1.0
    state: str = "ground"
    field_energy: float = 0.0

    size_min: float = DEFAULT_SIZE_MIN
    size_max: float = DEFAULT_SIZE_MAX
    energy_rate: float = DEFAULT_ENERGY_RATE
    max_energy: float = DEFAULT_MAX_ENERGY

    def __post_init__(self) -> None:
        # Валидация
        if self.size_min <= 0:
            raise ValueError("size_min must be > 0")
        if self.size_max <= self.size_min:
            raise ValueError("size_max must be > size_min")
        if self.energy_rate < 0:
            raise ValueError("energy_rate must be >= 0")
        if self.max_energy <= 0:
            raise ValueError("max_energy must be > 0")

    def pass_through(self, intensity: float = 1.0) -> str:
        """
        Прогон через вихрь.

        intensity — «сила» (priority, резонанс, ...).
        Возвращает фазу, в которой завершился акт (всегда "emission").

        Фазы:
        - intensity <= 0 → ground (нет акта)
        - intensity > 0 → excited → collapse → (отскок) → emission → ground
        """
        if intensity <= 0:
            self.state = "ground"
            self.size = 1.0
            return "ground"

        # excited (распухание)
        self.state = "excited"
        self.size = math.sqrt(intensity)

        # collapse (сжатие)
        self.state = "collapse"
        self.size = 1.0 / intensity if intensity > 0 else self.size_max

        # предел сжатия → отскок
        if self.size < self.size_min:
            self.size = self.size_min
            self.state = "отскок"
            self.size *= 1.5  # упругое расширение
            if self.size > self.size_max:
                self.size = self.size_max

        # emission (излучение)
        self.state = "emission"
        emitted = intensity * self.energy_rate
        self.field_energy += emitted
        # Насыщение (защита от роста)
        if self.field_energy > self.max_energy:
            self.field_energy = self.max_energy
        self.size = 0.0

        # ground (возврат)
        self.state = "ground"
        self.size = 1.0
        return "emission"

    def reset(self) -> None:
        """Сброс вихря (для переиспользования)."""
        self.size = 1.0
        self.state = "ground"
        # field_energy НЕ сбрасывается (накопление — часть физики)
        # Но можно сбросить вручную, если нужно:
        # self.field_energy = 0.0

    def reset_energy(self) -> None:
        """Сброс энергии (если нужно)."""
        self.field_energy = 0.0

    def stats(self) -> dict:
        """Статистика (для отладки). Не кэшируется."""
        return {
            "state": self.state,
            "size": self.size,
            "field_energy": self.field_energy,
            "size_min": self.size_min,
            "size_max": self.size_max,
            "energy_rate": self.energy_rate,
            "max_energy": self.max_energy,
        }


def emit(answer, vortex: Optional[Vortex] = None, intensity: float = 1.0) -> dict:
    """
    Проявить ответ (emission).

    answer — мода (или любой объект с hash).
    vortex — вихрь (если None — создать новый).
    intensity — сила (по умолчанию 1.0).

    Возвращает: dict с результатом акта (answer_hash, phase, field_energy).
    """
    if vortex is None:
        vortex = Vortex()

    phase = vortex.pass_through(intensity=intensity)

    answer_hash = getattr(answer, "hash", str(answer))
    return {
        "answer_hash": answer_hash,
        "phase": phase,
        "field_energy": vortex.field_energy,
        "size": vortex.size,
    }