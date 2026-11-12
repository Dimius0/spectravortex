# test_gpu_parallelism_honest.py
# 🧪 Честный тест: 10 ядер в 10 streams vs последовательно.
# Без out.get() внутри цикла. С прогревом. Только время ядер.
# Запуск: python test_gpu_parallelism_honest.py [N_per_kernel] [k_list]
# Пример: python test_gpu_parallelism_honest.py 10000000 1,2,4,8,10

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
        for (int j = 0; j < iterations; j++) {
            v = (v * 1103515245 + 12345) & 0x7fffffff;
        }
        sum += v;
    }
    atomicAdd((unsigned long long*)out, (unsigned long long)sum);
}
"""

def get_busy_kernel():
    import cupy as cp
    return cp.RawKernel(KERNEL_SRC, 'busy_kernel')

# ─────────────────────────────────────────────────────────────
# Последовательное выполнение: k ядер в default stream
# БЕЗ out.get() внутри цикла. Только время ядер.
# ─────────────────────────────────────────────────────────────

def run_sequential(kernel, k, n_per_kernel, iterations):
    """k ядер последовательно. Без out.get() внутри. Только время ядер."""
    import cupy as cp
    cp.cuda.Stream.null.synchronize()

    # Подготовка данных (вне замера)
    data_list = []
    out_list = []
    for i in range(k):
        data = cp.arange(n_per_kernel, dtype=cp.int64) + i * n_per_kernel
        out = cp.zeros(1, dtype=cp.int64)
        data_list.append(data)
        out_list.append(out)
    cp.cuda.Stream.null.synchronize()

    start = time.time()
    for i in range(k):
        block = 256
        grid = (n_per_kernel + block - 1) // block
        grid = min(grid, 1024)
        kernel((grid,), (block,), (data_list[i], out_list[i], n_per_kernel, iterations))
    cp.cuda.Stream.null.synchronize()
    elapsed = time.time() - start

    # Собираем результаты ПОСЛЕ замера
    results = [int(out_list[i].get()[0]) for i in range(k)]

    # Освобождаем
    for d in data_list:
        del d
    for o in out_list:
        del o
    cp.get_default_memory_pool().free_all_blocks()

    return results, elapsed

# ─────────────────────────────────────────────────────────────
# Параллельное выполнение: k ядер в k streams
# БЕЗ out.get() внутри цикла. Только время ядер.
# ─────────────────────────────────────────────────────────────

def run_streams(kernel, k, n_per_kernel, iterations):
    """k ядер в k streams. Без out.get() внутри. Только время ядер."""
    import cupy as cp
    cp.cuda.Stream.null.synchronize()

    streams = [cp.cuda.Stream() for _ in range(k)]
    data_list = []
    out_list = []
    for i in range(k):
        data = cp.arange(n_per_kernel, dtype=cp.int64) + i * n_per_kernel
        out = cp.zeros(1, dtype=cp.int64)
        data_list.append(data)
        out_list.append(out)
    cp.cuda.Stream.null.synchronize()

    start = time.time()
    for i in range(k):
        with streams[i]:
            block = 256
            grid = (n_per_kernel + block - 1) // block
            grid = min(grid, 1024)
            kernel((grid,), (block,), (data_list[i], out_list[i], n_per_kernel, iterations))
    cp.cuda.Stream.null.synchronize()
    elapsed = time.time() - start

    # Собираем результаты ПОСЛЕ замера
    results = [int(out_list[i].get()[0]) for i in range(k)]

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
    iterations = 100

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
    print(f"📋 Честный замер: без out.get() внутри цикла. Только время ядер.")

    # Компиляция и прогрев
    print(f"\n🔧 Компиляция ядра...")
    t0 = time.time()
    kernel = get_busy_kernel()
    print(f"   Готово за {time.time() - t0:.3f} сек")

    # Прогрев (один прогон, не в замере)
    print(f"🔥 Прогрев...")
    _ = run_sequential(kernel, 1, min(N_per_kernel, 1_000_000), iterations)
    print(f"   Готово")

    print(f"\n📊 Честный тест: k ядер по {N_per_kernel:,} элементов")
    print(f"   {'k':>4} | {'послед.':>10} | {'streams':>10} | {'ускорение':>10}")
    print(f"   {'-'*4}-+-{'-'*10}-+-{'-'*10}-+-{'-'*10}")

    results_seq = {}
    results_str = {}

    for k in k_list:
        # Последовательно (честно)
        _, t_seq = run_sequential(kernel, k, N_per_kernel, iterations)
        # Параллельно (честно)
        _, t_str = run_streams(kernel, k, N_per_kernel, iterations)
        speedup = t_seq / t_str if t_str > 0 else 0
        results_seq[k] = t_seq
        results_str[k] = t_str
        print(f"   {k:>4} | {t_seq:>10.4f} | {t_str:>10.4f} | {speedup:>9.2f}×")

    # Анализ
    print(f"\n📊 ИТОГ (честно):")
    print(f"   Если ускорение ~×1.0 — CUDA не параллелит k ядер на этом GPU.")
    print(f"   Если ускорение ~×k — CUDA параллелит k ядер на k SM.")
    print(f"   Если ускорение между — CUDA параллелит частично (overhead, ресурсы).")
    print(f"   P106-100 имеет 10 SM. Для k=10 нужно 10 SM. Впритык.")

    # Проверка: время streams для k=10 vs k=1
    if 1 in results_str and 10 in results_str:
        t1 = results_str[1]
        t10 = results_str[10]
        if t10 > 0:
            print(f"\n   Streams k=10 / k=1: {t10/t1:.2f}×")
            if t10 / t1 < 2:
                print(f"   → CUDA параллелит k=10 почти так же, как k=1 (хорошо)")
            elif t10 / t1 < 5:
                print(f"   → CUDA параллелит k=10 частично (overhead)")
            else:
                print(f"   → CUDA не параллелит k=10 (последовательно)")

if __name__ == '__main__':
    main()
    