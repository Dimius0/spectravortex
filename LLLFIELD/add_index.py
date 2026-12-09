# LLLFIELD/add_index.py
import sqlite3
import time

conn = sqlite3.connect(r"C:\conversations_layers_full.db")
print("Создаю индекс по sentence_hash (это займёт время)...")
t0 = time.time()
conn.execute("CREATE INDEX IF NOT EXISTS idx_wi_sentence ON word_index(sentence_hash)")
conn.commit()
print(f"Готово за {time.time() - t0:.1f} сек.")
conn.close()