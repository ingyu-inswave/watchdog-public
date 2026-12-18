"""통합검색 창 아이콘(이슈 #1409, 결정 62) — 보유 목록 밖이던 7개가 폰트에 들었다."""
import icon_scan
import searchui


def test_search_icons_are_in_font():
    have = icon_scan.manifest_names()
    for name in ("article", "code", "filter_list", "tag",
                 "match_case", "match_word", "regular_expression"):
        assert name in have, name
    assert set(searchui.NEW_IN_1409) <= have


def test_every_search_icon_is_in_font_and_seen_by_scan():
    used = icon_scan.scan_sources()
    for name in searchui.ICONS.values():
        assert name in icon_scan.manifest_names(), name
        assert name in used, name


def test_list_rows_use_tune_and_filter_list():
    """화면 목록 행(이슈 #20485 6-1 판단 33·34) — 설정은 `tune`, 「모두 보기」는 `filter_list`. 표에 든 뜻과 창이 그리는 이름이 같다."""
    import ui
    assert searchui.ICONS["set"] == "tune" and searchui.ICONS["filter"] == "filter_list"
    assert "row.src === 'settings') return 'tune'" in ui.SEARCH_JS
