# LLLFIELD/check_indexes.py
import sqlite3

conn = sqlite3.connect(r"C:\conversations_layers_full.db")

# Какие индексы есть?
rows = conn.execute(
    "SELECT name, sql FROM sqlite_master WHERE type='index' AND tbl_name='word_index'"
).fetchall()
if not rows:
    print("❌ Индексов на word_index НЕТ.")
else:
    for name, sql in rows:
        print(f"  {name}: {sql}")

# Сколько строк в word_index?
count = conn.execute("SELECT COUNT(*) FROM word_index").fetchone()[0]
print(f"\nСтрок в word_index: {count:,}")

conn.close()