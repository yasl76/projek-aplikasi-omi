import sqlite3
import os

db_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'pareto_store.db')
print(f"Connecting to database: {db_path}")

conn = sqlite3.connect(db_path)
c = conn.cursor()

c.execute("SELECT id, period_label, store_name, total_items FROM periods WHERE period_label LIKE 'tmp%' OR store_name = 'Test Store' OR period_label LIKE '%Test%'")
dummies = c.fetchall()
print(f"Found {len(dummies)} dummy periods to clean:")
for d in dummies:
    print(f"  ID: {d[0]}, Label: {d[1]}, Store: {d[2]}, Items: {d[3]}")

dummy_ids = [d[0] for d in dummies]
if dummy_ids:
    placeholders = ','.join('?' for _ in dummy_ids)
    c.execute(f"DELETE FROM items WHERE period_id IN ({placeholders})", dummy_ids)
    c.execute(f"DELETE FROM periods WHERE id IN ({placeholders})", dummy_ids)
    conn.commit()
    print(f"Successfully deleted {len(dummy_ids)} dummy periods and their corresponding items.")

c.execute("VACUUM")
conn.commit()

c.execute("SELECT id, period_label, store_name, total_items, total_sales, year, month_no FROM periods")
remaining = c.fetchall()
print(f"\nRemaining clean periods ({len(remaining)}):")
for r in remaining:
    print(f"  ID: {r[0]} | Label: {r[1]} | Store: {r[2]} | Items: {r[3]} | Sales: Rp {r[4]:,.0f} | Year: {r[5]} | Month: {r[6]}")

conn.close()

