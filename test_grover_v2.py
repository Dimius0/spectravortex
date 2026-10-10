# test_grover_v2.py
# 🚀 Grover v2: вычитание + БПФ

import numpy as np
import time


def grover_subtract(data, target):
    """Вычитание: data - target."""
    data_arr = np.asarray(data, dtype=np.float32)
    target_arr = np.asarray(target, dtype=np.float32)
    
    if len(target_arr) == 1:
        # Ищем одно значение
        diff = data_arr - target_arr[0]
        idx = np.where(diff == 0)[0]
        return idx[0] if len(idx) > 0 else None
    
    # Ищем фрагмент
    n = len(data_arr)
    m = len(target_arr)
    for i in range(n - m + 1):
        if np.allclose(data_arr[i:i+m], target_arr):
            return i
    return None


def grover_fft(data, target):
    """БПФ: кросс-спектр."""
    data_arr = np.asarray(data, dtype=np.float32)
    
    if isinstance(target, (int, float)):
        # Одно значение — ищем через равенство
        idx = np.where(data_arr == target)[0]
        return idx[0] if len(idx) > 0 else None
    
    target_arr = np.asarray(target, dtype=np.float32)
    n = len(data_arr)
    m = len(target_arr)
    
    # Паддинг target до n
    target_padded = np.zeros(n, dtype=np.float32)
    target_padded[:m] = target_arr
    
    # БПФ
    f_data = np.fft.fft(data_arr)
    f_target = np.fft.fft(target_padded)
    
    # Кросс-корреляция
    cross = f_data * np.conj(f_target)
    corr = np.fft.ifft(cross).real
    
    # Максимум
    return int(np.argmax(corr))


def run_test(n, target_val, seed=42):
    np.random.seed(seed)
    data = np.arange(n, dtype=np.float32)
    
    print(f"N={n:>9}, target={target_val}:")
    
    # Вычитание
    t0 = time.time()
    idx1 = grover_subtract(data, [target_val])
    t1 = time.time() - t0
    
    # БПФ
    t0 = time.time()
    idx2 = grover_fft(data, target_val)
    t2 = time.time() - t0
    
    print(f"  subtract: {t1:>8.5f} сек, idx={idx1}")
    print(f"  fft:      {t2:>8.5f} сек, idx={idx2}")


if __name__ == "__main__":
    print("=" * 60)
    print("🚀 Grover v2: вычитание vs БПФ")
    print("=" * 60)
    
    for n in [1000, 10000, 100000, 1000000]:
        run_test(n, n - 1)