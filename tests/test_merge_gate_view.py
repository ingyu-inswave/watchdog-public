"""게이트 로그 보기(이슈 #1328 라운드 2) — `/merge/<id>/gate` 화면과 받기 `/merge/<id>/gate.json`.

그물의 축: ① 화면이 도는 중·끝남·실패·원격·단계 없음·기다림 갈래마다 맞는 틀(스위치·안내 글·블록·끝 줄)을 그린다
② 받기는 단계 경계에서 갈라 덧붙이고(ANSI 는 가른 뒤 지운다), 끝으로 바뀌거나 경계·틀이 바뀌면 처음부터 다시 준다
③ 단계 머리의 줄 수·걸린 시간·「n째 · 보통 n」·「안 함」 ④ 라우트 — 없는 요청 404, 인증은 평문 로그와 같다
⑤ 화면 링크 넷(+flaky 카드)이 새 주소로, 평문 주소를 쓰는 기계 길(API `log`)은 그대로.
"""
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import gatelog  # noqa: E402
import merge_gate_view as gv  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402

T0 = dt.datetime(2026, 10, 27, 19, 0, 0)


def iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%S")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _req(conn, iid=None, repo="edge", state="running", created=T0, branch=None):
    if iid is None:
        iid = tracker.create(conn, "게이트 로그 보기 시험", size="S")
    branch = branch or f"i{iid}-gl{conn.execute('SELECT COUNT(*) FROM merge_request').fetchone()[0]}"
    rid = tracker.merge_req_create(conn, iid, branch, "초록", repo=repo)
    assert rid
    conn.execute("UPDATE merge_request SET state=?, created=?, updated=? WHERE id=?",
                 (state, iso(created), iso(created), rid))
    conn.commit()
    return rid


EDGE_HEAD = "> Task :compileJava\n> Task :processResources\n"
EDGE_WAR = "> Task :webapp-manager:warInitBuild\n\x1b[33m경고\x1b[39m 하나\n"
EDGE_TEST = "> Task :webapp-manager:test\n"


def _edge_running(conn, picked=T0):
    """edge 게이트가 test 단계를 도는 중 — 빌드·warInitBuild 끝, test 시작."""
    rid = _req(conn)
    tracker.merge_progress_reset(conn, rid, iso(picked))
    tracker.merge_progress_set(conn, rid, gate_start_at=iso(picked + dt.timedelta(seconds=2)), gate_where="local",
                               gate_profile="edge")
    a, b = len(EDGE_HEAD.encode()), len((EDGE_HEAD + EDGE_WAR).encode())
    t = picked
    for seq, (name, off, took, res) in enumerate((("준비", None, 2, "done"), ("빌드", 0, 130, "done"),
                                                  ("warInitBuild", a, 10, "done"), ("test", b, None, "run"))):
        end = None if took is None else iso(t + dt.timedelta(seconds=took))
        tracker.merge_stage_put(conn, rid, name, seq=seq, started_at=iso(t), ended_at=end, result=res, log_offset=off)
        t += dt.timedelta(seconds=took or 0)
    conn.commit()
    gatelog.write(rid, EDGE_HEAD + EDGE_WAR + EDGE_TEST + "반쯤 쓴 줄")
    return rid


def _finish(conn, rid, ok=True, text=None, verdict="BUILD SUCCESSFUL in 4m\n", at=T0 + dt.timedelta(minutes=5)):
    """끝 — 최종 파일을 정본으로 덮고 판정 위치를 남긴다."""
    text = text if text is not None else EDGE_HEAD + EDGE_WAR + EDGE_TEST + "> Task :jsTest\n"
    full = text + verdict
    gatelog.write(rid, full)
    tracker.merge_progress_set(conn, rid, gate_end_at=iso(at), finished_at=iso(at), gate_ok=1 if ok else 0,
                               verdict_offset=len(text.encode()))
    for name in ("test",):
        tracker.merge_stage_put(conn, rid, name, ended_at=iso(at), result="done" if ok else "fail")
    js = len((EDGE_HEAD + EDGE_WAR + EDGE_TEST).encode())
    if ok:
        tracker.merge_stage_put(conn, rid, "jsTest", seq=4, started_at=iso(at), ended_at=iso(at), result="done",
                                log_offset=js)
        tracker.merge_stage_put(conn, rid, "올리기", seq=1000, started_at=iso(at), ended_at=iso(at), result="done")
    tracker.merge_req_mark(conn, rid, "merged" if ok else "failed", "" if ok else "BUILD FAILED")
    conn.commit()
    return full


NOW = T0 + dt.timedelta(minutes=3)


def _markup(html):
    """화면 몫의 마크업만 — 인라인 CSS·JS 본문(설명 주석에 같은 낱말이 든다)을 뺀다."""
    return html.split('<div class="gl"', 1)[1].split("<script>", 1)[0]


# ── 화면 ────────────────────────────────────────────────────────────────────

def test_running_page_has_follow_switch_stage_heads_and_initial_text(conn):
    rid = _edge_running(conn)
    code, html = gv.render_page(conn, rid, NOW)
    assert code == 200
    assert f"게이트 로그 · 요청 {rid}" in html
    assert 'role="switch"' in html and "새 줄 따라가기" in html
    assert "맨 아래로" in html and 'data-gl-fab hidden' in html, "따라가는 동안 「맨 아래로」는 숨는다"
    assert f'data-gl-poll="/merge/{rid}/gate.json"' in html and 'data-gl-live="1"' in html
    main = html.split('<div class="gl"', 1)[1]
    assert not re.search(r"<[a-z]+[^>]*\sdata-frag\b", main), "받기 앵커 이름이 FRAG_JS 의 것과 겹치지 않는다"
    assert "data-frag" not in ui.GATELOG_JS.replace("data-frag 는", "")
    # 단계 블록 — 번호 단계 여섯, 끝난 단계는 닫히고 도는 단계는 연다
    keys = re.findall(r'<details class="gl-s (\w+)" id="[^"]+" data-gl-key="(\w+)"( open)?', html)
    assert [(k, st, bool(o)) for st, k, o in keys] == [
        ("s1", "done", False), ("s2", "done", False), ("s3", "done", False), ("s4", "run", True),
        ("s5", "todo", False), ("s6", "todo", False)]
    # 첫 글: 경계에서 갈렸고, 색 부호는 지웠고, 반쯤 쓴 줄은 아직 안 낸다
    assert "&gt; Task :compileJava\n&gt; Task :processResources\n</pre>" in html
    assert "경고 하나" in html and "\x1b" not in html and "반쯤 쓴 줄" not in html
    # 도는 단계 머리 — 줄 수 · n째 · (보통 기록 없으면 보통 없음)
    head = re.search(r'data-gl-key="s4" open><summary>(.*?)</summary>', html).group(1)
    assert "test</b> · 도는 중" in head and "1줄" in head and "째" in head and "data-gl-since" in head
    done = re.search(r'data-gl-key="s3"><summary>(.*?)</summary>', html).group(1)
    assert "2줄" in done and "10초" in done
    assert "끝에" in html, "판정 줄은 끝에 — 목록에 자리만"
    assert "게이트 도는 중" in html and "전체" in html
    assert "test · 4/6 단계" in html, "좁은 화면 메뉴 글 「<단계> · n/N 단계」"
    assert "마지막으로 받은 시각" in html and "4초마다 이어 받는다" in html
    assert 'href="/merge/%d/log"' % rid in html and "원문 텍스트" in html


def test_merged_page_shows_end_line_and_verdict_without_switch(conn):
    rid = _edge_running(conn)
    _finish(conn, rid)
    code, html = gv.render_page(conn, rid, T0 + dt.timedelta(minutes=6))
    html = _markup(html)
    assert code == 200
    assert 'role="switch"' not in html and "맨 아래로" not in html, "끝나면 스위치·「맨 아래로」 둘 다 없다"
    assert 'data-gl-live="0"' in html and "마지막으로 받은 시각" not in html
    assert re.search(r'머지됨 <span class="num">19:05</span> · <a href="#verdict" data-gl-jump="verdict">판정 줄로</a>',
                     html)
    assert re.search(r'<details class="gl-s verdict" id="verdict" data-gl-key="verdict" open>', html), "판정 줄은 끝나면 연다"
    assert "판정 줄</b> · 단계 아님" in html and "BUILD SUCCESSFUL in 4m" in html
    assert re.search(r'data-gl-key="s4"><summary>', html), "끝난 단계는 닫힌다"


def test_failed_page_opens_failed_stage_and_marks_not_run_as_close(conn):
    rid = _edge_running(conn)
    _finish(conn, rid, ok=False, text=EDGE_HEAD + EDGE_WAR + EDGE_TEST + "FAILED tests\n",
            verdict="BUILD FAILED in 3m\n")
    code, html = gv.render_page(conn, rid, T0 + dt.timedelta(minutes=6))
    html = _markup(html)
    assert re.search(r'<details class="gl-s fail" id="gl-s4" data-gl-key="s4" open>', html)
    assert re.search(r'<details class="gl-s close" id="gl-s5" data-gl-key="s5">', html), "못 간 단계는 「안 함」"
    s5 = re.search(r'data-gl-key="s5"><summary>(.*?)</summary>', html).group(1)
    assert ">close</span>" in s5 and "안 함" in s5
    assert "머지 실패" in html and "판정 줄로" in html and 'role="switch"' not in html


def test_remote_batch_has_note_and_no_follow(conn):
    rid = _req(conn, repo="claude")
    tracker.merge_progress_reset(conn, rid, iso(T0))
    tracker.merge_progress_set(conn, rid, gate_start_at=iso(T0), gate_where="remote", gate_profile="claude")
    conn.commit()
    code, html = gv.render_page(conn, rid, NOW)
    html = _markup(html)
    assert code == 200
    assert "원격 게이트 — 끝나면 한꺼번에 온다" in html
    assert 'role="switch"' not in html and "맨 아래로" not in html
    assert 'data-gl-live="1"' in html, "원격도 끝을 보려고 받기는 돈다"


def test_no_stage_data_is_one_block(conn):
    rid = _req(conn, repo="edge", state="merged")
    gatelog.write(rid, "옛 요청의 출력\n끝\n")
    code, html = gv.render_page(conn, rid, NOW)
    assert code == 200
    assert '<details class="gl-s all" id="gl-all" data-gl-key="all" open>' in html
    assert "단계 구분 없음" in html and "옛 요청의 출력\n끝\n" in html
    assert "2줄" in html


def test_waiting_page_shows_plan_and_note(conn):
    rid = _req(conn, repo="edge", state="approved")
    code, html = gv.render_page(conn, rid, NOW)
    assert "아직 차례 전이다" in html and "시작 전 · 0/6 단계" in html
    assert html.count('class="gl-s todo"') == 6


def test_unknown_request_is_404_page(conn):
    code, html = gv.render_page(conn, 999999, NOW)
    assert code == 404 and "머지 요청이 없다" in html


def test_page_icons_are_from_the_font_and_only_one_filled_button(conn):
    rid = _edge_running(conn)
    _code, html = gv.render_page(conn, rid, NOW)
    import icon_scan
    have = icon_scan.manifest_names()
    names = set(re.findall(r'<span class="msr[^"]*" aria-hidden="true">([a-z_0-9]+)</span>', html))
    assert names and names <= have, names - have
    main = html.split('<div class="gl"', 1)[1]
    assert len(re.findall(r'class="btn(?: [a-z-]+)*"', main)) == 2       # 「맨 아래로」(채움) + 메뉴 단추(ghost)
    assert len(re.findall(r'class="btn gl-fab"', main)) == 1 and 'class="btn ghost"' in main


# ── 띠: 공용 그리기 함수 하나(결정 3) ──────────────────────────────────────

def test_band_is_the_shared_renderer_without_buttons_or_its_own_poll(conn):
    """로그 보기 머리 띠는 `merge_band.band_html` 이 그린다 — 단추 없는 꼴(와이어프레임 「머지 띠(단추 없음)」, 결정 17),
    `.mp-slot[data-mpk]` 자리가 아니라서 `merge_band.js` 의 받기가 붙지 않는다(쪽마다 받기 하나 — 구현자 검토 13)."""
    import merge_band
    import merge_progress as mp
    rid = _edge_running(conn)
    code, html = gv.render_page(conn, rid, NOW)
    assert code == 200
    main = _markup(html)
    band = main.split("<div data-gl-band>", 1)[1].split('<div class="gl-grid', 1)[0]
    assert band.startswith('<section class="mp" data-state="run"') and "data-mplive" in band
    assert band == merge_band.band_html(mp.gate_view(conn, rid, NOW)["band"], place="panel") + "</div>"
    assert "mp-btn" not in band and "/retry" not in band, "로그 보기 띠는 단추를 안 둔다"
    assert not re.search(r"class=\"gl-(band|seg|track|bhead|st|bline)\b", html), "자기 띠 흔적이 없다"
    assert "data-mpk" not in main and ui.MERGE_BAND_JS not in html, "merge_band.js 받기는 이 쪽에 없다"
    assert "data-mpel=" in band, "전체·이 단계 경과는 gatelog.js 가 1초마다 센다"
    # 받기 JSON 의 band_html 도 같은 함수 그대로(4초마다 띠를 갈아 끼운다)
    out = gv.poll(conn, rid, start=0, now=NOW)
    assert out["band_html"] == band[:-len("</div>")]


def test_band_for_failed_and_cancelled_requests(conn):
    rid = _edge_running(conn)
    _finish(conn, rid, ok=False, text=EDGE_HEAD + EDGE_WAR + EDGE_TEST + "Svc > 저장 FAILED\n",
            verdict="BUILD FAILED in 3m\n")
    band = gv.poll(conn, rid, start=0, now=T0 + dt.timedelta(minutes=6))["band_html"]
    assert 'data-state="fail"' in band and "머지 실패" in band and "<code>Svc &gt; 저장 FAILED</code>" in band
    assert "mp-btn" not in band and "data-mplive" not in band
    gone = _req(conn, repo="edge", state="cancelled")
    band = gv.poll(conn, gone, start=0, now=NOW)["band_html"]
    assert '<section class="mp"' in band and "취소" in band
    assert "머지 실패" not in band and "data-mplive" not in band, "취소는 실패로 그리지 않는다"


def test_gatelog_assets_drop_own_band_and_drive_the_shared_one():
    css, js = ui.GATELOG_CSS, ui.GATELOG_JS
    for gone in (".gl-band", ".gl-seg", ".gl-track", ".gl-bhead", ".gl-st", ".gl-bline", ".gl-late", ".gl-why",
                 ".gl-repo", ".gl-bsub"):
        assert gone not in css, gone
    assert ".mp" in ui.CSS and ".mp.is-stale" in ui.CSS, "띠 CSS 는 셸 CSS(모든 쪽)에 있다"
    assert ".gl-band" not in js and "data-gl-st" not in js
    assert "data-mpel" in js and "[data-mplive]" in js and "is-stale" in js and "mp-seen" in js


# ── 받기 ────────────────────────────────────────────────────────────────────

def test_poll_appends_split_by_stage_and_advances(conn):
    rid = _edge_running(conn)
    first = gv.poll(conn, rid, start=0, now=NOW)
    end, sig, lay = first["end"], first["sig"], first["layout"]
    assert first["live"] and not first["final"] and not first["rebuild"]
    assert [p["key"] for p in first["parts"]] == ["s2", "s3", "s4"]
    assert end == len((EDGE_HEAD + EDGE_WAR + EDGE_TEST).encode()), "반쯤 쓴 줄은 아직"
    # 줄이 늘었다 — 덧붙임만
    with open(gatelog.path(rid), "a", encoding="utf-8") as f:
        f.write(" 마저\n둘째 줄\n")
    nxt = gv.poll(conn, rid, start=end, sig=sig, layout=lay, live=True, now=NOW)
    assert not nxt["rebuild"] and nxt["start"] == end
    assert nxt["parts"] == [{"key": "s4", "text": "반쯤 쓴 줄 마저\n둘째 줄\n"}]
    assert nxt["lines"]["s4"] == 3 and "3줄" in nxt["heads"]["s4"]["html"]
    assert nxt["heads"]["s4"]["open"] and not nxt["heads"]["s3"]["open"]
    assert set(nxt) >= {"band_html", "stages", "lanes", "verdict", "end", "sig", "layout", "heads", "index_html",
                        "pick", "skeleton", "now_epoch", "poll_sec", "remote_batch", "no_stage_split"}
    assert "_view" not in json.loads(gv.poll_json(conn, rid, {"from": [str(end)]}, NOW)[1])
    s = nxt["stages"][3]
    assert (s["name"], s["state"], s["n"]) == ("test", "run", 4) and s["offset"] is not None
    # 받을 것이 없다
    same = gv.poll(conn, rid, start=nxt["end"], sig=nxt["sig"], layout=nxt["layout"], live=True, now=NOW)
    assert same["parts"] == [] and not same["rebuild"]


def test_poll_rebuilds_once_when_final_flips(conn):
    rid = _edge_running(conn)
    first = gv.poll(conn, rid, start=0, now=NOW)
    full = _finish(conn, rid)
    out = gv.poll(conn, rid, start=first["end"], sig=first["sig"], layout=first["layout"], live=True,
                  now=T0 + dt.timedelta(minutes=6))
    assert out["final"] and not out["live"] and out["rebuild"] and out["start"] == 0
    assert out["skeleton"] and 'data-gl-key="verdict"' in out["skeleton"]
    assert "".join(p["text"] for p in out["parts"]) == gv.gs.strip_ansi(full)
    assert out["parts"][-1] == {"key": "verdict", "text": "BUILD SUCCESSFUL in 4m\n"}
    assert "판정 줄로" in out["end_html"]
    # 한 번이면 된다 — 끝을 아는 화면(live=0)은 다시 안 받는다
    again = gv.poll(conn, rid, start=out["end"], sig=out["sig"], layout=out["layout"], now=T0 + dt.timedelta(minutes=6))
    assert not again["rebuild"] and again["parts"] == []


def test_poll_rebuilds_when_a_late_boundary_lands_inside_sent_bytes(conn):
    """경계 사건이 줄보다 늦게 적혔다 — 이미 보낸 바이트 안에 새 경계가 서면 처음부터 다시 준다."""
    rid = _edge_running(conn)
    with open(gatelog.path(rid), "a", encoding="utf-8") as f:
        f.write("\n> Task :webapp-manager:jsTest\n")
    first = gv.poll(conn, rid, start=0, now=NOW)
    assert first["parts"][-1]["key"] == "s4"
    off = len((EDGE_HEAD + EDGE_WAR + EDGE_TEST + "반쯤 쓴 줄\n").encode())
    tracker.merge_stage_put(conn, rid, "test", ended_at=iso(NOW), result="done")
    tracker.merge_stage_put(conn, rid, "jsTest", seq=4, started_at=iso(NOW), result="run", log_offset=off)
    conn.commit()
    out = gv.poll(conn, rid, start=first["end"], sig=first["sig"], layout=first["layout"], live=True, now=NOW)
    assert out["rebuild"] and out["start"] == 0
    assert out["parts"][-1] == {"key": "s5", "text": "> Task :webapp-manager:jsTest\n"}
    assert out["heads"]["s5"]["open"] and not out["heads"]["s4"]["open"], "끝난 단계는 다음 단계가 서면 접힌다"


def test_poll_offset_past_eof_resets(conn):
    rid = _edge_running(conn)
    out = gv.poll(conn, rid, start=10 ** 6, now=NOW)
    assert out["rebuild"] and out["start"] == 0


def test_split_parts_caps_at_line_end_and_reports_more():
    data = b"aaaa\nbbbb\ncccc\n"
    c = gv.split_parts(data, 0, True, [], cap=7)
    assert c["end"] == 5 and c["parts"] == [{"key": "all", "text": "aaaa\n"}] and c["end"] < c["limit"]
    c2 = gv.split_parts(data, c["end"], True, [], cap=100)
    assert c2["end"] == len(data) and c2["end"] == c2["limit"]
    c3 = gv.split_parts(b"head\nX\nY\n", 0, True, [(0, "s2"), (7, "s3")])
    assert c3["parts"] == [{"key": "s2", "text": "head\nX\n"}, {"key": "s3", "text": "Y\n"}]
    assert c3["lines"] == {"s2": 2, "s3": 1}
    assert gv.split_parts(None, 0, False, [])["missing"]


def test_first_bound_owns_the_head_and_claude_gets_blocks_before_any_offset(conn):
    """첫 경계 앞(게이트 출력 머리 줄)은 첫 블록이 갖는다. claude 는 레인이 끝나야 그 줄이 와서 pytest 가 도는 동안은
    위치가 하나도 없다 — 그래도 단계 블록을 세우고 줄은 도는 단계가 받는다(「단계 구분 없음」으로 안 떨어진다)."""
    rid = _req(conn, repo="claude")
    tracker.merge_progress_reset(conn, rid, iso(T0))
    tracker.merge_progress_set(conn, rid, gate_start_at=iso(T0), gate_where="local", gate_profile="claude")
    tracker.merge_stage_put(conn, rid, "준비", seq=0, started_at=iso(T0), ended_at=iso(T0), result="done")
    tracker.merge_stage_put(conn, rid, "pytest", seq=1, started_at=iso(T0), result="run")
    tracker.merge_stage_put(conn, rid, "laptop-run", seq=2, lane=1, started_at=iso(T0), result="run")
    conn.commit()
    gatelog.write(rid, "[원격] 머리 줄\n")
    out = gv.poll(conn, rid, start=0, now=NOW)
    assert not out["no_stage_split"] and out["parts"] == [{"key": "s2", "text": "[원격] 머리 줄\n"}]
    assert "l0" in out["heads"] and "같이 도는 레인" in out["heads"]["l0"]["html"]
    line = "[claude-test] pytest : 실행됨 · 100 passed in 90s\n"
    with open(gatelog.path(rid), "a", encoding="utf-8") as f:
        f.write(line)
    off = len("[원격] 머리 줄\n".encode())
    tracker.merge_stage_put(conn, rid, "pytest", ended_at=iso(NOW), result="done", log_offset=off)
    tracker.merge_stage_put(conn, rid, "plugin-edgesquare", seq=3, started_at=iso(NOW), result="run")
    conn.commit()
    nxt = gv.poll(conn, rid, start=out["end"], sig=out["sig"], layout=out["layout"], live=True, now=NOW)
    assert not nxt["rebuild"], "첫 경계가 서도 머리 줄의 주인은 그대로라 다시 받지 않는다"
    assert nxt["parts"] == [{"key": "s2", "text": line}]
    assert nxt["heads"]["s3"]["open"] and not nxt["heads"]["s2"]["open"]


def test_dur_matches_mockup():
    assert [gv.dur(s) for s in (0, 9, 60, 61, 3600, 3725)] == ["0초", "9초", "1분", "1분 1초", "1시간 0분", "1시간 2분"]


# ── 라우트 ──────────────────────────────────────────────────────────────────

@pytest.fixture
def live(tmp_path, monkeypatch):
    import threading

    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    srv = console.ThreadingHTTPServer(("127.0.0.1", 0), console.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _get(url):
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, r.headers, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read().decode()


def test_live_routes_page_json_and_404(live, conn):
    rid = _edge_running(conn)
    code, hdr, html = _get(f"{live}/merge/{rid}/gate")
    assert code == 200 and hdr["Content-Type"].startswith("text/html") and "새 줄 따라가기" in html
    assert ui.GATELOG_JS.strip()[:40] in html
    code, hdr, text = _get(f"{live}/merge/{rid}/gate.json?from=0")
    assert code == 200 and hdr["Content-Type"].startswith("application/json")
    d = json.loads(text)
    assert d["rid"] == rid and d["live"] and d["parts"]
    q = urllib.parse.urlencode({"from": d["end"], "sig": d["sig"], "layout": d["layout"], "live": "1"})
    d2 = json.loads(_get(f"{live}/merge/{rid}/gate.json?{q}")[2])
    assert d2["parts"] == [] and not d2["rebuild"]
    assert _get(f"{live}/merge/{rid + 1}/gate")[0] == 404
    code, _h, text = _get(f"{live}/merge/{rid + 1}/gate.json")
    assert code == 404 and json.loads(text)["error"]
    assert _get(f"{live}/merge/abc/gate")[0] == 404
    # 평문 로그는 그대로 — 도는 동안 부분 + 표지
    code, hdr, text = _get(f"{live}/merge/{rid}/log")
    assert code == 200 and hdr["X-Gate-Running"] == "1" and text.startswith("> Task :compileJava")


def test_team_mode_gate_page_needs_login_like_plain_log(live, conn, monkeypatch):
    """인증은 평문 로그와 같다 — 팀 모드에서 로그인 없는 GET 은 둘 다 같은 답(로그인으로 302)."""
    import config
    rid = _edge_running(conn)
    monkeypatch.setattr(config, "is_team", lambda: True)

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **kw):
            return None
    opener = urllib.request.build_opener(_NoRedirect)
    got = {}
    for path in (f"/merge/{rid}/log", f"/merge/{rid}/gate", f"/merge/{rid}/gate.json"):
        try:
            with opener.open(live + path, timeout=10) as r:
                got[path] = (r.status, r.headers.get("Location"))
        except urllib.error.HTTPError as e:
            got[path] = (e.code, (e.headers.get("Location") or "").split("?")[0])
    assert len({v for v in got.values()}) == 1, got
    assert got[f"/merge/{rid}/gate"][0] in (302, 401), got


# ── 링크 ────────────────────────────────────────────────────────────────────

def test_screen_links_point_at_the_gate_page_api_keeps_plain():
    src = {}
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for name in ("timeline.py", "flow_view.py", "merge_queue.py", "sessionsteps.py"):
        with open(os.path.join(here, name), encoding="utf-8") as f:
            src[name] = f.read()
    for name, text in src.items():
        assert "/gate" in text, name
    # 화면 링크에 평문 주소가 남은 곳은 API `log` 칸 하나뿐이다(`bin/merge-status` 가 읽는다)
    plain = [ln.strip() for name, text in src.items() for ln in text.splitlines()
             if re.search(r"merge/\{[^}]*\}/log", ln) and not ln.strip().startswith("#")]
    assert plain == ['out["log"] = f"/merge/{r[\'id\']}/log" if gatelog.exists(r["id"]) else None'], plain
