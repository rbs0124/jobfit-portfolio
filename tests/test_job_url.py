from src.api.routers.jobs import job_url


def test_job_url_domestic_only():
    assert job_url("wanted:373605") == "https://www.wanted.co.kr/wd/373605"
    assert job_url("naukri:123") is None      # 해외 공고는 링크 없음
    assert job_url("wanted:abc") is None
    assert job_url(None) is None
