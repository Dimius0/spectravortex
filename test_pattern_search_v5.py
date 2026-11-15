import numpy as np
import time

# ── Бэкенды ──
try:
    import cupy as cp
    GPU_AVAILABLE = True
except ImportError:
    GPU_AVAILABLE = False

from numpy.lib.stride_tricks import sliding_window_view

def find_pattern_vectorized_v2(field, pattern, backend="numpy"):
    XP = cp if backend == "cupy" else np
    h, w = field.shape
    ph, pw = pattern.shape
    
    # 1. Характерная точка (центр)
    cy, cx = ph // 2, pw // 2
    val = pattern[cy, cx]
    if val == 0:
        for y in range(ph):
            for x in range(pw):
                if pattern[y, x] != 0:
                    cy, cx = y, x
                    val = pattern[y, x]
                    break
            if val != 0: break
    
    # 2. Десантирование (векторно)
    ys, xs = XP.where(field == val)
    if len(ys) == 0: return []
    
    # 3. Вычисляем (y0, x0) для всех кандидатов
    y0s = ys - cy
    x0s = xs - cx
    
    # 4. Фильтр по границам
    valid = (y0s >= 0) & (x0s >= 0) & (y0s + ph <= h) & (x0s + pw <= w)
    y0s = y0s[valid]
    x0s = x0s[valid]
    if len(y0s) == 0: return []
    
    # 5. Векторная проверка окон (без цикла)
    # Создаём "сетку" смещений: (ph, pw)
    dy = XP.arange(ph)
    dx = XP.arange(pw)
    # Индексы для всех кандидатов: (k, ph, pw)
    # y0s: (k,), dy: (ph,) -> y0s[:, None, None] + dy[None, :, None]
    yy = y0s[:, None, None] + dy[None, :, None]
    xx = x0s[:, None, None] + dx[None, None, :]
    # Извлекаем окна: (k, ph, pw)
    windows = field[yy, xx]
    # Сравниваем с паттерном: (k, ph, pw) == (ph, pw) -> (k, ph, pw)
    matches = XP.all(windows == pattern, axis=(-2, -1))
    # Индексы совпавших
    idx = XP.where(matches)[0]
    idx = idx.get() if hasattr(idx, 'get') else idx
    
    return [(int(y0s[i]), int(x0s[i])) for i in idx]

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
    matches_cpu_desant = find_pattern_vectorized_v2(field_np, pattern, backend="numpy")
    t1 = time.perf_counter()
    print(f"   Десантирование:  {len(matches_cpu_desant)} совпадений за {(t1-t0)*1000:.2f} мс")
    
    # ── GPU (cupy) ──
    if GPU_AVAILABLE:
        print("\n🎮 GPU (cupy):")
        
        field_gpu = cp.asarray(field_np)
        pattern_gpu = cp.asarray(pattern)
        
        # Прогрев
        _ = find_pattern_strict(field_gpu, pattern_gpu, backend="cupy")
        _ = find_pattern_vectorized_v2(field_gpu, pattern_gpu, backend="cupy")
        cp.cuda.Stream.null.synchronize()
        
        t0 = time.perf_counter()
        matches_gpu_strict = find_pattern_strict(field_gpu, pattern_gpu, backend="cupy")
        t1 = time.perf_counter()
        print(f"   Strict:          {len(matches_gpu_strict)} совпадений за {(t1-t0)*1000:.2f} мс")
        
        t0 = time.perf_counter()        
        matches_gpu_desant = find_pattern_vectorized_v2(field_gpu, pattern_gpu, backend="cupy")
        t1 = time.perf_counter()
        print(f"   Десантирование:  {len(matches_gpu_desant)} совпадений за {(t1-t0)*1000:.2f} мс")
    else:
        print("\n⚠️ GPU (cupy) недоступен")
    
    print("\n📊 ИТОГ:")
    print("   Strict: перебор всех окон (O(N²))")
    print("   Десантирование: сначала поиск точки (O(N²)), потом проверка кандидатов (O(k))")
    print("   На больших полях и маленьких паттернах десантирование должно быть быстрее.")