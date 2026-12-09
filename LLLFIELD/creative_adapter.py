# LLLFIELD/creative_adapter.py — мост: поле + творчество (с инверсией)

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.creative import creative

def sentences_for_many(conn, words, chunk=50):
    """Предложения для НАБОРА слов (один запрос)."""
    if not words:
        return {}
    result = {}
    words = list(words)
    for i in range(0, len(words), chunk):
        part = words[i:i+chunk]
        qs = ",".join("?" * len(part))
        rows = conn.execute(
            f"SELECT word, sentence_hash FROM word_index WHERE word IN ({qs})",
            part
        ).fetchall()
        for w, sh in rows:
            result.setdefault(w, set()).add(sh)
    return result

def words_in_many(conn, sentence_hashes, chunk=50):
    """Слова для НАБОРА предложений (один запрос)."""
    if not sentence_hashes:
        return {}
    result = {}
    hashes = list(sentence_hashes)
    for i in range(0, len(hashes), chunk):
        part = hashes[i:i+chunk]
        qs = ",".join("?" * len(part))
        rows = conn.execute(
            f"SELECT sentence_hash, word FROM word_index WHERE sentence_hash IN ({qs})",
            part
        ).fetchall()
        for sh, w in rows:
            result.setdefault(sh, set()).add(w)
    return result

def find_common(conn, vertices, mode="all"):
    """Творчество: поиск X, связанного со всеми вершинами."""
    # 1. Предложения вершин (один запрос).
    word_to_sentences = sentences_for_many(conn, vertices)

    # 2. Все предложения вершин.
    all_sentences = set()
    for sents in word_to_sentences.values():
        all_sentences.update(sents)

    # 3. Слова в этих предложениях (sentence → words).
    sentence_to_words = words_in_many(conn, all_sentences)

    # 4. ИНВЕРСИЯ В ПАМЯТИ: строим word_to_sentences для ВСЕХ слов.
    #    (Не ходим в базу снова! Просто переворачиваем словарь.)
    for sh, words in sentence_to_words.items():
        for w in words:
            word_to_sentences.setdefault(w, set()).add(sh)

    # 5. Творчество.
    return creative(vertices, word_to_sentences, sentence_to_words, mode=mode)