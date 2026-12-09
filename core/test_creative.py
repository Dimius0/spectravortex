# test_creative.py — исправленный

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.creative import creative

# Два словаря (как в реальной базе).
word_to_sentences = {
    "мягкое":  {"S1", "S2", "S3"},
    "тёплое":  {"S2", "S4", "S5"},
    "зелёное": {"S3", "S5", "S6"},
    "тело":    {"S2", "S5", "S6"},
    "весна":   {"S2", "S5"},
    "бумага":  {"S1"},
}

sentence_to_words = {
    "S1": {"мягкое", "бумага"},
    "S2": {"мягкое", "тёплое", "тело", "весна"},
    "S3": {"мягкое", "зелёное"},
    "S4": {"тёплое"},
    "S5": {"тёплое", "зелёное", "тело", "весна"},
    "S6": {"зелёное", "тело"},
}

# Вызов творчества (передаём word_to_sentences и sentence_to_words).
answers = creative(
    vertices=["мягкое", "тёплое", "зелёное"],
    links=word_to_sentences,
    sentence_words=sentence_to_words,   # ← новый параметр!
)
print("Ответы:", answers)