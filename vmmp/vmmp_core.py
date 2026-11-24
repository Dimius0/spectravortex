#!/usr/bin/env python3
# vmmp_core.py — спектральный верификатор ВММП v1.0
# Шов: VortexBC (четыре граничных условия) -> SpectralBiharmonic (∇⁴ψ = 0)
# Каноны: без Гаусса (детерминированная энтропия), TEES-обменный слой,
# шум = потенция (нераспознанный сигнал), петля самопричинения.
# Поле нигде не нормируется разрушающе; единственная нормировка —
# силы источников внутри петли самопричинения (параметр петли, не поля).

import hashlib, math, time, gc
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
        self.relax_kernel = 1.0 / (1.0 + 0.01 * self.L2)
        X, Y = np.meshgrid(np.arange(n), np.arange(n), indexing='ij')
        self.X = X; self.Y = Y
        self.field = None; self.sources = None

    def source(self, charges):
        s = np.zeros((self.n, self.n))
        s2 = self.sigma * self.sigma
        for q, (cx, cy) in charges:
            s += q * np.exp(-(((self.X - cx)**2 + (self.Y - cy)**2) / (2.0 * s2)))
        return s

    def solve(self, charges):
        s = self.source(charges)
        sh = np.fft.fft2(s); sh[0, 0] = 0.0
        ph = sh / self.L2; ph[0, 0] = 0.0
        field = np.real(np.fft.ifft2(ph))
        self.sources = s; self.field = field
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

def topological_fingerprint(field, block=8, rel_thr=0.25):
    """Квантованный отпечаток: позиции вихрей в блоках сетки,
    порог относительный к std поля. Шум мелкой амплитуды не роняет счётчики."""
    std = float(field.std())
    thr = rel_thr * std
    items = []
    if SCIPY_OK:
        mx = (field == ndi.maximum_filter(field, size=5)) & (field > thr)
        mn = (field == ndi.minimum_filter(field, size=5)) & (field < -thr)
        ys, xs = np.where(mx)
        for y, x in zip(ys.tolist(), xs.tolist()):
            items.append((1, x // block, y // block))
        ys, xs = np.where(mn)
        for y, x in zip(ys.tolist(), xs.tolist()):
            items.append((-1, x // block, y // block))
    items = sorted(set(items))
    nmax = sum(1 for it in items if it[0] > 0)
    sig = hashlib.sha256(repr(items).encode()).hexdigest()[:16]
    return {'n_max': nmax, 'n_min': len(items) - nmax, 'n': len(items),
            'blocks': tuple(items), 'signature': sig}

def extract_charges(field, rel_thr=0.25, k=4, cap=1.0):
    """Экстремумы поля -> источники. Нормируется ТОЛЬКО сила источников."""
    std = float(field.std()); thr = rel_thr * std
    cands = []
    if SCIPY_OK:
        mx = (field == ndi.maximum_filter(field, size=5)) & (field > thr)
        mn = (field == ndi.minimum_filter(field, size=5)) & (field < -thr)
        for mask in (mx, mn):
            ys, xs = np.where(mask)
            for y, x in zip(ys.tolist(), xs.tolist()):
                cands.append((float(field[y, x]), x, y))
    cands.sort(key=lambda t: -abs(t[0]))
    cands = cands[:k]
    if not cands: return []
    m = max(abs(c[0]) for c in cands) or 1.0
    return [(round(v / m * cap, 4), (x, y)) for v, x, y in cands]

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
    """Сохранение заряда: на периодической вселенной суммарный заряд = 0.
    Избыток компенсируется анти-вихрем в отдалённой ячейке."""
    total = sum(q for q, _ in charges)
    if abs(total) > 1e-9:
        cx, cy = charges[-1][1]
        charges = list(charges) + [(-total, ((cx + offset[0]) % n, (cy + offset[1]) % n))]
    return charges

def emission_to_charges(vx, charges, energy_rate=0.1, cap=2.0, n=64, offset=(5, 5)):
    """Шов: излучение вихря -> НОВАЯ ПАРА вихрь-антивихрь (заряд сохраняется).
    vx — словарь из pass_through или сам объект VortexBC."""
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

    def compute_and_verify(self, charges):
        field, s = self.solver.solve(charges)
        rel, err = self.solver.verify()
        if rel > 1e-9:
            return {'status': 'SELF_DESTRUCT', 'rel': rel}
        fp = topological_fingerprint(field)
        self.history.append(fp['signature'])
        return {'status': 'PASS', 'field': field, 'sources': s,
                'rel': rel, 'fingerprint': fp}

    def verify_existing_field(self, field, sources=None):
        rel, err = self.solver.verify(field, sources)
        if rel > 1e-3:
            return {'status': 'TAMPERING_DETECTED', 'rel': rel}
        fp = topological_fingerprint(field)
        return {'status': 'PASS', 'rel': rel, 'fingerprint': fp}

    def noise_as_potential(self, charges, seed, rel_noise=1e-4):
        solver = self.solver
        field, s = solver.solve(charges)
        std = float(field.std())
        noise = vmmp_entropy(seed, solver.n * solver.n).reshape(solver.n, solver.n)
        shift = tees_shift_bytes(field.astype(np.float64).tobytes(), noise.tobytes())
        coupling = 1.0 / (1.0 + abs(shift))
        field_p = field + coupling * rel_noise * std * noise
        fp0 = topological_fingerprint(field)
        fp1 = topological_fingerprint(field_p)
        if fp1['signature'] == fp0['signature']:
            return {'status': 'ABSORBED', 'shift': shift, 'coupling': coupling}
        # потенция сдвинула топологию: экстремумы становятся новыми источниками
        new_charges = balance_charges(extract_charges(field_p), solver.n)
        if new_charges:
            field_new, s_new = solver.solve(new_charges)
            rel, _ = solver.verify(field_new, s_new)
            fp2 = topological_fingerprint(field_new)
            if rel < 1e-9 and fp2['signature'] != fp0['signature']:
                return {'status': 'FURCATION_CANDIDATE', 'rel': rel,
                        'fingerprint': fp2, 'charges': new_charges}
            if fp2['signature'] == fp0['signature']:
                return {'status': 'ABSORBED', 'path': 're-solved'}
        return {'status': 'ABSORBED'}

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
    print('VMMP CORE v1.0 — спектральный верификатор')
    print('=' * 70)
    n = 64
    core = VmmpCore(n)
    charges = [(1.0, (32, 32)), (-1.0, (20, 20))]

    print('\n[ТЕСТ 1] Честное поле: ∇⁴ψ = s по построению')
    r = core.compute_and_verify(charges)
    fp = r['fingerprint']
    print('  статус: %s | относительная невязка: %.3e' % (r['status'], r['rel']))
    print('  отпечаток: вихрей max=%d min=%d, сигнатура %s' % (fp['n_max'], fp['n_min'], fp['signature']))
    ok1 = (r['status'] == 'PASS' and r['rel'] < 1e-9)
    print('  ожидание PASS, ~1e-12 →', 'OK' if ok1 else 'FAIL')

    print('\n[ТЕСТ 2] Подмена памяти: поддельное поле')
    fake = vmmp_entropy(12345, n * n).reshape(n, n)
    r2 = core.verify_existing_field(fake)
    print('  статус: %s | невязка: %.3e' % (r2['status'], r2['rel']))
    ok2 = (r2['status'] == 'TAMPERING_DETECTED')
    print('  ожидание TAMPERING_DETECTED →', 'OK' if ok2 else 'FAIL')

    print('\n[ТЕСТ 3] Шум как потенция: мелкая турбулентность, 3 зерна')
    for seed in (7, 42, 999):
        r3 = core.noise_as_potential(charges, seed)
        print('  seed=%-4d статус=%-9s shift=%+.3f coupling=%.3f' % (
            seed, r3['status'], r3.get('shift', 0.0), r3.get('coupling', 0.0)))
        if r3['status'] == 'FURCATION_CANDIDATE':
            print('      новый отпечаток:', r3['fingerprint']['signature'])
    print('  крупная потенция (rel_noise=0.5, seed=42):')
    r3b = core.noise_as_potential(charges, 42, rel_noise=2.0)
    print('  статус:', r3b['status'])
    if r3b['status'] == 'FURCATION_CANDIDATE':
        print('      новый отпечаток:', r3b['fingerprint']['signature'])
        print('      новые источники:', r3b['charges'])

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
            fp4['n'], r['fingerprint']['n'], fp4['signature']))
    ok4 = r4['status'] == 'PASS' and fp4 and fp4['n'] > r['fingerprint']['n']
    print('  ожидание PASS и отпечаток изменился →', 'OK' if ok4 else 'FAIL')

    print('\n[ТЕСТ 5] Петля самопричинения (12 оборотов)')
    r5 = core.self_causation(charges, steps=12)
    print('  вердикт: %s | шагов: %d' % (r5['verdict'], r5['steps']))
    print('  траектория отпечатков:', ' → '.join(r5['fingerprints'][:12]))

    try:
        import psutil
        print('\n[ПАМЯТЬ] RSS: %.1f МБ' % (psutil.Process().memory_info().rss / 1e6))
    except ImportError:
        pass

    print('\nИТОГ: Т1 %s | Т2 %s | Т4 %s | петля %s' % (
        'OK' if ok1 else 'FAIL', 'OK' if ok2 else 'FAIL',
        'OK' if ok4 else 'FAIL', r5['verdict']))

if __name__ == '__main__':
    run_tests()
