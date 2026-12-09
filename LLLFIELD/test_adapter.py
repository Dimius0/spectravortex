import sqlite3, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from creative_adapter import find_common

conn = sqlite3.connect(r"C:\conversations_layers_full.db")
vertices = ["мягкое", "тёплое", "зелёное"]

for mode in ["all", "entities", "hubs"]:
    print(f"\n=== Режим: {mode} ===")
    answers = find_common(conn, vertices, mode=mode)
    for a in answers[:15]:
        print(f"  - {a}")
    if len(answers) > 15:
        print(f"  ... и ещё {len(answers) - 15}")

conn.close()