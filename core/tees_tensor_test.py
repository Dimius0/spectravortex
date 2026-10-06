# core/tees_tensor_test.py
# 🧪 Тест: тензорное сжатие фрактала
#
# Проверяем: есть ли потери при сжатии?

import numpy as np
import sys
sys.path.insert(0, '.')

from core.tees_fractal_image import FractalImage


def fractal_to_matrix(img: FractalImage) -> np.ndarray:
    """Превращаем фрактал в матрицу для теста."""
    # Берём все уровни
    all_vortices = []
    for level_num, level in img.levels.items():
        vortex = level.get('vortex', b'')
        if vortex:
            # Превращаем bytes в массив чисел
            arr = np.frombuffer(vortex[:256], dtype=np.uint8).astype(np.float32)
            all_vortices.append(arr)
    
    if not all_vortices:
        return np.zeros((16, 16), dtype=np.float32)
    
    # Собираем в матрицу
    # Каждый уровень — строка
    # Дополняем до одинаковой длины
    max_len = max(len(v) for v in all_vortices)
    matrix = np.zeros((len(all_vortices), max_len), dtype=np.float32)
    for i, v in enumerate(all_vortices):
        matrix[i, :len(v)] = v
    
    return matrix


def mps_compress(matrix: np.ndarray, chi: int) -> np.ndarray:
    """
    Сжимаем матрицу через MPS (Matrix Product State).
    
    Простая реализация: SVD по строкам.
    """
    n_rows, n_cols = matrix.shape
    
    if chi >= min(n_rows, n_cols):
        # chi большой — сжатия нет. Возвращаем как есть.
        return matrix.copy()
    
    # SVD всей матрицы
    U, S, Vt = np.linalg.svd(matrix, full_matrices=False)
    
    # Усекаем до chi
    k = min(chi, len(S))
    U_k = U[:, :k]
    S_k = S[:k]
    Vt_k = Vt[:k, :]
    
    # Восстанавливаем
    compressed = U_k @ np.diag(S_k) @ Vt_k
    
    return compressed


def test_fractal_compression():
    """Тест: сжатие фрактала через MPS."""
    print("=" * 60)
    print("🧪 ТЕСТ: Тензорное сжатие фрактала")
    print("=" * 60)
    
    # Тестовые тексты
    texts = [
        "Привет, мир!",
        "Мама мыла раму.",
        "Это предложение средней длины для теста.",
        "Длинный текст. Он содержит несколько предложений. Разной длины. И разной структуры.",
        "Совсем другой текст про кота.",
    ]
    
    # Разные chi
    chi_values = [2, 4, 8, 16, 32]
    
    for text in texts:
        print(f"\n📝 Текст: '{text[:50]}...'")
        
        # Строим фрактал
        img = FractalImage(text)
        matrix = fractal_to_matrix(img)
        
        print(f"  Матрица: {matrix.shape} = {matrix.size} элементов")
        print(f"  Энергия: {np.sum(matrix ** 2):.2f}")
        
        # Сжимаем с разными chi
        for chi in chi_values:
            compressed = mps_compress(matrix, chi)
            
            # Считаем потери
            diff = matrix - compressed
            mse = float(np.mean(diff ** 2))
            max_err = float(np.max(np.abs(diff)))
            
            # Размер сжатия
            original_size = matrix.size
            compressed_size = matrix.shape[0] * chi + chi * matrix.shape[1]
            ratio = original_size / max(compressed_size, 1)
            
            # Точность
            if mse < 1e-10:
                accuracy = "БЕЗ ПОТЕРЬ"
            elif mse < 1e-6:
                accuracy = "почти без потерь"
            elif mse < 1e-3:
                accuracy = "малые потери"
            else:
                accuracy = "БОЛЬШИЕ ПОТЕРИ"
            
            print(f"  chi={chi:>3}: сжатие ×{ratio:.2f}, MSE={mse:.6f}, max_err={max_err:.6f} — {accuracy}")


if __name__ == "__main__":
    test_fractal_compression()