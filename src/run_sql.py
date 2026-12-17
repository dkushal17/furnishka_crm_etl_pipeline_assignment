"""Run sql/analytics.sql against the database and write the results to sql/analytics_results.md."""
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def split_queries(text):
    """Cut the file at each '-- Q<number>.' heading. Returns [(title, sql)]."""
    parts = re.split(r"^-- (Q\d\. .*)$", text, flags=re.M)
    queries = []
    for i in range(1, len(parts), 2):
        body = "\n".join(line for line in parts[i + 1].splitlines() if not line.strip().startswith("--"))
        queries.append((parts[i], body.strip()))
    return queries


def run_all(conn, sql_text):
    results = []
    for title, sql in split_queries(sql_text):
        cursor = conn.execute(sql)
        results.append((title, [c[0] for c in cursor.description], cursor.fetchall()))
    return results


def to_markdown(results):
    out = ["# Part C: results (run 2026-11-16)\n", "Produced by `python src/run_sql.py`. Queries are in `analytics.sql`.\n"]
    for title, columns, rows in results:
        out += [f"\n## {title}\n", "| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
        out += ["| " + " | ".join("" if v is None else f"{v:,.0f}" if isinstance(v, float) and v == int(v) else str(v)
                                  for v in row) + " |" for row in rows]
    return "\n".join(out) + "\n"


def main():
    conn = sqlite3.connect(ROOT / "output" / "crm.db")
    text = (ROOT / "sql" / "analytics.sql").read_text(encoding="utf-8")
    results = run_all(conn, text)
    markdown = to_markdown(results)
    (ROOT / "sql" / "analytics_results.md").write_text(markdown, encoding="utf-8")
    print(markdown)


if __name__ == "__main__":
    sys.exit(main())
