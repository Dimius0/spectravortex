# tees_skill_index.py
# 🧠 SkillIndex — файл индексов: ситуация → решение.
# Захардкожено. Не думаем. Быстро.

import hashlib
import json
import time
from pathlib import Path
from typing import Dict, Any, Optional


# Длина отпечатка (hex-символов от sha256)
FINGERPRINT_LENGTH = 16

# Лимит по умолчанию: сколько навыков держим в памяти
DEFAULT_MAX_SIZE = 10000


class SkillIndex:
    """
    🧠 Файл индексов: ситуация → решение.

    Это — сформированный навык.
    Не «думаем». Не «адаптируем». А — индекс.
    Сработало — быстро.

    Аналогия: подсознательные реакции.
    Мы не знаем, почему мы это сделали, не думали.

    Политика вытеснения — LRU по updated_at.
    learned_at — время первого изучения (не меняется).
    updated_at — время последнего обращения (get/put).
    """

    def __init__(self, path: str = None, max_size: int = DEFAULT_MAX_SIZE):
        if max_size < 1:
            raise ValueError("max_size must be >= 1")

        self.path = Path(path) if path else Path.home() / '.tees_skill_index.json'
        self.max_size = max_size
        self.skills: Dict[str, Dict[str, Any]] = {}
        self.hits = 0
        self.misses = 0
        self._load()

    # ------------------------------------------------------------------
    # Отпечаток ситуации
    # ------------------------------------------------------------------

    def _fingerprint(self, task: Dict[str, Any]) -> str:
        """
        Отпечаток задачи — ситуация.

        По типу и порядку размера.

        Диапазоны (пересмотрены 2026-10-15):
            tiny   : n < 10_000
            small  : n < 100_000
            medium : n < 1_000_000
            large  : n < 10_000_000
            huge   : n >= 10_000_000

        Огрубление до порядка — намеренное.
        Разные n внутри бакета считаются одной ситуацией
        (обобщение навыка).
        """
        if not isinstance(task, dict):
            raise TypeError("task must be a dict")

        task_type = task.get('type', 'generic')
        n = task.get('n_items', task.get('n_cities', 0))

        if n < 10000:
            n_bucket = 'tiny'
        elif n < 100000:
            n_bucket = 'small'
        elif n < 1000000:
            n_bucket = 'medium'
        elif n < 10000000:
            n_bucket = 'large'
        else:
            n_bucket = 'huge'

        fp = f"{task_type}:{n_bucket}"
        return hashlib.sha256(fp.encode()).hexdigest()[:FINGERPRINT_LENGTH]

    # ------------------------------------------------------------------
    # Чтение / запись
    # ------------------------------------------------------------------

    def get(self, task: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Найти навык для задачи.

        Возвращает dict или None.
        При попадании обновляет updated_at (LRU-политика).
        """
        fp = self._fingerprint(task)
        skill = self.skills.get(fp)
        if skill:
            self.hits += 1
            skill['updated_at'] = time.time()
            return skill
        self.misses += 1
        return None

    def put(self, task: Dict[str, Any], action: Dict[str, Any]):
        """
        Запомнить решение для ситуации.

        Если навык уже есть — обновляем action и hits,
        updated_at сдвигаем. learned_at не трогаем.
        """
        fp = self._fingerprint(task)
        now = time.time()

        existing = self.skills.get(fp)
        if existing:
            existing['action'] = action
            existing['hits'] = existing.get('hits', 0) + 1
            existing['updated_at'] = now
        else:
            self.skills[fp] = {
                'action': action,
                'learned_at': now,
                'updated_at': now,
                'hits': 1,
            }

        self._evict_if_needed()

    def learn_from(self, task: Dict[str, Any], result: Dict[str, Any]):
        """
        После успеха — запомнить.

        Это — обучение.
        """
        action = {
            'cell_size_factor': result.get('cell_size_factor', 1.0),
            'threads': result.get('threads', 1),
            'mode': result.get('mode', 'learn'),
        }
        self.put(task, action)

    # ------------------------------------------------------------------
    # Вытеснение (LRU)
    # ------------------------------------------------------------------

    def _evict_if_needed(self):
        """
        LRU-вытеснение: удаляем те, у кого updated_at самый старый.

        Сортируем по updated_at (fallback — learned_at).
        Удаляем ровно столько, сколько нужно, чтобы вернуться к max_size.
        """
        if len(self.skills) <= self.max_size:
            return

        sorted_skills = sorted(
            self.skills.items(),
            key=lambda x: x[1].get('updated_at', x[1].get('learned_at', 0))
        )
        to_remove = len(self.skills) - self.max_size
        for k, _ in sorted_skills[:to_remove]:
            del self.skills[k]

    # ------------------------------------------------------------------
    # Персистентность
    # ------------------------------------------------------------------

    def _load(self):
        """
        Загрузить индексы с диска.

        При повреждении файла — не падаем, но переименовываем в .corrupt
        и стартуем с пустого состояния. Так битый файл не теряется молча.
        """
        try:
            if self.path.exists():
                data = json.loads(self.path.read_text())
                self.skills = data.get('skills', {})
                self.hits = data.get('hits', 0)
                self.misses = data.get('misses', 0)
        except Exception as e:
            import sys
            print(f"[SkillIndex] load failed: {e}", file=sys.stderr)
            if self.path.exists():
                corrupt = self.path.with_suffix(self.path.suffix + '.corrupt')
                try:
                    self.path.rename(corrupt)
                except Exception:
                    pass
            self.skills = {}

    def save(self):
        """
        Сохранить индексы на диск.

        Атомарная запись: пишем во временный файл и заменяем.
        Так прерывание процесса не оставит битый основной файл.
        """
        try:
            data = {
                'skills': self.skills,
                'hits': self.hits,
                'misses': self.misses,
                'saved_at': time.time(),
            }
            tmp = self.path.with_suffix(self.path.suffix + '.tmp')
            tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False))
            tmp.replace(self.path)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Утилиты
    # ------------------------------------------------------------------

    def clear(self):
        """Полный сброс (для тестов и отладки)."""
        self.skills = {}
        self.hits = 0
        self.misses = 0

    def get_stats(self) -> Dict[str, Any]:
        """Статистика использования."""
        total = self.hits + self.misses
        hit_rate = self.hits / total if total > 0 else 0.0
        return {
            'skills_count': len(self.skills),
            'max_size': self.max_size,
            'hits': self.hits,
            'misses': self.misses,
            'hit_rate': round(hit_rate, 3),
        }

    # ------------------------------------------------------------------
    # Контекстный менеджер
    # ------------------------------------------------------------------

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.save()