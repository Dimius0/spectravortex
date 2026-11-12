# test_gpu_parallelism_limits.py
# 🧪 Предел параллелизма P106-100: 10 ядер в 10 streams vs последовательно.
# Искусственная нагрузка (цикл с задержкой), не cp.where.
# Запуск: python test_gpu_parallelism_limits.py [N_per_kernel] [k_list]
# Пример: python test_gpu_parallelism_limits.py 10000000 1,2,4,8,10

import time
import sys
import os

# ─────────────────────────────────────────────────────────────
# Ядро с искусственной нагрузкой (RawKernel)
# ─────────────────────────────────────────────────────────────

KERNEL_SRC = r"""
extern "C" __global__
void busy_kernel(const long long* data, long long* out, int n, int iterations) {
    int idx = blockIdx.x * blockDim.x + threadIdx.x;
    int stride = gridDim.x * blockDim.x;
    long long sum = 0;
    for (int i = idx; i < n; i += stride) {
        long long v = data[i];
        // Искусственная нагрузка: цикл с зависимостью
        for (int j = 0; j < iterations; j++) {
            v = (v * 1103515245 + 12345) & 0x7fffffff;
        }
        sum += v;
    }
    // Атомарно суммируем (чтобы не оптимизировалось)
    atomicAdd((unsigned long long*)out, (unsigned long long)sum);
}
"""

def get_busy_kernel():
    """Компилирует ядро (один раз)."""
    import cupy as cp
    return cp.RawKernel(KERNEL_SRC, 'busy_kernel')

# ─────────────────────────────────────────────────────────────
# Последовательное выполнение: k ядер в default stream
# ─────────────────────────────────────────────────────────────

def run_sequential(kernel, k, n_per_kernel, iterations):
    """k ядер последовательно в default stream."""
    import cupy as cp
    cp.cuda.Stream.null.synchronize()
    start = time.time()

    results = []
    for i in range(k):
        data = cp.arange(n_per_kernel, dtype=cp.int64) + i * n_per_kernel
        out = cp.zeros(1, dtype=cp.int64)
        block = 256
        grid = (n_per_kernel + block - 1) // block
        # Ограничиваем grid, чтобы не было слишком много блоков
        grid = min(grid, 1024)
        kernel((grid,), (block,), (data, out, n_per_kernel, iterations))
        results.append(int(out.get()[0]))
        del data, out

    cp.cuda.Stream.null.synchronize()
    elapsed = time.time() - start
    return results, elapsed

# ─────────────────────────────────────────────────────────────
# Параллельное выполнение: k ядер в k streams
# ─────────────────────────────────────────────────────────────

def run_streams(kernel, k, n_per_kernel, iterations):
    """k ядер в k streams (CUDA сам распределит по SM)."""
    import cupy as cp
    cp.cuda.Stream.null.synchronize()

    streams = [cp.cuda.Stream() for _ in range(k)]
    results = [None] * k
    data_list = []
    out_list = []

    # Подготовка данных (вне замера)
    for i in range(k):
        data = cp.arange(n_per_kernel, dtype=cp.int64) + i * n_per_kernel
        out = cp.zeros(1, dtype=cp.int64)
        data_list.append(data)
        out_list.append(out)

    cp.cuda.Stream.null.synchronize()
    start = time.time()

    # Запуск k ядер в k streams
    for i in range(k):
        with streams[i]:
            block = 256
            grid = (n_per_kernel + block - 1) // block
            grid = min(grid, 1024)
            kernel((grid,), (block,), (data_list[i], out_list[i], n_per_kernel, iterations))

    # Ждём все streams
    cp.cuda.Stream.null.synchronize()
    elapsed = time.time() - start

    for i in range(k):
        results[i] = int(out_list[i].get()[0])

    # Освобождаем
    for d in data_list:
        del d
    for o in out_list:
        del o
    cp.get_default_memory_pool().free_all_blocks()

    return results, elapsed

# ─────────────────────────────────────────────────────────────
# Основной тест
# ─────────────────────────────────────────────────────────────

def main():
    N_per_kernel = int(sys.argv[1]) if len(sys.argv) > 1 else 10_000_000
    k_list = [int(x) for x in sys.argv[2].split(',')] if len(sys.argv) > 2 else [1, 2, 4, 8, 10]
    iterations = 100  # искусственная нагрузка на элемент

    print(f"🖥️  CPU: {os.cpu_count()} ядер")
    try:
        import psutil
        print(f"💾 RAM: {psutil.virtual_memory().total / 1024**3:.1f} GB, свободно {psutil.virtual_memory().available / 1024**3:.1f} GB")
    except Exception:
        pass

    try:
        import cupy as cp
        props = cp.cuda.runtime.getDeviceProperties(0)
        name = props['name']
        if isinstance(name, bytes):
            name = name.decode()
        print(f"🎮 GPU: cupy {cp.__version__}, {name}")
        print(f"   SM (CUDA-ядер): {props['multiProcessorCount']}")
        free, total = cp.cuda.runtime.memGetInfo()
        print(f"   VRAM: свободно {free / 1024**3:.1f} GB, всего {total / 1024**3:.1f} GB")
    except ImportError:
        print("❌ cupy недоступен")
        return

    print(f"\n📋 N_per_kernel: {N_per_kernel:,}")
    print(f"📋 iterations: {iterations}")
    print(f"📋 k: {k_list}")
    print(f"📋 Искусственная нагрузка: цикл с зависимостью (не cp.where)")

    # Компилируем ядро
    print(f"\n🔧 Компиляция ядра...")
    t0 = time.time()
    kernel = get_busy_kernel()
    print(f"   Готово за {time.time() - t0:.3f} сек")

    print(f"\n📊 Искусственная нагрузка: k ядер по {N_per_kernel:,} элементов")
    print(f"   {'k':>4} | {'послед.':>10} | {'streams':>10} | {'ускорение':>10} | {'нагрузка':>10}")
    print(f"   {'-'*4}-+-{'-'*10}-+-{'-'*10}-+-{'-'*10}-+-{'-'*10}")

    for k in k_list:
        # Последовательно
        _, t_seq = run_sequential(kernel, k, N_per_kernel, iterations)
        # Параллельно (streams)
        _, t_str = run_streams(kernel, k, N_per_kernel, iterations)
        speedup = t_seq / t_str if t_str > 0 else 0
        # Нагрузка = сколько "работы" сделано (не строго, но для сравнения)
        load = f"{k}×{N_per_kernel//1000}K"
        print(f"   {k:>4} | {t_seq:>10.3f} | {t_str:>10.3f} | {speedup:>9.2f}× | {load:>10}")

    print(f"\n📊 ИТОГ (честно):")
    print(f"   Если ускорение ~×1.0 — CUDA не параллелит k ядер на этом GPU.")
    print(f"   Если ускорение ~×k — CUDA параллелит k ядер на k SM.")
    print(f"   Если ускорение между — CUDA параллелит частично (overhead, ресурсы).")
    print(f"   P106-100 имеет 10 SM. Для k=10 нужно 10 SM. Впритык.")
    print(f"   Если k=10 даёт ×10 — значит CUDA может. Если нет — не может.")

if __name__ == '__main__':
    main()