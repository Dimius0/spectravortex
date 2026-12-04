#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# vmmp_tools.py — мост верификатора ВММП в триолог v1.1
#
# Использование из дирижёра (одна команда = один батч в одном процессе):
#   ops = [
#     ["remember",  {"charges": [[1.0, 32, 32], [-1.0, 20, 20]]}],
#     ["tamper",    {"rel": 0.05, "seed": 777}],
#     ["potential", {"charges": [[1.0, 32, 32], [-1.0, 20, 20]], "seed": 42}],
#     ["loop",      {"charges": [[1.0, 32, 32], [-1.0, 20, 20]]}],
#   ]
#   p = subprocess.run([sys.executable, "vmmp_tools.py", json.dumps(ops)],
#                      capture_output=True, text=True)
#   answer = json.loads(p.stdout)          # {"results": [...]}
#
# Операции:
#   remember  — построить эталон (полоса источника + порог DESTROYED)
#   fresh     — честное поле из зарядов: статус + невязка + отпечаток
#   tamper    — подмешать шум к эталону, вердикт PASS/TAMPERING/DESTROYED
#   potential — шум как потенция: ABSORBED / FURCATION_CANDIDATE
#   loop      — петля самопричинения: ATTRACTOR / CYCLE / DIVERGENCE
#
# Замечание честности: числа полей через подпроцесс не передаются —
# все операции ссылаются на эталон, построенный в том же батче.

import json
import sys
import numpy as np
import vmmp_core as vc
import pickle
import pathlib

STATE_FILE = pathlib.Path(__file__).resolve().parent / "field_state.pkl"


def normalize_charges(raw):
    """[[q, x, y], ...] -> [(q, (x, y)), ...] — формат vmmp_core."""
    return [(float(q), (int(x), int(y))) for q, x, y in raw]

def get_charges(kw, name="charges"):
    raw = kw.get(name)
    if not raw:
        raise KeyError("нужен %s: [[q, x, y], ...] — без зарядов полю нечего строить" % name)
    return normalize_charges(raw)    


def json_safe(d):
    """Убираем из ответа всё, что JSON не переварит, и всё, что объёмно."""
    out = {}
    for k, v in d.items():
        if k in ("field", "sources", "blocks"):
            continue  # массивы и кортежи позиций не таскаем через мост
        if isinstance(v, (np.floating, np.integer)):
            out[k] = float(v)
        elif isinstance(v, np.ndarray):
            continue
        elif isinstance(v, dict):
            out[k] = json_safe(v)
        elif isinstance(v, (list, tuple)):
            out[k] = [json_safe(x) if isinstance(x, dict) else x for x in v]
        else:
            out[k] = v
    return out


# ---------- операции ----------

def op_remember(core, kw):
    charges = normalize_charges(kw["charges"])
    r = core.remember(charges)
    
    try:
        with open(STATE_FILE, "wb") as f:
            pickle.dump(core, f)          # стол целиком: поле + состояние решателя
    except Exception:
        pass    
    return json_safe(r)


def op_fresh(core, kw):
    charges = get_charges(kw)
    r = core.compute_and_verify(charges)
    return json_safe(r)


def op_tamper(core, kw):
    """T7 как операция: эталонное поле + шум amплитуды rel*std."""
    rel = float(kw.get("rel", 0.1))
    seed = int(kw.get("seed", 777))
    field = core.solver.field
    if field is None:
        return {"error": "нет эталона: сначала remember"}
    n = field.shape[0]       
    noise = vc.vmmp_entropy(seed, n * n).reshape(n, n)
    tamp = field + rel * float(field.std()) * noise
    r = core.verify_existing_field(tamp)
    r["rel_noise"] = rel
    return json_safe(r)


def op_potential(core, kw):
    charges = get_charges(kw)
    seed = int(kw.get("seed", 42))
    rel = float(kw.get("rel", 1e-4))
    r = core.noise_as_potential(charges, seed, rel_noise=rel)
    return json_safe(r)


def op_loop(core, kw):
    charges = get_charges(kw)
    steps = int(kw.get("steps", 12))
    r = core.self_causation(charges, steps=steps)
    return json_safe(r)

def op_chain(core, kw):
    """Замкнутая цепь A→B→C→A: C стартует снаружи, поле читает соседа.
    Вопрос испытания: доживает ли начальный C до аттрактора A."""
    ca = kw.get("charges_a")
    cc = kw.get("charges_c")
    if not ca:
        return {"error": "нужен charges_a: [[q, x, y], ...] — цепь начинается с эталона"}
    if not cc:
        return {"error": "нужен charges_c: [[q, x, y], ...] — третий узел цепи стартует снаружи"}
    steps = int(kw.get("steps", 12))
    k = int(kw.get("k", 4))
    solver = core.solver
    ch_a = vc.balance_charges(normalize_charges(ca), solver.n)
    ch_c = vc.balance_charges(normalize_charges(cc), solver.n)
    fps, verdict = [], 'DIVERGENCE'
    for _ in range(steps):
        f_c, _ = solver.solve(ch_c)
        ch_a = vc.extract_charges(f_c, k=k)
        f_a, _ = solver.solve(ch_a)
        ch_b = vc.extract_charges(f_a, k=k)
        f_b, _ = solver.solve(ch_b)
        ch_c = vc.extract_charges(f_b, k=k)
        sig = vc.topological_fingerprint(f_a)['signature']
        fps.append(sig)
        if len(fps) >= 2 and fps[-1] == fps[-2]:
            verdict = 'ATTRACTOR'; break
        if len(fps) >= 3 and sig in fps[:-2]:
            verdict = 'CYCLE'; break
    return {'verdict': verdict, 'steps': len(fps),
            'trajectory': ' -> '.join(fps), 'k': k}

OPS = {
    "remember":  op_remember,
    "fresh":     op_fresh,
    "tamper":    op_tamper,
    "potential": op_potential,
    "loop":      op_loop,
    "chain":     op_chain,
}


def main(argv):
    if len(argv) < 2:
        print(json.dumps({"error": "usage: vmmp_tools.py '<json-batch>'"}))
        return 1
    try:
        ops = json.loads(argv[1])
    except json.JSONDecodeError as e:
        print(json.dumps({"error": "bad json: %s" % e}))
        return 1

    n = 64
    core = vc.VmmpCore(n)
    if STATE_FILE.exists():
        try:
            with open(STATE_FILE, "rb") as f:
                core = pickle.load(f)         # стол прошлой сессии встаёт на место
        except Exception:
            pass
    results = []
    for item in ops:
        try:
            name, kw = item[0], (item[1] if len(item) > 1 else {})
            if name not in OPS:
                results.append({"op": name, "error": "unknown op"})
                continue
            res = OPS[name](core, kw)
            res["op"] = name
            results.append(res)
        except Exception as e:  # ошибка одной операции не роняет батч
            results.append({"op": item[0], "error": "%s: %s" % (type(e).__name__, e)})

    print(json.dumps({"results": results}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))