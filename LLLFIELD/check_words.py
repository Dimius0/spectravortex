# LLLFIELD/check_words.py
import sqlite3

conn = sqlite3.connect(r"C:\conversations_layers_full.db")

for word in ["мягкое", "тёплое", "зелёное", "мягкий", "тёплый", "зелёный"]:
    rows = conn.execute(
        "SELECT COUNT(*) FROM word_index WHERE word = ?", (word,)
    ).fetchone()
    print(f"{word}: {rows[0]} предложений")

conn.close()