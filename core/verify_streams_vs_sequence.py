# core/verify_streams_vs_sequence.py
# 🧪 Проверка: последовательность vs стримы на ТЯЖЁЛОМ кернеле.
# Тот же sum_kernel, что в tees_profiler_v34 (heavy=10000 — внутренний цикл).
# Отвечает на вопрос: реальное перекрытие SM или конвейеризация накладок?

import cupy as cp
import time

# ─── Тяжёлый кернел (тот же, что в профилировщике v3.4) ───
_sum_kernel = cp.RawKernel(r"""
extern "C" __global__
void sum_kernel(const int* data, long long* out, int n, int heavy) {
    int idx = blockIdx.x * blockDim.x + threadIdx.x;
    int stride = gridDim.x * blockDim.x;
    long long s = 0;
    for (int i = idx; i < n; i += stride) {
        int v = data[i];
        for (int j = 0; j < heavy; ++j) v = v * 1103515245 + 12345;
        s += v;
    }
    if (threadIdx.x == 0 && blockIdx.x == 0) out[0] += s;
}
""", 'sum_kernel')


def heavy_kernel(stream, data, out, n, heavy=10_000):
    """Один запуск sum_kernel в stream. data/out — предвыделены снаружи."""
    block = 256
    grid = min((n + block - 1) // block, 1024)
    with stream:
        _sum_kernel((grid,), (block,), (data, out, n, heavy))


# ─── Сценарий 1: последовательно, sync после каждого ───
def run_sequence(n, k, heavy=10_000, repeats=5):
    times = []
    data = cp.arange(n, dtype=cp.int32)
    out = cp.zeros(1, dtype=cp.int64)
    cp.cuda.runtime.deviceSynchronize()  # прогрев
    for _ in range(repeats):
        start = time.perf_counter()
        for _ in range(k):
            stream = cp.cuda.Stream()
            heavy_kernel(stream, data, out, n, heavy)
            stream.synchronize()
        end = time.perf_counter()
        times.append(end - start)
    del data, out
    cp.get_default_memory_pool().free_all_blocks()
    return sum(times) / len(times)


# ─── Сценарий 2: в стримах, sync только в конце ───
def run_streams(n, k, heavy=10_000, repeats=5):
    times = []
    data = cp.arange(n, dtype=cp.int32)
    out = cp.zeros(1, dtype=cp.int64)
    streams = [cp.cuda.Stream() for _ in range(k)]
    cp.cuda.runtime.deviceSynchronize()  # прогрев
    for _ in range(repeats):
        start = time.perf_counter()
        for i in range(k):
            heavy_kernel(streams[i], data, out, n, heavy)
        for s in streams:
            s.synchronize()
        end = time.perf_counter()
        times.append(end - start)
    del data, out, streams
    cp.get_default_memory_pool().free_all_blocks()
    return sum(times) / len(times)


if __name__ == "__main__":
    n = 2_000_000
    k = 2
    heavy = 10_000
    repeats = 5

    print(f"🧪 Тест: n={n}, k={k}, heavy={heavy}, repeats={repeats}")
    print("   Сценарий 1: последовательные запуски (sync после каждого)")
    print("   Сценарий 2: стримы (sync только в конце)")

    t_seq = run_sequence(n, k, heavy, repeats)
    t_str = run_streams(n, k, heavy, repeats)

    ratio = t_str / t_seq
    speedup = t_seq / t_str

    print("\n📊 Результаты:")
    print(f"   Время последовательности: {t_seq:.6f} сек")
    print(f"   Время стримов:           {t_str:.6f} сек")
    print(f"   ratio (streams/seq):     {ratio:.3f}")
    print(f"   speedup (seq/streams):   {speedup:.3f}x")

    if ratio >= 0.95:
        print("\n⚠️ Вывод: реального перекрытия нет. Задачи идут последовательно.")
        print("   SM карты забиты одним кернелом, второй ждёт.")
    elif ratio > 0.7:
        print("\n💡 Вывод: выигрыш есть, но это скорее конвейеризация запусков.")
        print("   Перекрытия SM почти нет, выигрыш — в экономии накладных расходов.")
    else:
        print("\n🎉 Вывод: есть реальное перекрытие задач (конкурентность стримов).")
        print("   Карта способна выполнять несколько тяжёлых кернелов одновременно.")