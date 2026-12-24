"""진행 중 줄의 출력 칸·머리의 합·값 표 줄(pulse_view.py 와 flow_view 의 이음, 이슈 #20699 작업 3)."""
import datetime as dt
import pathlib
import re

import pytest

import flow_view as fv
import pulse_view as pv

NOW = dt.datetime(2026, 10, 14, 15, 0, 0)
AT = NOW.timestamp()


def entry(**kw):
    """`outpulse.entry` 가 내는 꼴 — 이슈 몫까지 아는 일하는 세션."""
    base = {"key": "s-1a2b3c4d", "round": 129247, "issue": 182340, "run": 36, "irun": 117, "last": AT - 4, "missing": 0,
            "bars": [0, 0, 0, 0, 700, 1300, 0, 7000, 2100, 1750], "live": True, "wait": {"k": "", "at": None}, "gate": None}
    return {**base, **kw}


def gate(**kw):
    g = {"key": "g-31", "stage": "짧은점검", "idx": 2, "total": 3, "pct": 53, "late_s": None, "elapsed_s": 88, "normal_s": 166,
         "segs": ["done", "run", "todo"], **kw}
    return entry(key=g["key"], wait={"k": "gate", "at": None}, gate=g)


def wait(k, sec):
    return entry(wait={"k": k, "at": AT - sec})


def row(tk=None, iid=1, **kw):
    base = {"key": f"issue-{iid}", "iid": iid, "title": "제목", "free": False, "bucket": "run", "lead": "work", "why": "일하는 중", "note": [],
            "rounds": 3, "cost": "합 $80.7", "run": "합 5시간째", "action": None, "code": None}
    return {**base, **({"tk": tk} if tk else {}), **kw}


# ── 수와 시간의 꼴 ──

@pytest.mark.parametrize("n,want", [(0, "0"), (950, "950"), (8250, "8.3K"), (8655, "8.7K"), (129247, "129.2K"), (999949, "999.9K"),
                                    (999950, "1.00M"), (1200000, "1.20M")])
def test_unit_table(n, want):
    assert pv.unit(n) == want


@pytest.mark.parametrize("n,want", [(950, "950"), (8655, "8.7K"), (9999, "10K"), (182340, "182K"), (999499, "999K"), (999500, "1.0M"),
                                    (1204388, "1.2M")])
def test_short_table(n, want):
    assert pv.short(n) == want


@pytest.mark.parametrize("m,want", [(0, "0분"), (36, "36분"), (60, "1시간"), (117, "1시간 57분"), (599, "9시간 59분"), (600, "10시간"),
                                    (659, "10시간")])
def test_minutes_table(m, want):
    assert pv.mins(m) == want


@pytest.mark.parametrize("s,want", [(-3, "0초"), (45, "45초"), (60, "1분"), (299, "4분"), (7300, "2시간")])
def test_seconds_table(s, want):
    assert pv.dur(s) == want


def test_height_floor_and_cap():
    assert [pv.height(v, 7000) for v in (0, 1, 1750, 7000, 70000)] == [0, 12, 50, 100, 100]


# ── 문장 ──

STAGE = '<span class="wtk-g">짧은점검</span>'      # 긴 이름이 와도 끝의 %가 안 잘리게 이름만 준다


@pytest.mark.parametrize("e,sub,subm", [
    (entry(), "이슈 182K 1시간 57분", ""),
    (entry(issue=None, irun=None), "", ""),
    (entry(issue=None, missing=1), "이슈 1시간 57분", ""),       # 지난 회차의 토큰은 몰라도 시간은 안다
    (wait("tool", 250), "명령 4분째", "명령 4분"),
    (wait("quiet", 250), "<b>4분째 출력 없음</b>", "<b>4분째 출력 없음</b>"),
    (gate(), STAGE + " 2/3 · <b>53%</b>", "<b>53%</b>"),
    (gate(late_s=130, pct=99), STAGE + " 2/3 · <b>2분 늦음</b>", "<b>2분 늦음</b>"),
    (gate(pct=None, elapsed_s=None, normal_s=None), STAGE + " 2/3", "2/3"),
])
def test_said_table(e, sub, subm):
    got = pv.said(e, AT)
    assert (got["sub"], got["subm"]) == (sub, subm)


def test_said_tip_carries_full_numbers():
    assert pv.said(entry(), AT)["tip"] == "이번 회차 129,247토큰 · 36분 / 이슈 전체 182,340토큰 · 1시간 57분 · 마지막 응답 4초 전"
    alone = pv.said(entry(issue=None, irun=None), AT)
    assert alone["tip"] == "이번 회차 129,247토큰 · 36분 · 마지막 응답 4초 전"
    timed = pv.said(entry(issue=None, missing=1), AT)
    assert timed["tip"] == "이번 회차 129,247토큰 · 36분 / 이슈 전체 1시간 57분 · 마지막 응답 4초 전"
    assert pv.said(gate(), AT)["tip"].startswith("짧은점검 — 단계 3개 가운데 2번째. 1분 28초 지났고 보통 2분 46초 걸린다 / 이번 회차 129,247토큰")


def test_tip_says_the_wait_that_the_phone_and_screen_reader_miss():
    """칸은 `role="img"` 라 안의 글이 안 읽힌다 — 읽기 이름이 형편까지 말해야 한다."""
    assert pv.said(wait("tool", 250), AT)["tip"].startswith("명령 4분째 / 이번 회차 ")
    assert pv.said(wait("quiet", 250), AT)["tip"].startswith("4분째 출력 없음 / 이번 회차 ")


def test_missing_rounds_say_at_least():
    got = pv.said(entry(missing=2), AT)
    assert "이슈 전체 182,340토큰 이상 · 1시간 57분" in got["tip"] and "이슈 전체 182,340토큰 이상" in got["vt"]
    assert "이상" not in pv.said(entry(), AT)["tip"]
    assert got["sub"] == "이슈 182K 1시간 57분"


def test_stage_name_is_escaped():
    got = pv.said(gate(stage="<i>x"), AT)
    assert got["vtlast"].endswith("<i>x 2/3 · 53%") and "&lt;i&gt;x 2/3" in pv.table(gate(stage="<i>x"), AT)["outlast"]
    assert "<i>" not in got["sub"] and "<i>" not in pv.cell(gate(stage="<i>x"), AT).split(">", 1)[0]


# ── 칸 ──

def test_cell_shape():
    h = pv.cell(entry(), AT)
    assert h.startswith('<span class="wf-tk" data-tk="s-1a2b3c4d" data-n="129247" data-k="" role="img" aria-label="이번 회차 129,247토큰')
    assert '<b>129.2K</b> <span class="wtk-run">36분</span>' in h
    assert '<span class="wtk-sub"><span class="wtk-d">이슈 182K 1시간 57분</span><span class="wtk-m"></span></span><i class="wtk-plus"></i>' in h
    ems = re.findall(r'<i><em(?: class="(now)")? style="height:(\d+)%"></em></i>', h)
    assert [int(x) for _c, x in ems] == [0, 0, 0, 0, 32, 43, 0, 100, 55, 50]
    assert [c for c, _x in ems] == [""] * 9 + ["now"]
    assert 'class="now"' not in pv.cell(entry(live=False), AT)


def test_gate_cell_draws_stages():
    h = pv.cell(gate(), AT)
    assert 'data-k="gate"' in h and '<span class="wtk-bars gate"><i class="full"></i><i><em style="width:53%"></em></i><i></i></span>' in h
    for g in (gate(late_s=130, pct=99), gate(pct=None, elapsed_s=None, normal_s=None)):
        assert '<em style="width:100%">' in pv.cell(g, AT)


def test_cell_without_usage_has_no_number():
    h = pv.cell(entry(round=None, issue=None, irun=None, bars=None, last=None, live=False), AT)
    assert 'data-n=""' in h and "<b>" not in h and "wtk-bars" not in h and "토큰" not in h
    assert '<span class="wtk-num"><span class="wtk-run">36분</span></span>' in h
    bare = pv.cell(dict(gate(), round=None, issue=None, run=None, irun=None, bars=None, last=None, live=False), AT)
    assert '<span class="wtk-bars gate">' in bare and "None" not in bare


# ── 머리의 합 ──

def test_total_equals_rows():
    es = [entry(), entry(key="s-2", round=8655, bars=[0] * 9 + [900], live=False), entry(key="s-3", round=16000, bars=[100] * 10, live=False)]
    h = pv.total([row(e, i) for i, e in enumerate(es)], AT)
    n = sum(e["round"] for e in es)
    bars = [sum(x) for x in zip(*(e["bars"] for e in es))]
    assert f'data-tka data-n="{n}"' in h and f"<span>합 <b>{pv.unit(n)}</b></span>" in h
    assert [int(x) for x in re.findall(r"height:(\d+)%", h)] == [pv.height(b, 20000) for b in bars]
    assert f'title="진행 중 3개 줄의 이번 회차 출력 합 {n:,}토큰 · 최근 10분 {sum(bars):,}토큰"' in h
    assert h.count('class="now"') == 1


def test_total_skips_rows_without_usage():
    none = entry(key="s-2", round=None, issue=None, bars=None, live=False)
    assert "진행 중 1개 줄" in pv.total([row(entry()), row(none, 2), row(None, 3)], AT)
    assert pv.total([row(none), row(None, 3)], AT) == "" and pv.total([], AT) == ""


# ── 목록에 이은 자리 ──

def test_cell_only_on_running_rows():
    h = fv.row_html(row(entry()), token="T", now=NOW)
    go = h[h.index('<a class="wf-go"'):h.index("</a>")]
    assert go.count('class="wf-tk"') == 1 and go.index('class="wf-st') < go.index('class="wf-tk"') < go.index('class="wf-cost"')
    assert 'class="wf-tk"' not in fv.row_html(row(None), token="T", now=NOW)
    kid = fv.kid_html(1, {"id": 2, "kind": "kid", "title": "하위", "row": row(entry(), 2)})
    assert 'class="wf-tk"' not in kid and "data-tk" not in kid


def test_total_stands_on_the_running_head_only():
    rows = [row(entry()), row(entry(key="s-2", round=753), 2), row(None, 3, bucket="me", lead="me")]
    secs = {re.search(r'id="wf-g-(\w+)"', s)[1]: s for s in fv._sections(rows, token="T", now=NOW)}
    head = secs["run"][:secs["run"].index("</h2>")]
    assert head.endswith("</span></span>") and 'data-n="130000"' in head and head.index("wf-gx") < head.index("wf-tka")
    assert all("wf-tka" not in s for k, s in secs.items() if k != "run")


def test_cost_drops_time_when_cell_stands():
    assert ">3회차 · 합 $80.7</span>" in fv._cost(row(entry()))
    assert ">3회차 · 합 $80.7 · 합 5시간째</span>" in fv._cost(row(None))


def test_value_table_carries_full_numbers():
    h = fv.value_table(row(entry(missing=1)), now=NOW)
    assert ('<div data-vt="out"><dt>출력 토큰</dt><dd><span data-tkv="s-1a2b3c4d">129,247토큰 · 36분 / 이슈 전체 182,340토큰 이상 · 1시간 57분</span>'
            '</dd></div>') in h
    assert '<div data-vt="outlast"><dt>마지막 응답</dt><dd><span data-tkl="s-1a2b3c4d">4초 전</span></dd></div>' in h
    assert 'data-tkl="g-31">4초 전 · 짧은점검 2/3 · 53%</span>' in fv.value_table(row(gate()), now=NOW)
    none = fv.value_table(row(entry(round=None, issue=None, bars=None, last=None)), now=NOW)
    assert "data-tkv" not in none and "data-tkl" not in none and "data-tkv" not in fv.value_table(row(None))
    names = [k for k, _n in fv.VT_NAMES]
    assert names.index("now") < names.index("out") < names.index("outlast") < names.index("acct")


# ── 꾸밈 ──

def test_css_keeps_columns_fixed_and_colours_to_tokens():
    """막대와 글이 줄마다 같은 x 에 서려면 이 칸과 모델 열이 고정 폭이어야 한다. 호박은 내 차례의 색이라 이 칸에 쓰지 않는다."""
    css = (pathlib.Path(__file__).resolve().parent.parent / "web" / "shell.css").read_text(encoding="utf-8")
    part = css[css.index("/* 진행 중 줄의 출력 칸(이슈 #20699"):css.index("/* 동작 판(이슈 #20145 판단 5·7)")]
    part = re.sub(r"/\*.*?\*/", "", part, flags=re.S)
    assert "--warn" not in part and not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(", part)
    cols = [c for c in re.findall(r"grid-template-columns:([^;}]+)", part) if "calc(60px" in c]
    assert len(cols) == 4 and all(re.search(r"auto calc\(60px \+ var\(--tkw\)\) (72px|calc\(72px \* var\(--uz, 1\)\))$", c) for c in cols)
    for name in set(re.findall(r"\.(wtk-[a-z]+)", part)) - {"wtk-g", "wtk-bars"}:
        assert f'class="{name}"' in pv.cell(entry(), AT), name
