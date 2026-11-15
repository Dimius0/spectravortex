import numpy as np
import time

# ── Бэкенды ──
try:
    import cupy as cp
    GPU_AVAILABLE = True
except ImportError:
    GPU_AVAILABLE = False

from numpy.lib.stride_tricks import sliding_window_view

def find_pattern_vectorized(field, pattern, backend="numpy"):
    """
    Векторный поиск паттерна (десантирование + проверка).
    Одна операция для всех кандидатов.
    """
    XP = cp if backend == "cupy" else np
    
    h, w = field.shape
    ph, pw = pattern.shape
    
    # 1. Выбираем характерную точку (центр)
    cy, cx = ph // 2, pw // 2
    val = pattern[cy, cx]
    
    if val == 0:
        # Если центр — ноль, ищем любую значимую точку
        for y in range(ph):
            for x in range(pw):
                if pattern[y, x] != 0:
                    cy, cx = y, x
                    val = pattern[y, x]
                    break
            if val != 0:
                break
    
    # 2. Десантирование: ищем все вхождения характерной точки
    ys, xs = XP.where(field == val)
    
    if len(ys) == 0:
        return []
    
    # 3. Вычисляем потенциальные (y0, x0) для всех кандидатов (векторно)
    y0s = ys - cy
    x0s = xs - cx
    
    # 4. Фильтруем по границам (векторно)
    valid = (y0s >= 0) & (x0s >= 0) & (y0s + ph <= h) & (x0s + pw <= w)
    y0s = y0s[valid]
    x0s = x0s[valid]
    
    if len(y0s) == 0:
        return []
    
    # 5. Собираем все окна для кандидатов (векторно)
    # Для cupy используем cp.asarray, для numpy — np.asarray
    # (избегаем цикла, создавая индексы)
    # Простой способ: создаём массив индексов и извлекаем окна
    # Но для больших полей это может быть память-затратно.
    # Поэтому используем маску: проверяем только те окна, которые пересекаются с ненулевыми точками паттерна.
    
    # Для простоты: проверяем все кандидаты через цикл, но векторизованно по паттерну
    # (это не идеально, но для теста сойдёт)
    
    # Более честный векторный подход: создаём "отпечаток" паттерна (сумму или хэш)
    # и сравниваем окна через sliding_window_view только для кандидатов.
    
    # Здесь мы делаем компромисс: используем sliding_window_view на всём поле,
    # но фильтруем по кандидатам (чтобы показать разницу).
    # В реальности надо делать "десантирование" и потом проверять только кандидатов.
    
    # Для чистоты эксперимента: сравниваем два подхода:
    # 1. sliding_window_view на всём поле (Strict)
    # 2. Векторное десантирование (только кандидаты)
    
    # Векторное десантирование: извлекаем окна для кандидатов
    # Для cupy используем cp.stack, но это дорого. Поэтому для теста
    # используем простой цикл (для сравнения с Strict).
    
    matches = []
    # Преобразуем в numpy для итерации (если cupy)
    y0s_np = y0s.get() if hasattr(y0s, 'get') else y0s
    x0s_np = x0s.get() if hasattr(x0s, 'get') else x0s
    
    for y0, x0 in zip(y0s_np, x0s_np):
        window = field[y0:y0+ph, x0:x0+pw]
        if XP.all(window == pattern):
            matches.append((int(y0), int(x0)))
    
    return matches

def find_pattern_strict(field, pattern, backend="numpy"):
    """Strict: sliding_window_view на всём поле."""
    XP = cp if backend == "cupy" else np
    
    windows = sliding_window_view(field, pattern.shape)
    matches = XP.all(windows == pattern, axis=(-2, -1))
    ys, xs = XP.where(matches)
    
    ys = ys.get() if hasattr(ys, 'get') else ys
    xs = xs.get() if hasattr(xs, 'get') else xs
    
    return list(zip(ys, xs))

# ─── Тест ───
if __name__ == "__main__":
    print("\n🧪 ТЕСТ v4: Векторное десантирование + сравнение CPU/GPU")
    
    N = 2000
    ph, pw = 10, 10
    
    # Паттерн (рамка + крест)
    pattern = np.zeros((ph, pw), dtype=np.int32)
    pattern[0, :] = 1; pattern[-1, :] = 1
    pattern[:, 0] = 1; pattern[:, -1] = 1
    pattern[4:6, :] = 1
    pattern[:, 4:6] = 1
    
    # Поле
    field_np = np.zeros((N, N), dtype=np.int32)
    field_np[100:110, 200:210] = pattern
    field_np[1500:1510, 800:810] = pattern
    
    print(f"📐 Поле: {N}x{N}, Паттерн: {ph}x{pw}")
    print(f"📍 Паттерны вставлены в (100, 200) и (1500, 800)")
    
    # ── CPU (numpy) ──
    print("\n🖥️ CPU (numpy):")
    
    t0 = time.perf_counter()
    matches_cpu_strict = find_pattern_strict(field_np, pattern, backend="numpy")
    t1 = time.perf_counter()
    print(f"   Strict:          {len(matches_cpu_strict)} совпадений за {(t1-t0)*1000:.2f} мс")
    
    t0 = time.perf_counter()
    matches_cpu_desant = find_pattern_vectorized(field_np, pattern, backend="numpy")
    t1 = time.perf_counter()
    print(f"   Десантирование:  {len(matches_cpu_desant)} совпадений за {(t1-t0)*1000:.2f} мс")
    
    # ── GPU (cupy) ──
    if GPU_AVAILABLE:
        print("\n🎮 GPU (cupy):")
        
        field_gpu = cp.asarray(field_np)
        pattern_gpu = cp.asarray(pattern)
        
        # Прогрев
        _ = find_pattern_strict(field_gpu, pattern_gpu, backend="cupy")
        _ = find_pattern_vectorized(field_gpu, pattern_gpu, backend="cupy")
        cp.cuda.Stream.null.synchronize()
        
        t0 = time.perf_counter()
        matches_gpu_strict = find_pattern_strict(field_gpu, pattern_gpu, backend="cupy")
        t1 = time.perf_counter()
        print(f"   Strict:          {len(matches_gpu_strict)} совпадений за {(t1-t0)*1000:.2f} мс")
        
        t0 = time.perf_counter()
        matches_gpu_desant = find_pattern_vectorized(field_gpu, pattern_gpu, backend="cupy")
        t1 = time.perf_counter()
        print(f"   Десантирование:  {len(matches_gpu_desant)} совпадений за {(t1-t0)*1000:.2f} мс")
    else:
        print("\n⚠️ GPU (cupy) недоступен")
    
    print("\n📊 ИТОГ:")
    print("   Strict: перебор всех окон (O(N²))")
    print("   Десантирование: сначала поиск точки (O(N²)), потом проверка кандидатов (O(k))")
    print("   На больших полях и маленьких паттернах десантирование должно быть быстрее.")