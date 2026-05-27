import os
from dotenv import load_dotenv
load_dotenv()
from neo4j import GraphDatabase

driver = GraphDatabase.driver(
    os.getenv("NEO4J_URI"),
    auth=(os.getenv("NEO4J_USER"), os.getenv("NEO4J_PASSWORD"))
)
with driver.session() as s:
    print("=== 직군별 공고 수 ===")
    rows = s.run("MATCH (j:Job) RETURN j.category AS cat, count(*) AS cnt ORDER BY cnt DESC")
    for row in rows:
        print(f"  {row['cat']}: {row['cnt']}개")

    total = s.run("MATCH (j:Job) RETURN count(*) AS n").single()["n"]
    print(f"\n총 공고: {total}개")

    print("\n=== 공고 샘플 (title / category) ===")
    rows = s.run("MATCH (j:Job) RETURN j.title AS t, j.category AS c LIMIT 10")
    for row in rows:
        print(f"  [{row['c']}] {row['t']}")

driver.close()
