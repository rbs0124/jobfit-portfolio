"""pytest 공통 설정 (앱 기동 전 환경 변수)."""

import os

os.environ.setdefault("SECRET_KEY", "pytest-secret-key-at-least-32-characters-long")
os.environ.setdefault("JOBFIT_ENV", "development")
