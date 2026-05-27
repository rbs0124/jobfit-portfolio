"""로컬 Neo4j GDS 확인용 (비밀번호는 .env 의 NEO4J_PASSWORD 사용)."""
import os

from dotenv import load_dotenv
from neo4j import GraphDatabase

load_dotenv()

uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
user = os.getenv("NEO4J_USER", "neo4j")
password = os.getenv("NEO4J_PASSWORD", "")

d = GraphDatabase.driver(uri, auth=(user, password))
with d.session() as s:
    r = s.run(
        "CALL gds.list() YIELD name, signature WHERE name = 'gds.louvain.write' RETURN signature"
    )
    row = r.single()
    if row:
        print(row["signature"])
    else:
        print("not found")
d.close()
