# voice/tests/test_emission.py
"""Тесты emission: vortex, фазы, field_energy, утечки."""

from voice.emission import Vortex, emit
from voice.mode import Mode


def test_vortex_init():
    """Vortex: инициализация."""
    v = Vortex()
    assert v.state == "ground"
    assert v.size == 1.0
    assert v.field_energy == 0.0


def test_vortex_phases():
    """pass_through: все фазы пройдены, возврат в ground."""
    v = Vortex()
    phase = v.pass_through(intensity=1.0)
    assert phase == "emission"
    assert v.state == "ground"


def test_vortex_zero_intensity():
    """pass_through: intensity=0 → ground."""
    v = Vortex()
    phase = v.pass_through(intensity=0.0)
    assert phase == "ground"
    assert v.state == "ground"


def test_vortex_field_energy_grows():
    """field_energy: растёт с актами."""
    v = Vortex()
    v.pass_through(intensity=1.0)
    e1 = v.field_energy
    v.pass_through(intensity=1.0)
    e2 = v.field_energy
    assert e2 > e1


def test_vortex_field_energy_limited():
    """field_energy: ограничен max_energy."""
    v = Vortex(max_energy=10.0)
    for _ in range(1000):
        v.pass_through(intensity=1.0)
    assert v.field_energy <= 10.0


def test_vortex_size_limits():
    """size: ограничен size_min / size_max."""
    v = Vortex(size_min=0.1, size_max=10.0)
    v.pass_through(intensity=100.0)  # сильное сжатие
    assert v.size <= 10.0
    v.pass_through(intensity=0.01)  # слабое сжатие
    assert v.size <= 10.0


def test_vortex_reset():
    """reset: size/state → ground, field_energy сохраняется."""
    v = Vortex()
    v.pass_through(intensity=1.0)
    energy = v.field_energy
    v.reset()
    assert v.state == "ground"
    assert v.size == 1.0
    assert v.field_energy == energy  # не сброшено


def test_vortex_reset_energy():
    """reset_energy: field_energy → 0."""
    v = Vortex()
    v.pass_through(intensity=1.0)
    v.reset_energy()
    assert v.field_energy == 0.0


def test_emit_returns_dict():
    """emit: возвращает dict с answer_hash, phase, field_energy."""
    m = Mode(hash="", parents=[], role="noun", content="test")
    result = emit(m)
    assert result["answer_hash"] == m.hash
    assert result["phase"] == "emission"
    assert result["field_energy"] >= 0


def test_emit_with_vortex():
    """emit: с переданным vortex (переиспользование)."""
    v = Vortex()
    m = Mode(hash="", parents=[], role="noun")
    r1 = emit(m, vortex=v)
    r2 = emit(m, vortex=v)
    assert r2["field_energy"] > r1["field_energy"]  # накопление


def test_emit_any_object():
    """emit: любой объект (fallback str)."""
    result = emit("not_a_mode")
    assert result["answer_hash"] == "not_a_mode"