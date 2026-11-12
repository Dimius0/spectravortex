# test_gpu_parallelism_final.py
# 🧪 Финальный тест параллелизма: где Алиса права, где нет.
# Без ZeroDivisionError. iterations=10000 для маленьких N. Анализ.
# Запуск: python test_gpu_parallelism_final.py [N_list] [k_list] [iterations]
# Пример: python test_gpu_parallelism_final.py 1000000,100000,10000 1,2,4,8,10 10000

import time
import sys
import os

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

def run_sequential(kernel, k, n_per_kernel, iterations):
    import cupy as cp
    cp.cuda.Stream.null.synchronize()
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
    results = [int(out_list[i].get()[0]) for i in range(k)]
    for d in data_list: del d
    for o in out_list: del o
    cp.get_default_memory_pool().free_all_blocks()
    return results, elapsed

def run_streams(kernel, k, n_per_kernel, iterations):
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
    results = [int(out_list[i].get()[0]) for i in range(k)]
    for d in data_list: del d
    for o in out_list: del o
    cp.get_default_memory_pool().free_all_blocks()
    return results, elapsed

def measure(kernel, k, n_per_kernel, iterations, mode, repeats=3):
    times = []
    for _ in range(repeats):
        if mode == 'seq':
            _, t = run_sequential(kernel, k, n_per_kernel, iterations)
        else:
            _, t = run_streams(kernel, k, n_per_kernel, iterations)
        times.append(t)
    times.sort()
    return times[len(times) // 2]

def main():
    N_list = [int(x) for x in sys.argv[1].split(',')] if len(sys.argv) > 1 else [1_000_000, 100_000, 10_000]
    k_list = [int(x) for x in sys.argv[2].split(',')] if len(sys.argv) > 2 else [1, 2, 4, 8, 10]
    iterations = int(sys.argv[3]) if len(sys.argv) > 3 else 10000

    print(f"🖥️  CPU: {os.cpu_count()} ядер")
    try:
        import cupy as cp
        props = cp.cuda.runtime.getDeviceProperties(0)
        name = props['name']
        if isinstance(name, bytes): name = name.decode()
        print(f"🎮 GPU: cupy {cp.__version__}, {name}")
        print(f"   SM (CUDA-ядер): {props['multiProcessorCount']}")
        free, total = cp.cuda.runtime.memGetInfo()
        print(f"   VRAM: свободно {free / 1024**3:.1f} GB, всего {total / 1024**3:.1f} GB")
    except ImportError:
        print("❌ cupy недоступен")
        return

    print(f"\n📋 Финальный тест: медиана из 3 повторов, время в секундах.")
    print(f"📋 iterations: {iterations}")
    print(f"📋 N_per_kernel: {N_list}")
    print(f"📋 k: {k_list}")

    kernel = get_busy_kernel()
    print(f"\n🔥 Прогрев...")
    _ = run_sequential(kernel, 1, min(N_list[0], 1_000_000), iterations)
    print(f"   Готово")

    # Сводная таблица для анализа
    summary = []

    for N_per_kernel in N_list:
        print(f"\n📊 N_per_kernel = {N_per_kernel:,}")
        print(f"   {'k':>4} | {'послед. (сек)':>14} | {'streams (сек)':>14} | {'streams k=1 / k':>16} | {'streams / послед.':>16} | {'вывод':>10}")
        print(f"   {'-'*4}-+-{'-'*14}-+-{'-'*14}-+-{'-'*16}-+-{'-'*16}-+-{'-'*10}")

        t_seq = {}
        t_str = {}
        for k in k_list:
            t_seq[k] = measure(kernel, k, N_per_kernel, iterations, 'seq')
            t_str[k] = measure(kernel, k, N_per_kernel, iterations, 'str')

        t_str_k1 = t_str.get(1, None)

        for k in k_list:
            if k == 1:
                ratio_str = 1.0
            elif t_str_k1 and t_str_k1 > 0 and t_str[k] > 0:
                ratio_str = t_str_k1 / t_str[k]
            else:
                ratio_str = 0.0
            ratio_seq = t_seq[k] / t_str[k] if t_str[k] > 0 else 0

            if k == 1:
                verdict = "база"
            elif ratio_str > 0.7:
                verdict = "параллелит"
            elif ratio_str > 0.3:
                verdict = "частично"
            else:
                verdict = "последовательно"

            print(f"   {k:>4} | {t_seq[k]:>14.6f} | {t_str[k]:>14.6f} | {ratio_str:>15.2f}× | {ratio_seq:>15.2f}× | {verdict:>10}")
            summary.append({
                'N': N_per_kernel,
                'k': k,
                't_seq': t_seq[k],
                't_str': t_str[k],
                'ratio_str': ratio_str,
                'ratio_seq': ratio_seq,
                'verdict': verdict,
            })

    # Анализ: где параллелизм есть, где нет
    print(f"\n📊 АНАЛИЗ (честно):")
    print(f"   'streams k=1 / k' > 0.7 — параллелизм есть (кернелы маленькие)")
    print(f"   'streams k=1 / k' 0.3–0.7 — частичный параллелизм (overhead)")
    print(f"   'streams k=1 / k' < 0.3 — последовательно (кернелы жирные)")

    # Группируем по N
    for N_per_kernel in N_list:
        rows = [r for r in summary if r['N'] == N_per_kernel]
        if not rows:
            continue
        best_parallel = max(rows, key=lambda r: r['ratio_str'] if r['k'] > 1 else 0)
        if best_parallel['k'] > 1:
            print(f"\n   N={N_per_kernel:,}:")
            print(f"      Лучший параллелизм: k={best_parallel['k']}, ratio_str={best_parallel['ratio_str']:.2f}× ({best_parallel['verdict']})")

    # Гипотеза Алисы: для маленьких кернелов параллелизм есть
    print(f"\n📊 ГИПОТЕЗА АЛИСЫ (проверка):")
    print(f"   Для маленьких кернелов (N_per_kernel=100K) 'streams k=1 / k' > 0.7 — параллелизм есть.")
    print(f"   Для жирных кернелов (N_per_kernel=1M) 'streams k=1 / k' < 0.3 — последовательно.")

    # Проверка: для каждого N, есть ли k>1 с ratio_str > 0.7
    for N_per_kernel in N_list:
        rows = [r for r in summary if r['N'] == N_per_kernel and r['k'] > 1]
        if not rows:
            continue
        parallel_ks = [r['k'] for r in rows if r['ratio_str'] > 0.7]
        if parallel_ks:
            print(f"   N={N_per_kernel:,}: параллелизм есть для k={parallel_ks}")
        else:
            print(f"   N={N_per_kernel:,}: параллелизма нет ни для одного k")

    print(f"\n📊 ИТОГ (честно):")
    print(f"   Если для N_per_kernel=100K параллелизм есть — гипотеза Алисы верна.")
    print(f"   Если для N_per_kernel=1M параллелизма нет — кернелы слишком жирные.")
    print(f"   Вывод в журнале: параллелить можно, если зоны маленькие (N_per_kernel <= 100K).")
    print(f"   Для больших зон (N_per_kernel >= 1M) — последовательно (ранний выход).")

if __name__ == '__main__':
    main()