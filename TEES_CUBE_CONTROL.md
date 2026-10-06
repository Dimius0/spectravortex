# TEES: Управление кубами

Дата: 2026-09-21
Статус: Черновик
Авторы: Dimius0, DeepSeek

## Четыре уровня управления

Управление кубами — на четырёх уровнях.

### Уровень 1: Лес — `forest_server.py`

Что делает:
- Задаёт `TEES_QUBITS_PER_CORE` через переменную окружения.
- Создаёт `Beacon`.
- Создаёт `TeesCluster` с нужным `qubits_per_core`.

Код:
```python
qubits_per_core = int(os.environ.get('TEES_QUBITS_PER_CORE', '10000'))
beacon.cluster = TeesCluster(beacon=beacon, qubits_per_core=qubits_per_core)

Что даёт:

Сколько кубов на узел.

Масштаб сети.

Уровень 2: Маяк — tees_beacon_tees.py
Что делает:

Создаёт TeesCluster с qubits_per_core.

Создаёт AstroModule.

Код:

python
self.cluster = TeesCluster(beacon=self, qubits_per_core=7500)
self.astronomer = AstroModule(self)
Что даёт:

Сколько кубов в кластере.

Связь с звёздочётом.

Уровень 3: Звёздочёт — tees_astronomer.py
Что делает:

Выбирает метод: vortex, cluster, field.

Задаёт agents_percent для TSP.

Вызывает solve_tsp_massive_parallel.

Код:

python
if n_cities > 100:
    optimal_percent = self.cluster.adaptive.get_optimal_percent(n_cities, current_coh=self.beacon.glow)
    result = self.cluster.solve_tsp_massive_parallel(cities, agents_percent=optimal_percent)
Что даёт:

Какой процент агентов использовать.

Какой метод выбрать.

Уровень 4: Кластер — tees_cluster.py
Что делает:

QUBITS_PER_CORE — базовое число.

_init_qubits — пропорция TSP/Grover/Qubit.

solve_tsp_massive_parallel — как решать.

AdaptiveAgents — адаптив.

Код:

python
QUBITS_PER_CORE = 250
MAX_GROUP_SIZE = 5000

def _init_qubits(self):
    for i in range(self.QUBITS_PER_CORE):
        if i < 35:  # 14% TSP
            qubit = QuantumTSPQubit(...)
        elif i < 45:  # 1% Grover
            qubit = GroverQubit(...)
        else:
            qubit = Qubit(...)
Что даёт:

Как решать задачи.

Сколько TSP-кубитов.

Как распределять.

Как это работает вместе
Лес задаёт TEES_QUBITS_PER_CORE.

Маяк создаёт TeesCluster с этим параметром.

Звёздочёт получает задачу. Выбирает метод. Задаёт agents_percent.

Кластер решает.

Ключевые параметры
TEES_QUBITS_PER_CORE — переменная окружения. Задаёт число кубов на ядро.

QUBITS_PER_CORE — параметр TeesCluster. По умолчанию 250.

agents_percent — процент агентов для TSP. По умолчанию 100.

MAX_GROUP_SIZE — максимум городов на агента. По умолчанию 5000.