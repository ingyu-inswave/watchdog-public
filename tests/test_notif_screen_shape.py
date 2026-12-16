"""알림함 행 글을 폰 알림과 같은 꼴로(이슈 #20425, 설계서 `specs/2026-12-14-push-redesign-20415-design.md` §5.2).

- 묶음 밖 행: 제목 = 폰 제목(`<갈래 머리 말> · <무엇이·어디서>`), 상세 줄 끝 = 폰 본문 첫 줄(요지). 갈 곳 줄(`→ …`)은 안 싣는다.
- 이슈 묶음 안 행: `#N 이슈 제목` 은 묶음 머리 몫이라 제목 줄이 `<갈래 머리 말> · <요지>` 다(결정 20425 갈림길 2 권장).
- 원장(notification 표)의 제목·본문은 그대로다 — 손질은 화면에 그릴 때만.
- 손질이 안 닿는 행(계정 종류)은 종전대로 이모지만 뗀 제목과 본문이다.
"""
import notifications
import notify
import tracker


def _row_html(html, nid):
    a = html.index(f'id="n{nid}"')
    a = html.rindex('<div class="row nrow', 0, a)
    return html[a:html.index("</div></div>", a) + len("</div></div>")]


def _name(row):
    i = row.index('<div class="row-name"')
    i = row.index(">", i) + 1
    return row[i:row.index("</div>", i)]


def _detail(row):
    i = row.index('<div class="row-detail">') + len('<div class="row-detail">')
    return row[i:row.index("</div>", i)]


def _last_id(c):
    return c.execute("SELECT MAX(id) FROM notification").fetchone()[0]


def _phone(kind, title, body, lane, issue_id=None, issue_title=""):
    """폰으로 나갈 note 의 꼴(발송 직전 손질 `notify.shape_note`) — 기록 갈래는 공장값이 「알림함만」이라 실제로 안 나가서 직접 짓는다."""
    n = notify.shape_note({"kind": kind, "title": title, "body": body, "url": "", "lane": lane, "issue_id": issue_id},
                          issue_title=issue_title)
    return n["title"], n["body"]


def test_row_outside_groups_shows_the_phone_title_and_gist():
    c = tracker.connect()
    try:
        iid = tracker.create(c, "알림함 꼴 맞추기", size="M")
        # 이슈 칸 없이 제목에만 `#N` — 묶음에 안 들고, 손질이 제목 번호로 이슈 제목을 짓는다
        notify.emit("dep_unblocked", f"선행 해제: #{iid} 알림함 꼴 맞추기", body="#99999 완료로 선행이 전부 풀렸다",
                    now="2026-12-16T10:00:00", conn=c)
        nid = _last_id(c)
        stored = c.execute("SELECT title, body FROM notification WHERE id=?", (nid,)).fetchone()
    finally:
        c.close()
    assert tuple(stored) == (f"선행 해제: #{iid} 알림함 꼴 맞추기", "#99999 완료로 선행이 전부 풀렸다")      # 원장 그대로
    phone_title, phone_body = _phone("dep_unblocked", *stored, "log", issue_title="알림함 꼴 맞추기")
    assert phone_title == f"기록 · #{iid} 알림함 꼴 맞추기"
    row = _row_html(notifications.render_page("tok"), nid)
    assert _name(row) == phone_title
    assert f'data-title="{phone_title}"' in row                          # 거르기 칸도 보이는 제목을 본다
    gist = phone_body.split("\n")[0]
    assert gist == "선행 해제 — #99999 완료로 선행이 전부 풀렸다"
    detail = _detail(row)
    assert detail.endswith(" · 선행 해제 — #99999 완료로 선행이 전부 풀렸다")   # #99999 는 없는 이슈라 글자 그대로
    assert "→" not in detail                                            # 갈 곳 줄은 행 링크가 맡는다
    assert detail.count("선행 해제") == 1                                # 요지 머리와 같은 종류 낱말은 겹쳐 세우지 않는다


def test_row_in_an_issue_group_puts_the_gist_on_the_title_line():
    c = tracker.connect()
    try:
        iid = tracker.create(c, "묶음 이슈", size="M")
        notify.emit("session_end", f"■ 세션 종료: #{iid} 묶음 이슈", body="판정: 고쳤다\n할 일: 없음",
                    issue_id=iid, now="2026-12-16T10:00:00", conn=c)
        nid = _last_id(c)
    finally:
        c.close()
    html = notifications.render_page("tok")
    row = _row_html(html, nid)
    title, body = _phone("session_end", f"■ 세션 종료: #{iid} 묶음 이슈", "판정: 고쳤다\n할 일: 없음", "log", iid, "묶음 이슈")
    gist = body.split("\n")[0]
    assert title == f"기록 · #{iid} 묶음 이슈"
    assert _name(row) == f"기록 · {gist}" == "기록 · 세션 종료 — 판정: 고쳤다"
    assert "판정" not in _detail(row)                                      # 요지는 제목 줄 한 번만
    assert f"#{iid} 묶음 이슈" in html                                       # 이슈는 묶음 머리가 말한다


def test_rows_out_of_reach_of_the_shaping_keep_the_old_text():
    c = tracker.connect()
    try:
        notify.emit("acct_switch", "🔁 계정 전환: a → b", body="한도에 닿아 바꿨다", now="2026-12-16T10:00:00", conn=c)
        nid = _last_id(c)
    finally:
        c.close()
    row = _row_html(notifications.render_page("tok"), nid)
    assert _name(row) == "계정 전환: a → b"                                 # 계정 종류는 폰도 손질하지 않는다
    assert _detail(row).endswith(" · 한도에 닿아 바꿨다")


def test_cut_gist_drops_a_half_issue_number():
    """요지가 `#1234` 한가운데서 잘리면 남은 `#12` 는 다른 실존 이슈로 가는 링크가 된다 — 걷는다(`_body_text` 와 같은 까닭)."""
    assert notifications._gist_html("가 나 #12…", {12}) == "가 나 …"
    assert '<a href="/issues/12">#12</a>' in notifications._gist_html("가 #12 나", {12})
