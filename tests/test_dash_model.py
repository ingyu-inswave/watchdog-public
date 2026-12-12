"""dash_model — 대시보드 절·행·「살펴볼 것」(이슈 #2386 판 1)."""
import pytest

import dash_collect
import dash_model
import tracker

NOW = "2026-12-05T12:48:00"
OLD = "2026-01-01T00:00:00"
NAMES = {"local": "타워", "remote": "lg타워", "laptop": "노트북"}
FRESH = {"states": {}, "issues": {}}


def label(key):
    return {"watchdog": "관제소"}.get(key, key)


@pytest.fixture
def empty_data(tmp_path):
    """스키마만 있는 tracker.db 를 센 결과(Review Focus 1)."""
    conn = tracker.connect(str(tmp_path / "t.db"))
    conn.commit()
    data = dash_collect.collect(conn, NOW)
    conn.close()
    return data


def _build(data, **kw):
    args = dict(data_err=None, last_good=None, agents=FRESH, agents_age_s=30.0, plugin_sections=[],
                machine_names=NAMES, repo_label=label)
    args.update(kw)
    return dash_model.build(NOW, data, **args)


def _sec(out, key):
    return next(s for s in out["sections"] if s["key"] == key)


def _row(out, key):
    return next(r for s in out["sections"] for r in s["rows"] + s.get("hidden", []) if r["key"] == key)


def _plugin_row(key, name, verdict):
    return {"key": key, "name": name, "cx": "", "value": "", "usual": "", "verdict": verdict, "tail": "",
            "metric": None, "hero": False, "stale": False, "sheet": {}}


def _acct(rows):
    return {"key": "acct", "name": "계정·토큰", "short": "계정", "sub": None, "viz_head": "한도 막대 · 지난 15일",
            "rows": rows, "gaps": [], "err": None, "err_btn": None, "empty": None, "note": None,
            "src_time": ("계정 한도", "12:04")}


def _started(data):
    """출처마다 첫 기록을 모든 창보다 앞으로 — 창 0..28 이 모두 「기록 있음」."""
    data["source_start"] = {k: OLD for k in ("merge", "gate", "laptop", "flaky", "session", "batch")}
    return data


def _busy(data):
    """창마다 기록이 찬 자료 — 머지·장비·배치 절이 빈 꼴 없이 모든 행을 세운다."""
    data = _started(data)
    S = data["series"]
    S["merged"] = [30] + [20 + i for i in range(14)] + [25] * 14
    S["failed"] = [2] * 29
    S["tot"] = [m + 2 for m in S["merged"]]
    S["flaky"] = [1] * 29
    for k in ("launched", "reports", "closed"):
        S[k] = [10] * 29
    S["batch_runs"], S["batch_failed"] = [20] * 29, [1] * 29
    for k in ("wait", "gate", "total", "round", "m_tower", "m_remote", "m_laptop"):
        data["per_win"][k] = [[5.0] * 6 for _ in range(29)]
    return data


def test_model_sections_order(empty_data):
    out = _build(empty_data, plugin_sections=[_acct([])])
    assert [s["key"] for s in out["sections"]] == ["acct", "merge", "sess", "mach", "batch"]
    out = _build(empty_data)
    assert [s["key"] for s in out["sections"]] == ["merge", "sess", "mach", "batch"]


def test_look_order_and_outside(empty_data):
    acct = _acct([_plugin_row("a-up", "올라감", "above"), _plugin_row("a-warn", "계정 주의", "warn"),
                  _plugin_row("a-err", "다른 계정", "err"), _plugin_row("a-urg", "쓰는 계정", "urgent"),
                  _plugin_row("a-down", "내려감", "below")])
    out = _build(empty_data, plugin_sections=[acct], agents={"states": {"x1": "blocked", "x2": "working"}, "issues": {}})
    assert [(r["key"], r["sec"]) for r in out["look"]] == \
        [("a-urg", "계정"), ("a-err", "계정"), ("a-warn", "계정"), ("snow", "세션")]
    assert out["look_err"] == 1
    assert out["outside"] == {"above": ["올라감"], "below": ["내려감"]}
    assert _row(out, "snow")["tail"] == "답 기다림 1"
    assert dash_model.section_head(acct) == "급함 1 · 확인 못 함 1 · 주의 1 · 범위 밖 2"


def test_empty_form_hides_warn_row_but_keeps_it_in_look(empty_data):
    """판단 61: 끝난 머지 0 이면 몸통은 지금 큐 + 문장. 그래도 줄어듦 주의인 「머지됨」은 살펴볼 것에 선다."""
    data = _started(empty_data)
    S = data["series"]
    S["merged"] = [0] + list(range(20, 34)) + [20] * 14
    S["failed"] = [0] * 29
    S["tot"] = list(S["merged"])
    out = _build(data)
    merge = _sec(out, "merge")
    assert [r["key"] for r in merge["rows"]] == ["qnow"]
    assert [r["key"] for r in merge["hidden"]] == ["merged"] and merge["hidden"][0]["verdict"] == "warn"
    assert merge["empty"].endswith("견주면 적다.")
    assert [(r["key"], r["sec"], r["verdict"]) for r in out["look"]] == [("merged", "머지", "warn")]
    assert dash_model.section_head(merge) == "주의 1"


def test_model_empty_db(empty_data):
    out = _build(empty_data)
    merge = _sec(out, "merge")
    assert [r["key"] for r in merge["rows"]] == ["qnow"]
    assert merge["rows"][0]["value"] == "비어 있음" and merge["rows"][0]["verdict"] == "ok"
    assert merge["empty"].startswith("이 24시간에 끝난 머지가 없다(머지 0 · 실패 0).")
    assert merge["err_btn"] == ("머지 큐 열기", "/merge")
    mach = _sec(out, "mach")
    assert mach["rows"] == [] and mach["empty"].startswith("이 24시간에 게이트를 돈 장비가 없다")
    batch = _sec(out, "batch")
    assert [r["key"] for r in batch["rows"]] == ["brun"] and batch["rows"][0]["hero"]
    assert batch["rows"][0]["name"] == "배치 실행"
    assert batch["empty"] == "이 24시간에 배치가 한 번도 돌지 않았다. 실패율은 실행이 없어 견주지 않는다."
    sess = _sec(out, "sess")
    assert [r["key"] for r in sess["rows"]] == ["snow", "launched", "reports", "closed", "round"]
    assert sess["empty"] is None
    for r in sess["rows"][1:]:
        assert r["verdict"] == "nocmp" and r["tail"] == "기록 없음"
    assert out["look"] == []
    assert out["src_line"] == [("머지·세션·배치 기록", "12:48"), ("세션 상태", "12:47")]


@pytest.mark.parametrize("busy", [False, True])
def test_model_db_error_uses_last_good(empty_data, busy):
    last = dict(_busy(empty_data) if busy else empty_data, now="2026-12-05T11:30:00")
    out = _build(None, data_err="database is locked", last_good=last)
    for key in ("merge", "mach", "batch", "sess"):
        sec = _sec(out, key)
        assert sec["err"] == "tracker 기록을 12:48 에 읽으려 했지만 실패했다. 아래 값은 11:30 에 읽은 것이다"
        assert sec["err_btn"] == ("다시 읽기", "/dashboard")
    tracked = [r for k in ("merge", "mach", "batch", "sess") for r in _sec(out, k)["rows"] if r["key"] != "snow"]
    if busy:                                  # 지표 행·장비 행까지 지난 값으로 선다
        assert [r["key"] for r in _sec(out, "merge")["rows"]] == \
            ["qnow", "merged", "failed", "wait", "gate", "total", "flaky"]
        assert [r["key"] for r in _sec(out, "mach")["rows"]] == ["m-tower", "m-remote", "m-laptop"]
        assert [r["key"] for r in _sec(out, "batch")["rows"]] == ["bfail", "brep"]
        assert _row(out, "m-tower")["value"] == "5분" and _row(out, "merged")["value"] == "30건"
    else:                                     # 빈 지난 값의 장비 절은 흐린 행이 없다 — 「· 0행」을 붙이지 않는다
        assert next(r for r in out["look"] if r["key"] == "err-mach")["tail"] == "11:30 값"
    assert tracked
    for r in tracked:
        assert r["stale"] and r["verdict"] == "err" and r["tail"] == "11:30 값"
    snow = _row(out, "snow")
    assert snow["verdict"] == "ok" and not snow["stale"]
    # 살펴볼 것은 못 읽은 tracker 절마다 한 행 — 흐린 행 하나하나는 들지 않는다
    assert [r["key"] for r in out["look"]] == ["err-merge", "err-sess", "err-mach", "err-batch"]
    assert out["look_err"] == 4
    assert all(r["verdict"] == "err" for r in out["look"])
    assert dash_model.section_head(_sec(out, "merge")) == f"확인 못 함 {7 if busy else 1}"
    assert out["src_line"][0] == ("머지·세션·배치 기록", "11:30")


def test_model_db_error_no_last():
    out = _build(None, data_err="no such table", last_good=None, agents={"states": {"a": "blocked"}, "issues": {}})
    for key in ("merge", "mach", "batch"):
        sec = _sec(out, key)
        assert sec["rows"] == [] and sec["empty"] == "읽지 못했다"
        assert sec["err"] == "tracker 기록을 12:48 에 읽으려 했지만 실패했다"
        assert dash_model.section_head(sec) == "확인 못 함 1"
    sess = _sec(out, "sess")
    assert [r["key"] for r in sess["rows"]] == ["snow"] and sess["empty"] == "읽지 못했다"
    assert sess["rows"][0]["verdict"] == "warn"
    assert dash_model.section_head(sess) == "확인 못 함 1 · 주의 1"   # 지금 도는 세션이 주의여도 못 읽음을 잃지 않는다
    assert out["look_err"] == 4                                      # 「읽지 못했다」만 선 tracker 절 넷
    assert [r["key"] for r in out["look"]] == ["err-merge", "err-sess", "err-mach", "err-batch", "snow"]
    assert out["src_line"] == [("세션 상태", "12:47")]


def test_look_one_row_per_failed_section_with_last_good(empty_data):
    """판단 31: tracker 를 못 읽어도 폰 첫 화면이 흐린 행 스무 개로 차지 않는다 — 절마다 한 행."""
    last = dict(_busy(empty_data), now="2026-12-05T11:30:00")
    out = _build(None, data_err="database is locked", last_good=last)
    errs = [r for r in out["look"] if r["verdict"] == "err"]
    assert [r["key"] for r in errs] == ["err-merge", "err-sess", "err-mach", "err-batch"]
    assert [(r["sec"], r["name"], r["tail"]) for r in errs] == [
        ("머지", "머지 기록", "11:30 값 · 7행"), ("세션", "세션 기록", "11:30 값 · 4행"),
        ("장비", "장비 기록", "11:30 값 · 3행"), ("배치", "배치 기록", "11:30 값 · 2행")]
    assert out["look_err"] == 4
    sh = errs[0]["sheet"]
    assert sh["title"] == "머지 기록" and sh["head"] == "확인 못 함 · 11:30 값"
    assert sh["read"] == _sec(out, "merge")["err"] and sh["go"] == ("다시 읽기", "/dashboard")
    assert not any(r["stale"] for r in out["look"])
    # 절 몸통의 흐린 행과 절 머리 셈은 그대로
    assert dash_model.section_head(_sec(out, "merge")) == "확인 못 함 7"
    assert all(r["stale"] for r in _sec(out, "merge")["rows"])


def test_look_one_row_per_failed_section_no_last_good():
    out = _build(None, data_err="no such table", last_good=None)
    errs = [r for r in out["look"] if r["verdict"] == "err"]
    assert [r["key"] for r in errs] == ["err-merge", "err-sess", "err-mach", "err-batch"]
    assert {r["tail"] for r in errs} == {"읽지 못했다"}
    assert errs[1]["sheet"]["head"] == "확인 못 함 · 읽지 못했다"
    assert errs[1]["sheet"]["read"] == "tracker 기록을 12:48 에 읽으려 했지만 실패했다"
    assert out["look_err"] == 4


def _floor_metric(excess, floor):
    return {"kind": "time", "st": "out", "why": "바닥값 안", "pos": "above", "excess": excess, "floor": floor}


def test_time_diff_and_floor_same_tenth_get_extra_digit():
    """차이 2.31분 · 문턱 2.34분 — 한 자리로는 둘 다 「2.3분」이라 차이가 문턱 안인데 글이 같다."""
    m = _floor_metric(2.31, 2.34)
    assert dash_model._tail(m, "") == "+2.31분 · 문턱 2.34분 안"
    assert "2.31분 로 문턱 2.34분 안" in dash_model.head_of("above", m)


def test_time_diff_and_floor_apart_keep_one_digit():
    m = _floor_metric(1.2, 2.34)
    assert dash_model._tail(m, "") == "+1.2분 · 문턱 2.3분 안"
    assert "1.2분 로 문턱 2.3분 안" in dash_model.head_of("above", m)


@pytest.mark.parametrize("kind,excess,floor,want", [
    ("rate", 4.949999999999999, 5.0, "+4.9%p · 문턱 5%p 안"),      # 4.95 가 뺄셈 끝에 4.9499… 로 떨어진다
    ("time", 2.3499999999999996, 2.4, "+2.3분 · 문턱 2.4분 안")])
def test_float_noise_excess_still_differs_from_floor(kind, excess, floor, want):
    """판정 쪽 반올림(`_r1`)과 글 쪽 반올림이 같은 다듬기를 써야 문턱 안 차이가 문턱 글과 같아 보이지 않는다."""
    m = dict(_floor_metric(excess, floor), kind=kind)
    assert dash_model._tail(m, "") == want


@pytest.mark.parametrize("kw", [dict(agents=None, agents_age_s=None), dict(agents_age_s=601.0)])
def test_session_now_stale(empty_data, kw):
    out = _build(empty_data, **kw)
    errs = [r["key"] for s in out["sections"] for r in s["rows"] if r["verdict"] == "err"]
    assert errs == ["snow"]
    assert [r["key"] for r in out["look"]] == ["snow"] and out["look_err"] == 1
    snow = _row(out, "snow")
    if kw.get("agents", FRESH) is None:
        assert (snow["value"], snow["cx"], snow["tail"]) == ("—", "", "세션 상태 없음")
    else:
        assert snow["stale"] and snow["tail"] == "세션 상태 12:37 값"


def test_session_sheet_links_issue(empty_data):
    agents = {"states": {"aa11": "blocked", "bb22": "working", "cc33": "done", "dd44": "weird"},
              "issues": {"aa11": {"issue_id": 7, "title": "대시보드 <b>"}}}
    out = _build(empty_data, agents=agents)
    snow = _row(out, "snow")
    assert snow["value"] == "2개"
    assert snow["cx"] == "일하는 중 1 · 답 기다림 1 · 알 수 없음 1 · 세션 상태 12:47"
    html = snow["sheet"]["list_html"]
    assert "/issues/7/talk" in html and "#7 대시보드 &lt;b&gt;" in html
    assert html.index("#7 대시보드") < html.index("bb22")              # 답 기다림이 먼저
    assert "/sessions" in html and "알 수 없음(weird)" in html


def test_agents_issue_query(tmp_path):
    conn = tracker.connect(str(tmp_path / "t.db"))
    conn.execute("insert into issue(id, title, created, updated) values (7, '이슈 일곱', 'x', 'x')")
    conn.execute("insert into issue_session(issue_id, tmux, created, bg_id) values (7, '', 'x', 'aa11')")
    conn.commit()
    assert dash_model.agents_issue(conn, {"aa11": "working", "zz99": "done"}) == \
        {"aa11": {"issue_id": 7, "title": "이슈 일곱"}}
    assert dash_model.agents_issue(conn, {}) == {}
    conn.close()


def test_merge_wait_row_texts(empty_data):
    data = _started(empty_data)
    usual = [0.01, 5 / 60, 0.2, 0.3, 0.4, 0.48, 0.5, 0.6, 1.0, 2.0, 3.0, 4.0, 8.5, 10.0]
    data["per_win"]["wait"] = [[20.2] * 61] + [[v] * 5 for v in usual] + [[] for _ in range(14)]
    r = _row(_build(data), "wait")
    assert r["verdict"] == "warn"
    assert r["value"] == "20분"
    assert r["usual"] == "5초~8.5분"
    assert r["tail"] == "범위 위 +11.7분"
    assert r["cx"] == "걸고 게이트가 시작될 때까지 · 61건의 중앙값"
    assert r["metric"]["excess"] == pytest.approx(11.7)          # 판정 값은 반올림하지 않는다
    assert r["sheet"]["title"] == "머지 기다림" and r["sheet"]["go"] == ("머지 큐 열기", "/merge")


def test_machine_names_from_arg(empty_data):
    data = _started(empty_data)
    for m in ("tower", "remote", "laptop"):
        data["per_win"]["m_" + m][0] = [5.0] * 5
    out = _build(data)
    assert [r["name"] for r in _sec(out, "mach")["rows"]] == ["타워", "lg타워", "노트북"]
    assert _sec(out, "mach")["empty"] is None


def test_formatters():
    assert dash_model.fmt_min(None) == "건 없음"
    assert dash_model.fmt_min(0.004) == "1초"
    assert dash_model.fmt_min(5.65) == "5.7분"
    assert dash_model.fmt_min(31.4) == "31분"
    assert dash_model.fmt_min(125) == "2시간 5분"
    assert dash_model.fmt_min(119.9) == "2시간"
    assert dash_model.fmt_pct(18.6047) == "18.6%"
    assert dash_model.fmt_pct(0) == "0%"
    assert dash_model.fmt_diff("time", 0.67) == "40초"
    assert dash_model.fmt_diff("time", 11.65) == "11.7분"
    assert dash_model.fmt_diff("rate", 4.84) == "4.8%p"
    assert dash_model.fmt_diff("count", 31, "건") == "31건"


def test_section_head_all_ok():
    assert dash_model.section_head(_acct([_plugin_row("a", "a", "ok")])) == "모두 정상"
    rows = [_plugin_row(k, k, v) for k, v in (("a", "err"), ("b", "nocmp"), ("c", "ok"))]
    assert dash_model.section_head(_acct(rows)) == "확인 못 함 1 · 비교 없음 1"


@pytest.mark.parametrize("kw", [dict(agents=None, agents_age_s=None), dict(agents_age_s=601.0)])
def test_double_failure_counts_the_same(kw):
    """tracker 도 세션 상태도 못 읽음 — 파일이 없든 낡았든 셈이 같고 낱말은 한 번만 선다."""
    out = _build(None, data_err="x", last_good=None, **kw)
    assert dash_model.section_head(_sec(out, "sess")) == "확인 못 함 2"
    assert out["look_err"] == 5


def test_last_good_from_another_day_shows_date(empty_data):
    out = _build(None, data_err="x", last_good=dict(empty_data, now="2026-12-03T11:30:00"))
    assert _sec(out, "merge")["err"].endswith("아래 값은 12-03 11:30 에 읽은 것이다")
    assert _row(out, "qnow")["tail"] == "12-03 11:30 값"


def test_agents_raw_state_file_is_rejected(empty_data):
    with pytest.raises(TypeError):
        _build(empty_data, agents={"aa11": "blocked"})


def _first_day_db(path, with_gates):
    """기록이 창 0 안(3시간 전)에서 시작한 새 설치 — 머지 6건, 배치 5번."""
    conn = tracker.connect(path)
    at = "2026-12-05T09:48:00"
    for i in range(6):
        mr = conn.execute("insert into merge_request(issue_id, branch, state, created, updated, repo) "
                          "values (?, 'b', 'merged', ?, ?, 'watchdog')", (i + 1, at, at)).lastrowid
        if with_gates:
            conn.execute("insert into merge_progress(mr_id, gate_start_at, gate_end_at, finished_at, gate_where, gate_ok, "
                         "updated) values (?, ?, ?, ?, 'local', 1, ?)", (mr, at, at, at, at))
    conn.execute("insert into batch_job(id, key, name, created, updated) values (1, 'k', '작업', 'x', 'x')")
    for _ in range(5):
        conn.execute("insert into batch_run(job_id, at, ok) values (1, ?, 1)", (at,))
    conn.commit()
    data = dash_collect.collect(conn, NOW)
    conn.close()
    return data


@pytest.mark.parametrize("with_gates", [True, False])
def test_first_day_keeps_rows_without_false_sentence(tmp_path, with_gates):
    """창 0 이 None(기록이 그 안에서 시작)이면 빈 꼴 문장을 세우지 않는다 — 「끝난 머지가 없다」는 거짓이다."""
    out = _build(_first_day_db(str(tmp_path / "t.db"), with_gates))
    merge = _sec(out, "merge")
    assert merge["empty"] is None
    assert [r["key"] for r in merge["rows"]] == ["qnow", "merged", "failed", "wait", "gate", "total", "flaky"]
    merged = _row(out, "merged")
    assert (merged["value"], merged["verdict"], merged["tail"]) == ("기록 없음", "nocmp", "기록 없음")
    batch = _sec(out, "batch")
    assert batch["empty"] is None and [r["key"] for r in batch["rows"]] == ["bfail", "brep"]
    assert _row(out, "bfail")["cx"] == ""
    mach = _sec(out, "mach")
    if with_gates:
        assert mach["empty"] is None and len(mach["rows"]) == 3
        assert _row(out, "m-tower")["cx"].startswith("게이트 기록 없음")
        assert _row(out, "wait")["cx"] == "걸고 게이트가 시작될 때까지 · 기록 없음"
    else:                                       # 게이트 기록이 아예 없다 — 문장은 서되 「끝난 머지가 없었다」는 빼고
        assert mach["empty"] == "이 24시간에 게이트를 돈 장비가 없다. 장비 빠르기는 건이 없어 견주지 않는다."


def test_rate_excess_under_floor_is_cut_down(empty_data):
    """범위와의 차이 4.97%p 는 문턱 5%p 안이다 — 반올림해 「+5%p · 문턱 5%p 안」으로 보이면 안 된다."""
    data = _busy(empty_data)
    S = data["series"]
    S["tot"], S["merged"] = [100] * 29, [90] * 29
    S["failed"] = [14.97] + [10] * 28
    r = _row(_build(data), "failed")
    assert r["verdict"] == "above"
    assert r["tail"] == "+4.9%p · 문턱 5%p 안"
    assert "4.9%p 로 문턱 5%p 안" in r["sheet"]["head"]
    S["failed"] = [10.08] + [10] * 28                  # 작은 차이는 그대로 반올림 — 「+0%p」가 되지 않는다
    assert _row(_build(data), "failed")["tail"] == "+0.1%p · 문턱 5%p 안"
    assert dash_model.fmt_diff("rate", 4.97) == "5%p"
    assert dash_model.fmt_diff("rate", 4.97, down=True) == "4.9%p"
    assert dash_model.fmt_diff("time", 0.99, down=True) == "59초"


def test_flaky_without_record_wording(empty_data):
    data = _busy(empty_data)
    data["series"]["flaky"] = [None] * 29
    assert _row(_build(data), "flaky")["cx"] == "흔들린 시험 기록 없음 · 머지 32건"


def test_rule_text_follows_judge_constants(empty_data, monkeypatch):
    out = _build(_busy(empty_data))
    assert "3건 이상 적고" in _row(out, "merged")["sheet"]["rule"]
    assert "1분~5분" in _row(out, "wait")["sheet"]["rule"] and "건이 5개 미만" in _row(out, "wait")["sheet"]["rule"]
    monkeypatch.setattr(dash_model, "COUNT_FLOOR", 4)
    monkeypatch.setattr(dash_model, "RATE_FLOOR", 7.5)
    out = _build(_busy(empty_data))
    assert "4건 이상 적고" in _row(out, "merged")["sheet"]["rule"]
    assert "7.5%p 이상 높으면" in _row(out, "failed")["sheet"]["rule"]


def test_session_rows_go_to_issues_not_talk_list(empty_data):
    """이슈 #2417 판단 27 — 「대화 목록 열기」는 이슈 목록으로 간다. 이슈 없는 세션 링크(지금 도는 세션 시트)는 `/sessions` 그대로."""
    out = _build(_busy(empty_data))
    assert _row(out, "launched")["sheet"]["go"] == ("대화 목록 열기", "/issues")
    assert _row(out, "round")["sheet"]["go"] == ("대화 목록 열기", "/issues")
    agents = {"states": {"dd44": "working"}, "issues": {}}
    assert "/sessions" in _row(_build(empty_data, agents=agents), "snow")["sheet"]["list_html"]


def test_repeat_failure_rows_link_to_the_screen_that_holds_the_job(empty_data):
    """「되풀이 실패」 목록의 줄은 잡마다 갈 곳으로 잇는다 — 머지 큐 카드 몫은 그 카드, 그 밖과 옛 지난 값(href 없음)은 배치 화면."""
    rows = [{"id": 1, "name": "저장소 작업", "n": 3, "last_at": "2026-12-05T12:00:00", "href": "/settings#merge-rk"},
            {"id": 2, "name": "남의 잡", "n": 1, "last_at": "2026-12-05T11:00:00"}]
    html = _row(_build(dict(empty_data, batch_failed_24h=rows)), "brep")["sheet"]["list_html"]
    assert 'href="/settings#merge-rk"' in html and 'href="/batch"' in html
