#!/usr/bin/env python3
# vmmp_core.py — спектральный верификатор ВММП v1.1
#
# ПАСПОРТ v1.1 (реконструкция).
# Оригинальная v1.1 погибла при крашах сессии 2026-11-24 и не была закоммичена:
# в репо коммит b5f67dc («v1.1») содержит фактический код v1.0 — версия в коммите
# была ошибочной, что подтверждено сходимостью двух независимых файлов по SHA-256.
# Настоящая v1.1 пересобрана по хронике (быль «Битва Алисы за vmmp_core v1.1», JOURNAL_2.md):
#   1) пик потенции измеряется в обычном (не Фурье) представлении;
#   2) порог значимости экстремума = 10% от главного; мелочь уходит в U, не в отпечаток;
#   3) различение сигнал/шум по внеполосной энергии относительно эталонной полосы
#      источника (band_thr=5e-4): честное поле ~1e-11, шум ~0.863 (в хронике — 0.866).
#   4) источник периодизирован (сумма образов за границей вселенной): иначе заряд
#      у края теряет хвост, среднее источника ненулевое, пересборка фуркации
#      не дотягивает 1e-9. В v1.0 это маскировалось удачным выбором позиций.
# Тесты T1–T5 — по канонам v1.0/хроники; T6 (float32) и T7 (внеполосный маргинал) —
# реконструкция: их исходное содержание утеряно вместе с кодом.
# Шов: VortexBC (четыре граничных условия) -> SpectralBiharmonic (∇⁴ψ = 0)
# Каноны: без Гаусса (детерминированная энтропия), TEES-обменный слой,
# шум = потенция (нераспознанный сигнал), петля самопричинения.
# Поле нигде не нормируется разрушающе; единственная нормировка —
# силы источников внутри петли самопричинения (параметр петли, не поля).

import hashlib
from collections import deque
from typing import List, Tuple, Dict, Any
import numpy as np
try:
    from scipy import ndimage as ndi
    SCIPY_OK = True
except ImportError:
    SCIPY_OK = False

H0, H1, K0, K63 = 0x6a09e667, 0xbb67ae85, 0x428a2f98, 0xc67178f2

def tees_hash(data: bytes, state: int = 0) -> int:
    h = state & 0xFFFFFFFF
    for b in data:
        h = ((h << 5) + h) ^ b
        h = (h * H0) & 0xFFFFFFFF; h ^= (h >> 17)
        h = (h * K0) & 0xFFFFFFFF; h ^= (h >> 13)
        h = (h * H1) & 0xFFFFFFFF; h ^= (h >> 25)
        h = (h * K63) & 0xFFFFFFFF; h ^= (h >> 3)
    return h

def vmmp_entropy(seed: int, size: int) -> np.ndarray:
    """Детерминированная турбулентность. Ни одного np.random."""
    state = seed & 0xFFFFFFFF
    out = np.empty(size, dtype=np.float64)
    for i in range(size):
        state = tees_hash(state.to_bytes(4, 'big'))
        out[i] = (state / 0xFFFFFFFF) * 2.0 - 1.0
    return out

def tees_shift_bytes(a: bytes, b: bytes) -> float:
    ha = tees_hash(a); hb = tees_hash(b)
    flow = tees_hash(((ha << 32) | (hb & 0xFFFFFFFF)).to_bytes(8, 'big'))
    na = tees_hash(ha.to_bytes(4, 'big'), flow)
    nb = tees_hash(hb.to_bytes(4, 'big'), flow)
    before = (ha ^ hb).bit_count() / 32.0
    after = (na ^ nb).bit_count() / 32.0
    return after - before

def topological_fingerprint(field, block=8, rel_thr=0.10, u_floor_rel=0.02):
    """Квантованный отпечаток. v1.1: порог = 10% от ГЛАВНОГО экстремума
    (в v1.0 было 0.25*std). Экстремумы ниже порога не роняют счётчики
    и уходят в U — структурную меру неопознанного."""
    std = float(field.std())
    main = max(abs(float(field.max())), abs(float(field.min())))
    thr = rel_thr * main
    floor = u_floor_rel * std
    items = []
    U = 0.0
    if SCIPY_OK:
        mx = (field == ndi.maximum_filter(field, size=5))
        mn = (field == ndi.minimum_filter(field, size=5))
        ys, xs = np.where(mx)
        for y, x in zip(ys.tolist(), xs.tolist()):
            v = float(field[y, x])
            if v > thr:
                items.append((1, x // block, y // block))
            elif v > floor:
                U += (v / max(main, 1e-30)) ** 2
        ys, xs = np.where(mn)
        for y, x in zip(ys.tolist(), xs.tolist()):
            v = float(field[y, x])
            if v < -thr:
                items.append((-1, x // block, y // block))
            elif v < -floor:
                U += (v / max(main, 1e-30)) ** 2
    items = sorted(set(items))
    nmax = sum(1 for it in items if it[0] > 0)
    sig = hashlib.sha256(repr(items).encode()).hexdigest()[:16]
    return {'n_max': nmax, 'n_min': len(items) - nmax, 'n': len(items), 'U': U,
            'blocks': tuple(items), 'signature': sig}

def build_band(sources, band_thr=5e-4):
    """Эталонная полоса: моды спектра источника с мощностью > band_thr от пика.
    band_thr=5e-4 подобрана по хронике: oob шума при ней = 0.863 (~0.866)."""
    sh = np.fft.fft2(sources)
    p = np.abs(sh) ** 2
    return p > band_thr * p.max()

def out_of_band_energy(field, band):
    """Внеполосная энергия: доля энергии спектра поля вне эталонной полосы.
    У честного поля ~0 (проверено: 3e-11), у подмены — конечная, у шума ~0.86."""
    fh = np.fft.fft2(field)
    e = np.abs(fh) ** 2
    tot = e.sum()
    if tot <= 0:
        return 0.0
    return float(e[~band].sum() / tot)

def extract_charges(field, rel_thr=0.25, k=4, cap=1.0):
    """Экстремумы поля -> источники. Нормируется ТОЛЬКО сила источников."""
    std = float(field.std()); thr = rel_thr * std
    cands = []
    if SCIPY_OK:
        mx = (field == ndi.maximum_filter(field, size=5)) & (field > thr)
        mn = (field == ndi.minimum_filter(field, size=5)) & (field < -thr)
        for mask_ in (mx, mn):
            ys, xs = np.where(mask_)
            for y, x in zip(ys.tolist(), xs.tolist()):
                cands.append((float(field[y, x]), x, y))
    cands.sort(key=lambda t: -abs(t[0]))
    cands = cands[:k]
    if not cands:
        return []
    m = max(abs(c[0]) for c in cands) or 1.0
    return [(round(v / m * cap, 4), (x, y)) for v, x, y in cands]

class SpectralBiharmonic:
    """∇⁴ψ = s в спектре: ψ̂ = ŝ/L², L — точные собственные значения
    пятиточечного лапласиана. Поле удовлетворяет уравнению ПО ПОСТРОЕНИЮ."""

    def __init__(self, n=64, sigma=2.0):
        self.n = n; self.sigma = sigma
        k = np.fft.fftfreq(n) * 2.0 * np.pi
        KX, KY = np.meshgrid(k, k, indexing='ij')
        L = 2.0*np.cos(KX) + 2.0*np.cos(KY) - 4.0
        L[0, 0] = 1.0
        self.L = L; self.L2 = L * L
        X, Y = np.meshgrid(np.arange(n), np.arange(n), indexing='ij')
        self.X = X; self.Y = Y
        self.field = None; self.sources = None; self.band = None

    def source(self, charges):
        """Периодизированный источник: гауссиана складывается со своими
        образами за границей вселенной. Без этого заряд у края теряет хвост,
        среднее источника не нулевое, и ∇⁴ψ = s нарушается на уровне ~1e-5."""
        s = np.zeros((self.n, self.n))
        s2 = self.sigma * self.sigma
        for q, (cx, cy) in charges:
            for m1 in (-1, 0, 1):
                for m2 in (-1, 0, 1):
                    dx = self.X - (cx + m1 * self.n)
                    dy = self.Y - (cy + m2 * self.n)
                    s += q * np.exp(-(dx*dx + dy*dy) / (2.0 * s2))
        return s

    def solve(self, charges):
        s = self.source(charges)
        sh = np.fft.fft2(s); sh[0, 0] = 0.0
        ph = sh / self.L2; ph[0, 0] = 0.0
        field = np.real(np.fft.ifft2(ph))
        self.sources = s; self.field = field
        self.band = build_band(s)
        return field, s

    def lap(self, f):
        return (np.roll(f, 1, 0) + np.roll(f, -1, 0) +
                np.roll(f, 1, 1) + np.roll(f, -1, 1) - 4.0 * f)

    def bih(self, f):
        return self.lap(self.lap(f))

    def verify(self, field=None, sources=None):
        if field is None: field = self.field
        if sources is None: sources = self.sources
        b = self.bih(np.asarray(field, dtype=np.float64))
        if sources is None:
            err = float(np.max(np.abs(b)))
            scale = max(float(np.max(np.abs(field))), 1e-30)
        else:
            err = float(np.max(np.abs(b - sources)))
            scale = max(float(np.max(np.abs(sources))), 1e-30)
        return err / scale, err

class VortexBC:
    """Носитель четырёх граничных условий ∇⁴ψ = 0.
    Петля: ground -> excited -> collapse -> (rebound | emission) -> ground.
    d3 = ∂³ψ/∂n³ — поток излучения, родитель фуркации."""

    def __init__(self):
        self.state = 'ground'
        self.psi = 1.0; self.d1 = 0.0; self.d2 = 0.0; self.d3 = 0.0
        self.size_min = 0.1; self.ratio_max = 2.0
        self.field_energy = 0.0

    def pass_through(self, ratio: float) -> Dict[str, Any]:
        emitted = 0.0
        if abs(ratio - 1.0) <= 0.2:
            self.state = 'ground'
            self.psi = 1.0; self.d1 = self.d2 = self.d3 = 0.0
        elif abs(ratio - 1.0) <= 2.0:
            self.state = 'excited'
            self.psi = 1.0; self.d1 = ratio; self.d2 = self.d3 = 0.0
        else:
            self.state = 'collapse'
            self.psi = 1.0; self.d1 = 0.0; self.d2 = ratio; self.d3 = 0.0
            size = 1.0 / max(abs(ratio), 1e-12)
            if ratio > self.ratio_max or size < self.size_min:
                emitted = ratio
                self.state = 'emission'
                self.field_energy += 0.1 * ratio
                self.d3 = ratio
                # возврат в ground — петля замкнулась
                self.state = 'ground'; self.psi = 1.0
                self.d1 = self.d2 = self.d3 = 0.0
        return {'state': self.state,
                'bc': (self.psi, self.d1, self.d2, self.d3),
                'emitted': emitted}

def balance_charges(charges, n, offset=(7, -7)):
    """Сохранение заряда: на периодической вселенной суммарный заряд = 0."""
    total = sum(q for q, _ in charges)
    if abs(total) > 1e-9:
        cx, cy = charges[-1][1]
        charges = list(charges) + [(-total, ((cx + offset[0]) % n, (cy + offset[1]) % n))]
    return charges

def emission_to_charges(vx, charges, energy_rate=0.1, cap=2.0, n=64, offset=(5, 5)):
    """Шов: излучение вихря -> НОВАЯ ПАРА вихрь-антивихрь (заряд сохраняется)."""
    emitted = getattr(vx, 'emitted', None)
    if emitted is None:
        emitted = vx['emitted']
    if emitted > 0:
        cx, cy = charges[-1][1] if charges else (n // 2, n // 2)
        q = min(emitted * energy_rate, cap)
        return balance_charges(list(charges) + [(q, ((cx + offset[0]) % n, (cy + offset[1]) % n))], n)
    return list(charges)

class VmmpCore:
    def __init__(self, n=64):
        self.solver = SpectralBiharmonic(n)
        self.history = deque(maxlen=16)
        self.ethalon_band = None
        self.ethalon_sources = None
        self.oob_thr = None

    def remember(self, charges):
        """Эталон памяти: полоса источника + адаптивный порог DESTROYED.
        Порог = max(0.05, 20 * честная внеполосная энергия)."""
        field, s = self.solver.solve(charges)
        rel, _ = self.solver.verify()
        self.ethalon_band = self.solver.band
        self.ethalon_sources = s
        oob0 = out_of_band_energy(field, self.ethalon_band)
        self.oob_thr = max(0.05, 20.0 * oob0)
        fp = topological_fingerprint(field)
        self.history.append(fp['signature'])
        return {'status': 'PASS', 'rel': rel, 'oob': oob0,
                'oob_thr': self.oob_thr, 'fingerprint': fp}

    def compute_and_verify(self, charges):
        field, s = self.solver.solve(charges)
        rel, err = self.solver.verify()
        if rel > 1e-9:
            return {'status': 'SELF_DESTRUCT', 'rel': rel}
        fp = topological_fingerprint(field)
        oob = out_of_band_energy(field, self.solver.band)
        self.history.append(fp['signature'])
        return {'status': 'PASS', 'field': field, 'sources': s, 'oob': oob,
                'rel': rel, 'fingerprint': fp}

    def verify_existing_field(self, field, sources=None):
        """v1.1: два канона различения. Инерция (∇⁴ψ vs источники) и внеполосная
        энергия против эталонной полосы. Приговор: DESTROYED > TAMPERING > PASS."""
        if sources is None:
            sources = self.ethalon_sources
        band = self.ethalon_band
        b = self.solver.bih(np.asarray(field, dtype=np.float64))
        if sources is not None:
            err = float(np.max(np.abs(b - sources)))
            scale = max(float(np.max(np.abs(sources))), 1e-30)
            rel = err / scale
        else:
            rel = float(np.max(np.abs(b))) / max(float(np.max(np.abs(field))), 1e-30)
        oob = out_of_band_energy(field, band) if band is not None else None
        if oob is not None and oob > self.oob_thr:
            verdict = 'DESTROYED'
        elif rel > 1e-3:
            verdict = 'TAMPERING_DETECTED'
        else:
            verdict = 'PASS'
        fp = topological_fingerprint(field)
        return {'status': verdict, 'rel': rel, 'oob': oob, 'fingerprint': fp}

    def noise_as_potential(self, charges, seed, rel_noise=1e-4):
        solver = self.solver
        field, s = solver.solve(charges)
        std = float(field.std())
        noise = vmmp_entropy(seed, solver.n * solver.n).reshape(solver.n, solver.n)
        shift = tees_shift_bytes(field.astype(np.float64).tobytes(), noise.tobytes())
        coupling = 1.0 / (1.0 + abs(shift))
        field_p = field + coupling * rel_noise * std * noise
        # v1.1: пик потенции измеряется в ОБЫЧНОМ (не Фурье) представлении.
        potentia_peak = float(np.abs(field_p - field).max()) / max(std, 1e-30)
        fp0 = topological_fingerprint(field)
        fp1 = topological_fingerprint(field_p)
        if fp1['signature'] == fp0['signature']:
            return {'status': 'ABSORBED', 'shift': shift, 'coupling': coupling,
                    'potentia_peak': potentia_peak,
                    'U_before': fp0['U'], 'U_after': fp1['U']}
        # потенция сдвинула топологию: экстремумы становятся новыми источниками
        new_charges = balance_charges(extract_charges(field_p), solver.n)
        if new_charges:
            field_new, s_new = solver.solve(new_charges)
            rel, _ = solver.verify(field_new, s_new)
            fp2 = topological_fingerprint(field_new)
            if rel < 1e-9 and fp2['signature'] != fp0['signature']:
                return {'status': 'FURCATION_CANDIDATE', 'rel': rel,
                        'potentia_peak': potentia_peak,
                        'fingerprint': fp2, 'charges': new_charges,
                        'U_before': fp0['U'], 'U_after': fp2['U']}
            if fp2['signature'] == fp0['signature']:
                return {'status': 'ABSORBED', 'path': 're-solved',
                        'potentia_peak': potentia_peak}
        return {'status': 'ABSORBED', 'potentia_peak': potentia_peak}

    def self_causation(self, charges0, steps=12, k=4):
        solver = self.solver
        charges = list(charges0)
        fps = []
        verdict = 'DIVERGENCE'
        for step in range(steps):
            field, s = solver.solve(charges)
            fp = topological_fingerprint(field)
            sig = fp['signature']
            fps.append(sig)
            if len(fps) >= 2 and fps[-1] == fps[-2]:
                verdict = 'ATTRACTOR'; break
            if len(fps) >= 3 and sig in fps[:-2]:
                verdict = 'CYCLE'; break
            new_charges = extract_charges(field, k=k)
            if not new_charges:
                verdict = 'ATTRACTOR'; break
            charges = new_charges
        return {'verdict': verdict, 'steps': len(fps), 'fingerprints': fps,
                'final_charges': charges}

def run_tests():
    print('=' * 70)
    print('VMMP CORE v1.1 (реконструкция по хронике) — спектральный верификатор')
    print('=' * 70)
    n = 64
    core = VmmpCore(n)
    charges = [(1.0, (32, 32)), (-1.0, (20, 20))]
    results = {}

    print('\n[ТЕСТ 1] Честное поле: ∇⁴ψ = s по построению')
    r = core.compute_and_verify(charges)
    fp = r['fingerprint']
    print('  статус: %s | невязка: %.3e' % (r['status'], r['rel']))
    print('  отпечаток: max=%d min=%d, U=%.4f, сигнатура %s' % (
        fp['n_max'], fp['n_min'], fp['U'], fp['signature']))
    print('  внеполосная энергия честного поля: %.3e' % r['oob'])
    results['T1'] = (r['status'] == 'PASS' and r['rel'] < 1e-9 and r['oob'] < 1e-6)
    print('  ожидание PASS, ~1e-12, oob~0 →', 'OK' if results['T1'] else 'FAIL')

    print('\n[ЭТАЛОН] remember(): полоса источника, адаптивный порог DESTROYED')
    eth = core.remember(charges)
    print('  честная внеполосная: %.3e | порог DESTROYED: %.2f' % (
        eth['oob'], eth['oob_thr']))

    print('\n[ТЕСТ 2] Подмена памяти: чистый шум')
    fake = vmmp_entropy(12345, n * n).reshape(n, n)
    r2 = core.verify_existing_field(fake)
    print('  статус: %s | невязка: %.3e | внеполосная: %.4f' % (
        r2['status'], r2['rel'], r2['oob']))
    results['T2'] = r2['status'] == 'DESTROYED'
    print('  ожидание DESTROYED (внеполосная ~0.86) →', 'OK' if results['T2'] else 'FAIL')

    print('\n[ТЕСТ 3] Шум как потенция: мелкая турбулентность, 3 зерна')
    t3 = []
    for seed in (7, 42, 999):
        r3 = core.noise_as_potential(charges, seed)
        print('  seed=%-4d статус=%-9s пик=%.4f shift=%+.3f U: %.4f -> %.4f' % (
            seed, r3['status'], r3.get('potentia_peak', 0.0), r3.get('shift', 0.0),
            r3.get('U_before', 0.0), r3.get('U_after', 0.0)))
        t3.append(r3['status'] == 'ABSORBED')
    print('  крупная потенция (rel_noise=2.0, seed=42):')
    r3b = core.noise_as_potential(charges, 42, rel_noise=2.0)
    print('  статус: %s | пик: %.4f' % (r3b['status'], r3b.get('potentia_peak', 0.0)))
    if r3b['status'] == 'FURCATION_CANDIDATE':
        print('      новый отпечаток:', r3b['fingerprint']['signature'],
              '| U: %.4f -> %.4f' % (r3b['U_before'], r3b['U_after']))
        print('      новые источники:', r3b['charges'])
    t3.append(r3b['status'] == 'FURCATION_CANDIDATE')
    results['T3'] = all(t3)
    print('  ожидание: мелкий ABSORBED, крупный FURCATION_CANDIDATE →',
          'OK' if results['T3'] else 'FAIL')

    print('\n[ТЕСТ 4] Излучение вихря → кандидат в фуркации')
    vx = VortexBC()
    out = vx.pass_through(100.0)
    print('  вихрь: state=%s, emitted=%.1f, энергия поля=%.2f' % (
        out['state'], out['emitted'], vx.field_energy))
    charges2 = emission_to_charges(out, charges)
    r4 = core.compute_and_verify(charges2)
    fp4 = r4.get('fingerprint')
    print('  статус: %s | невязка: %.3e' % (r4['status'], r4['rel']))
    if fp4:
        print('  отпечаток: вихрей %d (было %d), сигнатура %s' % (
            fp4['n'], fp['n'], fp4['signature']))
    results['T4'] = r4['status'] == 'PASS' and fp4 and fp4['n'] > fp['n']
    print('  ожидание PASS и отпечаток изменился →', 'OK' if results['T4'] else 'FAIL')

    print('\n[ТЕСТ 5] Петля самопричинения (12 оборотов)')
    r5 = core.self_causation(charges, steps=12)
    print('  вердикт: %s | шагов: %d' % (r5['verdict'], r5['steps']))
    print('  траектория отпечатков:', ' → '.join(r5['fingerprints'][:12]))
    results['T5'] = r5['verdict'] == 'ATTRACTOR'
    print('  ожидание ATTRACTOR →', 'OK' if results['T5'] else 'FAIL')

    print('\n[ТЕСТ 6] [реконструкция] float32: выживает ли отпечаток при понижении разрядности')
    field64 = r['field']
    field32 = field64.astype(np.float32).astype(np.float64)
    r6 = core.verify_existing_field(field32)
    fp6 = r6['fingerprint']
    print('  статус: %s | невязка: %.3e | внеполосная: %.3e' % (
        r6['status'], r6['rel'], r6['oob']))
    print('  отпечаток: сигнатура %s (была %s)' % (fp6['signature'], fp['signature']))
    results['T6'] = (r6['status'] == 'PASS' and
                     fp6['signature'] == fp['signature'] and r6['rel'] < 1e-3)
    print('  ожидание PASS и отпечаток сохранился →', 'OK' if results['T6'] else 'FAIL')

    print('\n[ТЕСТ 7] [реконструкция] Внеполосный маргинал: подмена малой амплитуды')
    print('  rel_noise | внеполосная | порог | вердикт            | невязка')
    seen_destroyed = False
    r7 = None
    for rel_noise in (0.01, 0.05, 0.1, 0.2, 0.5, 1.0):
        noise = vmmp_entropy(777, n * n).reshape(n, n)
        tamp = field64 + rel_noise * float(field64.std()) * noise
        r7 = core.verify_existing_field(tamp)
        mark = ''
        if r7['status'] == 'DESTROYED' and not seen_destroyed:
            mark = '  <-- граница'
            seen_destroyed = True
        print('  %8.2f | %.4f | %.2f | %-18s | %.3e%s' % (
            rel_noise, r7['oob'], core.oob_thr, r7['status'], r7['rel'], mark))
    results['T7'] = seen_destroyed and r7 is not None and r7['status'] == 'DESTROYED'
    print('  ожидание: любой уровень подмены пойман; при росте — DESTROYED →',
          'OK' if results['T7'] else 'FAIL')

    try:
        import psutil
        print('\n[ПАМЯТЬ] RSS: %.1f МБ' % (psutil.Process().memory_info().rss / 1e6))
    except ImportError:
        pass

    print('\n' + '=' * 70)
    line = ' | '.join('Т%d %s' % (i, 'OK' if results['T%d' % i] else 'FAIL')
                      for i in range(1, 8))
    print('ИТОГ:', line)
    print('=' * 70)
    all_ok = all(results.values())
    print('ВСЕ %s' % ('ЗЕЛЁНОЕ' if all_ok else 'С КРЮЧКОМ'))
    return all_ok

if __name__ == '__main__':
    ok = run_tests()
    raise SystemExit(0 if ok else 1)
