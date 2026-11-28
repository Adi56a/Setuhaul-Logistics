import sqlite3
import os
import gc

def reseed():
    db_path = os.path.join(os.path.dirname(__file__), "setuhaul_freight_operations.db")
    sql_path = os.path.join(os.path.dirname(__file__), "setuhaul_schema_and_seed.sql")
    
    with open(sql_path, "r", encoding="utf-8") as f:
        sql = f.read()
        
    gc.collect()
    if os.path.exists(db_path):
        try:
            os.remove(db_path)
        except Exception as e:
            print("Could not remove db:", e)

    conn = sqlite3.connect(db_path)
    conn.executescript(sql)
    conn.close()
    print("Database cleanly reseeded at:", db_path)

if __name__ == "__main__":
    reseed()
