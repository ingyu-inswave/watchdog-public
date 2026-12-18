"""내 요청(이슈 #20161) 쪽·조각·판 HTML 과 길 — 진짜 소켓 콘솔(`LiveConsole`)로 GET 한다. 시각은 「오늘 12:00」 기준 상대값이다."""
import datetime as dt
import re

import pytest

import config
import myreq
import myreq_data as d
import myreq_stage
import myreq_view
import tracker
from helpers import LiveConsole

NOW = dt.datetime.combine(dt.date.today(), dt.time(12, 0))


def _judge(conn, ids, today):
    return lambda iid: {"kind": "idle", "word": "대기", "short": "", "perm": False, "live_known": True}


@pytest.fixture(autouse=True)
def _fixed(monkeypatch):
    monkeypatch.setattr(myreq_view, "_now", lambda: NOW)
    monkeypatch.setattr(myreq_stage, "make_judge", _judge)
    monkeypatch.setattr(myreq_stage, "ladder_of", lambda conn, iid, sid: {})
    myreq._MEMO.clear()
    yield
    myreq._MEMO.clear()


def seed(n_new=0):
    """기술지원 창 하나(답 알림이 온 물음 덩이 — 번호 없는 새 결과) · 창에서 넘긴 이슈 하나(리포트 — 새 결과) ·
    `n_new` 개의 작업 이슈(직접 보낸 글 + 리포트 — 새 결과). → dict(f, x, rx, works)."""
    conn = tracker.connect()
    try:
        f = d.issue(conn, "현장", at=d.stamp(NOW, 900), tags="기술지원")
        d.chat(conn, f, d.stamp(NOW, 200), d.SID, "c00000001", "서버에 무엇이 깔려 있는지 알려 줘")
        d.note(conn, f, d.stamp(NOW, 190), f"#{f} 깔린 것은 톰캣 하나다")
        d.chat(conn, f, d.stamp(NOW, 100), d.SID2, "c00000002", "이건 이슈로 올려서 고쳐 줘")
        x = d.issue(conn, "올린 일", at=d.stamp(NOW, 98), src_session=d.SID2[:8], src_detail="issue-new",
                    state="done", done_at=d.stamp(NOW, 50))
        rx = d.report(conn, x, d.stamp(NOW, 50), verdict="올린 일 통과")
        works = []
        for k in range(n_new):
            w = d.issue(conn, f"작업 {k}", at=d.stamp(NOW, 700), state="done", done_at=d.stamp(NOW, 40 - k))
            d.chat(conn, w, d.stamp(NOW, 600 - k), d.SID, f"c1{k:07d}", f"작업 {k} 을 맡긴다 이렇게 해 줘")
            d.report(conn, w, d.stamp(NOW, 40 - k), verdict=f"작업 {k} 통과")
            works.append(w)
        return {"f": f, "x": x, "rx": rx, "works": works}
    finally:
        conn.close()


def get(path):
    with LiveConsole() as lc:
        return lc.get(path)


def rows_of(body):
    return re.findall(r'<a class="rq-row[^"]*"[^>]*>.*?</a>', body, re.S)


def test_empty_console_renders_both_views():
    with LiveConsole() as lc:
        s, body = lc.get("/requests")
    assert s == 200 and 'data-fresh="issues decisions perms"' in body
    assert body.count("맡긴 일이 아직 없다") == 2
    assert re.search(r'<section data-rq-view="res" hidden', body) and 'data-rq-view="sent">' in body


def test_view_param_shows_result_view():
    s, body = get("/requests?view=res")
    assert s == 200
    assert re.search(r'<section data-rq-view="sent" hidden', body) and 'data-rq-view="res">' in body
    assert 'data-v="res" aria-checked="true"' in body and 'data-rq data-view="res"' in body


def test_rows_band_all_and_bad_values():
    seed(n_new=7)
    s, body = get("/requests/rows?view=res&band=new&all=1")
    assert s == 200 and len(rows_of(body)) == 9
    assert "data-more" not in body and "rq-all" in body
    for bad in ("view=x", "view=res&band=zz", "view=res&band=new&all=2", "view=sent&before=nope", "view=res&before=2026-01-01"):
        assert get(f"/requests/rows?{bad}")[0] == 400, bad


def test_more_buttons_only_over_each_limit():
    seed(n_new=4)
    s, body = get("/requests?view=res")
    band = re.search(r'<section class="rq-band" data-band="new" data-total="6">.*?</section>', body, re.S).group(0)
    assert len(re.findall(r'class="rq-it"', band)) == 6
    more = re.findall(r'<button type="button" class="rq-more (l\d)" data-more="new">(.*?)</button>', band)
    assert more == [("l3", "3건 더 보기"), ("l5", "1건 더 보기")]


def test_item_panel_has_one_primary():
    seed()
    s, body = get("/requests?view=res")
    keys = re.findall(r'data-key="(u:[^"]+)"', body)
    assert keys
    for k in keys:
        s, panel = get(f"/requests/item?key={k}")
        assert s == 200, k
        assert len(re.findall(r'class="rq-btn pri"', panel)) == 1, k
    skey = re.search(r'data-key="(s:[^"]+)"', body).group(1)
    s, panel = get(f"/requests/item?key={skey}")
    assert s == 200 and len(re.findall(r'class="rq-btn pri"', panel)) == 1 and "data-goto=" in panel
    assert get("/requests/item?key=u:hand:0:0")[0] == 404
    assert get("/requests/item?key=zz")[0] == 404


def test_rows_link_to_the_message():
    s_ = seed()
    s, body = get("/requests?view=res")
    row = next(r for r in rows_of(body) if f'<span class="rq-no">#{s_["x"]}</span>' in r)
    assert f'href="/issues/{s_["f"]}/talk#m-c00000002"' in row
    assert f'data-o="/issues/{s_["x"]}/report/{s_["rx"]}"' in row
    assert f'data-seen="/issues/{s_["x"]}/seen"' in row and f'data-talk="/issues/{s_["x"]}/talk"' in row


def test_relay_prefix_on_every_address(monkeypatch):
    seed(n_new=1)
    monkeypatch.setattr(config, "base_path", lambda: "/x")
    s, body = get("/requests?view=res")
    rows = rows_of(body)
    assert rows
    for r in rows:
        for attr in ("href", "data-o", "data-talk"):
            for v in re.findall(fr'{attr}="([^"]*)"', r):
                assert v.startswith("/x/"), (attr, v)
    assert 'data-rq-rows="/x/requests/rows"' in body and 'data-rq-item="/x/requests/item"' in body
    key = re.search(r'data-key="(u:hand:[^"]+)"', body).group(1)
    panel = myreq_view.render_item({"key": [key]})[1]
    assert all(v.startswith("/x/") for v in re.findall(r'href="([^"]*)"', panel))


def test_no_issue_number_for_field_question():
    s_ = seed()
    for view in ("res", "sent"):
        s, body = get(f"/requests?view={view}")
        rows = rows_of(body)
        assert rows
        assert not any(re.search(fr'#{s_["f"]}(?!\d)', r) for r in rows), view
    s, body = get("/requests?view=res")
    ask = next(r for r in rows_of(body) if "c00000001" in r)
    assert "rq-no" not in ask and "<b>답</b>" in ask


def test_sent_view_dests_and_search():
    s_ = seed()
    s, body = get("/requests")
    assert "오늘 · " in body and "보낸 요청 2" in body
    srow = next(r for r in rows_of(body) if "이건 이슈로" in r)
    assert f'<b>#{s_["x"]}</b>' in srow and 'data-key="s:' in srow
    s, frag = get("/requests/rows?view=res&q=%EC%98%AC%EB%A6%B0")       # 「올린」
    assert s == 200 and frag.startswith('<i hidden data-wd-total="1" data-q="올린">')
    s, frag = get("/requests/rows?view=sent&q=zzz")
    assert 'data-wd-total="0"' in frag and "fbox-zero" in frag


def test_done_fold_and_open():
    conn = tracker.connect()
    try:
        w = d.issue(conn, "옛 일", at=d.stamp(NOW, 4000), state="done", done_at=d.stamp(NOW, 3000))
        d.chat(conn, w, d.stamp(NOW, 3500), d.SID, "c00000009", "옛 일을 맡긴다 이렇게 해 줘")
        d.report(conn, w, d.stamp(NOW, 3000), verdict="옛 결과")
    finally:
        conn.close()
    s, body = get("/requests?view=res")
    assert 'data-more="done" aria-expanded="false"' in body and "이번 주 1" in body
    done = re.search(r'<section class="rq-band rq-done" data-band="done" data-total="1">(.*?)</section>', body, re.S).group(1)
    assert "rq-row" not in done
    s, frag = get("/requests/rows?view=res&band=done&all=1")
    assert s == 200 and 'aria-expanded="true"' in frag and len(rows_of(frag)) == 1


def test_root_does_not_wear_shell_list_marker():
    """뿌리에 `data-rows` 를 달면 셸 키 바탕(web/kbdbase.js `[data-rows] > *`)이 머리·거르기 칸·판을 목록 행으로 세어 j/k 가 그리로
    걷는다 — 조각 주소는 `data-rq-rows` 로 싣는다. 거르기 0건 줄은 찾기 글이 있어도 쪽에 하나 숨은 채 선다(거르기 칸이 쥔다)."""
    seed(n_new=1)
    for path in ("/requests", "/requests?q=%EC%97%86%EB%8A%94%EB%82%B1%EB%A7%90"):
        s, body = get(path)
        assert s == 200
        assert not re.search(r"\sdata-rows[=\s>]", body)
        assert re.search(r'</section></div>\s*<div class="fbox-zero" data-wd-fzero[^>]* hidden>', body) or \
            re.search(r'</section><div class="fbox-zero" data-wd-fzero[^>]* hidden>', body)


def test_title_is_the_shell_heading_only():
    """제목은 셸 머리의 h1 하나다 — 쪽 안에 「내 요청」 h1 을 또 두면 폰·데스크톱 모두 제목이 두 줄로 겹친다(작업 10 하네스 그림).
    좁은 폭 찾기 아이콘은 나눔과 같은 줄(`.rq-tools`)에 선다."""
    s, body = get("/requests")
    assert s == 200
    assert len(re.findall(r"<h1[\s>]", body)) == 1 and re.search(r"<h1[^>]*>내 요청", body)
    tools = re.search(r'<div class="rq-tools">(.*?)</div><div class="rq-cols">', body, re.S)
    assert tools and 'data-rq-find' in tools.group(1) and 'class="rq-seg"' in tools.group(1)


def test_primary_button_key_hint_is_readable():
    """주 단추(`.rq-btn.pri`) 안 키 표지는 셸 kbd 의 밝은 바탕을 걷고 단추 글자색을 쓴다 — 아니면 흰 글자가 밝은 칸에 얹혀 안 읽힌다
    (작업 10 하네스 1280 판 그림). 셸의 같은 꼴은 `.sw-btn.sw-primary kbd`."""
    import ui
    assert re.search(r"\.rq-btn\.pri kbd\{[^}]*background:transparent[^}]*color:var\(--accent-ink\)", ui.MYREQ_CSS)


def test_empty_first_page_offers_older_not_empty_line():
    """첫 쪽(사흘)과 그 앞 주가 비어도 더 앞 글이 있으면 「맡긴 일이 아직 없다」 대신 「더 앞」 단추가 선다."""
    conn = tracker.connect()
    try:
        w = d.issue(conn, "작업", at=d.stamp(NOW, 30 * 1440), state="doing")
        d.chat(conn, w, d.stamp(NOW, 20 * 1440), d.SID, "c00000001", "스무 날 전에 맡긴 일이다 이렇게")
    finally:
        conn.close()
    body = get("/requests")[1]
    sent = body.split('data-rq-view="sent"', 1)[1].split("</section>", 1)[0]
    assert myreq_view.EMPTY not in sent
    assert f'data-before="{(NOW.date() - dt.timedelta(days=19)).isoformat()}"' in sent and "1건 보기" in sent


def test_talk_buttons_use_forum_not_arrow_right_alt():
    """이슈 #20279 판 2 어긋남 35 — 「#N 대화」는 `forum`(`arrow_right_alt` 는 「그리로 가기」 몫)."""
    src = open(myreq_view.__file__, encoding="utf-8").read()
    calls = re.findall(r'_btn\(f"#\{int\(u\[\'no\'\]\)\} 대화", "(\w+)"', src)
    assert calls == ["forum", "forum"]
