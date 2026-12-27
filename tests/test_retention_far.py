"""보관 현황의 다른 PC(이슈 #20676 판 6) — 고른 PC 의 측정 기록을 창구로 읽는다(비우기는 `test_retention_far_clean`). 「아직 안 쟀다」와 「모름」을 가른다."""
import json
import os
import re
import time

import pytest

import config
import farside
import retention
import retention_page as page

GB = 10 ** 9
NOW = time.time()


def rnd(days=0, tmp=30 * GB, **more):
    ts = int(NOW - days * 86400)
    return {"ts": ts, "at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ts)),
            "places": {"tmp": {"path": "/tmp", "bytes": tmp, "entries": 12, "oldest_days": 3.0, "exists": True, "err": "", "partial": False},
                       "jobs-<b>": {"path": "/srv/w/jobs", "bytes": 2 * GB, "entries": 4, "oldest_days": None, "exists": True, "err": "du: 못 읽음", "partial": True}},
            "unlisted": [{"path": "/srv/w/big", "bytes": 40 * GB}], "scan": [],
            "df": [{"path": "/", "pct": 91, "used": 91 * GB, "size": 100 * GB, "avail": 9 * GB}], **more}


@pytest.fixture
def far(monkeypatch):
    """w1·w2 가 있다. `far.answer` 는 창구의 답 또는 예외다."""
    monkeypatch.setattr(page, "_far_names", lambda: ["w1", "w2"])

    def ask(pc, do, args, *, timeout):
        if do == "retention_clean":
            if far.recs is None:
                raise farside.Failed("모르는 물음이다")
            return {"ok": True}, json.dumps({"now": NOW, "recent": far.recs}).encode()
        assert do == "retention" and args == {}
        far.asked.append(pc)
        if isinstance(far.answer, Exception):
            raise far.answer
        return {"ok": True}, json.dumps({"rounds": far.answer}).encode()
    far.asked, far.answer, far.recs = [], [], []
    monkeypatch.setattr(farside, "ask", ask)
    return far


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<style>.*?</style>|<[^>]+>", " ", html, flags=re.S)).strip()


def test_no_other_pc_keeps_the_page(monkeypatch):
    monkeypatch.setattr(page, "_far_names", lambda: [])
    assert page.render_page("tok", pc="w1") == page.render_page("tok")
    assert 'aria-label="PC"' not in page.render_page("tok")


def test_console_pc_page_gets_only_the_picker(far):
    html = page.render_page("tok")
    assert re.findall(r'data-pact="pc-([^"]*)"', html) == ["", "w1", "w2"] and far.asked == []
    assert re.search(r'<a class="chip on" href="/retention"[^>]*aria-current="page"', html)


def test_worker_page_offers_the_same_way_to_clean(far, monkeypatch):
    import tmpsweep
    monkeypatch.setattr(tmpsweep, "job_on", lambda: True)
    monkeypatch.setattr(retention, "job_views", lambda pl: {"tmp": {"enabled": True, "name": "정리"}})
    far.answer = [rnd()]
    far.answer[0]["places"]["voice"] = {"path": "/srv/w/없는-자리", "bytes": 1, "exists": True}
    start = {"no": 3, "at": "2026-12-26T10:00:00", "key": "tmp", "label": "임시 폴더", "items": [], "skipped": []}
    far.recs = [{"no": 3, "start": start, "items": {}, "end": {}, "state": "done", "counts": {"removed": 4, "removed_bytes": GB}}]
    html = page.render_page("tok", pc="w1")
    assert html.count("name=retention-plan&amp;key=w1:tmp") == 1 and html.count("name=retention-plan") == 1
    assert 'href="/retention/cleaned/w1:3"' in html and "4개" in text(html)
    assert "경로 없음" not in text(html), "다른 PC 의 경로를 이 PC 에서 찾지 않는다"
    far.recs = None
    t = text(page.render_page("tok", pc="w1"))
    assert "모르는 물음이다" in t and "30.0GB" in t, "옛 코드의 PC 도 자리는 보인다"


def test_worker_page_shows_its_numbers(far):
    far.answer = [rnd(8, tmp=10 * GB), rnd()]
    html = page.render_page("tok", pc="w1")
    t = text(html)
    assert far.asked == ["w1"]
    assert "임시 폴더" in t and "30.0GB" in t and "+20.0GB" in t and "사용 91%" in t and "/srv/w/big" in t and "일부만 잼" in t
    assert "jobs-&lt;b&gt;" in html and "jobs-<b>" not in html
    assert "retention-plan" not in html and "<form" not in html[html.index('class="ret"'):html.index("대장에 없는 큰 자리")]
    assert "정리 잡 꺼짐" in t and "아직 안 비웠다" not in t


def test_not_measured_and_unknown_are_two_words(far):
    t = text(page.render(pc="w1"))
    assert "w1 은 아직 안 쟀다" in t and "모름" not in t
    far.answer = farside.Away("w2 가 닿지 않는다")
    t = text(page.render(pc="w2"))
    assert "모름" in t and "w2 가 닿지 않는다" in t and "안 쟀다" not in t


def test_failed_rounds_are_said(far):
    far.answer = [rnd(1), {"ts": int(NOW), "at": "", "err": "OSError: 자리가 없다"}]
    t = text(page.render(pc="w1"))
    assert "마지막 측정이 실패했다" in t and "OSError: 자리가 없다" in t and "30.0GB" in t
    far.answer = far.answer[1:]
    t = text(page.render(pc="w1"))
    assert "마지막 측정이 실패했다" in t and "아직 안 쟀다" not in t


def test_old_measure_is_marked(far):
    far.answer = [rnd(5)]
    assert "stalechip" in page.render(pc="w1")


def verb():
    head, body = farside.VERBS["retention"].body({})
    return json.loads(body)["rounds"]


def test_window_tells_no_file_from_an_unreadable_one(monkeypatch):
    assert verb() == []
    os.makedirs(os.path.dirname(config.RETENTION_LOG_PATH), exist_ok=True)
    retention._append(rnd())
    assert [r["places"]["tmp"]["bytes"] for r in verb()] == [30 * GB]
    with open(config.RETENTION_LOG_PATH, "w", encoding="utf-8") as f:
        f.write("깨진 줄\n")
    with pytest.raises(farside.Failed):
        verb()
    os.unlink(config.RETENTION_LOG_PATH)
    os.mkdir(config.RETENTION_LOG_PATH)
    with pytest.raises(farside.Failed):
        verb()


@pytest.mark.parametrize("bad", [
    rnd(places={"tmp": {"path": "/tmp", "bytes": "많다", "exists": True}}),
    rnd(places={"tmp": {"path": "/tmp", "bytes": 1, "entries": "열둘", "exists": True}}),
    rnd(places={"tmp": "글"}),
    rnd(df=[{"path": "/"}]),
    rnd(ts="어제"),
    ["목록"],
])
def test_an_odd_record_of_one_worker_keeps_the_page_and_the_picker(far, bad):
    far.answer = [bad]
    html = page.render_page("tok", pc="w1")
    assert re.findall(r'data-pact="pc-([^"]*)"', html) == ["", "w1", "w2"]
    assert "모름" in text(html) and "기록의 꼴을 못 읽었다" in text(html) and "조회 실패" not in html


def test_reached_but_unread_does_not_promise_a_reconnect(far):
    far.answer = farside.Failed("측정 기록을 못 읽었다")
    t = text(page.render(pc="w1"))
    assert "모름" in t and "측정 기록을 못 읽었다" in t and "다시 닿으면" not in t
    far.answer = farside.Away("w1 이 닿지 않는다")
    assert "다시 닿으면" in text(page.render(pc="w1"))
