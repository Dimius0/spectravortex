import numpy as np
import time

try:
    import cupy as cp
    XP = cp
    from cupyx.scipy.ndimage import correlate  # Для свёртки (если нужно)
    print("🖥️ Используем GPU (cupy)")
except ImportError:
    XP = np
    print("🖥️ Используем CPU (numpy)")

from numpy.lib.stride_tricks import sliding_window_view

def find_pattern_strict(field, pattern):
    """
    Точное совпадение (strict).
    Использует sliding_window_view — одна операция на GPU.
    """
    # Создаём окна: (H-ph+1, W-pw+1, ph, pw)
    windows = sliding_window_view(field, pattern.shape)
    
    # Сравниваем все окна с паттерном
    # axis=(-2, -1) — сравниваем по последним двум осям (сам паттерн)
    matches = XP.all(windows == pattern, axis=(-2, -1))
    
    # Находим координаты
    ys, xs = XP.where(matches)
    return list(zip(
        ys.get() if hasattr(ys, 'get') else ys,
        xs.get() if hasattr(xs, 'get') else xs
    ))

def find_pattern_recall(field, pattern, threshold=0.8):
    """
    Режим recall: проверяем только значимые точки (не нули).
    Если паттерн содержит нули, мы их игнорируем.
    """
    # Создаём окна
    windows = sliding_window_view(field, pattern.shape)
    
    # Маска значимых точек паттерна (где pattern != 0)
    mask = (pattern != 0)
    
    # Если в паттерне нет значимых точек — возвращаем пусто
    if not XP.any(mask):
        return []
    
    # Считаем, сколько значимых точек совпало в каждом окне
    # windows: (H, W, ph, pw), pattern: (ph, pw), mask: (ph, pw)
    # match_count: (H, W) — число совпавших значимых точек
    match_count = XP.sum((windows == pattern) * mask, axis=(-2, -1))
    
    # Общее число значимых точек в паттерне
    total_significant = XP.sum(mask)
    
    # Если совпало больше threshold * total_significant — считаем совпадением
    matches = match_count >= (threshold * total_significant)
    
    ys, xs = XP.where(matches)
    return list(zip(
        ys.get() if hasattr(ys, 'get') else ys,
        xs.get() if hasattr(xs, 'get') else xs
    ))

def find_pattern_with_fingerprint(field, pattern, fingerprint_coords=None):
    """
    Использует отпечаток (характерную точку) для префильтра.
    fingerprint_coords: (y, x) — координаты характерной точки в паттерне.
    Если None — берём центр паттерна.
    """
    ph, pw = pattern.shape
    if fingerprint_coords is None:
        fingerprint_coords = (ph // 2, pw // 2)
    
    fy, fx = fingerprint_coords
    fp_value = pattern[fy, fx]
    
    if fp_value == 0:
        # Если отпечаток — ноль, ищем любую значимую точку
        for y in range(ph):
            for x in range(pw):
                if pattern[y, x] != 0:
                    fy, fx = y, x
                    fp_value = pattern[y, x]
                    break
            if fp_value != 0:
                break
    
    # 1. Ищем отпечаток в поле (дешёвый взгляд)
    # Координаты в поле: (y_field, x_field), где field[y_field, x_field] == fp_value
    fy_field, fx_field = XP.where(field == fp_value)
    
    # 2. Для каждого кандидата проверяем полный паттерн
    matches = []
    h, w = field.shape
    
    # Переводим в numpy для итерации (если GPU)
    fy_field = fy_field.get() if hasattr(fy_field, 'get') else fy_field
    fx_field = fx_field.get() if hasattr(fx_field, 'get') else fx_field
    
    for y_c, x_c in zip(fy_field, fx_field):
        # Верхний левый угол окна, где отпечаток попал в (fy, fx)
        y0 = y_c - fy
        x0 = x_c - fx
        
        # Проверяем границы
        if y0 < 0 or x0 < 0 or y0 + ph > h or x0 + pw > w:
            continue
        
        # Проверяем всё окно (дорогой взгляд)
        window = field[y0:y0+ph, x0:x0+pw]
        if XP.all(window == pattern):
            matches.append((y0, x0))
    
    return matches

# ─── Тест ───
if __name__ == "__main__":
    print("\n🧪 ТЕСТ: Матричный поиск v2 (вектор + режимы + отпечатки)")
    
    N = 100
    field = XP.zeros((N, N), dtype=XP.int32)
    
    # Паттерн — крестик 3x3
    pattern = XP.array([
        [0, 1, 0],
        [1, 1, 1],
        [0, 1, 0]
    ], dtype=XP.int32)
    
    # Вставляем в (40, 40)
    field[40:43, 40:43] = pattern
    # И ещё один в (70, 20) для проверки множественных находок
    field[70:73, 20:23] = pattern
    
    print(f"📐 Поле: {N}x{N}, Паттерн: 3x3 (крестик)")
    print(f"📍 Паттерны вставлены в (40, 40) и (70, 20)")
    
    # 1. Strict
    t0 = time.perf_counter()
    matches_strict = find_pattern_strict(field, pattern)
    t1 = time.perf_counter()
    print(f"\n✅ Strict: найдено {len(matches_strict)} совпадений за {(t1-t0)*1000:.2f} мс")
    print(f"   Координаты: {matches_strict}")
    
    # 2. Recall (с шумом)
    # Добавим шум в паттерн (одну единицу заменим на 0)
    pattern_noisy = pattern.copy()
    pattern_noisy[0, 1] = 0  # Ломаем верхнюю точку крестика
    t0 = time.perf_counter()
    matches_recall = find_pattern_recall(field, pattern_noisy, threshold=0.8)
    t1 = time.perf_counter()
    print(f"\n✅ Recall (с шумом): найдено {len(matches_recall)} совпадений за {(t1-t0)*1000:.2f} мс")
    print(f"   Координаты: {matches_recall}")
    
    # 3. Отпечаток (префильтр)
    # Характерная точка — центр крестика (1,1)
    t0 = time.perf_counter()
    matches_fp = find_pattern_with_fingerprint(field, pattern, fingerprint_coords=(1, 1))
    t1 = time.perf_counter()
    print(f"\n✅ Отпечаток (префильтр): найдено {len(matches_fp)} совпадений за {(t1-t0)*1000:.2f} мс")
    print(f"   Координаты: {matches_fp}")
    
    # 4. Сравнение: точка vs паттерн (оба вектором)
    t0 = time.perf_counter()
    point_matches = XP.where(field == 1)[0].get()
    t1 = time.perf_counter()
    print(f"\n🔍 Точка (вектор): найдено {len(point_matches)} единиц за {(t1-t0)*1000:.2f} мс")
    
    # 5. Честная проверка: паттерн 5x5 на поле 200x200
    N2 = 200
    field2 = XP.zeros((N2, N2), dtype=XP.int32)
    pattern2 = XP.ones((5, 5), dtype=XP.int32)  # Квадрат 5x5
    # Вставляем в (100, 50) и (20, 150)
    field2[100:105, 50:55] = pattern2
    field2[20:25, 150:155] = pattern2
    
    t0 = time.perf_counter()
    matches2 = find_pattern_strict(field2, pattern2)
    t1 = time.perf_counter()
    print(f"\n🧪 Паттерн 5x5 на поле 200x200: найдено {len(matches2)} за {(t1-t0)*1000:.2f} мс")
    print(f"   Координаты: {matches2}")