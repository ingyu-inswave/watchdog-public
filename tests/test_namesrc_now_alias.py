"""검색 창 이름 색인의 「지금」(#20145 판 2 판단 45) — 「지금」은 이슈 화면으로 합쳐 메뉴에서 빠졌다. 손에 밴 「지금」으로
찾으면 이슈가 나오게 화면 항목 끝에 「지금 → 이슈」 하나를 둔다. `/` 화면 항목(`a:/`)은 없다."""
import namesrc


def test_now_word_finds_issues():
    items = namesrc.screen_items()
    keys = [it.key for it in items]
    assert "a:/" not in keys
    alias = [it for it in items if "지금" in it.name]
    assert len(alias) == 1
    a = alias[0]
    assert (a.key, a.kind, a.sub, a.name, a.path, a.loc, a.href) == (
        "a:/issues#지금", "act", "screen", "지금 → 이슈", "/issues", "작업", "/issues")
    assert len(keys) == len(set(keys))                                  # 키가 겹치지 않는다(`a:/issues` 와 따로)
