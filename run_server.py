"""
백엔드 서버 실행 스크립트.
개발 시: python run_server.py --reload
배포 시: python run_server.py
"""
import sys
import uvicorn

if __name__ == "__main__":
    reload = "--reload" in sys.argv
    uvicorn.run(
        "src.api.main:app",
        host="0.0.0.0",
        port=8001,
        reload=reload,
    )
