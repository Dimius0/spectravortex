import numpy as np
import time

try:
    import cupy as cp
    XP = cp
    print("🖥️ Используем GPU (cupy)")
except ImportError:
    XP = np
    print("🖥️ Используем CPU (numpy)")

def find_pattern(field, pattern):
    """
    Ищет pattern в field.
    Возвращает список координат (y, x), где pattern совпал.
    """
    h, w = field.shape
    ph, pw = pattern.shape
    
    # Если паттерн 1x1 — это просто поиск точки
    if ph == 1 and pw == 1:
        target = pattern[0, 0]
        # cp.where находит все совпадения сразу
        ys, xs = XP.where(field == target)
        return list(zip(ys.get() if hasattr(ys, 'get') else ys, 
                        xs.get() if hasattr(xs, 'get') else xs))
    
    # Если паттерн больше — это корреляция (свёртка)
    # Для простоты используем скользящее окно и сравнение
    # (в реальности лучше использовать cp.correlate2d, но тут для наглядности)
    matches = []
    for y in range(h - ph + 1):
        for x in range(w - pw + 1):
            window = field[y:y+ph, x:x+pw]
            if XP.all(window == pattern):
                matches.append((y, x))
    return matches

# ─── Тест ───
if __name__ == "__main__":
    print("\n🧪 ТЕСТ: Матричный поиск (Миланин метод)")
    
    # 1. Поле 100x100, заполненное нулями
    N = 100
    field = XP.zeros((N, N), dtype=XP.int32)
    
    # 2. Ставим "метку" (паттерн 3x3) в случайное место
    # Например, паттерн — это крестик
    pattern = XP.array([
        [0, 1, 0],
        [1, 1, 1],
        [0, 1, 0]
    ], dtype=XP.int32)
    
    # Ставим его в (40, 40)
    field[40:43, 40:43] = pattern
    
    print(f"📐 Поле: {N}x{N}, Паттерн: 3x3 (крестик)")
    print(f"📍 Паттерн вставлен в (40, 40)")
    
    # 3. Ищем паттерн
    t0 = time.perf_counter()
    matches = find_pattern(field, pattern)
    t1 = time.perf_counter()
    
    print(f"✅ Найдено совпадений: {len(matches)}")
    print(f"📍 Координаты: {matches}")
    print(f"⏱️ Время: {(t1-t0)*1000:.2f} мс")
    
    # 4. Проверка: поиск одной точки (для сравнения)
    t0 = time.perf_counter()
    point_matches = find_pattern(field, XP.array([[1]]))
    t1 = time.perf_counter()
    print(f"\n🔍 Поиск одной точки (единицы): найдено {len(point_matches)}")
    print(f"⏱️ Время: {(t1-t0)*1000:.2f} мс")