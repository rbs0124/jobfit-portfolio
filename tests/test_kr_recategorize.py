"""2026-11-19 국내 공고 직군 재분류 규칙 (scripts/kr_recategorize.py) — 결과 CSV 에서 고른 실제 제목."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from kr_recategorize import classify_kr  # noqa: E402
from src.phase1.categorizer import load_rules  # noqa: E402

R = load_rules()


def test_title_beats_loose_roles():
    assert classify_kr("백엔드 개발자 (결제 및 제휴연동 개발)", "개발 매니저 | 웹 개발자", R) == "Backend"
    assert classify_kr("DevOps 엔지니어 (3년 이상)", "DevOps / 시스템 관리자 | 서버 개발자", R) == "DevOps"
    assert classify_kr("Frontend Engineer (MLOps, Vision AI Platform)", "웹 개발자 | 프론트엔드 개발자", R) == "Frontend"  # 가장 앞 키워드


def test_security_kept_and_added():
    assert classify_kr("DevSecOps / 보안 엔지니어 (인프라 보안 및 인증 대응)", "보안 엔지니어 | 보안관제", R) == "Security"
    assert classify_kr("[Weavers Group] 인프라 엔지니어", "보안 엔지니어", R) == "Security"          # 직무 라벨이 보안뿐
    assert classify_kr("WEBFRONT-K 웹 보안 기능 및 시그니처 개발", "C,C++ 개발자 | 웹 개발자", R) == "Security"
    assert classify_kr("[ESTsecurity] 리눅스 백엔드 서버 개발자", "서버 개발자", R) == "Backend"      # 회사명 속 security 는 무시


def test_generic_title_defers_to_role_and_non_dev():
    assert classify_kr("Software Engineer (전문연구요원)", "서버 개발자 | 자바 개발자", R, "react,typescript") == "Backend"
    assert classify_kr("레벨 디자이너 (8년 이상)", "게임 기획자 | 모바일 게임 개발자", R) == "Unknown"
