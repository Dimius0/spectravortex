# voice/builder.py — строит поле из текста: слои paragraph → sentence →
# phrase → word → syllable, с двусторонними связями и хешами узлов.

import hashlib
import re
from dataclasses import dataclass, field


def _h(role: str, content: str) -> str:
    """Детерминированный хеш узла: роль + содержимое."""
    raw = f"{role}|{content}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


@dataclass
class Node:
    hash: str
    role: str
    content: str
    children: list = field(default_factory=list)


class Graph:
    """Хеш-граф: узлы по хешам, связи в обе стороны."""

    def __init__(self):
        self.nodes = {}        # hash -> Node
        self._children = {}    # hash -> set(hashes)
        self._parents = {}     # hash -> set(hashes)

    def add(self, role: str, content: str) -> Node:
        content = " ".join(str(content).split())
        h = _h(role, content)
        node = self.nodes.get(h)
        if node is None:
            node = Node(h, role, content)
            self.nodes[h] = node
            self._children[h] = set()
            self._parents[h] = set()
        return node

    def link(self, parent: Node, child: Node):
        self._children[parent.hash].add(child.hash)
        self._parents[child.hash].add(parent.hash)

    @property
    def modes(self):
        """Псевдоним для совместимости со search.py: узлы по хешам."""
        return self.nodes    

    def get(self, h):
        if isinstance(h, str):
            return self.nodes.get(h)
        return h  # уже Node

    def children(self, node):
        h = node.hash if hasattr(node, "hash") else str(node)
        return sorted(self._children.get(h, ()))

    def parents(self, node):
        h = node.hash if hasattr(node, "hash") else str(node)
        return sorted(self._parents.get(h, ()))

    def __len__(self):
        return len(self.nodes)


_WORD_RE = re.compile(r"[а-яёa-zA-Z0-9]+")
_SENT_SPLIT = re.compile(r"(?<=[.!?;…])\s+")
_STOP = {
    "и", "а", "но", "или", "же", "ли", "бы", "то", "это", "этот", "эта",
    "эти", "тот", "та", "те", "что", "как", "где", "когда", "почему",
    "зачем", "кто", "какой", "какая", "такое", "так", "вот", "в", "на",
    "с", "по", "для", "из", "у", "о", "об", "не", "да",
}
_VOWELS = "аеёиоуыэюяaeiouy"

# Приоритеты слоёв: выше роль — раньше в блоке (импортируется в bridge)
_LAYER_PRIORITY = {
    "paragraph": 5, "section": 4, "document": 4,
    "sentence": 3, "phrase": 2, "noun": 1, "word": 1, "syllable": 1,
}


def _syllables(word: str) -> list:
    """Грубая разбивка на слоги: по гласным; короткие слова — целиком."""
    w = word.lower()
    if len(w) <= 6:
        return [w]
    chunks, cur = [], ""
    for ch in w:
        cur += ch
        if ch in _VOWELS and len(cur) >= 2:
            chunks.append(cur)
            cur = ""
    if cur:
        if chunks:
            chunks[-1] += cur
        else:
            chunks.append(cur)
    return chunks


def build_field(text: str) -> Graph:
    """Текст → многослойное поле с обратными связями."""
    g = Graph()

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]

    for para in paragraphs:
        pnode = g.add("paragraph", para)

        sentences = [s.strip() for s in _SENT_SPLIT.split(para) if s.strip()]
        for sent in sentences:
            # срезаем markdown-шум из начала предложения
            clean = sent.lstrip("#*->` ").strip()
            if not clean:
                continue
            snode = g.add("sentence", clean)
            g.link(pnode, snode)

            words = [w.lower() for w in _WORD_RE.findall(clean)]
            content = [w for w in words if len(w) >= 3 and w not in _STOP]

            # фразы: окно из 3 слов вокруг каждого содержательного слова
            for w in content:
                idx = words.index(w)
                lo, hi = max(0, idx - 1), min(len(words), idx + 2)
                phrase = " ".join(words[lo:hi])
                ph = g.add("phrase", phrase)
                g.link(snode, ph)

                # слова
                wn = g.add("noun", w)
                g.link(ph, wn)

                # слоги
                for syl in _syllables(w):
                    sn = g.add("syllable", syl)
                    g.link(wn, sn)

    return g


if __name__ == "__main__":
    import time
    from pathlib import Path

    text = Path("JOURNAL.md").read_text(encoding="utf-8", errors="ignore")

    t0 = time.time()
    g = build_field(text)
    dt = time.time() - t0
    print(f"построение поля: {dt:.1f} сек")
    print(f"узлов: {len(g)}")

    # диагностика связей: родители и дети предложения с «вихрем»
    sample = g.add("noun", "вихрь")
    node = g.get(sample.hash)
    kids = g.children(node)
    print(f"у узла «вихрь» детей: {len(kids)}")
    for h in kids[:5]:
        n = g.get(h)
        print(f"  [{n.role}] {n.content[:60]}")
    # и главное — родители:
    ps = g.parents(node)
    print(f"у узла «вихрь» родителей: {len(ps)}")
    for h in ps[:5]:
        n = g.get(h)
        print(f"  [{n.role}] {n.content[:60]}")
