import numpy as np
import time
import random

try:
    import cupy as cp
    XP = cp
    print("🖥️ Используем GPU (cupy)")
except ImportError:
    XP = np
    print("🖥️ Используем CPU (numpy)")

def find_pattern_desant(field, pattern, num_landing_points=10):
    """
    Метод «десантирования и расширения плацдарма».
    
    1. Выбираем характерные точки паттерна (десант).
    2. Ищем эти точки в поле через cp.where (дешёвый взгляд).
    3. Для каждого кандидата проверяем окно (дорогой взгляд).
    """
    h, w = field.shape
    ph, pw = pattern.shape
    
    # ── Шаг 1: Выбор точек десантирования ──
    # Берём точки, где pattern != 0, и стараемся выбрать самые «редкие»
    # (чтобы было меньше кандидатов). Для простоты берём углы и центр.
    candidates = []
    
    # Углы паттерна (если они не нулевые)
    corners = [(0, 0), (0, pw-1), (ph-1, 0), (ph-1, pw-1)]
    for (cy, cx) in corners:
        if pattern[cy, cx] != 0:
            candidates.append((cy, cx))
    
    # Центр (если не нулевой)
    center = (ph // 2, pw // 2)
    if pattern[center[0], center[1]] != 0:
        candidates.append(center)
    
    # Если углы и центр нулевые — берём любые ненулевые точки
    if not candidates:
        for y in range(ph):
            for x in range(pw):
                if pattern[y, x] != 0:
                    candidates.append((y, x))
    
    # Берём не более num_landing_points точек
    candidates = candidates[:num_landing_points]
    
    # ── Шаг 2: Десантирование (поиск точек в поле) ──
    landing_points = []
    for (cy, cx) in candidates:
        val = pattern[cy, cx]
        # Ищем все вхождения этой точки в поле
        ys, xs = XP.where(field == val)
        ys = ys.get() if hasattr(ys, 'get') else ys
        xs = xs.get() if hasattr(xs, 'get') else xs
        
        # Для каждой найденной точки вычисляем потенциальный (y0, x0) окна
        for y_c, x_c in zip(ys, xs):
            y0 = y_c - cy
            x0 = x_c - cx
            # Проверяем границы
            if y0 >= 0 and x0 >= 0 and y0 + ph <= h and x0 + pw <= w:
                landing_points.append((y0, x0))
    
    # Убираем дубликаты (один и тот же угол мог быть найден с разных точек)
    landing_points = list(set(landing_points))
    
    # ── Шаг 3: Расширение плацдарма (проверка кандидатов) ──
    matches = []
    for (y0, x0) in landing_points:
        window = field[y0:y0+ph, x0:x0+pw]
        if XP.all(window == pattern):
            matches.append((y0, x0))
    
    return matches

def find_pattern_strict(field, pattern):
    """Для сравнения: строгий перебор всех окон."""
    from numpy.lib.stride_tricks import sliding_window_view
    windows = sliding_window_view(field, pattern.shape)
    matches = XP.all(windows == pattern, axis=(-2, -1))
    ys, xs = XP.where(matches)
    return list(zip(
        ys.get() if hasattr(ys, 'get') else ys,
        xs.get() if hasattr(xs, 'get') else xs
    ))

# ─── Тест ───
if __name__ == "__main__":
    print("\n🧪 ТЕСТ: Матричный поиск v3 (десантирование + плацдарм)")
    
    # Большое поле (2000x2000)
    N = 2000
    field = XP.zeros((N, N), dtype=XP.int32)
    
    # Паттерн 10x10 (квадрат с рамкой и крестом)
    pattern = XP.zeros((10, 10), dtype=XP.int32)
    pattern[0, :] = 1; pattern[-1, :] = 1
    pattern[:, 0] = 1; pattern[:, -1] = 1
    pattern[4:6, :] = 1  # горизонтальная линия
    pattern[:, 4:6] = 1  # вертикальная линия
    
    # Вставляем два паттерна в поле
    # (100, 200) и (1500, 800)
    field[100:110, 200:210] = pattern
    field[1500:1510, 800:810] = pattern
    
    print(f"📐 Поле: {N}x{N}, Паттерн: 10x10 (рамка + крест)")
    print(f"📍 Паттерны вставлены в (100, 200) и (1500, 800)")
    
    # 1. Десантирование
    t0 = time.perf_counter()
    matches_desant = find_pattern_desant(field, pattern)
    t1 = time.perf_counter()
    print(f"\n✅ Десантирование: найдено {len(matches_desant)} совпадений за {(t1-t0)*1000:.2f} мс")
    print(f"   Координаты: {matches_desant}")
    
    # 2. Strict (для сравнения)
    t0 = time.perf_counter()
    matches_strict = find_pattern_strict(field, pattern)
    t1 = time.perf_counter()
    print(f"\n✅ Strict: найдено {len(matches_strict)} совпадений за {(t1-t0)*1000:.2f} мс")
    print(f"   Координаты: {matches_strict[:5]}{'...' if len(matches_strict) > 5 else ''}")
    
    # 3. Сравнение честно
    print(f"\n📊 Сравнение:")
    print(f"   Десантирование: {len(matches_desant)} за {t1-t0:.4f} с")
    print(f"   Strict:          {len(matches_strict)} за {t1-t0:.4f} с")