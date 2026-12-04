"""관제소 TLS 인증서 자리의 중립 기본값(이슈 #732, #1050).

ttyd 유닛 둘이 관제소와 같은 인증서·같은 인터페이스를 쓰는지는 이제 렌더가 지킨다 — 개인 home 템플릿이
`@TLS_CERT@`·`@TLS_KEY@`·`@CONSOLE_BIND@` 를 `config` 값으로 채운다(이슈 #1053). 그 단언은 개인
`home/tests/test_home_units.py` 에 있다."""
import os

import pytest

import config


def test_tls_defaults_are_the_home_relative_paths():
    """사이트 설정이 없을 때(루트 conftest 가 없는 파일로 고정한다) 중립 기본값 `console.*`."""
    if os.environ.get("WATCHDOG_TLS_CERT") or os.environ.get("WATCHDOG_TLS_KEY"):
        pytest.skip("env 로 덮은 실행")
    home = os.path.expanduser("~")
    assert config.TLS_CERT_REL == ".watchdog/tls/console.crt"
    assert config.TLS_KEY_REL == ".watchdog/tls/console.key"
    assert config.TLS_CERT == os.path.join(home, config.TLS_CERT_REL)
    assert config.TLS_KEY == os.path.join(home, config.TLS_KEY_REL)
