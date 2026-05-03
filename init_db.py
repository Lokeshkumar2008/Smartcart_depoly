import sqlite3
import os

# 🔥 Optional: delete old DB (clean start)
if os.path.exists("smartcart.db"):
    os.remove("smartcart.db")

conn = sqlite3.connect("smartcart.db")

with open("schema.sql") as f:
    conn.executescript(f.read())

conn.commit()
conn.close()

print("Database initialized successfully.")