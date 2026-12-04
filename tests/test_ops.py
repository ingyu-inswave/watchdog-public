"""핵심 동작 목록(`ops`, ⑧)의 허용 목록 계약 — 등록 안 된 이름은 KeyError 다.

옛 `test_ops_catalog` 의 일반 건 둘이다. 그 파일의 나머지(home 동작 다섯)는 판 C 가
개인 플러그인 트리의 home 플러그인 `tests/test_home_ops.py` 로 옮겼다."""
import pytest

import ops


def test_unknown_op_raises():
    with pytest.raises(KeyError):
        ops.get("rm-rf-root", params={})            # 허용목록 밖


def test_wg_bounce_removed():
    # 자기차단 토글은 제거됨 — 공유기 재부팅(home 의 router-reboot)으로 대체
    with pytest.raises(KeyError):
        ops.get("wg-bounce", params={})
