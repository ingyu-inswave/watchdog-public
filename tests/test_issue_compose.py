# tests/test_issue_compose.py
"""이슈 상세의 「기록 쓰기」(이슈 #20621 결정 10, 답 12) — 기록 머리 아래 접힌 칸. 브라우저로 누르는 것은 test_idhead_js.py."""
import re

import issues
import sessionchat_data as sd
import tracker


def _detail(iid, agents=None):
    return issues.render_issue_detail("tok", iid, agents=agents)[1]


def _sec(h):
    """기록 칸의 HTML — `section.tlsec` 부터 그 칸이 끝나기 전까지."""
    s = h[h.index('<section class="card isec tlsec"'):]
    return s[:s.index("</section>")]


def _box(h):
    s = _sec(h)
    at = s.index('<details class="logw"')
    return s[at:s.index("</details>", at) + len("</details>")]


def _issue(state="open"):
    conn = tracker.connect()
    iid = sd.issue_with_session(conn)
    if state != "open":
        tracker.update(conn, iid, state=state)
    conn.commit()
    return iid


def test_composer_sits_closed_between_the_record_head_and_the_first_line():
    iid = _issue()
    conn = tracker.connect()
    tracker.add_log(conn, iid, "첫 줄")
    conn.commit()
    s = _sec(_detail(iid, agents=sd.live()))
    head, box, line = s.index('<div class="ish">'), s.index('<details class="logw"'), s.index('class="tlu')
    assert head < box < line
    tag = s[box:s.index(">", box) + 1]
    assert " open" not in tag and "data-wf-fold" in tag and "data-fresh-ok" in tag
    summary = s[s.index("<summary", box):s.index("</summary>", box)]
    assert "기록 쓰기" in summary and "쓰던 글 있음" in summary and "edit_note" in summary and "<kbd" in summary
    assert s.index("</details>", box) < line                                  # 쓰기 칸은 접이 안에 다 있다
    assert s.count('class="composer"') == 1 and box < s.index('class="composer"') < line


def test_tabs_and_the_talk_line_live_in_the_box_below_the_text_field():
    iid = _issue()
    b = _box(_detail(iid, agents=sd.live()))
    assert re.findall(rf'<label for="ctab{iid}-\d">([^<]+)</label>', b) == ["댓글·결정 기록", "후속 등록"]
    go = b.index('<p class="tk-go"')
    assert b.index("<textarea") < go < b.index('class="cpane cp2')               # 글 칸 아래, 첫 탭 안
    assert f'<p class="tk-go" data-iid="{iid}" data-live="1">' in b and "세션에 말하려면 대화 열기" in b
    assert b.count("data-logw-close hidden") == 2                                # 탭마다 「닫기」, 스크립트가 켠다


def test_followup_closes_the_open_issue_by_default_and_a_done_issue_has_no_box():
    b = _box(_detail(_issue()))
    assert re.search(r'<input type="checkbox" name="close_parent" value="1" checked> 이 이슈를 완료로 닫는다\(후속 등록 = 인계\)', b)
    done = _box(_detail(_issue("done")))
    assert 'name="close_parent"' not in done and 'name="title"' in done and '<select name="size"' in done


def test_no_session_no_talk_line():
    conn = tracker.connect()
    iid = tracker.create(conn, "세션 없음", size="S", src=("web", "시험"))
    conn.commit()
    assert 'class="tk-go"' not in _box(_detail(iid))
