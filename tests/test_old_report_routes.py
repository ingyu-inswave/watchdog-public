"""옛 리포트 자리(`/nightly/`, `/docs-stale/`)는 없다(#961 · 결정 947.6).

두 트랙은 143 으로 옮겼고(#630·#742) 콘솔은 타워에 남은 옛 산출물만 내주고 있었다.
그 라우트를 걷었으니 어떤 꼴의 주소든 일반 404(「없는 주소다」)여야 하고, 옛 리포트의
404 문구(「없는 야간 리포트」·「없는 낡음 리포트/산출」)가 다시 나오면 안 된다."""
import urllib.error
import urllib.request

import pytest

from helpers import LiveConsole

PATHS = (
    "/nightly/", "/nightly/2026-01-01",
    "/docs-stale/", "/docs-stale/2026-01-01",
    "/docs-stale/2026-01-01/draft.patch",
    "/docs-stale/2026-01-01/compare/index.html",
)


@pytest.mark.parametrize("path", PATHS)
def test_old_report_routes_are_gone(path):
    with LiveConsole() as c:
        with pytest.raises(urllib.error.HTTPError) as ei:
            urllib.request.urlopen(c.base + path, timeout=10)
    err = ei.value
    body = err.read().decode("utf-8")
    err.close()
    assert err.code == 404
    assert "야간 리포트" not in body
    assert "낡음 리포트" not in body
