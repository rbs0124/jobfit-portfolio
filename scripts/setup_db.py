"""PostgreSQL jobfit DB / user 초기 셋업"""
from sqlalchemy import create_engine, text

admin = create_engine(
    "postgresql://postgres:jobfit_password@localhost:5432/postgres",
    isolation_level="AUTOCOMMIT",
)

with admin.connect() as conn:
    row = conn.execute(
        text("SELECT 1 FROM pg_roles WHERE rolname = 'jobfit'")
    ).scalar()
    if not row:
        conn.execute(text("CREATE USER jobfit WITH PASSWORD 'jobfit_password'"))
        print("jobfit 유저 생성")
    else:
        print("jobfit 유저 이미 존재")

    row = conn.execute(
        text("SELECT 1 FROM pg_database WHERE datname = 'jobfit'")
    ).scalar()
    if not row:
        conn.execute(text("CREATE DATABASE jobfit OWNER jobfit"))
        print("jobfit DB 생성")
    else:
        print("jobfit DB 이미 존재")

print("setup done")
