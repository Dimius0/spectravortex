# LLLFIELD/check_common.py
import sqlite3
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from LLLFIELD.creative_adapter import sentences_with, words_in_many

conn = sqlite3.connect(r"C:\conversations_layers_full.db")

vertices = ["мягкое", "тёплое", "зелёное"]

# Собираем слова в окрестностях.
word_to_sentences = {v: sentences_with(conn, v) for v in vertices}
all_sentences = set()
for sents in word_to_sentences.values():
    all_sentences.update(sents)
sentence_to_words = words_in_many(conn, all_sentences)

# Считаем, сколько раз каждое слово встречается в окрестностях.
from collections import Counter
counts = Counter()
for s, words in sentence_to_words.items():
    for w in words:
        counts[w] += 1

# Показываем топ-20 слов, которые есть хотя бы в 2 окрестностях.
print("Топ-20 слов (по числу предложений):")
for w, c in counts.most_common(20):
    print(f"  {w}: {c}")

# Проверяем: есть ли слово, которое есть во ВСЕХ трёх окрестностях.
print("\nСлова, которые есть во всех трёх окрестностях:")
for w, c in counts.items():
    if c >= 3:
        print(f"  {w}: {c}")

conn.close()