# LLLFIELD/test_fractal_creative.py
import sqlite3
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.tees_fractal_search import FractalSearch
from creative_adapter import sentences_for_many, words_in_many

conn = sqlite3.connect(r"C:\conversations_layers_full.db")
vertices = ["мягкое", "тёплое", "зелёное"]

# Собираем данные (как в find_common).
word_to_sentences = sentences_for_many(conn, vertices)
all_sentences = set()
for sents in word_to_sentences.values():
    all_sentences.update(sents)
sentence_to_words = words_in_many(conn, all_sentences)
all_words = set()
for words in sentence_to_words.values():
    all_words.update(words)
all_word_sentences = sentences_for_many(conn, all_words)
word_to_sentences.update(all_word_sentences)

# Вызываем через FractalSearch.
search = FractalSearch()
for mode in ["all", "entities", "hubs"]:
    print(f"\n=== Режим: {mode} ===")
    answers = search.find_creative(
        vertices, word_to_sentences, sentence_to_words, mode=mode
    )
    for a in answers[:10]:
        print(f"  - {a}")
    if len(answers) > 10:
        print(f"  ... и ещё {len(answers) - 10}")

conn.close()