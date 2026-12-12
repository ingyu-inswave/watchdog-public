"""옛 첫 화면 「지금」 라우트(이슈 #1214 → #2349 → #20145 판 2) — 쪽은 이슈 화면으로 합쳤다(`/` 는 302, `test_home_page`).

열린 옛 「지금」 탭이 조각 다섯을 다시 받으면 200 빈 조각 한 줄이 선다 — `data-refetch` 가 없어 되풀이해 받지 않는다(5절).
플러그인 자리 `now.tokens` 이름은 개인 계정 플러그인이 아직 등록해 남긴다 — 지우면 그 플러그인 싣기가 깨진다(#20192)."""
from helpers import LiveConsole

import console
import plugin_registry


def test_old_now_fragments_answer_reopen_line():
    assert console.OLD_NOW_FRAGS == ("/now/pins", "/now/next", "/now/cards", "/now/done", "/delegate/card")
    with LiveConsole() as lc:
        for path in console.OLD_NOW_FRAGS:
            code, body = lc.get(path)
            assert code == 200 and body.lstrip().startswith('<div class="nw-gone" role="status">'), path
            assert "새로 열어 주세요" in body and "data-refetch" not in body, path
    for path in console.OLD_NOW_FRAGS:
        assert console.target_kind(path) is None, path          # 미리 짓기 대상이 아니다


def test_now_tokens_is_a_fragment_slot():
    assert "now.tokens" in plugin_registry.FRAGMENT_SLOTS
