"""옛 관제소 주소 접기(이슈 #732 spec 3.6).

https 전환 전에 DB·알림·브리핑에 쌓인 URL 은 옛 http origin 으로 남는다.
`OPS_SVC_BASE` 접두로 거르는 허용목록 두 곳이 그걸 '외부'로 판정하면
알림은 `/notifications` 로 떨어지고 브리핑 제안은 링크를 조용히 잃는다."""
import os

import pytest

import config

NEW = "https://192.0.2.8:8097"


@pytest.fixture
def OLD(monkeypatch, legacy_console_base):
    """옛 origin(문서용 대역)과 지금 주소 — 사이트 설정 없는 스위트에선 둘 다 비거나 중립값이라 세운다."""
    monkeypatch.setattr(config, "OPS_SVC_BASE", NEW)
    return legacy_console_base


def test_default_console_base_is_neutral_without_site():
    """사이트 설정이 없으면 루프백 평문이다(이슈 #1050). 사용자 관제소의 https 주소는 site.toml 이 준다."""
    if os.environ.get("WATCHDOG_OPS"):
        pytest.skip("WATCHDOG_OPS 로 덮은 실행")
    assert config.OPS_SVC_BASE == "http://127.0.0.1:8097"
    assert config.LEGACY_OPS_BASES == ()


def test_old_origin_and_everything_under_it_fold_to_the_current_base(OLD):
    assert config.upgrade_console_url(OLD) == NEW
    for tail in ("/", "/issues/732", "/issues?state=doing", "?x=1", "#a",
                 "/notifications/9/go"):
        assert config.upgrade_console_url(OLD + tail) == NEW + tail, tail


def test_other_urls_pass_through_untouched(OLD):
    neighbour = OLD[:-len("8097")] + "8098/"          # 같은 호스트의 터미널 포트
    for u in (OLD + "1/x", neighbour, NEW + "/infra", "/issues/1", "",
              "https://example.com/a", "javascript:alert(1)"):
        assert config.upgrade_console_url(u) == u, u
    assert config.upgrade_console_url(None) is None
