import os
import sqlite3
from pathlib import Path
from typing import Dict, List

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent
ENV_ROOT = BASE_DIR.parent  # text2sql310 folder
DB_PATH = BASE_DIR / "sample.db"

# Load Bedrock credentials from the project .env (if present), else from parent
if not load_dotenv(BASE_DIR / ".env"):
    load_dotenv(ENV_ROOT / ".env")

# Schema metadata tuned to the requested example (customers + orders only)
SCHEMA: Dict[str, Dict[str, List[str]]] = {
    "customers": {
        "columns": ["customer_id", "first_name", "last_name", "email", "signup_date"],
        "keywords": {"customer", "customers", "user", "users", "email", "signup"},
    },
    "orders": {
        "columns": ["order_id", "customer_id", "order_date", "amount"],
        "keywords": {"order", "orders", "amount", "purchase", "spend"},
    },
}


class QueryRequest(BaseModel):
    question: str


class QueryResponse(BaseModel):
    question: str
    used_tables: List[str]
    sql_draft: str
    rows: List[Dict]
    trace: Dict


def ensure_sample_db(db_path: Path) -> None:
    """Create a SQLite db with the requested customers/orders schema and seed data."""
    # Reset DB to match the schema exactly
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE customers (
            customer_id INTEGER PRIMARY KEY,
            first_name TEXT,
            last_name TEXT,
            email TEXT,
            signup_date TEXT
        );
        CREATE TABLE orders (
            order_id INTEGER PRIMARY KEY,
            customer_id INTEGER,
            order_date TEXT,
            amount REAL,
            FOREIGN KEY(customer_id) REFERENCES customers(customer_id)
        );
        """
    )

    # Seed 100 dummy customers (enterprise banking context)
    customers = []
    for i in range(1, 101):
        customers.append(
            (
                i,
                f"Customer{i:03d}",
                "XBTO",
                f"customer{i:03d}@xbto.com",
                f"2024-{((i - 1) % 12) + 1:02d}-{((i - 1) % 28) + 1:02d}",
            )
        )
    cur.executemany(
        "INSERT INTO customers (customer_id, first_name, last_name, email, signup_date) VALUES (?, ?, ?, ?, ?);",
        customers,
    )

    # Seed 200 orders referencing customers with varied amounts
    orders = []
    for i in range(1, 201):
        cust_id = ((i - 1) % 100) + 1
        amount = 50.0 + (i * 3.75)  # predictable growth
        orders.append(
            (
                i,
                cust_id,
                f"2024-{((i - 1) % 12) + 1:02d}-{((i - 1) % 28) + 1:02d}",
                round(amount, 2),
            )
        )
    cur.executemany(
        "INSERT INTO orders (order_id, customer_id, order_date, amount) VALUES (?, ?, ?, ?);",
        orders,
    )
    conn.commit()
    conn.close()


def keyword_score(question: str, table_keywords: set) -> float:
    tokens = {tok.strip(".,?!") for tok in question.lower().split()}
    overlap = tokens.intersection(table_keywords)
    return len(overlap) / (len(table_keywords) or 1)


def pick_relevant_tables(question: str, limit: int = 2) -> List[str]:
    scored = [
        (tbl, keyword_score(question, meta["keywords"]))
        for tbl, meta in SCHEMA.items()
    ]
    scored.sort(key=lambda x: x[1], reverse=True)
    return [tbl for tbl, score in scored if score > 0][:limit] or ["customers"]


def validate_sql(sql: str) -> None:
    lowered = sql.lower()
    banned = ["drop", "delete", "update", "insert", "alter", "truncate"]
    if not lowered.startswith("select"):
        raise HTTPException(status_code=400, detail="Only SELECT is permitted in this PoC.")
    if any(word in lowered for word in banned):
        raise HTTPException(status_code=400, detail="Unsafe SQL detected.")


def generate_sql(question: str, tables: List[str]) -> str:
    q = question.lower()
    wants_count_customers = "how many" in q and "customer" in q
    wants_amount_filter = ("amount" in q or "over" in q or "greater" in q) and (
        "order" in q or "orders" in q
    )

    if wants_count_customers:
        return "SELECT COUNT(*) AS customer_count FROM customers;"

    if wants_amount_filter:
        # Simple heuristic: extract a number if present, else default to 100
        threshold = 100
        for token in q.replace("$", "").replace(",", "").split():
            if token.isdigit():
                threshold = int(token)
                break
        return f"SELECT * FROM orders WHERE amount > {threshold};"

    # Default: show recent customers
    return """
    SELECT
        c.first_name,
        c.last_name,
        c.email,
        c.signup_date
    FROM customers c
    ORDER BY c.signup_date DESC;
    """.strip()


def execute_sql(sql: str) -> List[Dict]:
    validate_sql(sql)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute(sql)
    rows = [dict(row) for row in cur.fetchall()]
    conn.close()
    return rows


ensure_sample_db(DB_PATH)

app = FastAPI(title="Text2SQL PoC", version="0.1.0")


@app.get("/health")
def health():
    return {"status": "ok", "db": str(DB_PATH)}


@app.post("/query", response_model=QueryResponse)
def query(request: QueryRequest):
    tables = pick_relevant_tables(request.question)
    sql_draft = generate_sql(request.question, tables)
    rows = execute_sql(sql_draft)
    trace = {
        "picked_tables": tables,
        "schema": {k: v["columns"] for k, v in SCHEMA.items()},
        "bedrock_key_name": os.getenv("BEDROCK_API_KEY_NAME", "not-set"),
    }
    return QueryResponse(
        question=request.question,
        used_tables=tables,
        sql_draft=sql_draft,
        rows=rows,
        trace=trace,
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host="127.0.0.1",
        port=8000,
        reload=False,
    )
