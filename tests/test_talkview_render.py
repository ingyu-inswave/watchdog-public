"""대화 면 흐름 그리기(`talkview`, 이슈 #2245 판단 6·9·12·13·23·29·44·45·58) — `talkflow.build` 결과를 손으로 지은 dict 로 넣어
HTML 만 잰다. 이력 한 줄·이음매·묶음·앞 회차 줄·접힌 보관 회차·받는 세션 조각."""
import html
import json
import re
import time

import pytest

import driver
import sessionchat
import talkflow
import talkview
import talk_data as tk
import tracker
import ui


def _f(items, threads=()):
    return {"items": items, "threads": list(threads), "window": {"start": tk.loc(0), "next": None, "first": True},
            "cuts": {}, "relay": None, "views": {}}


def _th(n, seam, **kw):
    return dict({"n": n, "seam": seam, "sid8": f"{n:08x}", "sid": tk.sid_of(n), "at": tk.loc(n * 60),
                 "ms": tk.ms(n * 60), "row": {"tmux": f"#9 {n}회", "model": "opus", "id": n}, "from_n": n - 1,
                 "batch": False, "only": seam != "shared"}, **kw)


def _hist(kind, sec, row=None, rows=(), rnd=None, key=None):
    ev = {"kind": kind, "at": tk.loc(sec), "round": rnd, "row": row or {}, "rows": list(rows)}
    return {"kind": "hist", "key": key or f"h:{kind}:{(row or {}).get('id', '')}", "ms": tk.ms(sec), "ev": ev}


def _tool(i, start, end, name="Bash", cmd="ls"):
    return {"t": "tool", "id": f"t{i}", "name": name, "input": {"command": cmd} if name == "Bash" else {"file_path": "/a"},
            "ts": tk.z(start), "end_ts": tk.z(end), "error": False, "result": "ok"}


def _line(e, fold=""):
    k = f"t:{e['id']}"
    html = sessionchat._tool_html(e, key=k, now_kind="", now_tool_id=None, card=True, gist=talkview.gist)
    return sessionchat.Line(sessionchat._ms(e["ts"]), k, html, "tool", e)


def _render(items, threads=(), **kw):
    return "".join(talkview.render_items(9, _f(items, threads), token="t", **kw))


def test_history_line_clips_at_110_and_times_are_hh_mm():
    ev = {"kind": "log", "at": tk.loc(5), "round": None, "rows": [],
          "row": {"id": 3, "text": "가" * 150, "at": tk.loc(5), "src_kind": "cli"}}
    h = "".join(talkview.render_items(9, _f([{"kind": "hist", "key": "h:log:3", "ms": tk.ms(5), "ev": ev}]), token="t"))
    assert "<summary>전문 펼치기</summary>" in h and ("가" * 110) in h
    assert f'<time title="{tk.loc(5)[11:]}">{tk.loc(5)[11:16]}</time>' in h


def test_short_one_line_log_has_no_fold_and_carries_kind_and_epoch():
    h = _render([_hist("log", 7, {"id": 4, "text": "짧은 글", "at": tk.loc(7)})])
    assert "전문 펼치기" not in h and "짧은 글" in h
    assert 'class="ln hist"' in h and 'data-kind="log"' in h and f'data-at="{tk.ms(7)}"' in h


def test_seams_by_kind():
    items = [{"kind": "seam", "key": f"s:{n:08x}", "ms": tk.ms(n), "th": _th(n, k), "sub": "", "text_log": None,
              "cut": None, "ho": "file" if k == "handoff" else ""} for n, k in ((1, "launch"), (2, "handoff"), (3, "shared"))]
    h = "".join(talkview.render_items(9, _f(items), token="t"))
    assert "1회차 · " in h and "새로 띄움 · opus" in h and 'id="s-00000001"' in h
    assert "2회차 · 1회차에서 인계" in h and 'href="/issues/9/handoff"' in h
    assert 'href="/issues/9/talk?session=00000003"' in h and "그 대화 보기" in h


def test_handoff_seam_prefers_paired_remainder_log_then_says_it_is_gone():
    log = {"id": 31713, "text": "[잔여 본문] 다음 회차는 이것을 한다", "at": tk.loc(1)}
    a = {"kind": "seam", "key": "s:00000002", "ms": tk.ms(120), "th": _th(2, "handoff"), "sub": "", "text_log": log,
         "cut": None, "ho": "file"}
    b = {"kind": "seam", "key": "s:00000003", "ms": tk.ms(180), "th": _th(3, "handoff", from_n=None), "sub": "",
         "text_log": None, "cut": None, "ho": "gone"}
    h = _render([a, b])
    assert "<details" in h and "다음 회차는 이것을 한다" in h and "/handoff" not in h
    assert "인계문은 그 워크트리에 있었다 — 지금 찾을 수 없다" in h
    assert "3회차 · " in h and "None" not in h                       # 앞 회차를 모르는 인계(from_n None)도 선다


def test_handoff_seam_of_an_unread_pc_says_unknown_and_opens_the_reason():
    h = _render([{"kind": "seam", "key": "s:00000003", "ms": tk.ms(180), "th": _th(3, "handoff"), "sub": "", "text_log": None, "cut": None,
                  "ho": "unknown"}])
    assert "인계문이 있는지 모른다" in h and 'href="/issues/9/handoff"' in h and talkview.HANDOFF_GONE not in h


def test_ledger_seam_points_at_the_ledger_and_never_at_a_handoff_file():
    """조수는 HANDOFF.md 를 안 쓴다(이슈 #20640) — 이음매는 원장을 말하고, 마지막 것만 원장 자리로 간다."""
    a, b = ({"kind": "seam", "key": f"s:{n:08x}", "ms": tk.ms(n * 60), "th": _th(n, "handoff"), "sub": "", "text_log": None,
             "cut": None, "ho": ho} for n, ho in ((2, "told"), (3, "ledger")))
    told, led = _render([a]), _render([b])
    assert "조수 원장으로 넘겼다" in told and "<a " not in told
    assert '<a href="/issues/9#ledger">조수 원장 보기</a>' in led
    for h in (told, led):
        assert "/handoff" not in h and "HANDOFF" not in h and "워크트리" not in h


def test_cut_seam_offers_loading_the_front_part():
    cut = {"offset": 4096, "first_ms": tk.ms(400)}
    s = {"kind": "seam", "key": "s:00000001", "ms": tk.ms(60), "th": _th(1, "launch"), "sub": "겹친 줄", "text_log": None,
         "cut": cut, "ho": ""}
    h = _render([s])
    assert f"이 회차 앞부분({tk.loc(60)[11:16]}~{tk.loc(400)[11:16]})은 길어 접었다" in h
    assert 'data-before="00000001:4096"' in h and "앞부분 불러오기" in h and "겹친 줄" in h


def test_batch_seam_folds_and_its_lines_carry_data_fold():
    th = _th(4, "commit", batch=True, row={"tmux": "batch-edge-push", "model": "", "id": 4})
    s = {"kind": "seam", "key": "s:00000004", "ms": tk.ms(240), "th": th, "sub": "", "text_log": None, "cut": None,
         "ho": "", "fold": "00000004"}
    ln = {"kind": "line", "key": "t:t1", "ms": tk.ms(250), "line": _line(_tool(1, 250, 251)), "sid8": "00000004",
          "fold": "00000004"}
    h = _render([s, ln])
    assert 'class="seam sfold"' in h and 'role="button"' in h
    assert (f"커밋 세션 00000004 · {tk.loc(240)[11:16]} batch-edge-push · 이 이슈에만 붙음 · 도구 1번 · 세션 글 0 · "
            f"{tk.loc(250)[11:16]}~{tk.loc(250)[11:16]}") in h
    assert re.search(r'data-k="t:t1"[^>]*data-fold="00000004"', h)


def test_bundle_head_counts_and_wall_clock():
    tools = [_tool(1, 10, 11), _tool(2, 20, 30, "Edit"), _tool(3, 40, 50), _tool(4, 60, 104)]
    b = {"kind": "bundle", "key": "b:t1", "ms": tk.ms(10), "lines": [_line(e) for e in tools], "sid8": "00000001", "fold": ""}
    h = _render([b])
    assert "도구 4번 · Bash 3 · Edit 1 · 1분 34초" in h
    assert 'class="tb"' in h and 'data-k="b:t1"' in h and 'aria-expanded="false"' in h
    assert h.count('data-k="t:t') == 4                                   # 안쪽 도구 줄은 제 열쇠를 든다


def test_session_line_times_become_hh_mm_with_seconds_in_title():
    html = sessionchat._keyed("u1", "div", "ln say", f'<div>말</div><time>{tk.loc(9)[11:19]}</time>')
    ln = {"kind": "line", "key": "u1", "ms": tk.ms(9), "line": sessionchat.Line(tk.ms(9), "u1", html, "say", None),
          "sid8": "00000001", "fold": ""}
    h = _render([ln])
    assert f'<time title="{tk.loc(9)[11:19]}">{tk.loc(9)[11:16]}</time>' in h and "data-fold" not in h


def test_say_time_cell_carries_context_usage_and_growth_in_the_tooltip():
    """5-4 — 세션 글 시각 칸은 「13:27 · 127K」, 툴팁에 초·사용량·앞 글 대비. usage 없는 글은 시각만. 줄을 한 번에 그리든
    새 줄만 따로 그리든 같은 글이다(같은 `_say_html` 를 지난다)."""
    def line(k, sec, **kw):
        e = {"text": f"글 {k}", "ts": tk.z(sec), **kw}
        html = sessionchat._say_html(e, k, ctx_note=True)
        return {"kind": "line", "key": k, "ms": tk.ms(sec), "line": sessionchat.Line(tk.ms(sec), k, html, "say", None),
                "sid8": "00000001", "fold": ""}
    h = _render([line("a", 9, ctx=127_400, ctx_d=12_300), line("b", 20, ctx=850), line("c", 30)])
    hms = tk.loc(9)[11:19]
    assert (f'<time title="{hms} · 컨텍스트 127K · 앞 글보다 +12K">{hms[:5]}<span class="ctxu"> · 127K</span></time>') in h
    assert f'<time title="{tk.loc(20)[11:19]} · 컨텍스트 850">' in h and ' · 850</span>' in h
    assert f'<time title="{tk.loc(30)[11:19]}">{tk.loc(30)[11:16]}</time>' in h
    # 정보 면(`ctx_note` 없음)은 시각만 그대로
    assert "data-ctx" not in sessionchat._say_html({"text": "x", "ts": tk.z(1), "ctx": 5000}, "k")
    assert sessionchat.tok(-85_000, sign=True) == "-85K" and sessionchat.tok(999_600) == "1.0M" and sessionchat.tok(0, sign=True) == "+0"


def _say(k, sec, who):
    e = {"text": f"글 {k}", "ts": tk.z(sec)}
    html = sessionchat._say_html(e, k, who=who, clip=False)
    return {"kind": "line", "key": k, "ms": tk.ms(sec), "line": sessionchat.Line(tk.ms(sec), k, html, "say", None),
            "sid8": "00000001", "fold": ""}


def _tline(i, sec):
    ln = _line(_tool(i, sec, sec + 1))
    return {"kind": "line", "key": ln.key, "ms": ln.ms, "line": ln, "sid8": "00000001", "fold": ""}


def test_continued_session_line_is_marked_only_after_same_name_across_tools():
    """이어 쓴 세션 글(#2342) — 같은 이름표 글 사이에 도구 줄·묶음만 있으면 `cont`. 회차가 엇갈리면(3회차 뒤 2회차, 독립 확인
    실측) 이름이 달라 안 단다. 다른 줄(이력)이 끼면 끊는다. 표지가 달린 줄은 지문도 바뀌고 `data-at` 이 그대로 붙는다."""
    b = {"kind": "bundle", "key": "b:t5", "ms": tk.ms(31), "lines": [_line(_tool(5, 31, 32)), _line(_tool(6, 33, 34))]}
    items = [_say("a", 10, "세션 · 3회차"), _tline(1, 20), _say("b", 25, "세션 · 3회차"), b, _say("c", 40, "세션 · 3회차"),
             _tline(2, 45), _say("d", 50, "세션 · 2회차"), _say("e", 55, "세션 · 2회차"),
             _hist("log", 60, {"id": 4, "text": "끼어든 이력", "at": tk.loc(60)}), _say("f", 65, "세션 · 2회차")]
    h = _render(items)
    cls = dict(re.findall(r'<div class="(ln say[^"]*)" data-k="(\w)"', h)[i][::-1] for i in range(6))
    assert cls == {"a": "ln say", "b": "ln say cont", "c": "ln say cont", "d": "ln say", "e": "ln say cont", "f": "ln say"}
    plain = _render([_say("b", 25, "세션 · 3회차")])
    hb = lambda s: re.search(r'data-k="b" data-h="([0-9a-f]{10})" data-at=', s)[1]
    assert hb(h) != hb(plain)


def test_gist_drops_cd_and_env_prefixes():
    assert talkview.gist("Bash", {"command": "cd /a/b && X=1 && git status\nmore"}) == "git status"
    assert talkview.gist is talkflow.gist


def test_older_line_is_a_button_or_the_first_record_note():
    nxt = {"kind": "older", "key": "older", "ms": None, "next": tk.loc(30), "first": False}
    h = _render([nxt])
    assert f'data-act="older" data-from="{tk.loc(30)}"' in h and "앞 회차 불러오기" in h and "expand_less" in h
    first = {"kind": "older", "key": "older", "ms": None, "next": None, "first": True}
    assert f"여기가 첫 기록이다 — {tk.loc(0)[5:10]}" in _render([first])


def test_expired_rounds_fold_into_one_line():
    ths = [dict(_th(n, "expired"), past=True) for n in (2, 3, 4)]
    fold = {"kind": "fold", "key": "f:00000002", "ms": tk.ms(120), "threads": ths}
    h = _render([fold])
    assert "2~4회차 · 보관 기간이 지나 대화가 없다 · 3개" in h and h.count("<summary") == 1
    ths[1]["past"] = False                 # 하나라도 기간 탓이라 말할 수 없으면 찾지 못했다고만 한다(이슈 #20914)
    assert "2~4회차 · 기록 파일을 찾지 못했다 · 3개" in _render([fold])


def test_history_kinds_link_where_the_info_face_does():
    q = _hist("dec_q", 10, rows=[{"id": 77, "seq": 1, "title": "무엇을 고르나", "state": "open"}],
              row={"id": 77}, key="h:dec_q:77")
    a = _hist("dec_a", 20, row={"id": 78}, rows=[{"id": 78, "title": "첫째", "answer": "가", "state": "answered"},
                                                {"id": 79, "title": "둘째", "answer": "나", "state": "answered"}])
    r = _hist("report", 30, row={"id": 5, "title": "결과", "verdict": "통과", "created": tk.loc(30)})
    e = _hist("round_end", 40, row={"id": 1, "created": tk.loc(0)}, rnd=1)
    c = _hist("child", 50, row={"id": 12, "title": "후속 일", "state": "todo"})
    h = _render([q, a, r, e, c])
    # 열린 결정은 그 결정에서 바닥 칸 결정 카드를 편다(이슈 #2403 판단 10 — 정보 면 `#d<id>` 대신)
    assert "결정 필요 · 무엇을 고르나" in h and 'href="#dec-77" data-dec="77">결정 카드에서 답하기</a>' in h
    assert "결정 답함 · 첫째 → 가" in h and "결정 답함 · 둘째 → 나" in h
    assert "결과 리포트 5 · 결과" in h and 'href="/issues/9/report/5"' in h and "통과" in h
    assert "1회차 끝남 · " in h and 'href="/issues/12"' in h
    for ic in ("priority_high", "check_circle", "description", "stop_circle", "subdirectory_arrow_right"):
        assert f">{ic}</span>" in h


def test_answered_decision_line_counts_images_and_shows_a_48px_row():
    """이슈 #2403 판단 24 — 「결정 답함」 줄은 그림 꼬리의 경로 대신 「· 그림 n장」이고, 그 아래 답마다 `[data-flow]` 로 묶인
    그림 줄(`a.tm-shot[data-shot]` — 대화 면 덮개가 그 답의 그림만 넘긴다)이 선다."""
    tail = " — 답 그림 2장(Read 도구로 열어 봐라): a.png(#31) → /x/31.png · b.png(#32) → /x/32.png"
    a = _hist("dec_a", 20, row={"id": 78}, rows=[{"id": 78, "title": "첫째", "answer": "1) 가" + tail, "state": "answered"}])
    h = _render([a])
    assert "결정 답함 · 첫째 → 1) 가 · 그림 2장" in h and "/x/31.png" not in h
    assert '<div class="dgot" data-flow>' in h and 'data-shot="/issues/9/file/31/img"' in h and 'data-shot="/issues/9/file/32/img"' in h


def test_attach_line_names_size_and_links_the_file():
    h = _render([{"kind": "attach", "key": "a:6", "ms": tk.ms(3),
                  "row": {"id": 6, "name": "log.txt", "bytes": 2048, "created": tk.loc(3)}}])
    assert '첨부 · <a href="/issues/9/file/6" download>log.txt</a> · 2KB' in h and 'data-kind="attach"' in h   # download 가 없으면 폰 셸이 화면 이동으로 본다(#20604)


def test_history_keys_do_not_move_when_the_first_question_is_answered():
    """1초 갱신의 열쇠 맞추기(`web/sessionchat.js` merge)가 펼침을 지키려면 열쇠가 갱신 사이에 그대로여야 한다 — 결정
    물음 상자의 첫 물음이 답으로 빠져도(build 가 `row` 를 남은 첫 물음으로 바꾼다) 사건 시각이 같으면 같은 열쇠다."""
    rows = [{"id": 1, "seq": 1, "title": "가", "state": "open"}, {"id": 2, "seq": 2, "title": "나", "state": "open"}]
    before = _render([_hist("dec_q", 10, row=rows[0], rows=rows, key="h:dec_q:1")])
    after = _render([_hist("dec_q", 10, row=rows[1], rows=rows[1:], key="h:dec_q:2")])
    k = lambda h: re.search(r'data-k="([^"]+)"', h)[1]
    assert k(before) == k(after)


def test_keys_are_shared_with_the_dock_pieces():
    keys = sessionchat._Keys()
    talkview.render_items(9, _f([_hist("log", 1, {"id": 1, "text": "x", "at": tk.loc(1)})]), token="t", keys=keys)
    assert keys("h:log:1") == "h:log:1~2"


def test_tab_html_is_a_dot_for_live_kinds_and_a_word_for_the_link():
    """#2291 — 대화 탭은 상태 글 없이 산 상태의 점 하나다. 색 갈래 `ok` 는 `st ok`(초록 점), `warn` 은 `st warn`(주황 점),
    `idle`(쉬는 중·종료됨·상태 모름)은 점이 없다. 상태 낱말은 `data-word` 로만 실어 링크 이름이 된다."""
    for kind, tone, word in (("busy", "ok", "작업 중"), ("waking", "ok", "깨우는 중"), ("relay", "ok", "다음 회차 뜨는 중"),
                             ("card", "warn", "나를 기다림"), ("perm", "warn", "나를 기다림"), ("limit", "warn", "계정 한도")):
        h = talkview.tab_html(kind)
        assert h == (f'<span class="st {tone}" data-kind="{kind}" data-word="{word}">'
                     '<i class="dot" aria-hidden="true"></i></span>'), kind
    for kind, word in (("idle", "쉬는 중"), ("gone", "종료됨"), ("unknown", "상태 모름"), ("loading", "불러오는 중")):
        h = talkview.tab_html(kind)
        assert h == f'<span class="st idle" data-kind="{kind}" data-word="{word}"></span>', kind
    assert 'class="msr"' not in talkview.tab_html("busy") and 'class="tx"' not in talkview.tab_html("busy")


def test_faces_nav_names_the_talk_link_with_the_status_word():
    """#2291 — 면 전환은 「정보」「대화」 두 글 탭이고 상태 낱말은 대화 링크의 `title`·`aria-label` 에만 있다. 탭 상태가
    없으면(세션 없음) 이름은 「대화」."""
    nav = talkview.faces_nav(5, [], {}, current="talk", tab=talkview.tab_html("gone"))
    assert ('<a href="/issues/5/talk" aria-current="page" title="대화 — 종료됨" aria-label="대화 — 종료됨">대화'
            '<span class="tk-tabslot"><span class="st idle"') in nav
    assert '<a href="/issues/5#info">정보</a>' in nav and "종료됨</" not in nav
    bare = talkview.faces_nav(5, [], {}, current="info")
    assert 'title="대화" aria-label="대화">대화<span class="tk-tabslot"></span>' in bare


def _view(conn, iid, sid, *, team=False, kind="idle"):
    return {"team": team, "nl": {"kind": kind, "tool": None}, "prow": None,
            "late": None, "rows": [], "chats": [], "path": None, "pairs": [], "reg_rows": [], "mine_reg": {}}


def test_dock_pieces_name_button_sheet_and_tab():
    conn = tracker.connect()
    iid = tracker.create(conn, "받는 세션", size="S")
    ths = [_th(1, "launch"), _th(2, "expired"), _th(3, "shared")]
    keys = sessionchat._Keys()
    h = talkview.render_dock_pieces(conn, _view(conn, iid, ths[0]["sid"]), iid=iid, threads=ths, recv=ths[0]["sid"],
                                    lock="", relay=None, now=tk.T0, keys=keys)
    assert 'class="sc-headx"' in h and 'class="sc-mid"' in h and 'class="sc-subx"' in h
    assert 'class="sc-sheetx"' in h and 'class="sc-tabx"' in h
    # 받는 세션 칩(#2291) — 지금 줄이 아니라 열쇠 줄 `.sc-whox` 로 실려 작성 줄 맨 앞으로 간다. 이름·sid8 은 `title`·`aria-label`
    assert re.search(r'<span class="sc-whox" data-k="who" data-h="[0-9a-f]{10}"><button class="tk-who" type="button" '
                     r'data-act="sheet" aria-haspopup="dialog" title="받는 세션 고르기 — 지금 1회차\(#9 1회 · 00000001\)" '
                     r'aria-label="[^"]+"><span class="n">1회차</span><span class="msr"[^>]*>expand_more</span></button></span>', h)
    mid = h[h.index('class="sc-mid"'):h.index('class="sc-subx"')]
    assert "data-act=\"sheet\"" not in mid and "tk-who" not in mid and "who2" not in h
    radios = re.findall(r'name="tk-sid" value="([^"]+)"( checked)?', h)
    assert radios == [(ths[1]["sid"], ""), (ths[0]["sid"], " checked")]          # 최근이 위, 남과 나눈 실은 빠진다
    assert "보관 지남" in h and "지금 열리지 않는다(404)" in h and "터미널</a>" not in h   # 웹 터미널 단추는 걷었다(#2395)
    assert 'data-kind="idle"' in h


def test_dock_pieces_without_a_session_say_so():
    conn = tracker.connect()
    iid = tracker.create(conn, "빈", size="S")
    h = talkview.render_dock_pieces(conn, None, iid=iid, threads=[], recv="", lock="none", relay=None, now=tk.T0,
                                    keys=sessionchat._Keys())
    assert "보낼 세션이 없다" in h and 'class="sc-mid"' in h and "tk-who" not in h
    assert '<span class="sc-whox" data-k="who" data-h="' in h            # 빈 칩 줄 — 지난 칩을 걷는다


def test_real_build_renders_every_item_once_with_unique_keys(tmp_path, monkeypatch):
    """실제 `talkflow.build` 결과를 그대로 — 항목마다 한 줄, 조각 안 열쇠가 겹치지 않고, 같은 재료로 두 번 그리면 같다."""
    import transcript_data as td
    conn = tracker.connect()
    iid = tracker.create(conn, "끝에서 끝", size="S")
    s1, b1 = tk.session(conn, iid, 0, n=1)
    s2, b2 = tk.session(conn, iid, 100, n=2, origin="inherit")
    tracker.lease_add(conn, iid, "relay", b1, b2)
    tk.log(conn, iid, 30, "보통 기록")
    tk.log(conn, iid, 90, "[잔여 본문] 넘길 것", session=b1)
    tracker.add_decision(conn, iid, title="무엇을", body="본문", at=tk.loc(40))
    tracker.add_file(conn, iid, "로그.txt", 10)
    rows = [td.turn_user("일", "p1", ts=tk.z(1))]
    for i in (1, 2):
        rows += [td.tool_use("Bash", f"t{i}", ts=tk.z(10 + i)), td.tool_result(f"t{i}", ts=tk.z(10 + i))]
    tk.transcript(tmp_path, monkeypatch, s1, rows + [td.answer("일 말", ts=tk.z(20))])
    tk.transcript(tmp_path, monkeypatch, s2, [td.answer("이 말", ts=tk.z(120))])
    f = talkflow.build(conn, iid, frm=tk.loc(0))
    out = talkview.render_items(iid, f, token="t")
    assert len([h for h in out if 'class="ln day"' not in h]) == len(f["items"])   # 날짜 경계는 항목 밖이다(#2279)
    ks = [re.match(r'<\w+ class="[^"]*" data-k="([^"]+)"', h)[1] for h in out]
    assert len(ks) == len(set(ks))
    h = "".join(out)
    assert "결정 필요 · 무엇을" in h and "보통 기록" in h and "넘길 것" in h and 'class="tb"' in h
    assert "".join(talkview.render_items(iid, talkflow.build(conn, iid, frm=tk.loc(0)), token="t")) == h


def test_inner_folds_carry_a_key_from_their_line():
    """Task 7 리뷰 넘김 3 — 줄 안 접이(「커밋 n건」·「전문 펼치기」·인계 지시문)에 그 줄 열쇠를 딴 열쇠가 있다. 줄 지문이
    바뀌어 노드가 갈려도 `web/sessionchat.js` 의 `carry` 가 안쪽 열쇠 짝으로 펼침을 옮긴다(옮기기는 test_talk_js 가 잰다)."""
    rows = [{"id": 1, "sha": "a" * 40, "subject": "하나"}, {"id": 2, "sha": "b" * 40, "subject": "둘"}]
    h = _render([_hist("commits", 5, rows[0], rows=rows, key="h:commits:" + "a" * 40),
                 _hist("log", 6, {"id": 3, "text": "줄\n여럿"})])
    assert f'<details class="more" data-k="h:commits:{"a" * 40}:more"><summary>커밋 2건</summary>' in h
    assert '<details class="more" data-k="h:log:3:more"><summary>전문 펼치기</summary>' in h
    log = {"id": 31713, "text": "다음 회차는 이것을 한다", "at": tk.loc(1)}
    s = _render([{"kind": "seam", "key": "s:00000002", "ms": tk.ms(120), "th": _th(2, "handoff"), "sub": "",
                  "text_log": log, "cut": None, "ho": "file"}])
    assert '<details class="ho" data-k="s:00000002:ho">' in s


def test_view_handles_are_icon_only_with_names_and_pressed_state():
    """판단 4, #2291 — 넓은 창 세 칸은 아이콘만이고 이름은 `title`·`aria-label`, 지금 방식은 `aria-pressed`(처음은 묶음).
    좁은 창 단추는 지금 방식 아이콘 하나 + 「도구 보기: 묶음」. 보이는 글이 없다. 고른 값은 페이지 JS 가 기기 값으로 다시 단다."""
    h = talkview._views_html()
    for v, name, ic in talkview.VIEWS:
        on = "true" if v == "b" else "false"
        assert (f'data-act="view-set" data-v="{v}" title="{name}" aria-label="{name}" aria-pressed="{on}">'
                f'{ui.icon(ic)}</button>') in h
    assert 'role="group" aria-label="도구 보기"' in h and "aria-checked" not in h and 'role="radio"' not in h
    assert re.search(r'class="btn ghost tk-view1" data-act="view" title="도구 보기: 묶음 — 누르면 줄마다" aria-label="도구 보기: 묶음 — 누르면 줄마다">'
                     + re.escape(ui.icon("unfold_less")) + "</button>", h)
    assert re.sub(r"<[^>]+>", "", re.sub(r'<span class="msr"[^>]*>[a-z_]+</span>', "", h)) == ""   # 보이는 글이 없다


def _ymd(sec):
    return time.strftime("%Y-%m-%d", time.localtime(tk.ms(sec) / 1000))


def test_day_break_goes_before_the_first_line_of_a_new_day_only():
    """날짜 경계(#2279) — 앞 줄과 날이 다른 첫 줄 앞에만, 첫 줄 앞에는 없다. 열쇠는 `d:<날짜>`, `data-at` 이 없다."""
    d2 = 86400 * 2
    items = [_hist("log", s, {"id": n, "text": f"글{n}", "at": tk.loc(s)})
             for n, s in enumerate((0, 60, d2, d2 + 60), 1)]
    out = talkview.render_items(9, _f(items), token="t")
    days = [h for h in out if 'class="ln day"' in h]
    assert len(days) == len({_ymd(s) for s in (0, 60, d2, d2 + 60)}) - 1 >= 1
    assert 'class="ln day"' not in out[0]
    i = next(n for n, h in enumerate(out) if "글3" in h)
    assert 'class="ln day"' in out[i - 1] and 'role="separator"' in out[i - 1] and "data-at" not in out[i - 1]
    tm = time.localtime(tk.ms(d2) / 1000)
    assert f"{tm.tm_mon}월 {tm.tm_mday}일 ({talkview.WEEKDAYS[tm.tm_wday]})" in out[i - 1]
    assert f'data-k="d:{_ymd(d2)}"' in out[i - 1]
    assert 'class="ln day"' not in out[i + 1]


def test_day_label_names_the_year_only_for_other_years_and_older_line_has_no_break():
    """올해가 아닌 날은 연도를 단다. 시각 없는 줄(앞 회차 줄)은 날을 넘기지 않는다."""
    assert talkview._day_label("2001-02-03").startswith("2001년 2월 3일 (")
    this = time.localtime().tm_year
    assert talkview._day_label(f"{this}-01-01").startswith("1월 1일 (")
    out = talkview.render_items(9, _f([{"kind": "older", "key": "older", "next": None}]), token="t")
    assert not any('class="ln day"' in h for h in out)


# ── 판 3 미디어(Task 4) ─────────────────────────────────────────────────────

import base64  # noqa: E402
import os  # noqa: E402

import issue_file  # noqa: E402
import issue_report  # noqa: E402
import talkmedia  # noqa: E402
import transcript_data as td  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 24
PNG_B64 = base64.b64encode(PNG).decode()


def _info_face_html():
    """옛 조각(정보 면, `render_log`) — 그림 든 Read·그림 경로 든 Bash·그림 둘과 파일 하나를 실은 내 글. 시각·지문은 지운다."""
    rows = [td.turn_user("일", "p1", ts=tk.z(1)),
            td.tool_use("Read", "t1", {"file_path": "/srv/cache/a.png"}, tk.z(10)),
            td.tool_result("t1", "", tk.z(11), images=[("image/png", PNG_B64), ("image/png", PNG_B64)]),
            td.tool_use("Bash", "t2", {"command": "ls /srv/cache/a.png"}, tk.z(12)),
            td.tool_result("t2", "/srv/cache/b.png", tk.z(13)),
            td.answer("끝", ts=tk.z(14))]
    c = {"id": 1, "mid": "c1a2b3c4d", "sid": td.SID, "mode": "socket", "created": tk.loc(5), "updated": tk.loc(5),
         "state": "sent", "text": "사진", "fids": "1,2,3"}
    files = {1: ("a.jpg", True), 2: ("b.jpg", True), 3: ("r.pdf", False)}
    lad = {"st": "sent", "base": "", "recv": None, "read": None, "ans": None, "first": None, "branch": ""}
    out, _k = sessionchat.render_log(rows, [c], {c["mid"]: lad}, iid=9, files=files, alive=True)
    h = "\n".join(out)
    h = re.sub(r"<time>[0-9:]+</time>", "<time>T</time>", h)
    h = re.sub(r'data-h="[0-9a-f]+"', 'data-h=""', h)
    return re.sub(r'data-k="s:[^"]*"', 'data-k="s:"', h)


# 판 3 앞(977829db3) `_info_face_html()` 의 sha256 — 정보 면(옛 조각)은 판 3 밖이라 글자 하나 안 바뀐다(갈림길 4).
# 이슈 #20149 가 도구 칸 출력(`.out`)을 쓴 대로 두는 표지 짝(`ui.as_written`)으로 감싸 값을 바꿨다 — 화면 글자는 그대로다.
INFO_FACE_SHA = "099c8340308240238975b3f6545757d218b64f077dfe3d05646a3ed1afee3c0c"


def test_info_face_fragment_is_byte_identical():
    import hashlib
    h = _info_face_html()
    assert "max-width:160px" in h and "tm-" not in h and "data-shot" not in h
    assert hashlib.sha256(h.encode()).hexdigest() == INFO_FACE_SHA, "정보 면 출력이 판 3 앞과 다르다 — 앞부분:\n" + h[:1500]


def _media_tool(e, sid="", sent=None, iid=9):
    return sessionchat._tool_html(e, key=f"t:{e['id']}", now_kind="", now_tool_id=None, card=True, gist=talkview.gist,
                                  sid=sid, iid=iid, sent=sent)


def _read(tid, path, imgs, sec=10):
    return {"t": "tool", "id": tid, "name": "Read", "input": {"file_path": path}, "ts": tk.z(sec), "end_ts": tk.z(sec + 1),
            "error": False, "result": "", "imgs": imgs}


def test_read_image_line_has_talk_img():
    sid = tk.sid_of(1)
    one = _media_tool(_read("toolu_a1", "/srv/cache/after.png", 1), sid=sid)
    src = f"/issues/9/talk/img?sid={sid}&amp;tid=toolu_a1&amp;n=0"
    assert (f'<a class="tm-shot" href="{src}" data-shot="{src}" target="_blank" rel="noopener">'
            f'<img loading="lazy" src="{src}" alt="after.png"></a>') in one
    assert "tm-shots" not in one                               # 한 장은 감싸지 않는다
    two = _media_tool(_read("toolu_a2", "/srv/cache/x.png", 2), sid=sid)
    assert '<div class="tm-shots">' in two and two.count('class="tm-shot"') == 2 and "&amp;n=1" in two
    assert "tm-shot" not in _media_tool(_read("toolu_a3", "/srv/cache/x.png", 0), sid=sid)   # 그림 없는 Read
    assert "tm-shot" not in _media_tool(_read("toolu_a4", "/srv/cache/x.png", 1), sid="")    # 기록 자리 없는 실
    info = sessionchat._tool_html(_read("toolu_a5", "/srv/cache/x.png", 1), key="t:x", now_kind="", now_tool_id=None,
                                  sid=sid, iid=9)
    assert "tm-" not in info                                   # 정보 면 꼴(card=False)은 그대로


def test_read_of_sent_file_is_one_line():
    path = os.path.join(issue_file.FILES_DIR, "9", "41")
    sent = {41: ("현장 사진.jpg", tk.loc(30), True), 42: ("로그 화면.png", None, False), 43: ("시각 없음.jpg", "", True)}
    ln = _line(_read("toolu_s1", path, 1))
    html = sessionchat._tool_html(ln.entry, key="t:toolu_s1", now_kind="", now_tool_id=None, card=True,
                                  gist=talkview.gist, sid=tk.sid_of(1), iid=9, sent=sent)
    assert "tm-shot" not in html and "/talk/img" not in html
    h = _render([{"kind": "line", "key": "t:toolu_s1", "ms": tk.ms(10), "sid8": "00000001", "fold": "",
                  "line": sessionchat.Line(ln.ms, "t:toolu_s1", html, "tool", ln.entry)}])
    hms = tk.loc(30)[11:19]
    assert f'읽은 그림: 현장 사진.jpg (<time title="{hms}">{hms[:5]}</time> 내 글)' in h
    other = _media_tool(_read("toolu_s2", os.path.join(issue_file.FILES_DIR, "8", "41"), 1), sid=tk.sid_of(1), sent=sent)
    assert "읽은 그림" not in other and "tm-shot" in other     # 다른 이슈 폴더는 보낸 파일이 아니다


def test_read_of_issue_file_not_sent_is_an_attachment_line():
    """대화로 안 보낸 이슈 첨부를 Read 하면 「읽은 그림: 이름 (첨부)」(controller 판정, Task 4 고침 1) — 첨부 줄에 이미 그림이 선다.
    짝 표에 없는 fid(행이 지워진 첨부)도 그림을 다시 그리지 않는다. 보낸 글 시각이 비면 「(내 글)」."""
    sid, f = tk.sid_of(1), issue_file.FILES_DIR
    sent = {42: ("로그 화면.png", None, False), 43: ("시각 없음.jpg", "", True)}
    att = _media_tool(_read("toolu_c1", os.path.join(f, "9", "42"), 1), sid=sid, sent=sent)
    assert '<div class="tm-read">읽은 그림: 로그 화면.png (첨부)</div>' in att and "tm-shot" not in att
    gone = _media_tool(_read("toolu_c2", os.path.join(f, "9", "77"), 1), sid=sid, sent=sent)
    assert "읽은 그림: 첨부 77 (첨부)" in gone and "tm-shot" not in gone
    no_at = _media_tool(_read("toolu_c3", os.path.join(f, "9", "43"), 1), sid=sid, sent=sent)
    assert "읽은 그림: 시각 없음.jpg (내 글)" in no_at and "<time" not in no_at


def test_bash_long_token_result_renders_fast():
    """빈칸 없는 긴 `+/` 토큰이 든 Bash 결과도 그리기가 바로 끝난다 — 앞 `SCAN_MAX` 만 훑고, 훑기가 선형이다(Task 4 리뷰 Minor 1)."""
    e = {"t": "tool", "id": "toolu_b9", "name": "Bash", "input": {"command": "cat blob"}, "ts": tk.z(1), "end_ts": tk.z(2),
         "error": False, "result": "x+/" * 200000 + ".pngx", "imgs": 0}
    t0 = time.monotonic()
    h = sessionchat._tool_media(e, iid=9, sid="", sent=None)
    assert time.monotonic() - t0 < 0.5 and h == ""


def _places(monkeypatch, tmp_path):
    import config
    import textlinks
    root = tmp_path / "place"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "a.png").write_bytes(PNG)
    monkeypatch.setattr(config, "SEARCH_PLACES", {"p": str(root)})
    monkeypatch.setattr(config, "MERGE_REPOS", {})
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", ())
    textlinks.clear()
    return root


def test_bash_image_paths_inside_and_outside(monkeypatch, tmp_path):
    import textlinks
    root = _places(monkeypatch, tmp_path)
    inside, outside = str(root / "sub" / "a.png"), "/srv/proof/after/1.png"
    e = {"t": "tool", "id": "toolu_b1", "name": "Bash", "input": {"command": f"cp x {inside}"}, "ts": tk.z(1),
         "end_ts": tk.z(2), "error": False, "result": f"wrote {inside}\nsaved {outside}", "imgs": 0}
    try:
        h = _media_tool(e)
    finally:
        textlinks.clear()
    assert h.count('class="tm-shot"') == 1                                   # 명령·결과에 두 번 나와도 한 장
    assert '<a class="tm-shot" href="/f/p/sub/a.png" data-shot="/f/p/sub/a.png"' in h and 'alt="a.png"' in h
    assert "1.png" in h and "관제소가 열 수 있는 자리 밖이라 이름만" in h
    assert 'href="/srv' not in h and 'src="/srv' not in h                    # 자리 밖은 링크가 없다
    plain = dict(e, input={"command": "ls"}, result="ok")
    assert "tm-" not in _media_tool(plain)


def test_bash_same_image_names_carry_their_folder(monkeypatch, tmp_path):
    """최종 리뷰 Minor 4 — 이름이 겹치는 그림(#2189 실기록 before/after 의 「1.png · 1.png」)은 부모 폴더 한 칸을 붙여 가른다.
    겹치지 않는 이름은 그대로 이름만이다. 자리 안 그림(alt)도 같은 규칙이다."""
    import textlinks
    root = _places(monkeypatch, tmp_path)
    (root / "before").mkdir()
    (root / "before" / "a.png").write_bytes(PNG)
    inside = [str(root / "sub" / "a.png"), str(root / "before" / "a.png")]
    outside = ["/srv/proof/before/1.png", "/srv/proof/after/1.png", "/srv/proof/after/2.png"]
    e = {"t": "tool", "id": "toolu_b3", "name": "Bash", "input": {"command": "ls"}, "ts": tk.z(1), "end_ts": tk.z(2),
         "error": False, "result": "\n".join(inside + outside), "imgs": 0}
    try:
        h = _media_tool(e)
    finally:
        textlinks.clear()
    names = h.split('class="tm-names"', 1)[1]
    assert ">before/1.png<" in names and ">after/1.png<" in names and ">2.png<" in names and ">after/2.png<" not in names
    assert 'alt="sub/a.png"' in h and 'alt="before/a.png"' in h


def test_bash_image_paths_cap_at_twelve(monkeypatch, tmp_path):
    import textlinks
    _places(monkeypatch, tmp_path)
    paths = [f"/srv/proof/{i}.png" for i in range(20)]
    e = {"t": "tool", "id": "toolu_b2", "name": "Bash", "input": {"command": "ls " + " ".join(paths[:10])},
         "ts": tk.z(1), "end_ts": tk.z(2), "error": False, "result": "\n".join(paths), "imgs": 0}
    try:
        h = _media_tool(e)
    finally:
        textlinks.clear()
    names = h.split('<div class="tm-media">', 1)[1]
    assert names.count("<span title=") == 12 and ">11.png<" in names and "12.png" not in names


def _chat(fids):
    return {"id": 1, "mid": "c1a2b3c4d", "sid": td.SID, "mode": "socket", "created": tk.loc(5), "updated": tk.loc(5),
            "state": "sent", "text": "사진", "fids": fids}


_LAD = {"st": "sent", "base": "", "recv": None, "read": None, "ans": None, "first": None, "branch": ""}


def test_mine_bubble_card_images_two_columns():
    files = {1: ("a.jpg", True), 2: ("b.jpg", True), 3: ("r.pdf", False)}
    os.makedirs(os.path.dirname(issue_file.path_for(9, 3)), exist_ok=True)
    with open(issue_file.path_for(9, 3), "wb") as fh:
        fh.write(b"%PDF" + b"\0" * 2044)
    card = sessionchat._mine_html(9, _chat("1,2,3"), _LAD, files, key="m:x", card=True)
    assert ' r.pdf <span class="sub">2KB</span></a>' in card          # 말풍선 파일 칩도 첨부 줄 칩처럼 크기를 단다
    assert "max-width:160px" not in card
    grid = re.search(r'<div class="tm-shots">(.*?)</div>', card)[1]
    assert grid.count('class="tm-shot"') == 2 and 'href="/issues/9/file/1/img" data-shot="/issues/9/file/1/img"' in grid
    assert 'alt="a.jpg"' in grid and 'href="/issues/9/file/3" download' in card and "r.pdf" in card
    one = sessionchat._mine_html(9, _chat("1"), _LAD, files, key="m:x", card=True)
    assert "tm-shots" not in one and one.count('class="tm-shot"') == 1
    info = sessionchat._mine_html(9, _chat("1,2,3"), _LAD, files, key="m:x")
    assert info.count("max-width:160px") == 2 and "tm-" not in info


def test_shots_carry_the_base_path(monkeypatch):
    """접두(`config.BASE_PATH`)는 그림 칸 함수 하나가 `href`·`data-shot`·`src` 셋에 붙인다 — 부르는 쪽은 앱 경로만 넘긴다."""
    import config
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    h = sessionchat._mine_html(9, _chat("1"), _LAD, {1: ("a.jpg", True)}, key="m:x", card=True)
    u = "/watchdog/issues/9/file/1/img"
    assert f'href="{u}" data-shot="{u}"' in h and f'src="{u}"' in h
    t = _media_tool(_read("toolu_p1", "/srv/cache/x.png", 1), sid=tk.sid_of(1))
    assert 'data-shot="/watchdog/issues/9/talk/img?' in t and 'src="/watchdog/issues/9/talk/img?' in t


def _put_file(conn, iid, name, data):
    fid = tracker.add_file(conn, iid, name, len(data))
    os.makedirs(os.path.dirname(issue_file.path_for(iid, fid)), exist_ok=True)
    with open(issue_file.path_for(iid, fid), "wb") as f:
        f.write(data)
    return fid


def test_attach_kinds():
    conn = tracker.connect()
    iid = tracker.create(conn, "첨부 꼴", size="S")
    got = {}
    for name, data in (("p.png", PNG), ("v.webm", b"\x1a\x45\xdf\xa3" + b"\0" * 40),
                       ("s.mp3", b"ID3\x04" + b"\0" * 40), ("d.pdf", b"%PDF-1.7\n" + b"\0" * 40)):
        fid = _put_file(conn, iid, name, data)
        row = {"id": fid, "name": name, "bytes": len(data), "created": tk.loc(3)}
        got[name] = (fid, "".join(talkview.render_items(iid, _f([{"kind": "attach", "key": f"a:{fid}", "ms": tk.ms(3),
                                                                   "row": row}]), token="t")))
    fid, h = got["p.png"]
    img = f"/issues/{iid}/file/{fid}/img"
    assert f'<a class="tm-shot" href="{img}" data-shot="{img}"' in h and 'alt="p.png"' in h
    assert f'첨부 · <a href="/issues/{iid}/file/{fid}" download>p.png</a>' in h
    fid, h = got["v.webm"]
    assert (f'<div class="tm-video"><video preload="metadata" playsinline src="/issues/{iid}/file/{fid}/media"></video>'
            '<button type="button" class="tm-play" aria-label="재생">') in h and '<span class="tm-dur">길이 모름</span>' in h
    fid, h = got["s.mp3"]
    assert f'<div class="tm-audio"><audio preload="metadata" src="/issues/{iid}/file/{fid}/media"></audio>' in h
    assert '<progress class="tm-prog" max="1" value="0"></progress>' in h
    assert '<span class="sub">s.mp3 · <span class="tm-dur">길이 모름</span> · ' in h
    fid, h = got["d.pdf"]
    assert f'href="/issues/{iid}/file/{fid}" download' in h and ">attach_file</span>" in h
    assert "tm-shot" not in h and "/media" not in h and "/img" not in h
    gone = "".join(talkview.render_items(iid, _f([{"kind": "attach", "key": "a:999", "ms": tk.ms(3),
                                                   "row": {"id": 999, "name": "없음.png", "bytes": 1}}]), token="t"))
    assert "tm-" not in gone and "없음.png" in gone            # 본문 파일이 없으면 첨부 줄 글만


def _report_file(iid, rid, html):
    os.makedirs(os.path.dirname(issue_report.path_for(iid, rid)), exist_ok=True)
    with open(issue_report.path_for(iid, rid), "w", encoding="utf-8") as f:
        f.write(html)


def test_report_line_shot_or_none():
    _report_file(9, 5, f'<div class="pv-shot"><img src="data:image/png;base64,{PNG_B64}"></div>')
    _report_file(9, 6, "<p>그림 없는 리포트</p>")
    with_shot = _render([_hist("report", 30, row={"id": 5, "title": "결과", "verdict": "통과", "created": tk.loc(30)})])
    thumb = "/issues/9/report/5/thumb"
    assert f'<a class="tm-shot" href="{thumb}" data-shot="{thumb}"' in with_shot
    assert f'<img class="tm-rep" loading="lazy" src="{thumb}"' in with_shot and "캡처 없음" not in with_shot
    none = _render([_hist("report", 30, row={"id": 6, "title": "결과", "verdict": "고침 끝", "created": tk.loc(30)})])
    assert "고침 끝" in none and "캡처 없음" in none and "/thumb" not in none and "tm-rep" not in none


def test_flow_render_reads_report_once(monkeypatch):
    """1초 갱신이 같은 흐름을 다시 그려도 리포트 HTML·첨부 머리는 한 번만 연다(콘솔 메모리 메모, 갈림길 2)."""
    conn = tracker.connect()
    iid = tracker.create(conn, "메모", size="S")
    fid = _put_file(conn, iid, "v.webm", b"\x1a\x45\xdf\xa3" + b"\0" * 40)
    _report_file(iid, 7, f'<div class="pv-shot"><img src="data:image/png;base64,{PNG_B64}"></div>')
    opened = []
    real = open

    def spy(path, *a, **kw):
        opened.append(str(path))
        return real(path, *a, **kw)
    monkeypatch.setattr(talkmedia, "open", spy, raising=False)
    items = [_hist("report", 30, row={"id": 7, "title": "결과", "verdict": "통과", "created": tk.loc(30)}),
             {"kind": "attach", "key": f"a:{fid}", "ms": tk.ms(3),
              "row": {"id": fid, "name": "v.webm", "bytes": 44, "created": tk.loc(3)}}]
    a = "".join(talkview.render_items(iid, _f(items), token="t"))
    b = "".join(talkview.render_items(iid, _f(items), token="t"))
    assert a == b and "tm-rep" in a and "tm-video" in a
    assert opened.count(issue_report.path_for(iid, 7)) == 1
    assert opened.count(issue_file.path_for(iid, fid)) == 1


def test_history_sub_lines_start_at_the_title_left_edge_and_keep_their_own_colour():
    """이력 줄 부제(#2287) — 셸 `.sub{text-align:right}` 를 대화 면이 왼쪽으로 덮고, 본문 색은 판정 글에만 준다(「캡처 없음」은 흐린 색).
    리포트 줄의 판정 글·「캡처 없음」은 `.tx` 바로 아래라 두 고르개가 그 둘을 잡는다."""
    css = ui.TALK_CSS
    left = re.search(r"#sessionchat\.talk \.ln\.hist \.sub\{([^}]*)\}", css)
    assert left and "text-align:left" in left.group(1)
    assert "color:" not in left.group(1)                                   # 흐린 색 규칙(.tm-none·.tm-audio .sub)을 누르지 않는다
    assert "#sessionchat.talk .ln.hist .tx>.sub:not(.tm-none){color:var(--text)}" in css
    assert re.search(r"#sessionchat\.talk \.tm-none\{color:var\(--muted\)", css)
    conn = tracker.connect()
    iid = tracker.create(conn, "부제", size="S")
    item = _hist("report", 30, row={"id": 7, "title": "결과", "verdict": "통과", "created": tk.loc(30)})
    html = "".join(talkview.render_items(iid, _f([item]), token="t"))
    assert re.search(r'</a><div class="sub">통과</div><div class="sub tm-none">캡처 없음</div></div>', html)


# ── #2291 대화 면 다듬기 — 종료됨 입력칸 안내 ─────────────────────────────────────────────────────────────────────

def test_dock_ph_carries_the_ended_notice_only_when_ended():
    """종료됨이면 지금 줄이 서지 않고(talk.css) 입력칸 안내가 「n회차는 HH:MM 에 꺼졌다 — 보내면 이어 띄운다 · …」를 진다.
    보관 지난 회차 잠금은 「n회차는 보관 기간이 지나 이어 띄울 수 없다」. 그 밖(산 상태·인계 중·실 없음)은 빈 글."""
    th = _th(3, "launch")
    at = tk.ms(600)
    hm = time.strftime("%H:%M", time.localtime(at / 1000))
    gone = {"nl": {"kind": "gone", "at": at}}
    assert talkview.dock_ph(gone, th, "", None) == f"3회차는 {hm} 에 꺼졌다 — 보내면 이어 띄운다 · Ctrl+Enter 로 보낸다"
    assert talkview.dock_ph({"nl": {"kind": "gone"}}, th, "", None) == "3회차는 꺼졌다 — 보내면 이어 띄운다 · Ctrl+Enter 로 보낸다"
    assert talkview.dock_ph(None, dict(th, past=True), "expired", None) == "3회차는 보관 기간이 지나 이어 띄울 수 없다"
    assert talkview.dock_ph(None, th, "expired", None) == "3회차는 기록 파일을 찾지 못해 이어 띄울 수 없다"
    for v in ({"nl": {"kind": "busy"}}, {"nl": {"kind": "idle", "at": at}}, {"nl": {"kind": "waking"}}):
        assert talkview.dock_ph(v, th, "", None) == ""
    assert talkview.dock_ph(gone, th, "", {"n": 4}) == "" and talkview.dock_ph(gone, None, "", None) == ""
    # 폰·좁은 창 짧은 글(`data-ph-n`) — 회차는 칩이 보인다
    assert talkview.dock_ph(gone, th, "", None, short=True) == "보내면 이어 띄운다"
    assert talkview.dock_ph(None, dict(th, past=True), "expired", None, short=True) == "보관 기간이 지났다"
    assert talkview.dock_ph(None, th, "expired", None, short=True) == "기록을 찾지 못했다"
    assert talkview.dock_ph({"nl": {"kind": "busy"}}, th, "", None, short=True) == ""


# 390 폭 폰에서 칩·📎·보내기 옆 글 칸 안쪽은 173px(16px 글자, 사본 콘솔 실측) — 한글 16px 한 자가 16px 안팎이라 공백 포함 12자를
# 넘는 안내는 감겨 두 줄이 된다(#2291 눈 확인). 글자 수로 지킨다
PHONE_PH_MAX = 12


def test_phone_placeholders_fit_one_line_and_an_empty_box_is_one_line():
    """#2291 — 폰·좁은 창에 서는 안내(`PH` 의 둘째 글, 기본 안내, 조각의 짧은 글)는 390 폭 한 줄에 든다. 그리고 안내 글 높이로
    빈 칸이 자라지 않게 빈 칸(`:placeholder-shown`)은 단추 높이(`--tap`)에 묶고 안내는 감지 않는다 — `field-sizing:content` 는
    감긴 안내 높이로 빈 칸을 키웠다."""
    js = ui.SESSIONCHAT_JS
    body = js[js.index("var PH = {"):js.index("var HINT_CARD")]
    short = [m[1] for m in re.finditer(r"\[\s*'[^']*',\s*'([^']*)'\s*\]", body)]
    assert len(short) >= 5                                  # busy·gone·waking·card·relay
    for t in short + [talkview.DOCK_PLACEHOLDER, talkview.PH_GONE_N, talkview.PH_EXPIRED_N, talkview.PH_LOST_N]:
        assert len(t) <= PHONE_PH_MAX, t
    # 대화 면 폰 문턱이 짧은 글을 고른다
    assert "matchMedia('(max-width:1179px) and (pointer:coarse),(max-width:767px)')" in js
    css = ui.TALK_CSS
    assert "#sessionchat.talk .sc-form textarea:placeholder-shown{height:var(--tap);overflow:hidden}" in css
    assert "#sessionchat.talk .sc-form textarea::placeholder{white-space:nowrap;" in css


def test_say_clip_only_off_the_talk_face():
    """#2291 — 대화 면(`clip=False`)의 세션 글은 자르지 않는다(터미널처럼 전문). 정보 면 꼴(기본값)은 6줄·480자 자름 그대로다."""
    text = "\n".join(f"줄 {i}" for i in range(1, 11))
    e = {"text": text, "ts": tk.z(1)}
    assert '<div class="md clip">' in sessionchat._say_html(e, "k")
    full = sessionchat._say_html(e, "k", clip=False)
    assert "md clip" not in full and "줄 10" in full
    assert "md clip" not in sessionchat._say_html({"text": "짧은 글", "ts": tk.z(1)}, "k")


def test_talk_flow_never_clips_a_long_session_message(tmp_path, monkeypatch):
    """끝에서 끝 — `talkflow.build` 가 대화 면 꼴(`card=True`)로 그린 긴 세션 글에 `clip` 이 없다."""
    import transcript_data as td
    conn = tracker.connect()
    iid = tracker.create(conn, "긴 보고", size="S")
    s1, _b1 = tk.session(conn, iid, 0, n=1)
    long = "\n".join(f"보고 {i}줄" for i in range(1, 21))
    tk.transcript(tmp_path, monkeypatch, s1, [td.turn_user("일", "p1", ts=tk.z(1)), td.answer(long, ts=tk.z(20))])
    h = "".join(talkview.render_items(iid, talkflow.build(conn, iid, frm=tk.loc(0)), token="t"))
    assert "보고 20줄" in h and 'class="ln say"' in h and "md clip" not in h


def test_flow_root_carries_both_input_notices(tmp_path, monkeypatch):
    """#2291 리뷰 — 조각 뿌리가 입력칸 안내 두 벌(`data-ph`, 폰·좁은 창 `data-ph-n`)을 싣는다. 종료됨이면 지금 줄이 서지 않아
    이 연결이 끊기면 꺼진 시각도, 보관 기간이 지났다는 것도 화면 어디에도 없다."""
    import transcript_data as td
    conn = tracker.connect()
    iid = tracker.create(conn, "꺼진 회차", size="S")
    s1, _b1 = tk.session(conn, iid, -40 * 86400, n=1)                  # 기록 없음 — 보관 지난 회차
    s2, _b2 = tk.session(conn, iid, 30, n=2)
    tk.transcript(tmp_path, monkeypatch, s2, [td.turn_user("일", "p2", ts=tk.z(31)), td.answer("끝", ts=tk.z(35))])
    code, h = talkview.render_flow(conn, iid, sid=s2, token="t", agents={}, registry=[])
    assert code == 200 and 'data-block="gone"' in h and 'data-lock=""' in h
    ph = re.search(r'data-ph="([^"]*)"', h)[1]
    assert re.fullmatch(r"2회차는 (\d\d:\d\d 에 )?꺼졌다 — 보내면 이어 띄운다 · Ctrl\+Enter 로 보낸다", ph), ph
    assert 'data-ph-n="보내면 이어 띄운다"' in h
    code, h = talkview.render_flow(conn, iid, sid=s1, token="t", agents={}, registry=[])
    # 이어 띄울 수 없는 회차 — 글 칸은 열려 있고 보내면 새 회차가 뜬다(이슈 #20808)
    assert code == 200 and 'data-lock=""' in h and 'data-block="gone"' in h
    assert 'data-round="1회차는 대화 기록의 보관 기간이 지나 이어 띄울 수 없다. 보내면 3회차가 새로 뜬다"' in h
    assert 'data-ph="보내면 3회차를 띄운다"' in h and 'data-ph-n="보내면 3회차를 띄운다"' in h
    code, h = talkview.render_flow(conn, iid, sid=s1, token="t", agents={}, registry=None)      # 산 세션을 모르면 예전 잠금 그대로다
    assert 'data-lock="expired"' in h and 'data-ph="1회차는 보관 기간이 지나 이어 띄울 수 없다"' in h


def _sc_form(page):
    """바닥 칸 작성 폼 — ⋮ 메뉴의 숨은 띄우기 폼(`.tk-launchf`, #20061)이 앞에 있어 그 폼 다음의 `</form>` 까지 자른다."""
    start = page.index('<form id="sc-form-')
    return page[start:page.index("</form>", start)]


def _page(iid, monkeypatch, **kw):
    import commits
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    return talkview.render_page("tok", iid, agents={}, registry=None, **kw)


def test_page_title_is_the_number_only_and_the_header_keeps_the_title(monkeypatch):
    """#2291 — 앱 창 제목줄(`document.title`)에 이슈 제목이 두 번 서지 않게 대화 면 `<title>` 은 「#<id> 대화」다. 제목 전문은
    머리 줄(`.tk-title`) 한 곳."""
    conn = tracker.connect()
    iid = tracker.create(conn, "아주 긴 이슈 제목이 머리 줄에만 선다", size="S")
    conn.commit()
    code, page = _page(iid, monkeypatch)
    assert code == 200 and f"<title>{ui.brand()} · #{iid} 대화</title>" in page
    assert page.count("<title>") == 1
    head = page[page.index('<header class="hd">'):page.index("</header>")]
    # 누르면 본문 팝업(이슈 #20420 ④) — 버튼 구실의 표지가 붙는다
    assert ('<span class="tk-title" title="아주 긴 이슈 제목이 머리 줄에만 선다" role="button" tabindex="0" aria-haspopup="dialog" '
            'data-bp-open>아주 긴 이슈 제목이 머리 줄에만 선다</span>') in head


def test_page_puts_the_receiving_session_chip_in_the_form_before_the_text_box(monkeypatch):
    """#2291 — 받는 세션 고르개는 지금 줄이 아니라 작성 줄 맨 앞 칩(「n회차」)이다. 처음 그린 칩은 흐름 조각의 칩 줄과 같은
    열쇠(`who`)다. 지금 줄 자리(처음은 「불러오는 중」)에는 고르개가 없다."""
    import sessionchat_data as sd
    conn = tracker.connect()
    iid = sd.issue_with_session(conn)
    conn.commit()
    _code, page = _page(iid, monkeypatch)
    form = _sc_form(page)
    assert re.search(r'<span class="tk-whoslot"><span class="sc-whox" data-k="who" data-h="[0-9a-f]{10}">'
                     r'<button class="tk-who" type="button" data-act="sheet" aria-haspopup="dialog"[^>]*>'
                     r'<span class="n">\d+회차</span>', form)
    assert form.index('class="tk-whoslot"') < form.index("<textarea")
    mid = page[page.index('class="sc-midslot"'):page.index('class="sc-subslot"')]
    assert 'data-act="sheet"' not in mid


def test_now_line_is_hidden_only_when_ended():
    """#2291 — 종료됨이면 지금 줄 자리가 서지 않고 그 밖 종류는 그대로 선다. 서버는 늘 `.now[data-kind]` 를 그리고(1초 갱신이
    종류를 바꾸면 곧바로 다시 선다) CSS 한 규칙이 `gone` 만 숨긴다."""
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    hides = [h.strip() for h in re.findall(r"([^{}]*)\{[^{}]*display:none", css) if ".now" in h or "sc-midslot" in h]
    # 자판이 올라왔을 때 설명 줄만 숨기는 규칙(판단 39)은 그대로다 — 지금 줄 전체를 숨기는 것은 종료됨 하나
    # 폼이 있을 때만 숨긴다 — 팀 모드는 보내기 칸이 없어 종료를 알릴 입력칸 안내가 없다(#2291 리뷰)
    # 폰 메신저 꼴(#2395)은 단추 없는 지금 줄 자리를 숨기고 그 상태를 머리줄 부제가 진다 — 카드·「멈추는 중」 두 단추·[다시 받기]
    # 줄은 남긴다. 그 규칙은 폰 미디어 질의 안 하나뿐이다. 결정 카드가 펴진 동안(`.dc-on`)은 질문 카드 칸을 가린다 — 쓰던 결정
    # 답이 있을 때만 카드가 펴진 채 남고 카드 안 알림 줄이 질문 카드를 알린다(#2403 판단 33). 「멈추는 중」 줄은 폰에서 내 글이 하나라도
    # 있으면 안 선다 — 그 글의 상태 줄과 점 셋이 말한다(이슈 #20705). 끊긴 PC 의 고르기(`.pcm-tk`, 이슈 #20676)가 있으면 두 규칙 다 안 숨긴다
    assert hides == ["#sessionchat.talk:has(form.sc-form) .sc-midslot:has(>.sc-mid>.now[data-kind=gone]):not(:has(.pcm-tk))",
                     "#sessionchat.talk.dc-on>.sc-dockwrap>.sc-midslot:has(.cq)",
                     "#sessionchat.talk.kbd .now .d",
                     "#sessionchat.talk>.sc-dockwrap>.sc-midslot:not(:has(.cq,.now.two,[data-act=reload],.now.bad[data-kind=frelay],.now[data-kind=limit],.now[data-rest],.pcm-tk))",
                     "#sessionchat.talk:has(>.sc-body .sa-one)>.sc-dockwrap>.sc-midslot:has(.now.two[data-kind=busy]):not(:has(.cq,[data-act=reload]))",
                     # 음성 대화 동안(이슈 #20349 판단 59)은 모드 줄이 세션 상태를 말해 지금 줄을 접는다 — 질문·권한 카드(`.cq`)는 남는다
                     "#sessionchat.talk.tk-loop .sc-midslot .now"]
    conn = tracker.connect()
    iid = tracker.create(conn, "지금 줄", size="S")
    ths = [_th(1, "launch")]
    for kind in ("busy", "wait", "limit", "idle", "waking", "unknown", "gone"):
        v = dict(_view(conn, iid, ths[0]["sid"]), nl={"kind": kind, "tool": None})
        h = talkview.render_dock_pieces(conn, v, iid=iid, threads=ths, recv=ths[0]["sid"], lock="", relay=None, now=tk.T0,
                                        keys=sessionchat._Keys())
        assert '<div class="now' in h and f'data-kind="{kind}"' in h, kind


# ── 폰 메신저 꼴(이슈 #2395) ─────────────────────────────────────────────────────────────────────────────

def _messenger_page(monkeypatch, title="[기술지원] 2026-12-05 관제소2 — 폰 머리줄이 제목을 다 보여야 한다", tags=""):
    import sessionchat_data as sd
    conn = tracker.connect()
    iid = tracker.create(conn, title, size="M", tags=tags)
    tracker.add_session(conn, iid, f"i{iid}x1", claude_sid=sd.SID, bg_id=sd.BG)
    conn.commit()
    code, page = _page(iid, monkeypatch)
    assert code == 200
    return iid, page


def test_phone_header_has_back_full_title_subtitle(monkeypatch):
    """머리줄 — [‹](이슈 목록) · 제목 덩이(제목 전문 + 부제, 누르면 본문 팝업 — 링크는 JS 없을 때의 정보 면) · ⋮(#20420 ③ — ＋ 서랍
    「메뉴」 칸(#20071 결정 18)과 같은 메뉴). 옛 손잡이는 그대로 함께 선다(넓은 창이 쓴다 — CSS 가 폭으로 가른다)."""
    title = "[기술지원] 2026-12-05 관제소2 — 폰 머리줄이 제목을 다 보여야 한다"
    iid, page = _messenger_page(monkeypatch, title)
    head = page[page.index('<header class="hd">'):page.index("</header>")]
    assert f'<a class="tk-back tipdown" href="/issues" data-stage-back data-tip="뒤로" title="뒤로" aria-label="뒤로">{ui.icon("chevron_left")}</a>' in head
    tt = re.search(r'<a class="tk-tt" href="([^"]+)"[^>]*>(.*?)</a>', head, re.S)
    assert tt and tt.group(1) == f"/issues/{iid}#info"           # 정보를 고른 링크 표지(#20090)
    assert f'<span class="tk-tt1">{ui.esc(title)}</span>' in tt.group(2)
    assert '<span class="tk-subt">' in tt.group(2) and f"#{iid}" in tt.group(2)
    assert 'data-bp-open' in tt.group(0) and 'aria-haspopup="dialog"' in tt.group(0)
    assert head.count(ui.icon("more_horiz")) == 2             # 넓은 창 ⋮(`.tk-dmore`)와 폰 머리 ⋮(`.tk-hmore`, #20420 ③)
    for old in ('class="tk-id"', 'class="tk-title"', '<nav class="faces"', "tk-tl", "tk-views", "tk-view1", "tk-fz1"):
        assert old in head                             # 넓은 창 손잡이는 그대로다


def test_phone_back_goes_to_the_list_holding_the_issue(monkeypatch):
    """‹ 링크는 목록을 안 거친 진입(알림·최근 칩·검색)의 갈 곳이다 — 그 이슈가 서는 목록(이슈 #20145 r2 8.3 → #20243 판 3). 기술지원
    이슈(태그 「기술지원」)는 기술지원 창 목록 `/field`, 작업 이슈(제목만 「[기술지원]」도)는 맨 `/issues`. 목록에서 들어왔으면 JS 가 뒤로
    가기를 하므로 떠난 주소 그대로다."""
    import fieldstart
    _iid, page = _messenger_page(monkeypatch, "현장 창", tags="repo:x,기술지원")
    head = page[page.index('<header class="hd">'):page.index("</header>")]
    assert f'<a class="tk-back tipdown" href="{ui.addr(fieldstart.PATH)}" data-stage-back data-tip="뒤로" title="뒤로"' in head
    assert fieldstart.PATH == "/field"
    _iid, page = _messenger_page(monkeypatch, "[기술지원] 제목만")
    head = page[page.index('<header class="hd">'):page.index("</header>")]
    assert '<a class="tk-back tipdown" href="/issues" data-stage-back data-tip="뒤로" title="뒤로"' in head
    assert 'class="tk-back tipdown" href="/field"' in talkview._bar_html(5, "제목", tags="기술지원")
    assert 'class="tk-back tipdown" href="/issues"' in talkview._bar_html(5, "제목")


def test_phone_bar_has_no_more(monkeypatch):
    """#20071 결정 18·16절 1 — 옛 폰 머리 줄 ⋮(`.tk-more`)는 없다(머리 ⋮ 는 #20420 ③ 의 `.tk-hmore` 로 돌아왔다 —
    `test_phone_head_more_opens_the_same_menu`). 조정 이슈 메뉴에는 모델 줄이 없다."""
    _iid, page = _messenger_page(monkeypatch)
    assert page.count('class="tk-more"') == 0 and page.count("tk-more") == 0
    assert page.count('class="btn ghost tk-dmore"') == 1
    tile = re.search(r'<button type="button" class="tk-dt" data-d="menu"[^>]*>', _sc_form(page)).group(0)
    assert 'aria-haspopup="menu"' in tile and 'aria-expanded="false"' in tile and 'aria-controls="tk-menu"' in tile


def test_compose_row_unchanged(monkeypatch):
    """#20071 Global Constraints — 폰 작성 줄은 [＋][글 칸][보내기] 그대로, 단추를 더하지 않는다(칩 자리·＋·글 칸·보내기 차례)."""
    _iid, page = _messenger_page(monkeypatch)
    form = _sc_form(page)
    row = form[:form.index('<div class="tk-drawer"')]
    marks = ['class="tk-whoslot"', 'class="tk-plus"', "<textarea", 'class="btn pri"']     # 보내기(잠금이면 띄우기 링크) 자리
    at = [row.index(m) for m in marks]
    assert at == sorted(at)
    before = re.findall(r'<button [^>]*class="([^"]+)"', row[:row.index("<textarea")])
    assert before and set(before) <= {"tk-who", "tk-plus"}            # 칩(받는 세션)과 ＋ — 그 밖 단추 없음


def _menu(page):
    return page[page.index('<div class="tk-menu"'):page.index('<div class="tk-mfoot"')]


def test_more_menu_has_three_groups_in_order(monkeypatch):
    """#20061 결정 3·4 — 이슈와 세션에 하는 일, 옮겨 가기와 보기, 끊는 일. 줄마다 아이콘. 다시 띄우기·세션 끄기는 상태가 정할
    때까지 숨는다(JS 가 켠다)."""
    iid, page = _messenger_page(monkeypatch)
    end = page.index("</header>")
    assert page[end:].startswith('</header><div class="tk-menu" id="tk-menu" role="menu"')
    m = _menu(page)
    assert re.findall(r'data-act="([a-z-]+)"', m) == ["pin", "watch", "model", "relaunch", "relay-now", "tl-open", "find", "sheet", "viewset", "newwin",
                                                       "tl-open", "kill"]       # 지켜보기(이슈 #20791)는 고정, 새 세션으로 넘어가기(이슈 #20300)는 다시 띄우기 바로 뒤
    # 넓은 창은 둘째 묶음을 숨기고 그 끝의 「화면 보내기」만 세운다 — 제 가름줄을 따로 든다(#20110)
    assert m.count("<hr ") == 3 and m.index("data-dec-next") < m.index('class="tk-mi tk-mg2"') < m.index('class="tk-mgd"') < m.index('class="tk-mg3"')
    for ic in ("push_pin", "memory", "play_circle", "info", "forum", "find_in_page", "swap_horiz", "tune", "stop_circle"):
        assert f">{ic}<" in m, ic
    assert '<button type="button" class="tk-mi" role="menuitemcheckbox" aria-checked="false" data-act="pin">' in m
    assert "이슈 고정" in m and "모델 바꾸기" in m and "이 대화에서 찾기" in m and "보기 설정" in m and "세션 끄기" in m
    assert re.search(r'data-act="relaunch" hidden>', m) and re.search(r'data-act="kill" hidden>', m)
    assert re.search(r'data-act="sheet" hidden>', m)                       # 회차 하나 — 고를 것이 없다(결정 6)
    # 다 답함 줄이 걷힌 뒤의 길(이슈 #20435) — 넓은 창에도 서는 두 줄이고, 다음 결정은 JS 가 번호를 채울 때까지 숨는다
    assert re.search(r'<a class="tk-mi" role="menuitem" data-dec-next href="/decisions" hidden>', m)
    assert re.search(r'<a class="tk-mi" role="menuitem" href="/decisions"><[^>]*>call_split</span><span class="l">결정 목록</span></a>', m)
    f = re.search(r'<form class="tk-launchf" action="/sessions/launch" method="post" hidden>(.*?)</form>', m, re.S)
    x = talkview._menu_html(iid, None, token="t", facts={"pinned": 0, "coord": 0, "pm": "", "pe": "", "dm": "", "de": "", "rounds": 1, "next": 9})
    assert re.search(r'data-dec-next href="/issues/9/talk#dec"><.*?<span class="l">다음 결정 #9</span>', x)
    assert f and '<input type="hidden" name="back" value="talk">' in f.group(1)
    assert f'<input type="hidden" name="iid" value="{iid}">' in f.group(1) and 'name="token"' in f.group(1)
    head = re.search(r'<div class="tk-menu"[^>]*>', page).group(0)
    assert f'data-iid="{iid}"' in head and 'data-pinned="0"' in head and 'data-coord="0"' in head
    assert 'data-rounds="1"' in head and 'tabindex="-1"' in head and " hidden" in head


def test_more_menu_facts_follow_the_issue(monkeypatch):
    import sessionchat_data as sd
    conn = tracker.connect()
    iid = tracker.create(conn, "사실", size="M")
    tracker.add_session(conn, iid, f"i{iid}x1", claude_sid=sd.SID, bg_id=sd.BG)
    tracker.set_pinned(conn, iid, 1)
    tracker.set_launch_preset(conn, iid, model="fable", effort="max")
    conn.commit()
    _code, page = _page(iid, monkeypatch)
    head = re.search(r'<div class="tk-menu"[^>]*>', page).group(0)
    assert 'data-pinned="1"' in head and 'data-pm="fable"' in head and 'data-pe="max"' in head
    assert 'data-dm="' in head and 'data-de="' in head
    m = _menu(page)
    assert 'aria-checked="true" data-act="pin">' + ui.icon("push_pin", fill=True) in m and "고정 해제" in m


def test_coordinator_issue_menu_has_no_model_row(monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "조정", size="M")
    conn.execute("UPDATE issue SET tags=? WHERE id=?", (tracker.COORD_TAG, iid))
    conn.commit()
    _code, page = _page(iid, monkeypatch)
    assert 'data-act="model"' not in _menu(page) and 'data-coord="1"' in page


def test_desktop_head_has_its_own_more_button(monkeypatch):
    _iid, page = _messenger_page(monkeypatch)
    head = page[page.index('<header class="hd">'):page.index("</header>")]
    b = re.search(r'<button type="button" class="btn ghost tk-dmore"[^>]*>', head).group(0)
    assert 'aria-haspopup="menu"' in b and 'aria-controls="tk-menu"' in b and 'aria-label="더 보기"' in b
    assert head.index("tk-fz1") < head.index("tk-dmore") < head.index('class="tk-back tipdown"')


def test_phone_head_more_opens_the_same_menu(monkeypatch):
    """#20420 ③(결정 20420.1) — 폰 머리 줄 오른쪽 끝 ⋮(`.tk-hmore`)는 넓은 창 ⋮ 와 같은 메뉴 `#tk-menu` 를 연다. 제목 덩이 뒤, 머리 줄
    끝이다. ＋ 서랍 「메뉴」 칸도 그대로 남는다. 넓은 창은 CSS 가 숨기고, 폰은 다시 붙이기 뒤 끝 차례로 세운다."""
    _iid, page = _messenger_page(monkeypatch)
    head = page[page.index('<header class="hd">'):page.index("</header>")]
    b = re.search(r'<button type="button" class="tk-hmore tipdown"[^>]*>', head).group(0)
    assert 'aria-haspopup="menu"' in b and 'aria-controls="tk-menu"' in b and 'aria-expanded="false"' in b
    assert 'aria-label="더 보기"' in b
    assert head.index('class="tk-tt"') < head.index('class="tk-hmore tipdown"') and head.endswith(f'{ui.icon("more_horiz")}</button>')
    assert 'data-d="menu"' in _sc_form(page)                         # 서랍 「메뉴」 칸은 남는다(결정 20420.1 물음 4)
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    assert "#sessionchat.talk .tk-hmore," in css                      # 모든 폭에서 숨김이 기본
    assert re.search(r"#sessionchat\.talk>\.hd>\.tk-hmore\{order:10;display:inline-flex", css)   # 폰만 선다
    assert "#sessionchat.talk>.tk-menu[data-at=top]{top:var(--hdh,56px)" in css   # 머리 ⋮ 로 열면 머리 줄 아래


def test_body_popup_shows_the_issue_body(monkeypatch):
    """#20420 ④ — 머리 제목(폰 `.tk-tt`·넓은 창 `.tk-title`)이 `data-bp-open` 이고, 뿌리 자식 `dialog.tk-bodypop` 에 「이 대화를 시작한
    이유」 · `#번호 제목` · 본문(정보 면과 같은 `md_html`) · 「정보 면 전체 보기」(정보 면 링크) · 닫기가 선다. 머리 줄 밖이다."""
    import mdrender
    conn = tracker.connect()
    iid = tracker.create(conn, "팝업 <제목>", size="S", body="## 까닭\n\n- **굵게** 한 줄")
    conn.commit()
    _code, page = _page(iid, monkeypatch)
    head = page[page.index('<header class="hd">'):page.index("</header>")]
    assert head.count("data-bp-open") == 2 and "tk-bodypop" not in head
    pop = page[page.index('<dialog class="tk-bodypop"'):]
    pop = pop[:pop.index("</dialog>")]
    assert 'aria-labelledby="tk-bp-t"' in pop and '<h2 class="tk-bpt" id="tk-bp-t">이 대화를 시작한 이유</h2>' in pop
    assert f'<p class="tk-bpi"><span class="tk-bpn">#{iid}</span> 팝업 &lt;제목&gt;</p>' in pop
    assert f'<div class="tk-bpb">{mdrender.md_html("## 까닭" + chr(10) + chr(10) + "- **굵게** 한 줄")}</div>' in pop
    assert "<li><b>굵게</b> 한 줄</li>" in pop
    assert re.search(rf'<a class="tk-bpl" href="/issues/{iid}#info" data-face-go>.*정보 면 전체 보기</a>', pop)
    assert 'data-bp-close' in pop and 'aria-label="닫기"' in pop
    assert page.index('<div class="tk-menu"') < page.index('<dialog class="tk-bodypop"')
    assert f"<script>{ui.TALKBODY_JS}</script>" in page
    assert page.index(f"<script>{ui.TALKMENU_JS}</script>") < page.index(f"<script>{ui.TALKBODY_JS}</script>")


def test_body_popup_empty_body_is_a_muted_line(monkeypatch):
    """#20420 ④ — 본문이 비면(공백뿐도) 흐린 한 줄 「본문이 없다」."""
    conn = tracker.connect()
    iid = tracker.create(conn, "빈 본문", size="S", body="  \n ")
    conn.commit()
    _code, page = _page(iid, monkeypatch)
    pop = page[page.index('<dialog class="tk-bodypop"'):]
    assert '<div class="tk-bpb"><p class="muted tk-bpe">본문이 없다</p></div>' in pop[:pop.index("</dialog>")]


def test_body_popup_link_keeps_the_base_path(monkeypatch):
    """#20420 ④ — 「정보 면 전체 보기」 는 이웃 링크처럼 경로 접두(`ui.base()`)를 단다."""
    monkeypatch.setattr(ui, "base", lambda: "/wd")
    html = talkview._bodypop_html(7, "제목", {"body": ""})
    assert '<a class="tk-bpl" href="/wd/issues/7#info" data-face-go>' in html


def test_talk_page_declares_stage_head_marks(monkeypatch):
    """#20420 ③④ — 폰 단계 칸 문서(`wdstage=1`)의 대화 면 `<body>` 는 `data-stage-more`·`data-stage-body` 를 단다(껍데기 머리 ⋮·제목
    누름). 표지는 `ui.STAGE_MARKS` 안의 이름만이고, 넷째 자리를 안 준 화면(정보 면 등)에는 없다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "단계 표지", size="S")
    conn.commit()
    ui.set_stage_slot(True)
    try:
        _code, page = _page(iid, monkeypatch)
    finally:
        ui.set_stage_slot(False)
    tag = re.search(r'<body class="stage"[^>]*>', page).group(0)
    assert ' data-stage-more="1" data-stage-body="1"' in tag
    other = ui._stage_head_attrs("t", "", "/issues", None, ("t", "s", ()))
    assert "data-stage-more" not in other and "data-stage-body" not in other
    with pytest.raises(ValueError):
        ui._stage_head_attrs("t", "", "/issues", None, ("t", "s", (), ("nope",)))


def test_dock_has_the_status_line_slot_and_the_sheet_box(monkeypatch):
    _iid, page = _messenger_page(monkeypatch)
    assert page.index('<div class="tk-noteslot" role="status"></div>') < page.index('<div class="sc-noteslot">')
    assert '<div class="tk-msheet" role="dialog" aria-modal="false" aria-labelledby="tk-msh-t" hidden></div>' in page


def test_model_log_line_reads_as_a_model_change():
    h = _render([_hist("log", 7, {"id": 4, "text": "[모델] Opus 5.5 high → Sonnet high (지금 세션)", "at": tk.loc(7)})])
    assert ui.icon("memory") in h and "모델 바꿈 · Opus 5.5 high → Sonnet high (지금 세션)" in h and "[모델]" not in h


def test_flow_root_carries_the_menu_facts(tmp_path, monkeypatch):
    import json as _json
    import os as _os
    import claude_run
    import transcript_data as td
    conn = tracker.connect()
    iid = tracker.create(conn, "메뉴 사실", size="S")
    _code, h = talkview.render_flow(conn, iid, sid="", token="t", agents={}, registry=[])
    assert 'data-opts=""' in h and 'data-relaunch="launch"' in h and 'data-sm=""' in h
    s1, b1 = tk.session(conn, iid, 0, n=1, model="opus")
    tk.transcript(tmp_path, monkeypatch, s1, [td.turn_user("일", "p1", ts=tk.z(1)), td.answer("끝", ts=tk.z(5))])
    _code, h = talkview.render_flow(conn, iid, sid=s1, token="t", agents={}, registry=[])
    assert 'data-block="gone"' in h and 'data-opts="0"' in h and 'data-sm="opus"' in h
    assert 'data-ph-n="보내면 이어 띄운다"' in h
    d = _os.path.join(claude_run.jobs_dir(), b1)
    _os.makedirs(d, exist_ok=True)
    with open(_os.path.join(d, "state.json"), "w", encoding="utf-8") as f:
        _json.dump({"respawnFlags": ["--bg", "--model", "sonnet", "--effort", "high"]}, f)
    _code, h = talkview.render_flow(conn, iid, sid=s1, token="t", agents={}, registry=[])
    assert 'data-opts="1"' in h and 'data-ph-n="보내면 Sonnet high로 이어 띄운다"' in h


def test_menu_carries_the_server_model_table(monkeypatch):
    """⋮ 「모델 바꾸기」의 목록은 서버 것이다(이슈 #20644) — 메뉴 뿌리 `data-models` 가 `driver.pick_data` 에 짧은 이름을 더한 것이고, 짝 맞추기 스크립트가
    ⋮ 메뉴 스크립트 앞에 선다. 다른 구동기를 안 실은 관제소의 조각에는 `data-driver` 가 없다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "모델 표", size="S")
    s1, _b = tk.session(conn, iid, 0, n=1, model="opus")
    conn.commit()
    _code, page = _page(iid, monkeypatch)
    raw = re.search(r'<div class="tk-menu"[^>]* data-models="([^"]*)"', page).group(1)
    short = [r.name for r in driver.catalog("short")]
    assert json.loads(html.unescape(raw)) == {**driver.pick_data(conn), "short": short}
    assert page.index(f"<script>{ui.MODELPICK_JS}</script>") < page.index(f"<script>{ui.TALKMENU_JS}</script>")
    _code, frag = talkview.render_flow(conn, iid, sid=s1, token="t", agents={}, registry=[])
    assert "data-driver" not in frag


def test_statusline_model_is_a_handle_only_on_the_talk():
    d = {"model": {"display_name": "Opus 5.5"}, "effort": "high"}
    plain = sessionchat._statusline_html(d)
    assert '<span class="sl-m">Opus 5.5 high</span>' in plain
    btn = sessionchat._statusline_html(d, handle=True)
    assert ('<button type="button" class="sl-m" data-act="model" title="모델 바꾸기" '
            'aria-label="모델 바꾸기 — Opus 5.5 high">Opus 5.5 high</button>') in btn


def test_form_has_plus_drawer_with_three_file_inputs_and_no_camera_outside_it(monkeypatch):
    iid, page = _messenger_page(monkeypatch)
    form = _sc_form(page)
    plus = re.search(r'<button type="button" class="tk-plus"[^>]*>', form).group(0)
    assert 'aria-label="첨부와 도구"' in plus and 'aria-expanded="false"' in plus and f'aria-controls="tk-drawer-{iid}"' in plus
    assert form.index("tk-plus") < form.index("<textarea")
    drawer = form[form.index('<div class="tk-drawer"'):]
    assert f'id="tk-drawer-{iid}"' in drawer and " hidden>" in drawer[:drawer.index(">") + 1]
    files = re.findall(r'<input type="file"[^>]*>', drawer)
    assert len(files) == 3
    assert sum('capture="environment"' in f for f in files) == 1
    assert all("name=" not in f for f in files)          # 보내기는 JS 가 FormData 를 지어 `img` 로 싣는다
    for tile in ("사진", "카메라", "파일", "받는 세션", "글자 크기", "이슈 정보"):
        assert f"<span>{tile}</span>" in drawer
    cam, shot = ui.icon("photo_camera"), ui.icon("screenshot_monitor")
    assert form.count(cam) == drawer.count(cam) == 1     # 카메라 칸 하나 — 글 칸 안·옆 카메라 아이콘은 없다(사용자가 버렸다)
    assert drawer.count(shot) == 1                       # 화면 보내기(#20110) 칸은 카메라와 다른 아이콘(이슈 #20318)
    # 클립 칸(`name="img"`)은 지금 길 그대로 — 서랍 파일이 그 앞에 서지 않는다(`querySelector('input[type=file]')`)
    assert form.index('name="img"') < form.index('<div class="tk-drawer"')


def test_send_long_press_menu_offers_the_whens(monkeypatch):
    """「보내는 때」 메뉴(이슈 #20289 판단 6) — 일하는 중 셋(멈추고 보내기·지금 끼워 넣기·끝난 뒤 보내기) 위에 쉬는 세션의 지금 보내기,
    예약 발송 묶음, 임시저장이 한 메뉴다. 쉬는 꼴로 처음 그린다(일하는 중 줄은 숨음)."""
    _iid, page = _messenger_page(monkeypatch)
    form = _sc_form(page)
    lp = form[form.index('<div class="tk-lp tk-lpw"'):form.index('<div class="tk-quick"')]
    assert re.findall(r'data-when="(\w+)"', lp) == ["stop", "now", "after", "now", "pick", "at", "sched", "sched", "sched", "sched",
                                                    "kept"]
    assert "지금 끼워 넣기" in lp and "끝난 뒤 보내기" in lp and "멈추고 보내기" in lp and "임시저장" in lp


def test_quick_commands_ride_on_the_root_only_for_field_issues(monkeypatch):
    """빠른 명령(`data-quick`)은 기술지원 이슈만 싣고, 「/」 목록 자리와 스킬 주소(`data-slash`)는 모든 이슈에 선다(이슈 #20099)."""
    import html as _html
    import json as _json
    import fieldstart
    box = '<div class="tk-quick" role="listbox" aria-label="빠른 명령과 스킬" hidden></div>'
    iid, plain = _messenger_page(monkeypatch, "보통 이슈")
    assert "data-quick=" not in plain and box in plain
    assert f'data-slash="/issues/{iid}/talk/slash"' in plain
    iid, field = _messenger_page(monkeypatch, "[기술지원] 2026-12-05 현장", tags=fieldstart.FIELD_TAG)
    raw = re.search(r'<div id="sessionchat"[^>]*data-quick="([^"]+)"', field).group(1)
    got = _json.loads(_html.unescape(raw))
    assert got and got == fieldstart.quick_commands({"tags": fieldstart.FIELD_TAG})
    assert box in field and f'data-slash="/issues/{iid}/talk/slash"' in field


def _slash(monkeypatch, tmp_path, title="보통 이슈", tags=""):
    """`render_slash` 시험 자리 — 스킬 훑기(`slashcmds.listing`)는 받은 cwd 를 적고 스킬 하나를 돌려주는 대역이다."""
    import json as _json
    import slashcmds
    seen = []

    def fake(cwd, **_kw):
        seen.append(cwd)
        return [{"cmd": "grilling", "desc": "캐묻기", "text": "/grilling ", "src": "user", "path": "/srv/x/SKILL.md"}]
    monkeypatch.setattr(slashcmds, "listing", fake)
    conn = tracker.connect()
    iid = tracker.create(conn, title, size="S", tags=tags)
    conn.commit()

    def call(**kw):
        code, body = talkview.render_slash(conn, kw.pop("iid", iid), **kw)
        return code, (_json.loads(body) if body else None)
    return iid, call, seen


def test_render_slash_puts_field_quick_first(monkeypatch, tmp_path):
    import fieldstart
    _iid, call, _seen = _slash(monkeypatch, tmp_path, "[기술지원] 2026-12-08 현장", tags=fieldstart.FIELD_TAG)
    code, j = call(sid="", registry=[])
    quick = fieldstart.quick_commands({"tags": fieldstart.FIELD_TAG})
    assert code == 200 and j["items"][:len(quick)] == quick
    assert j["items"][len(quick):] == [{"cmd": "grilling", "desc": "캐묻기", "text": "/grilling "}]
    assert all("path" not in x and "src" not in x for x in j["items"])      # 출처·경로는 브라우저로 안 나간다(R8)


def test_render_slash_unknown_issue_is_404(monkeypatch, tmp_path):
    _iid, call, seen = _slash(monkeypatch, tmp_path)
    assert call(iid=987654, sid="", registry=[]) == (404, None) and seen == []


def test_render_slash_takes_cwd_from_the_registry_row(monkeypatch, tmp_path):
    import repos
    _iid, call, seen = _slash(monkeypatch, tmp_path)
    monkeypatch.setattr(repos, "launch_cwd", lambda conn, iid=None, **kw: "/launch/dir")
    reg = [{"sid": "aaaaaaaa-1111", "cwd": "/other"}, {"sid": "bbbbbbbb-2222", "cwd": "/work/repo"}]
    code, j = call(sid="bbbbbbbb-2222", registry=reg)
    assert code == 200 and [x["cmd"] for x in j["items"]] == ["grilling"] and seen == ["/work/repo"]
    call(sid="bbbbbbbb", registry=reg)                       # 앞 8자 sid 도 같은 행
    call(sid="cccccccc-3333", registry=reg)                  # 등록부에 없으면 이슈의 띄울 폴더
    call(sid="", registry=None)                              # 등록부를 못 읽었어도 같은 길
    assert seen[1:] == ["/work/repo", "/launch/dir", "/launch/dir"]

    def refuse(conn, iid=None, **kw):
        raise repos.NoLaunchRepo("등록되지 않은 저장소다")
    monkeypatch.setattr(repos, "launch_cwd", refuse)
    assert call(sid="", registry=[])[0] == 200 and seen[-1] is None     # 못 풀면 None(사용자·플러그인 것만)


_PHONE_HEAD = "@media (max-width:767px),(max-width:1179px) and (pointer:coarse){\n  #sessionchat.talk>.hd{height:auto"


def test_phone_css_hides_old_controls_and_keeps_cards_and_two_button_line():
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    phone = css[css.index(_PHONE_HEAD):]
    first_hide = phone[:phone.index("{display:none}")]
    for sel in (".tk-id", ".tk-title", "nav.faces", ".tk-tl", ".tk-views", ".tk-view1", ".tk-th", ".tk-fz1"):
        assert f"#sessionchat.talk>.hd>{sel}" in first_hide
    for sel in (".tk-whoslot", "label.btn", ".cmphint", ".sc-subslot>*"):
        assert sel in phone
    # 넘어가기 실패 줄(#20300)과 계정 한도 줄(#20290 시안 나3)은 폰에도
    assert (".sc-midslot:not(:has(.cq,.now.two,[data-act=reload],.now.bad[data-kind=frelay],.now[data-kind=limit],.now[data-rest],.pcm-tk)){display:none}"
            in phone)
    # 넓은 창은 새 조각을 모두 숨긴다
    base = css[:css.index(_PHONE_HEAD)]
    tail = base[base.rindex("#sessionchat.talk .tk-back"):]
    assert tail.startswith("#sessionchat.talk .tk-back,#sessionchat.talk .tk-tt,#sessionchat.talk .tk-hmore,#sessionchat.talk>.tk-menu,")
    assert ".tk-more" not in css                         # 폰 머리 줄 ⋮ 자리 규칙은 걷혔다(#20071 16절 3)
    assert "{display:none}" in tail


def test_menu_css_groups_icons_and_desktop_menu():
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    phone = css[css.index(_PHONE_HEAD):]
    assert "#sessionchat.talk>.hd>.tk-dmore" in phone[:phone.index("{display:none}")]     # 폰은 머리 ⋮ 하나
    assert "#sessionchat.talk .tk-mi.risk" in css and "#sessionchat.talk>.tk-menu>hr" in css
    assert ".tk-mg2" in css and "#sessionchat.talk .tk-noteslot" in css
    # 이월 1 — `.tk-mi{display:flex}` 가 `hidden` 을 이기지 않는다(숨은 다시 띄우기·받는 세션·끄기 줄과 그 선)
    assert "#sessionchat.talk .tk-mi[hidden],#sessionchat.talk>.tk-menu>hr[hidden]{display:none}" in css
    # 데스크톱(폰의 반대 문턱) — 열린 메뉴는 머리 줄 아래 오른쪽, 옮겨 가기 묶음과 아래 줄은 숨는다(결정 19, 판정 4)
    desk = css[css.index("@media (min-width:1180px),(min-width:768px) and (pointer:fine){\n  #sessionchat.talk>.tk-menu:not([hidden])"):]
    desk = desk[:desk.index("\n}")]
    assert "#sessionchat.talk>.tk-menu .tk-mg2,#sessionchat.talk>.tk-menu .tk-mfoot{display:none}" in desk
    assert "top:var(--hdh,56px);right:8px" in desk


def test_flow_root_says_when_another_session_of_the_issue_is_live(tmp_path, monkeypatch):
    """이월 4·6 — 끝난 지난 회차를 받는 세션으로 골라도 이슈에 산 세션이 있으면 `data-ilive="1"` 이다(메뉴가 「다시 띄우기」를 안 세운다).
    등록부에 이 이슈 세션이 없으면 0."""
    import sessionchat_data as sd
    import transcript_data as td
    conn = tracker.connect()
    iid = tracker.create(conn, "산 세션", size="S")
    s1, _b1 = tk.session(conn, iid, 0, n=1)
    tk.transcript(tmp_path, monkeypatch, s1, [td.turn_user("일", "p1", ts=tk.z(1)), td.answer("끝", ts=tk.z(5))])
    s2, b2 = tk.session(conn, iid, 60, n=2)
    _code, h = talkview.render_flow(conn, iid, sid=s1, token="t", agents={}, registry=[])
    assert 'data-block="gone"' in h and 'data-ilive="0"' in h
    _code, h = talkview.render_flow(conn, iid, sid=s1, token="t", agents={}, registry=[sd.reg(sid=s2, bg=b2)])
    assert 'data-block="gone"' in h and 'data-ilive="1"' in h


# ── 뿌리의 신호 속성(#20026) ──────────────────────────────────────────────
def _sig(h):
    import html
    import json
    root = re.match(r'<div class="sc-frag"[^>]*>', h)[0]
    return int(re.search(r' data-now="(\d+)"', root)[1]), json.loads(html.unescape(re.search(r' data-sig="([^"]*)"', root)[1]))


def test_flow_root_carries_signal_outside_the_mid_fingerprint(tmp_path, monkeypatch):
    import sessionchat_data as sd
    conn = tracker.connect()
    iid = tracker.create(conn, "신호", size="S")
    s1, b1 = tk.session(conn, iid, 0, n=1)
    rows = [td.turn_user("일", "p1", ts=tk.z(1)), td.tool_use("Bash", "b", ts=tk.z(3)), td.tool_use("Read", "r", ts=tk.z(4)),
            td.tool_result("r", ts=tk.z(5))]

    def flow(now=tk.T0 + 60, stamp_in=""):
        return talkview.render_flow(conn, iid, sid=s1, token="t", agents={}, stamp_in=stamp_in, now=now,
                                    registry=[sd.reg(sid=s1, bg=b1, status="busy")])
    tk.transcript(tmp_path, monkeypatch, s1, rows)
    _code, a = flow()
    now, sig = _sig(a)
    assert now == int((tk.T0 + 60) * 1000)
    assert sig == {"kind": "busy", "sub": "", "hold": 5, "row": tk.ms(5), "turn": tk.ms(1), "ended": None,
                   "tools": [{"id": "b", "name": "Bash", "t0": tk.ms(3)}]}
    tk.transcript(tmp_path, monkeypatch, s1, rows + [td.queued("끼운 글", ts=tk.z(9), kind="task")])
    _code, b = flow()
    mid = [re.search(r'class="sc-mid" data-k="[^"]*" data-h="([0-9a-f]{10})"', h)[1] for h in (a, b)]
    assert _sig(b)[1]["row"] == tk.ms(9) and mid[0] == mid[1]
    # 시계만 흐르면 도장은 그대로다 — 기다리는 요청은 304 로 끝난다
    assert flow(now=tk.T0 + 79, stamp_in=re.search(r'data-stamp="([^"]+)"', b)[1]) == (304, "")


def test_flow_signal_reads_subagents_once(tmp_path, monkeypatch):
    """작업 목록과 하위 작업 값이 같은 읽기를 쓴다 — 기록을 요청마다 두 번 풀지 않는다(이슈 #20124). 프로세스가 선 때를 모르면 목록 없이
    옛 읽기(`transcript.subagents`)를 한 번 쓴다."""
    import bgtasks
    import sessionchat_data as sd
    import transcript
    conn = tracker.connect()
    iid = tracker.create(conn, "하위", size="S")
    s1, b1 = tk.session(conn, iid, 0, n=1)
    tk.transcript(tmp_path, monkeypatch, s1, [td.turn_user("일", "p1", ts=tk.z(1)), td.answer("끝", ts=tk.z(5)),
                                              td.turn_end(ts=tk.z(6))])
    td.subagent(os.path.dirname(transcript.path_for(s1)), s1, "a1", [td.tool_use("Bash", "s1", ts=tk.z(4))], desc="리뷰")
    calls = []
    for mod, fn in ((transcript, "subagents"), (bgtasks, "running")):
        monkeypatch.setattr(mod, fn, lambda *a, fn=fn, real=getattr(mod, fn): calls.append((fn, bool(a[-1]))) or real(*a))
    for started, want in ((tk.ms(0), [("running", True)]), (0, [("running", False), ("subagents", True)])):
        calls.clear()
        _code, h = talkview.render_flow(conn, iid, sid=s1, token="t", agents={},
                                        registry=[sd.reg(sid=s1, bg=b1, status="busy", started_at=started)])
        sig = _sig(h)[1]
        assert calls == want and "서브에이전트" not in h
        assert [x["name"] for x in sig.get("bg") or ()] == (["리뷰"] if started else []) and ("bg" in sig) is bool(started)
        assert sig["ended"] == tk.ms(6) and sig["subs"]["n"] == 1 and sig["subs"]["tool"] == {"name": "Bash", "t0": tk.ms(4)}


def test_flow_sig_lists_tasks(tmp_path, monkeypatch):
    """조각은 목록을 싣되 명령 전문은 안 싣는다 — 하위 에이전트가 띄운 명령은 흐름의 도구 줄에도 없으니 조각 어디에도 없다."""
    import sessionchat_data as sd
    import transcript
    conn = tracker.connect()
    iid = tracker.create(conn, "작업", size="S")
    s1, b1 = tk.session(conn, iid, 0, n=1)
    tk.transcript(tmp_path, monkeypatch, s1, [td.turn_user("일", "p1", ts=tk.z(1)), td.answer("끝", ts=tk.z(5))])
    cmd = "python3 bench.py --rounds 20 && echo 전문에만-있는-글 > /srv/u/after.log"
    td.subagent(os.path.dirname(transcript.path_for(s1)), s1, "a1", td.shell("b1", tk.z(4), cmd=cmd, desc="벤치 <b>"), desc="리뷰")

    def flow(registry):
        return talkview.render_flow(conn, iid, sid=s1, token="t", agents={}, registry=registry)[1]
    h = flow([sd.reg(sid=s1, bg=b1, status="shell", started_at=tk.ms(0))])
    sig = _sig(h)[1]
    b = next(x for x in sig["bg"] if x["id"] == "b1")
    assert (b["kind"], b["name"], b["t0"], b["by"], b["byname"]) == ("shell", "벤치 <b>", tk.ms(4), "a1", "리뷰") and sig["ends"] == {}
    assert len(sig["bg"]) == 2 and "벤치 <b>" not in h and "전문에만-있는-글" not in h and "after.log" not in h
    off = _sig(flow([]))[1]                                                                 # 꺼진 세션
    assert off["kind"] == "gone" and not {"bg", "ends", "subs"} & set(off)


def test_dock_has_one_place_for_the_task_line():
    conn = tracker.connect()
    iid = tracker.create(conn, "자리", size="S")
    conn.close()
    _code, page = talkview.render_page("t", iid, agents={}, registry=[])
    assert page.count('class="tk-bgslot"') == 1 and '<div class="tk-bgslot"></div><div class="tk-subrow">' in page


def test_flow_signal_is_there_even_without_a_session():
    """화면은 새 조각의 뿌리 속성을 덮어쓸 뿐 지우지 않는다(`paint`) — 빠뜨리면 앞 세션의 신호가 남아 「작업 중」으로 선다."""
    conn = tracker.connect()
    empty = {"sub": "", "row": None, "turn": None, "ended": None, "tools": []}
    iid = tracker.create(conn, "빈", size="S")
    _code, h = talkview.render_flow(conn, iid, sid="", token="t", agents={}, registry=[])
    assert 'data-lock="none"' in h and _sig(h)[1] == dict(empty, kind="none")
    s1, _b1 = tk.session(conn, iid, 0, n=1)                  # 기록 없음 — 보관 지난 회차
    _code, h = talkview.render_flow(conn, iid, sid=s1, token="t", agents={}, registry=[])
    assert "data-round=" in h and _sig(h)[1] == dict(empty, kind="gone")


# ── 상태 점(#20026) ───────────────────────────────────────────────────────
def test_working_kinds_draw_the_status_mark_instead_of_the_spinner():
    """일하는 네 종류의 아이콘 자리는 상태 점이다(판단 15) — 도는 고리 그림이 서 있으면 고장으로 읽힌다. 나머지 종류는 아이콘 그대로다."""
    marked = {k for k, (_tone, ic, _label) in sessionchat.NOW_KIND.items() if ic == sessionchat.MARK}
    assert marked == {"busy", "waking", "relay", "shell", "frelay"}      # 넘기는 중(이슈 #20300)도 산 쪽이다 — 도는 고리는 지금 줄 몫
    assert all('class="msr"' in ic for k, (_tone, ic, _label) in sessionchat.NOW_KIND.items() if k not in marked)
    for kind in ("busy", "idle"):
        h = sessionchat._now_html({"kind": kind, "tool": None})
        assert "progress_activity" not in h and ('class="mk ok"' in h) == (kind == "busy")


def test_talk_page_has_one_live_cell_and_the_header_mark(monkeypatch):
    """상태를 읽어 주는 칸은 하나(`.sc-live`)다 — 지금 줄까지 알림 영역이면 같은 낱말을 두 번 읽는다. 머리 점은 첫 조각까지 빈 고리다."""
    iid, page = _messenger_page(monkeypatch)
    assert page.count('<div class="sc-live" role="status"></div>') == 1
    now = re.search(r'<div class="now"[^>]*>', page).group(0)
    assert "role=" not in now and "aria-live" not in now
    assert (f'<i class="tk-dot mk open" aria-hidden="true"></i><span class="tk-subw"><span class="s1"><b>불러오는 중</b> · #{iid}</span>'
            '</span>') in page


def test_flow_tail_is_phone_only_and_the_mark_lives_in_the_shell():
    """끝줄은 폰에만 선다(넓은 창은 지금 줄이 흐름 바로 아래다). 점은 목록 화면도 쓰니 셸 CSS 에 있고, 움직임은 CSS 가 아니라 화면 JS 가
    건다 — 목록에 점을 두어도 움직이지 않는다."""
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    i = css.index(_PHONE_HEAD)
    assert "#sessionchat.talk .tk-tail," in css[:i] and ".tk-tail:not([hidden]){display:grid" in css[i:]
    assert ".tk-tail:not([hidden]){" not in css[:i]
    shell = re.sub(r"/\*.*?\*/", "", ui.CSS, flags=re.S)
    rules = re.findall(r"(?m)^(\.mk[^{]*)\{([^}]*)\}", shell)
    assert {s for s, _b in rules} >= {".mk", ".mk.ok", ".mk.ink", ".mk.open", ".mk::before", ".mk.ring::after"}
    assert not any("animation" in b for _s, b in rules)


def test_flow_end_makes_room_for_the_find_chip():
    """대화 화면은 흐름 상자가 굴려 문서 끝 여백(.inf-spacer)이 안 먹는다 — 칩이 서 있는 동안 흐름 끝에 같은 여백(#20061 결정 22)."""
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    assert "html.inf-on #sessionchat.talk>.sc-body{padding-bottom:64px}" in css


# ── 조수 대화(이슈 #20111 판 3 작업 8) ─────────────────────────────────────────────────────────────────────

def _sec_issues(conn):
    """조수 이슈 하나와 그 자식 임시 조수 이슈 하나 — (조수 번호, 임시 조수 번호)."""
    import secretary_ledger
    sec = tracker.create(conn, "[조수] 관제소", size="S", tags=secretary_ledger.TAG)
    temp = tracker.create(conn, "[임시 조수] 디스크 정리", size="S", tags=secretary_ledger.TEMP_TAG, parent_id=sec)
    conn.commit()
    return sec, temp


def _root_tag(page):
    return re.search(r'<div id="sessionchat"[^>]*>', page).group(0)


def _markup(page):
    """대화 면 마크업만 — 인라인 CSS·스크립트를 뺀다(그 안의 이름은 마크업이 아니다)."""
    return re.sub(r"<(style|script)\b[^>]*>.*?</\1>", "", page[page.index('<div id="sessionchat"'):], flags=re.S)


def test_secretary_root_carries_role_and_secretary_number(monkeypatch):
    """뿌리 `#sessionchat` 의 `data-role`(`sec`·`temp`)과 `data-sec`(조수 번호) — 다른 이슈 대화에는 없다(태그로 가른다, 결정 12)."""
    conn = tracker.connect()
    sec, temp = _sec_issues(conn)
    plain = tracker.create(conn, "보통 이슈", size="S")
    conn.commit()
    roots = {k: _root_tag(_page(i, monkeypatch)[1]) for k, i in (("sec", sec), ("temp", temp), ("plain", plain))}
    assert f'data-role="sec" data-sec="{sec}"' in roots["sec"] and 'data-tname="임시 조수"' in roots["sec"]
    assert f'data-role="temp" data-sec="{sec}"' in roots["temp"]
    assert "data-role" not in roots["plain"] and "data-sec" not in roots["plain"] and "data-tname" not in roots["plain"]
    assert talkview.sec_role({"id": 3, "tags": "조수", "parent_id": None}) == ("sec", 3)
    assert talkview.sec_role({"id": 4, "tags": "repo:x,임시조수", "parent_id": 3}) == ("temp", 3)
    assert talkview.sec_role({"id": 5, "tags": "조수장", "parent_id": None}) == ("", 0)


def test_secwin_page_has_no_chrome(monkeypatch):
    """조수 창 모드(이슈 #20243 작업 6, `chrome=0&secwin=1`) — 레일·머리 조수 단추(`tk-sec`)가 없고 대화 뿌리에 `data-secwin` 이
    선다. `data-flow` 는 질의 없이 `/flow` 로 끝난다(`web/sessionchat.js` 가 그 뒤에 `?sid=` 를 잇고 `/seen` 주소를 짓는다).
    창 모드가 아니면(패널만·보통) `data-secwin` 이 없다."""
    conn = tracker.connect()
    sec, _temp = _sec_issues(conn)
    pages = {}
    try:
        for k, chrome, win in (("win", False, True), ("panel", False, False), ("plain", True, False)):
            ui.set_chrome(chrome)
            ui.set_secwin(win)
            pages[k] = _page(sec, monkeypatch)[1]
    finally:
        ui.set_chrome(True)
        ui.set_secwin(False)
    root = _root_tag(pages["win"])
    assert "data-secwin" in root and re.search(r'data-flow="[^"?]*/flow"', root)
    assert "tk-sec" not in _markup(pages["win"]) and 'id="mtog"' not in pages["win"] and '<aside class="drawer">' not in pages["win"]
    assert "data-secwin" not in _root_tag(pages["panel"]) and "data-secwin" not in _root_tag(pages["plain"])
    # 창 모드는 대화 면 ‹ 를 안 그린다 — iframe 의 뒤로 가기가 바깥 쪽을 떠나게 한다(9-10 리뷰 I2). 창 밖은 그대로다
    assert 'class="tk-back tipdown"' not in pages["win"] and 'class="tk-back tipdown"' in pages["panel"] and 'class="tk-back tipdown"' in pages["plain"]
    import pathlib
    css = (pathlib.Path(__file__).resolve().parent.parent / "web" / "secwin.css").read_text(encoding="utf-8")
    assert "#sessionchat.talk[data-secwin]>.hd{display:none}" in css          # 머리 줄(폰 꼴 「‹ 제목」)도 창에서는 안 선다
    assert '#sessionchat.talk[data-secwin] .tk-srow[data-act="sec-leave"]{display:none}' in css   # 서랍 「← 이슈」도 창에서는 안 선다
    assert ui.secwin_on() is False


def test_drawer_bottom_row_is_outside_the_tile_order(monkeypatch):
    """결정 4·5·59 — ＋ 서랍 맨 아래 줄은 칸 열쇠(`data-d`) 없이 붙박이 「순서 바꾸기」 뒤에 선다. 다른 이슈 대화는 「조수」 줄(종·이름,
    누르면 조수 누름 규칙), 조수·임시 조수 대화는 왼쪽 「← 이슈, 쓰던 글은 남는다」와 숨은 「대화 고르기」. ＋ 의 볼 것 수 자리는
    다른 이슈 대화에만 있다."""
    conn = tracker.connect()
    sec, temp = _sec_issues(conn)
    plain = tracker.create(conn, "보통 이슈", size="S")
    conn.commit()
    for iid, role in ((plain, ""), (sec, "sec"), (temp, "temp")):
        form = _sc_form(_page(iid, monkeypatch)[1])
        drawer = form[form.index('<div class="tk-drawer"'):]
        tail = drawer[drawer.index('data-d="edit"'):]
        if role:
            assert ('<div class="tk-srow2"><button type="button" class="tk-srow" data-act="sec-leave" '
                    'aria-label="돌아가기 · 이슈, 쓰던 글은 남는다">') in tail
            assert '<b class="tk-bkn">이슈</b><span class="r">쓰던 글은 남는다</span>' in tail
            assert 'class="tk-srow pk1" data-act="sec-pick" aria-haspopup="dialog" hidden' in tail and "<b>대화 고르기</b>" in tail
            assert 'data-act="sec"' not in tail and "tk-pcnt" not in form
        else:
            assert f'<button type="button" class="tk-srow hi" data-act="sec" aria-label="조수">{ui.icon("room_service")}<b>조수</b>' in tail
            assert "sec-leave" not in form and "sec-pick" not in form
            assert '<span class="tk-pcnt" aria-hidden="true" hidden></span></button>' in form
        assert not re.search(r'class="tk-srow[^"]*"[^>]*data-d=', drawer)


def test_desktop_head_has_the_secretary_button_first_on_the_right(monkeypatch):
    """결정 2 — 데스크톱 대화 머리 오른쪽 묶음의 맨 앞(제목 바로 뒤)에 값 없는 `data-sec` 단추(`web/secretary.js` 가 칠하고 받는다).
    조수 대화에서는 그 단추 대신 제목 앞 뒤로 단추(이슈 #20278)와 숨은 「대화 고르기」 글 단추. 셸 칸 문서에는 없다(칸 줄 끝 단추가 있다, 결정 1)."""
    conn = tracker.connect()
    sec, _temp = _sec_issues(conn)
    plain = tracker.create(conn, "보통 이슈", size="S")
    conn.commit()
    heads = {}
    for k, iid in (("plain", plain), ("sec", sec)):
        page = _page(iid, monkeypatch)[1]
        heads[k] = page[page.index('<header class="hd">'):page.index("</header>")]
    for h in (heads["plain"],):
        after = h[h.index("</span>", h.index('class="tk-title"')) + len("</span>"):]
        assert after.startswith(f'<a class="btn ghost tk-sec" href="/secretary" role="button" data-sec data-keep-label="clash" aria-label="조수" aria-pressed="false"'), after[:160]
        # 툴팁 첫 줄은 머리 단추와 같은 꼴(판단 56)이고 글쇠는 단추 안에 그리지 않는다(단추 규칙 2-2)
        assert re.search(r'class="btn ghost tk-sec"[^>]*data-tip="조수 창(?: — 단축키 g 다음 \w+)?"', h), h[:600]
        assert '<span class="tslbl">조수</span>' in h and "<kbd>" not in h and '<i class="dot" aria-hidden="true" hidden></i>' in h
    assert 'class="btn ghost tk-secpick" data-act="sec-pick" aria-haspopup="dialog" hidden>대화 고르기' in heads["sec"]
    assert "tk-secpick" not in heads["plain"] and "tk-secbk" not in heads["plain"]
    b = re.match(r'<header class="hd">(<a class="btn ghost tk-sec tk-secbk".*?</a>)<span class="tk-id">', heads["sec"], re.S).group(1)
    assert 'aria-label="뒤로 — 이슈"' in b and re.search(r'data-tip="뒤로 — 이슈(?: — 단축키 g 다음 \w+)?"', b) and 'data-sec-tip="조수 창' in b
    assert ui.icon("chevron_left") in b and "room_service" not in heads["sec"] and "tslbl" not in heads["sec"]
    ui.set_slot(True)
    try:
        slot = _page(plain, monkeypatch)[1]
    finally:
        ui.set_slot(False)
    assert "tk-sec" not in slot[slot.index('<header class="hd">'):slot.index("</header>")]


def test_plain_issue_talk_keeps_its_send_menu_and_compose(monkeypatch):
    """다른 이슈 대화는 바뀌지 않는다 — 보내는 때 메뉴는 지금 세 줄(`SEND_WHEN`), ⋮ 메뉴에 멈춤 줄이 없고, 임시 조수 붙박이가 없고,
    작성 줄은 [칩][＋][글 칸][보내기] 그대로다. 조수·임시 조수 대화도 작성 줄에 단추를 더하지 않고, 임시 조수 대화의 메뉴는 지금 세 줄이다."""
    conn = tracker.connect()
    sec, temp = _sec_issues(conn)
    plain = tracker.create(conn, "보통 이슈", size="S")
    conn.commit()
    page = _markup(_page(plain, monkeypatch)[1])
    assert talkview._send_when_html() in page and "tk-lpsec" not in page
    assert 'data-act="stop"' not in _menu(page)
    for gone in ("tk-tfirst", "tk-tfold", "tk-closed", "tk-closedon", "data-role"):
        assert gone not in page
    for iid in (plain, sec, temp):
        form = _sc_form(_page(iid, monkeypatch)[1])
        row = form[:form.index("<textarea")]
        assert set(re.findall(r'<button [^>]*class="([^"]+)"', row)) <= {"tk-who", "tk-plus"}
    tpage = _markup(_page(temp, monkeypatch)[1])
    assert talkview._send_when_html() in tpage and "tk-lpsec" not in tpage


def test_secretary_send_menu_rows_in_order(monkeypatch):
    """결정 25~27 — 조수 대화의 보내는 때 메뉴: 머리 「작업 중이다. 어떻게 보낼까」와 닫기, 접힌 「멈추고 보내기」(빨강)·「지금 끼워
    넣기」, 「다른 방법」, 「임시 조수에게 보내기」, 셋이 찼을 때의 글(숨음), 맨 아래 「보내고 기다리기」. ⋮ 메뉴에는 「세션 끄기」
    위에 숨은 멈춤 줄이 선다."""
    import tempsec
    conn = tracker.connect()
    sec, temp = _sec_issues(conn)
    page = _page(sec, monkeypatch)[1]
    lp = page[page.index('<div class="tk-lp tk-lpsec"'):]
    lp = lp[:lp.index('data-when="after"') + 200]
    # 예약 발송 묶음·임시저장(이슈 #20289 빈칸 14)은 「다른 방법」과 「임시 조수에게 보내기」 사이 — 쉬는 조수면 지금 보내기 · 예약 발송 · 임시저장만
    marks = ["작업 중이다. 어떻게 보낼까", 'data-lp="close"', '<div class="tk-lpx" hidden>',
             'class="tk-lpi risk" role="menuitem" data-when="stop"', "멈추고 보내기", "조수가 하던 일을 세우고 읽는다",
             'data-when="now"', "지금 끼워 넣기", 'data-lp="other"', "다른 방법",
             'data-when="now" data-in="idle" hidden><b>지금 보내기</b>', "예약 발송", 'data-when="pick"', 'data-when="kept"',
             'class="tk-lpi big" role="menuitem" data-when="temp"', "임시 조수에게 보내기", "임시 조수가 지금 시작한다",
             f'<p class="tk-lpwhy" data-in="busy" hidden>{tempsec.FULL_TEXT}</p>', 'data-when="after"', "보내고 기다리기",
             "조수가 하던 일을 끝내고 읽는다"]
    at = [lp.index(m) for m in marks]
    assert at == sorted(at)
    for iid in (sec, temp):
        menu = _menu(_page(iid, monkeypatch)[1])
        assert menu.index('data-act="stop"') < menu.index('data-act="kill"')
        assert '<button type="button" class="tk-mi risk tk-mg3 tk-mgp" role="menuitem" data-act="stop" hidden>' in menu


def test_temp_talk_has_first_line_fold_and_closed_shape(monkeypatch):
    """결정 35·36 — 임시 조수 대화: 흐름 위 첫 줄, 일하는 중이 아닐 때의 끝줄(상태 글 셋과 「부탁 접기」 — JS 가 고른다), 닫혔을 때 글
    칸 자리의 한 줄과 「조수 대화로」(폰은 돌아가기가 나란히). 닫힌 임시 조수는 뿌리 `tk-closedon` 이고 흐름 조각은 `data-lock="closed"`
    이며 그 잠금이 도장에 든다."""
    conn = tracker.connect()
    sec, temp = _sec_issues(conn)
    page = _page(temp, monkeypatch)[1]
    assert f'<p class="tk-tfirst">{talkview.TEMP_FIRST}</p><div class="sc-body" data-ask="talk">' in page
    assert talkview.TEMP_FIRST == "조수가 작업 중일 때 받은 부탁 하나 — 끝나면 닫힌다"
    fold = page[page.index('<div class="tk-tfold" hidden>'):]
    for w, t in (("idle", "쉬고 있다. 더 시킬 것이 없으면 접는다"), ("wait", "답을 기다린다. 안 시킬 일이면 접는다"),
                 ("gone", "결과 없이 끝났다. 글을 보내면 이어서 한다")):
        assert f'<span class="tk-tft" data-w="{w}" hidden>{t}</span>' in fold
    assert '<button type="button" class="btn ghost" data-act="fold">부탁 접기</button>' in fold
    closed = page[page.index('<div class="tk-closed" hidden>'):page.index('<form id="sc-form-')]
    assert "끝난 대화다. 이어서 시킬 말은 조수에게 보낸다." in closed and 'data-t="사진 {n}장은 임시 조수 대화에 있다"' in closed
    assert 'data-act="sec-leave"' in closed and f'href="/secretary/{sec}">' in closed and "조수 대화로" in closed
    assert "tk-closedon" not in _root_tag(page)
    _code, h_open = talkview.render_flow(conn, temp, sid="", token="t", agents={}, registry=[])
    stamp_open = re.search(r'data-stamp="([^"]+)"', h_open)[1]
    assert 'data-lock="closed"' not in h_open
    tracker.update(conn, temp, state="done", end_kind="완료")
    conn.commit()
    page2 = _page(temp, monkeypatch)[1]
    assert 'class="sc talk tk-closedon"' in _root_tag(page2) and '<div class="tk-closed"><p>' in page2
    _code, h = talkview.render_flow(conn, temp, sid="", token="t", agents={}, registry=[])
    assert 'data-lock="closed"' in h and re.search(r'data-stamp="([^"]+)"', h)[1] != stamp_open
    _code, hs = talkview.render_flow(conn, sec, sid="", token="t", agents={}, registry=[])
    assert 'data-lock="closed"' not in hs


def test_secretary_flow_lists_given_rows():
    """결정 31 — 조수 대화 조각은 임시 조수에게 준 행을 `data-given="<mid>:<자식>"` 로 싣는다(보낸 기기가 그 대화로 넘어간다). 준 행이
    없으면 속성이 없다."""
    conn = tracker.connect()
    sec, temp = _sec_issues(conn)
    _code, h0 = talkview.render_flow(conn, sec, sid="", token="t", agents={}, registry=[])
    assert "data-given" not in h0
    cid = tracker.add_session_chat(conn, sec, "", "m77", "socket", "디스크 정리", [], state="temp")
    tracker.set_session_chat_state(conn, cid, "given", child_id=temp)
    conn.commit()
    _code, h = talkview.render_flow(conn, sec, sid="", token="t", agents={}, registry=[])
    assert f'data-given="m77:{temp}"' in h


def test_flow_root_carries_open_decision_ids_and_moves_when_one_is_answered():
    """조각 뿌리 `data-decs` 는 이 이슈의 열린 결정 id(이슈 #20252) — 펴 둔 결정 카드가 다른 기기에서 답한 것을 알아채는 재료다.
    답하면 도장이 바뀌어 새 조각이 오고 그 조각의 `data-decs` 에서 빠진다."""
    import issues
    conn = tracker.connect()
    iid = tracker.create(conn, "결정 둘", size="S")
    _code, h = talkview.render_flow(conn, iid, sid="", token="t", agents={}, registry=[])
    assert 'data-decs="" ' in h
    for q in ("A 로 갈까 B 로 갈까", "C 로 갈까 D 로 갈까"):
        t = f"{tracker.DECISION_PREFIX} {q}"
        issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, t), t)
    conn.commit()
    dids = sorted(r["id"] for r in tracker.decisions(conn, iid, state="open"))
    assert len(dids) == 2

    def stamp():
        return talkview.flow_stamp(conn, iid, sid="", frm="", before="", session="", registry=[], agents={}, memo={})
    st0 = stamp()
    _code, h = talkview.render_flow(conn, iid, sid="", token="t", agents={}, registry=[])
    assert f'data-decs="{dids[0]},{dids[1]}" ' in h
    tracker.answer_decision(conn, dids[0], answer="A", by="test")
    conn.commit()
    _code, h = talkview.render_flow(conn, iid, sid="", token="t", agents={}, registry=[])
    assert stamp() != st0 and f'data-decs="{dids[1]}" ' in h


def test_stamp_tells_an_unread_session_list_from_a_gone_session():
    """끈 직후에는 세션 목록 캐시가 비어 「n회차 끝남」 이 못 선다. 목록이 채워져 그 세션이 없다고 알게 되면 도장이 바뀌어야
    그 줄이 열린 화면에도 선다(이슈 #20637 독립 확인)."""
    conn = tracker.connect()
    iid = tracker.create(conn, "끌 회차", size="S")
    tracker.add_session(conn, iid, "회차", "aaaaaaaa-0000-4000-8000-000000000001", "aaaaaaaa")

    def stamp(agents):
        return talkview.flow_stamp(conn, iid, sid="", frm="", before="", session="", registry=[], agents=agents, memo={}, now=1.0)
    unread, gone, live = stamp(None), stamp({}), stamp({"aaaaaaaa": {"id": "aaaaaaaa", "state": "working"}})
    assert len({unread, gone, live}) == 3
    assert stamp({}) == gone and stamp({"bbbbbbbb": {"id": "bbbbbbbb", "state": "working"}}) == gone


# ── 이 대화에서 찾기(이슈 #20301) ──────────────────────────────────────────────────────────────────────────────

def test_find_button_sits_right_after_the_faces_tabs(monkeypatch):
    """판단 14 — 데스크톱 머리 줄 「정보·대화」 탭 뒤 첫 단추, `find_in_page` 아이콘만, 이름 「이 대화에서 찾기」(툴팁 끝 키 `f` 는 키 표
    `ACTS`). 폰 머리 줄에서는 숨는다(＋ 서랍 칸이 같은 일)."""
    import keytable
    _iid, page = _messenger_page(monkeypatch)
    head = page[page.index('<header class="hd">'):page.index("</header>")]
    btn = (f'<button type="button" class="btn ghost tk-find" data-act="find" data-tip="이 대화에서 찾기" aria-label="이 대화에서 찾기" '
           f'aria-haspopup="dialog" aria-expanded="false">{ui.icon("find_in_page")}</button>')
    assert head.count(btn) == 1
    assert head.index("</nav>") < head.index(btn) < head.index("tk-tl")
    assert head[head.index("</nav>") + len("</nav>"):].startswith(btn)
    assert ("#sessionchat .tk-find", "f", "") in keytable.ACTS
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    phone = css[css.index(_PHONE_HEAD):]
    assert "#sessionchat.talk>.hd>.tk-find" in phone[:phone.index("{display:none}")]


def test_find_nav_slot_menu_row_and_script(monkeypatch):
    """판단 24·31 — 찾은 곳 오가기 줄 그릇은 내 글 오가기 줄 바로 뒤(안은 JS 가 짓는다), ⋮ 「이 대화에서 찾기」 줄은 그대로 서고
    (누르면 새 판 — `web/talkmenu.js` 는 찾기 판이 없을 때만 통합 검색 창으로), 찾기 스크립트는 내 글 오가기 뒤에 실린다."""
    _iid, page = _messenger_page(monkeypatch)
    assert ('<div class="tk-mnav" role="group" aria-label="내 글" hidden></div>'
            '<div class="tk-fnav" role="toolbar" aria-label="찾은 곳 오가기" hidden></div>') in page
    menu = page[page.index('<div class="tk-menu"'):]
    assert f'data-act="find">{ui.icon("find_in_page")}<span class="l">이 대화에서 찾기</span></button>' in menu
    assert page.index(ui.TALKMINE_JS) < page.index(ui.TALKFIND_JS) < page.index(ui.TALKDRAWER_JS)
    assert "if (!root.tkFind && window._sw && window._sw.open) window._sw.open('page');" in ui.TALKMENU_JS


def test_dock_ph_of_a_round_ended_by_a_login_cut():
    """로그인 끊김으로 끝난 회차는 「계정을 바꾼 뒤 보내면」(이슈 #20290) — 로그인이 이미 바뀌어 곧 깨울 때와 한도는 옛 글이다."""
    import limitcase
    th = {"n": 3}
    wait = limitcase.Case("console", "login", None, False, "auto", "계정 바뀌면 깨움", "", "")
    assert talkview.dock_ph({"nl": {"kind": "gone", "case": wait}}, th, "", None) == talkview.PH_LOGIN
    assert talkview.dock_ph({"nl": {"kind": "gone", "case": wait}}, th, "", None, short=True) == "계정 바꾼 뒤 보낸다"
    soon = wait._replace(soon=True, tail="곧 깨움")
    assert talkview.dock_ph({"nl": {"kind": "gone", "case": soon}}, th, "", None, short=True) == "보내면 이어 띄운다"
    lim = wait._replace(why="limit")
    assert talkview.dock_ph({"nl": {"kind": "gone", "case": lim}}, th, "", None, short=True) == "보내면 이어 띄운다"
