"""다른 PC 의 보관 자리 비우기(이슈 #20676) — 관제소와 작업자를 자리만 가른 한 프로세스로 돌린다. 부탁과 창구는 JSON 을 지나고, 작업자 쪽에서는 DB 를
열면 진다. 지우는 것은 `tmp_path` 의 진짜 파일이다."""
import contextlib
import json
import os
import re
import time

import pytest

import claude_run
import config
import console
import errand
import farside
import retention
import retention_clean as rc
import retention_clean_page as page
import retention_far as far
import tmpsweep
import tracker

RULE = tmpsweep.Rule(1e-9, 1e-9, 100, 1e-9)


class World:
    def __init__(self, mp, tmp):
        self.mp, self.root, self.w1 = mp, tmp / "w1-tmp", tmp / "w1-ret"
        self.spawned, self.answer, self.away, self.sent, self.boot = [], None, "", [], True
        self.lose, self.late, self.book, self.deaf, self.opened = False, [], {}, False, []
        self.root.mkdir()
        self.w1.mkdir()

    @contextlib.contextmanager
    def worker(self):
        """작업자의 자리로 들어간다."""
        def no(*_a, **_k):
            self.opened.append(1)           # 부른 쪽이 예외를 삼켜도 `w` 의 끝에서 진다
            raise AssertionError("작업자에서 DB 를 열었다")
        with self.mp.context() as m:
            m.setattr(config, "RETENTION_DIR", str(self.w1))
            m.setattr(config, "RETENTION_LOG_PATH", str(self.w1 / "measure.jsonl"))
            m.setattr(tmpsweep, "ROOT", str(self.root))
            m.setattr(tracker, "connect", no)
            m.setattr(tracker, "connect_ro", no)
            m.setattr(tmpsweep, "job_on", no)
            m.setattr(retention, "job_views", no)
            m.setattr(retention, "next_at", no)
            yield

    def ask(self, pc, do, args, *, timeout):
        if self.away:
            raise farside.Away(self.away)
        with self.worker():
            v = farside.VERBS[do]
            head, body = v.body(v.check(json.loads(json.dumps(args))))
        return head, body

    def call(self, pc, name, args, *, id="", timeout=None):
        assert name == far.NAME and pc == "w1"
        self.sent.append(args)
        if self.away:
            raise errand.Refused("away", self.away)
        if self.lose:                       # 다리는 받았고 그 PC 에서는 아직 차례를 기다린다
            self.late.append((id, args))
            raise errand.Unsure(name, 1, "끊겼다")
        state, got = self.do(id, args)
        if self.answer:
            raise self.answer
        if state == "refused":
            raise errand.Refused(got["code"], f"{pc}: {got['reason']}")
        if state == "failed":
            raise errand.Unsure(name, 1, got["reason"])
        assert state == "done", got
        return got

    def do(self, id, args):
        if id in self.book:
            return "refused", {"code": "asked", "reason": errand.ASKED}
        with self.worker():
            e = errand.TABLE[far.NAME]
            self.book[id] = errand._outcome(e, e.check(json.loads(json.dumps(args))))
        return self.book[id]

    def what(self, pc, id):
        if self.away or self.deaf:
            raise errand.Unsure("what", 1, "닿지 않는다")
        return self.book.setdefault(id, ("none", {}))

    def arrive(self):
        """기다리던 부탁이 이제 돈다."""
        while self.late:
            self.do(*self.late.pop(0))

    def run(self):
        """띄운 유닛을 하나씩 끝까지 돌린다."""
        while self.spawned:
            argv, _unit = self.spawned.pop(0)
            with self.worker():
                assert rc.main(argv[2:]) == 0

    def files(self):
        return sorted(os.listdir(self.root))

    def given(self):
        return [n for n in os.listdir(self.w1 / "clean") if n.endswith(".given")]


@pytest.fixture
def w(monkeypatch, tmp_path):
    w = World(monkeypatch, tmp_path)
    for i, n in enumerate(("a", "b", "c")):
        (w.root / n).write_bytes(b"x" * 5000 * (3 - i))
    monkeypatch.setattr(far, "names", lambda: ["w1"])
    monkeypatch.setattr(farside, "ask", w.ask)
    monkeypatch.setattr(errand, "call", w.call)
    monkeypatch.setattr(errand, "ask_what", w.what)
    monkeypatch.setattr(config, "RETENTION_DIR", str(tmp_path / "hub-ret"))
    monkeypatch.setattr(claude_run, "systemd_user_ok", lambda: w.boot)
    monkeypatch.setattr(tmpsweep, "job_on", lambda: True)
    monkeypatch.setattr(tmpsweep, "load_rule", lambda: RULE)
    monkeypatch.setattr(tmpsweep, "_docker_sources", lambda: [])
    monkeypatch.setattr(retention, "job_views", lambda pl: {"tmp": {"enabled": True, "name": "임시 폴더 정리"}})
    monkeypatch.setattr(retention, "next_at", lambda place, now: None)
    monkeypatch.setattr(retention, "_load_plugins", lambda: None)
    monkeypatch.setattr(rc, "SPAWN", lambda argv, unit: w.spawned.append((argv, unit)) or (True, ""))
    with w.worker():
        retention._append({"ts": int(time.time()), "at": "2026-12-26T03:50:00", "unlisted": [], "df": [],
                           "places": {"tmp": {"path": str(w.root), "bytes": 9, "exists": True}, "voice": {"path": "/v", "bytes": 1, "exists": True}}})
    yield w
    assert w.opened == [], "작업자에서 DB 를 열었다"


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<style>.*?</style>|<script.*?</script>|<[^>]+>", " ", html, flags=re.S)).strip()


def ready(w):
    path, code = rc.op_plan("w1:tmp")
    assert code == 0, path
    w.run()
    return path.rsplit("/", 1)[1]


def post(w, lid, skip=""):
    return console.handle_op(console.auth.page_token(), "retention-clean", {"key": "w1:tmp", "list": lid, "skip": skip}, True)


def test_the_list_the_form_and_the_record_are_that_pcs(w):
    lid = ready(w)
    code, html = page.handle_get(f"/retention/clean/w1:tmp/{lid}", "t")
    assert code == 200 and "임시 폴더 · w1" in text(html) and len(re.findall('class="rc-row"', html)) == 3
    assert w.files() == ["a", "b", "c"] and w.given() == []
    form = console.handle_confirm("retention-clean", "t", {"key": "w1:tmp", "list": lid, "skip": "1"})[1]
    assert "2개 · " in text(form) and "PC w1" in text(form) and "되돌릴 수 없다" in form and f"key=w1:tmp&amp;list={lid}" in form
    assert not re.search(r"<button[^>]*danger[^>]*disabled", form)
    code, to = post(w, lid, "1")
    assert (code, to) == (303, "/retention/cleaned/w1:1") and w.files() == ["a", "b", "c"], "지우는 것은 유닛이다"
    w.run()
    assert w.files() == ["b"] and w.given() == [], "뺀 것은 남는다"
    code, html = page.handle_get("/retention/cleaned/w1:1", "t")
    assert code == 200 and "지움 2" in text(html) and "뺌 1" in text(html) and "w1 에서" in text(html)
    assert not os.path.exists(rc.log_path()), "관제소의 기록에는 안 남는다"


def test_pressed_twice_deletes_once(w):
    lid = ready(w)
    post(w, lid, "0,1")
    code, html = post(w, lid, "")
    assert code == 409 and "이미 썼다" in html and "/retention/cleaned/w1:1" in html
    assert rc.op_apply("w1:tmp", lid, (0, 1)) == ("/retention/cleaned/w1:1", 0) and len(w.spawned) == 1, "검사를 함께 지난 두 번째"
    said, code = rc.op_apply("w1:tmp", lid, ())
    assert code == 1 and "앞서 누른 것" in said and len(w.spawned) == 1, "다른 것을 뺀 두 번째"
    w.run()
    assert w.files() == ["a", "b"]


def test_an_answer_cut_off_is_said_and_never_sent_again(w):
    lid = ready(w)
    w.answer = errand.Unsure("retention_clean", 1, "끊겼다")
    code, to = post(w, lid, "")
    assert (code, to) == (303, f"/retention/clean/w1:tmp/{lid}/sent")
    w.away = "w1 이 닿지 않는다"
    code, html = page.handle_get(to, "t")
    assert code == 200 and "시작됐는지 모른다" in html and "지우지 않았다" not in html and "wd-refresh" in html
    code, html = page.handle_get("/retention/cleaned/w1:1", "t")
    assert code == 200 and "어디까지 됐는지 지금은 모른다" in html
    w.away = ""
    assert page.handle_get(to, "t") == (302, "/retention/cleaned/w1:1")
    assert "지우는 중" in page.handle_get("/retention/cleaned/w1:1", "t")[1], "유닛이 서는 사이를 멈춤으로 안 읽는다"


def sent(w, lid):
    code, html = page.handle_get(f"/retention/clean/w1:tmp/{lid}/sent", "t")
    return (code, html) if code == 302 else (code, text(html), f"/retention/clean/w1:tmp/{lid}\"" in html, "wd-refresh" in html)


def test_a_press_that_never_began_is_barred_before_choosing_again(w):
    lid = ready(w)
    w.lose = True
    code, to = post(w, lid, "")
    assert (code, to) == (303, f"/retention/clean/w1:tmp/{lid}/sent")
    w.deaf = True
    _c, said, back, again = sent(w, lid)
    assert "시작됐는지 모른다" in said and not back and again, "못 물은 동안은 다시 고르는 길이 없다"
    w.deaf = False
    _c, said, back, again = sent(w, lid)
    assert "시작되지 않았다" in said and back and not again
    w.arrive()
    assert w.spawned == [], "막힌 번호는 늦게 와도 안 돈다"
    w.lose = False
    assert post(w, lid, "1") == (303, "/retention/cleaned/w1:1")
    w.run()
    assert w.files() == ["b"]


def test_a_second_choice_waits_for_the_first_press(w):
    lid = ready(w)
    w.lose = True
    post(w, lid, "")
    w.lose, w.deaf = False, True
    assert post(w, lid, "1") == (303, f"/retention/clean/w1:tmp/{lid}/sent") and len(w.sent) == 2, "앞 누름을 못 물은 동안은 안 보낸다"
    w.deaf = False
    assert post(w, lid, "1")[0] == 303 and len(w.spawned) == 1
    w.arrive()
    w.run()
    assert w.files() == ["b"], "마지막 확인 화면이 뺀 것은 남는다"


def test_a_press_that_began_shows_its_own_record(w):
    lid = ready(w)
    w.lose = True
    post(w, lid, "")
    w.arrive()
    assert sent(w, lid) == (302, "/retention/cleaned/w1:1")
    with w.worker():
        got = far.do({"op": "apply", "key": "tmp", "list": lid, "skip": [], "known": {}, "given": {}})
        assert got == {"no": 1}
        with pytest.raises(far.No, match="앞서 누른 것"):
            far.do({"op": "apply", "key": "tmp", "list": lid, "skip": [1], "known": {}, "given": {}})
    assert len(w.spawned) == 1


def test_the_sent_page_ends_when_the_list_can_no_longer_start(w):
    lid = ready(w)
    w.lose = True
    post(w, lid, "")
    w.deaf = True
    with w.worker():
        rc.write_list({**rc.read_list(lid), "ready_at": time.time() - 7000})
    _c, said, back, again = sent(w, lid)
    assert "10분이 지" in said and "이제 시작될 수 없다" in said and back and not again
    _c, said, back, again = sent(w, "tmp-20260101-000000-abcd")
    assert "그 목록이 없다" in said and "안 쓴 목록" not in said and not back and not again


def test_a_timed_out_start_is_not_called_undone(w, monkeypatch):
    """`systemd-run` 이 끊겼는데 유닛은 떠서 값을 읽었다."""
    lid, held = ready(w), []

    def spawn(argv, _unit):
        with w.worker():
            held.append(far.place("tmp", argv[-1], str(w.root)))
        raise TimeoutError("timed out after 30 seconds")
    monkeypatch.setattr(rc, "SPAWN", spawn)
    assert post(w, lid) == (303, "/retention/cleaned/w1:1") and len(held) == 1
    said = text(page.handle_get("/retention/cleaned/w1:1", "t")[1])
    assert "지우지 않았다" not in said and "지우는 중" in said


def test_a_start_taken_back_never_deletes(w, monkeypatch):
    """유닛이 값을 안 읽은 채면 관제소에 「안 지웠다」고 답하고, 늦게 뜬 유닛도 못 지운다."""
    lid, late = ready(w), []

    def spawn(argv, unit):
        late.append((argv, unit))
        raise TimeoutError("timed out after 30 seconds")
    monkeypatch.setattr(rc, "SPAWN", spawn)
    post(w, lid)
    said = text(page.handle_get("/retention/cleaned/w1:1", "t")[1])
    assert "아무것도 지우지 않았다" in said and "timed out" in said
    w.spawned = late
    w.run()
    assert len(w.files()) == 3


def test_the_criteria_name_the_job(w):
    assert "정리 잡 「임시 폴더 정리」과 같은 기준" in text(page.handle_get(f"/retention/clean/w1:tmp/{ready(w)}", "t")[1])


def test_a_lost_pc_locks_the_button(w):
    lid = ready(w)
    w.away = "w1 이 닿지 않는다"
    html = console.handle_confirm("retention-clean", "t", {"key": "w1:tmp", "list": lid, "skip": ""})[1]
    assert "닿지 않는다" in html and "목록을 못 읽었다" in html and re.search(r"<button[^>]*disabled", html)
    code, html = post(w, lid)
    assert code == 409 and "이번 누름으로는" in html and len(w.sent) == 1
    assert "못 읽었다" in page.handle_get(f"/retention/clean/w1:tmp/{lid}", "t")[1]


def test_an_old_list_deletes_nothing(w):
    lid = ready(w)
    with w.worker():
        rc.write_list({**rc.read_list(lid), "ready_at": time.time() - 700})
    code, html = post(w, lid)
    assert code == 409 and "10분이 지났다" in html
    assert rc.op_apply("w1:tmp", lid, ())[1] == 1 and w.spawned == [] and len(w.files()) == 3, "검사를 지난 뒤 지난 것도"


def test_what_the_worker_refuses(w):
    lid, known = ready(w), {"known": {"repos": {}, "tmp_swept": True}, "given": {}}

    def got(**a):
        e = errand.TABLE[far.NAME]
        with w.worker():
            try:
                return errand._outcome(e, e.check({**known, **a}))
            except errand.Refused as r:
                return "refused", {"code": r.code, "reason": r.reason}
    base = {"op": "apply", "key": "tmp", "list": lid, "skip": []}
    for bad in ({"path": "/etc"}, {"key": "../x"}, {"key": "w1:tmp"}, {"list": "../../x"}, {"list": lid + "/.."}, {"skip": [True]}, {"skip": [0, 0]}, {"skip": [-1]},
                {"skip": "0"}, {"skip": [100]}, {"items": ["a"]}, {"known": None}):
        assert got(**{**base, **bad})[0] == "refused", bad
    assert "잰 적이 없는" in got(**{**base, "key": "state-backup"})[1]["reason"]
    assert got(**{**base, "key": "voice"})[0] == "refused", "다른 갈래의 목록"
    assert got(**{**base, "skip": [0, 1, 2]})[0] == "refused" and got(**{**base, "skip": [7]})[0] == "refused"
    with w.worker():
        rc.write_list({**rc.read_list(lid), "far": False})
    assert "그 목록이 없다" in got(**base)[1]["reason"], "이 PC 의 화면이 재던 때의 목록"
    w.boot = False
    assert "systemd" in got(**base)[1]["reason"] and w.spawned == [] and len(w.files()) == 3


@pytest.mark.parametrize("spoil", [
    lambda g: g["given"].pop("rule"), lambda g: g["given"]["rule"].pop("days"), lambda g: g["given"].update(at=time.time() - 3600),
    lambda g: g["given"]["rule"].update(days=0), lambda g: g.pop("given"), lambda g: g["known"].update(tmp_swept=False), lambda g: g["known"].pop("repos")])
def test_a_short_rule_deletes_nothing(w, spoil):
    lid = ready(w)
    post(w, lid)
    path = w.w1 / "clean" / "1.given"
    g = json.loads(path.read_text())
    spoil(g)
    path.write_text(json.dumps(g))
    w.run()
    assert len(w.files()) == 3
    html = page.handle_get("/retention/cleaned/w1:1", "t")[1]
    assert "아무것도 지우지 않았다" in html


def test_a_moved_place_deletes_nothing(w, tmp_path):
    lid = ready(w)
    post(w, lid)
    other = tmp_path / "other"
    other.mkdir()
    (other / "a").write_text("남의 것")
    w.root = other
    w.run()
    assert (other / "a").exists() and "방식이 바뀌었다" in page.handle_get("/retention/cleaned/w1:1", "t")[1]


def test_the_table_comes_from_the_hub_every_time(w):
    ready(w)
    assert w.sent[0]["given"]["rule"] == RULE._asdict() and set(w.sent[0]) == {"op", "key", "known", "given", "next_at"}


def test_places_without_a_far_way_say_so(w, monkeypatch):
    p = retention.make_place("cj", {"label": "잡", "path": "/x", "runner": "batch:cj", "clean": {"plan": len, "apply": len, "lock": len}}, source="core")
    monkeypatch.setattr(rc, "place_of", lambda key: p)
    monkeypatch.setattr(rc, "job_on", lambda _p: True)
    assert "손으로 비우는 길이 없다" in rc.precheck_plan("w1:cj") and rc.op_plan("w1:cj")[1] == 1 and w.sent == []


def test_a_name_that_is_no_pc_never_leaves(w):
    lid = ready(w)
    sent = len(w.sent)
    assert "등록된 PC 가 아니다" in rc.precheck_apply("w9:tmp", lid, ()) and rc.op_apply("w9:tmp", lid, ())[1] == 1
    assert len(w.sent) == sent and page.handle_get("/retention/cleaned/w9:1", "t")[0] == 404
    for bad in ("W1:tmp", "w1:", ":tmp", "w1:tmp:x", "w1:../x"):
        with pytest.raises(ValueError):
            rc.valid_key(bad)


def test_files_of_the_hand_over_are_guarded_and_swept(w, monkeypatch):
    import wdhome
    live = os.path.join(sorted(wdhome._live_homes())[0], ".watchdog", "retention")
    monkeypatch.setattr(config, "RETENTION_DIR", live)
    with pytest.raises(wdhome.LiveStateInTest):
        far._hand("x", {"known": {}, "given": {}})
    with w.worker():
        far._hand("x", {"known": {}, "given": {}})
        old = far._given_file("x")
        os.utime(old, (1, 1))
        rc._sweep_old_lists(time.time())
        assert not os.path.exists(old)
