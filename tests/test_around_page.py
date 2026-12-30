"""#20806 이슈 둘레 화면의 주소와 쪽(`around_page`·`console`) — `/issues/<번호>/around` 와 `around.json`.

둘레를 뽑는 규칙은 `tests/test_issuegraph.py` 가 재고, 여기는 주소를 지나온 답(상태·꼴·접두·표)만 본다. 제목은 지어낸 것만 쓴다."""
import html
import json
import re
import threading

import pytest

import around_page
import auth
import config
import defaults
import issuegraph
import migrate
import relayproto
import stages
import tracker
from helpers import LiveConsole, RELAY_PREFIX, relay_request


@pytest.fixture(autouse=True)
def _no_held_graph():
    """한 시험이 읽어 둔 그림을 다음 시험이 쓰지 않게 — 같은 시험 안에서도 고친 뒤 다시 읽어야 하면 비운다."""
    around_page.forget()
    yield
    around_page.forget()


@pytest.fixture()
def lc():
    with LiveConsole() as c:
        yield c


def _issue(conn, title="둘레 시험", **cols):
    iid = tracker.create(conn, title, size="S")
    if cols:
        conn.execute(f"UPDATE issue SET {', '.join(k + '=?' for k in cols)} WHERE id=?", (*cols.values(), iid))
        conn.commit()
    return iid


def _seal(conn, old, new):
    conn.execute(migrate.MAP_SCHEMA)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, at) VALUES('seal', ?, ?, '2026-01-01T00:00:00')", (old, new))
    conn.commit()


def _first(page):
    return json.loads(re.search(r'<script type="application/json" id="ar-first">(.*?)</script>', page, re.S)[1])


def _cfg(page):
    return json.loads(html.unescape(re.search(r'id="ar-root"[^>]* data-cfg="([^"]*)"', page)[1]))


# ── 쪽 ───────────────────────────────────────────────────────────────

def test_page_carries_the_first_answer_and_the_addresses(conn, lc):
    up = _issue(conn, "위 이슈")
    me = _issue(conn, "</script><b>가운데</b> <!--<script>", parent_id=up)
    code, page = lc.get(f"/issues/{me}/around")
    assert code == 200
    first = _first(page)
    assert first["ok"] is True and first["id"] == me and first["anc"] == [up]
    assert first["nodes"][0]["t"] == "</script><b>가운데</b> <!--<script>"
    blob = re.search(r'id="ar-first">(.*?)</script>', page, re.S)[1]
    assert "<" not in blob
    cfg = _cfg(page)
    assert cfg == {"id": me, "page": "/issues/{id}/around", "data": "/issues/{id}/around.json",
                   "find": f"/issues/{me}/around.json?find=", "issue": "/issues/{id}", "words": tracker.STATE_LABEL}
    assert re.search(rf"<title>[^<]*#{me} 둘레</title>", page)


def test_page_has_the_three_screen_actions_and_their_targets(conn, lc):
    me = _issue(conn)
    _code, page = lc.get(f"/issues/{me}/around")
    for target in ("ar-find", "ar-fit", "ar-all"):
        assert re.search(rf'<button type="button" class="gk-tool" data-pact="{target}"', page), target
    mount = page[page.index('id="ar-root"'):page.index('id="ar-first"')]
    assert re.findall(r'data-pact="(ar-[a-z]+)"><span[^>]*>[a-z_]+</span>([^<]+)<', mount) == [("ar-find", "이슈 찾기"), ("ar-fit", "전체 보기"), ("ar-all", "모두 펼치기")]
    for target in ("ar-find", "ar-fit", "ar-all"):                 # 폰 ＋ 메뉴의 「이 화면」
        assert f'data-fab-pact="{target}"' in page, target


def test_page_of_a_missing_issue_or_idea_is_404(conn, lc):
    idea = _issue(conn, "조각", kind="idea")
    for iid in (99999, idea):
        code, page = lc.get(f"/issues/{iid}/around")
        assert code == 404 and "없는 이슈" in page and "ar-root" not in page


def test_old_number_of_a_promoted_issue_moves_to_the_new_page_with_the_query(conn, lc):
    new, old = _issue(conn, "올린 것"), _issue(conn, "올린 것")
    _seal(conn, old, new)
    code, loc, _body = lc.get_raw(f"/issues/{old}/around?chrome=0&x=1")
    assert code == 302 and loc == f"/issues/{new}/around?chrome=0&x=1"
    code, loc, _body = lc.get_raw(f"/issues/{old}/around")
    assert code == 302 and loc == f"/issues/{new}/around"


def test_page_stands_without_the_tracker(conn, lc, monkeypatch, capsys):
    me = _issue(conn)

    def broken(_conn):
        raise OSError("디스크")

    monkeypatch.setattr(issuegraph, "load", broken)
    code, page = lc.get(f"/issues/{me}/around")
    assert code == 200 and _first(page) is None and _cfg(page)["id"] == me
    assert "디스크" in capsys.readouterr().err


# ── JSON ─────────────────────────────────────────────────────────────

def test_json_answers_the_graph_and_is_not_stored(conn, lc):
    up = _issue(conn, "위")
    me = _issue(conn, "가운데", parent_id=up)
    status, headers, body = lc.request("GET", f"/issues/{me}/around.json")
    got = json.loads(body)
    assert status == 200 and headers["cache-control"] == "no-store" and headers["content-type"].startswith("application/json")
    assert got["ok"] is True and got["id"] == me and got["anc"] == [up]


def test_json_of_a_sealed_old_number_answers_the_new_one(conn, lc):
    new, old = _issue(conn), _issue(conn)
    _seal(conn, old, new)
    code, body = lc.get(f"/issues/{old}/around.json")
    assert code == 200 and json.loads(body)["id"] == new


def test_json_of_a_missing_issue(conn, lc):
    _issue(conn)
    for path in ("/issues/99999/around.json", "/issues/99999/around.json?find=x"):
        code, body = lc.get(path)
        assert code == 404 and json.loads(body) == {"ok": False, "why": "없는 이슈"}, path


def test_json_when_the_tracker_cannot_be_read(conn, lc, monkeypatch, capsys):
    me = _issue(conn)

    def broken(_conn):
        raise OSError("디스크")

    monkeypatch.setattr(issuegraph, "load", broken)
    for path in (f"/issues/{me}/around.json", f"/issues/{me}/around.json?find=x"):
        code, body = lc.get(path)
        assert code == 500 and json.loads(body) == {"ok": False, "why": "이슈를 못 읽었다"}, path
    assert "디스크" in capsys.readouterr().err


def test_find(conn, lc):
    me = _issue(conn, "가운데")
    hit = _issue(conn, "배포 문서 고치기")
    code, body = lc.get(f"/issues/{me}/around.json?find=%EB%B0%B0%ED%8F%AC+%EB%AC%B8%EC%84%9C")        # 「배포 문서」
    assert code == 200 and json.loads(body) == {"ok": True, "hits": [[hit, "배포 문서 고치기", "open"]]}
    code, body = lc.get(f"/issues/{me}/around.json?find=")            # 빈 글은 찾기다 — 둘레를 내지 않는다
    assert code == 200 and json.loads(body) == {"ok": True, "hits": []}


# ── 접두·표·POST ─────────────────────────────────────────────────────

def test_every_address_follows_the_base_path(conn, relay_srv):
    me = _issue(conn)
    status, _h, body = relay_request(relay_srv, "GET", f"/issues/{me}/around")
    page = body.decode()
    cfg = _cfg(page)
    assert status == 200
    for key in ("page", "data", "find", "issue"):
        assert cfg[key].startswith(RELAY_PREFIX + "/issues/"), (key, cfg[key])
    new, old = _issue(conn), _issue(conn)
    _seal(conn, old, new)
    around_page.forget()
    status, headers, _b = relay_request(relay_srv, "GET", f"/issues/{old}/around?x=1")
    assert status == 302 and headers["location"] == f"{RELAY_PREFIX}/issues/{new}/around?x=1"


def test_one_screen_ticket_gets_no_titles(conn, relay_srv):
    me = _issue(conn, "표로는 못 보는 제목")
    for path in (f"/issues/{me}/around", f"/issues/{me}/around.json", f"/issues/{me}/around.json?find=%EC%A0%9C%EB%AA%A9"):
        status, _h, body = relay_request(relay_srv, "GET", path, {relayproto.H_TICKET: "0123456789abcdef" * 2}, origin="https://relay.example")
        assert status == 404 and "표로는" not in body.decode(), path
    assert config.request_ticket() == ""


def test_post_is_refused(conn, lc):
    me = _issue(conn)
    for action in ("around", "around.json"):
        code, _loc, _body = lc.post(f"/issues/{me}/{action}", {}, token=auth.page_token())     # 토큰이 없으면 주소를 보기 전에 403 이다
        assert code == 404, action


def test_phone_stage_of_the_screen_sits_above_the_issue():
    got = stages.of("/issues/12/around", [("/issues", "이슈", "sync")])
    assert (got.level, got.parent, got.parent_label) == (3, "/issues/12", "#12 정보")


def test_phone_shell_head_has_the_number_and_the_title(conn, lc):
    """폰 껍데기의 머리는 두 줄이다 — 「#번호 둘레」와 가운데 이슈의 제목. 껍데기 밖의 쪽은 종전대로 한 줄이다."""
    up = _issue(conn, "위 이슈")
    me = _issue(conn, "가운데 <이슈>", parent_id=up)
    _code, slot = lc.get(f"/issues/{me}/around?wdstage=1")
    assert f'data-stage-title="#{me} 둘레" data-stage-sub="가운데 &lt;이슈&gt;" data-faces="[]"' in slot
    _code, plain = lc.get(f"/issues/{me}/around")
    assert "data-stage-sub=" not in plain[plain.index("<body"):plain.index('id="ar-root"')]


# ── 이슈 상세의 「그림으로 보기」 ──────────────────────────────────────

def _rel_box(lc, iid):
    code, page = lc.get(f"/issues/{iid}")
    assert code == 200
    return page[page.index('id="lineage"'):page.index("<!--/rel-->")]


def _entry(lc, iid):
    """관계 칸의 링크 주소, 없으면 None."""
    found = re.search(r'<span class="r"><a class="ar-go" href="([^"]*)"[^>]*>그림으로 보기</a></span>', _rel_box(lc, iid))
    return found and found[1]


def _head(lc, iid):
    return re.search(r'<div class="(ish[^"]*)">', _rel_box(lc, iid))[1]


def _done(conn, title="x", **cols):
    return _issue(conn, title, state="done", **cols)


def _with_neighbours(conn, n):
    """끝난 가운데 이슈와 끝난 이웃 `n`(위 하나 + 달린 이슈)."""
    up = _done(conn) if n else None
    me = _done(conn, parent_id=up)
    for _ in range(max(0, n - 1)):
        _done(conn, req_id=me)
    return me


@pytest.mark.parametrize("least, shown", [("0", {0, 1, 3, 6}), ("1", {1, 3, 6}), ("3", {3, 6}), ("6", {6})])
def test_entry_follows_each_choice_of_the_setting(conn, lc, least, shown):
    defaults.put(conn, "around.entry_min", least)
    issues_with = {n: _with_neighbours(conn, n) for n in (0, 1, 3, 6)}
    for n, iid in issues_with.items():
        assert (_entry(lc, iid) is not None) == (n in shown), (least, n)


def test_entry_comes_with_three_neighbours_or_unfinished_work_by_default(conn, lc):
    assert defaults.get(conn, "around.entry_min") == "3"
    few = _with_neighbours(conn, 2)
    assert _entry(lc, few) is None
    _issue(conn, parent_id=few)                  # 남은 일
    assert _entry(lc, few) == f"/issues/{few}/around"
    box = _rel_box(lc, few)
    assert "이 이슈가 어디서 나왔고 무엇이 남았는지 그림으로 본다" in box


def test_entry_in_a_box_without_relations_shows_the_head_only_when_the_link_stands(conn, lc):
    alone = _done(conn)
    assert _head(lc, alone) == "ish vh" and _entry(lc, alone) is None
    defaults.put(conn, "around.entry_min", "0")
    assert _head(lc, alone) == "ish" and _entry(lc, alone) == f"/issues/{alone}/around"
    assert "관계 만들기" in _rel_box(lc, alone)


def test_entry_is_absent_on_a_chat_and_an_idea(conn, lc):
    defaults.put(conn, "around.entry_min", "0")
    for kind in (tracker.CHAT_KIND, "idea"):
        iid = _issue(conn, "창", kind=kind)
        code, page = lc.get(f"/issues/{iid}")
        assert code == 200 and 'class="ar-go"' not in page, kind


def test_entry_follows_the_base_path(conn, relay_srv):
    me = _with_neighbours(conn, 3)
    status, _h, body = relay_request(relay_srv, "GET", f"/issues/{me}")
    assert status == 200 and f'href="{RELAY_PREFIX}/issues/{me}/around"' in body.decode()


def test_issue_page_stands_when_the_entry_cannot_be_judged(conn, lc, monkeypatch, capsys):
    me = _with_neighbours(conn, 6)

    def broken(*_a):
        raise OSError("디스크")

    monkeypatch.setattr(issuegraph, "worth", broken)
    assert _entry(lc, me) is None and "관계 고치기" in _rel_box(lc, me)
    assert "디스크" in capsys.readouterr().err


def test_entry_setting_stands_after_the_open_in_choice(conn):
    ids = [s.key for s in defaults.SPECS if s.group == "ui"]
    assert ids.index("around.entry_min") == ids.index("issues.open_in") + 1
    assert [label for _v, label in defaults.spec("around.entry_min").options] == [
        "늘", "이어진 이슈가 하나라도 있으면", "셋 이상이거나 남은 일이 있으면", "여섯 이상이거나 남은 일이 있으면"]


# ── 한 번 읽은 그림 ──────────────────────────────────────────────────

class _Loads:
    """`issuegraph.load` 를 세는 대역 — `hold` 를 주면 그동안 첫 읽기가 안 끝난다."""

    def __init__(self, monkeypatch, hold=None):
        self.count, self.hold, self.started = 0, hold, threading.Event()
        self.real = issuegraph.load
        monkeypatch.setattr(issuegraph, "load", self)

    def __call__(self, conn):
        self.count += 1
        self.started.set()
        if self.hold is not None:
            assert self.hold.wait(10)
        return self.real(conn)


def test_requests_arriving_together_share_one_load(conn, monkeypatch):
    me = _issue(conn)
    release = threading.Event()
    loads = _Loads(monkeypatch, hold=release)
    got = []
    threads = [threading.Thread(target=lambda: got.append(around_page.reply(me))) for _ in range(2)]
    threads[0].start()
    assert loads.started.wait(10)
    threads[1].start()
    release.set()
    for t in threads:
        t.join(10)
    assert loads.count == 1 and [g["id"] for g in got] == [me, me]


def test_the_graph_is_loaded_again_after_three_seconds(conn, monkeypatch):
    me = _issue(conn)
    now = [100.0]
    monkeypatch.setattr(around_page, "clock", lambda: now[0])
    loads = _Loads(monkeypatch)
    around_page.reply(me)
    now[0] += 2.9
    around_page.find_reply("x")
    assert loads.count == 1
    now[0] += 0.2
    around_page.reply(me)
    assert loads.count == 2


def test_a_failed_load_is_not_kept(conn, monkeypatch):
    me = _issue(conn)
    real = issuegraph.load
    calls = []

    def once_broken(c):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("한 번만")
        return real(c)

    monkeypatch.setattr(issuegraph, "load", once_broken)
    with pytest.raises(OSError):
        around_page.reply(me)
    assert around_page.reply(me)["id"] == me and len(calls) == 2


class _Gate:
    """`around_page._lock` 자리 — 락 앞까지 온 요청을 센다."""

    def __init__(self):
        self.lock, self.arrived = threading.Lock(), threading.Semaphore(0)

    def __enter__(self):
        self.arrived.release()
        self.lock.acquire()

    def __exit__(self, *_exc):
        self.lock.release()


def test_requests_waiting_on_a_failing_load_share_the_failure(conn, monkeypatch):
    me = _issue(conn)
    real, gate, release, calls, got = issuegraph.load, _Gate(), threading.Event(), [], []

    def once_broken(c):
        calls.append(1)
        if len(calls) == 1:
            assert release.wait(10)
            raise OSError("DB 잠김")
        return real(c)

    def ask():
        try:
            got.append(around_page.reply(me))
        except Exception as e:  # noqa: BLE001 — 무엇을 받았는지 잰다
            got.append(str(e))

    monkeypatch.setattr(issuegraph, "load", once_broken)
    monkeypatch.setattr(around_page, "_lock", gate)
    threads = [threading.Thread(target=ask) for _ in range(3)]
    for t in threads:
        t.start()
    for _ in threads:
        assert gate.arrived.acquire(timeout=10)
    release.set()
    for t in threads:
        t.join(10)
    assert len(calls) == 1 and len(got) == 3 and all("DB 잠김" in str(g) for g in got), got
    assert around_page.reply(me)["id"] == me and len(calls) == 2        # 실패 뒤에 온 요청은 새로 읽는다


def test_an_issue_made_after_the_load_is_answered(conn, lc, monkeypatch):
    first = _issue(conn)
    monkeypatch.setattr(around_page, "clock", lambda: 100.0)
    loads = _Loads(monkeypatch)
    around_page.reply(first)
    for path in ("/issues/{}/around", "/issues/{}/around.json"):
        new = _issue(conn, "방금 난 것")
        code, _body = lc.get(path.format(new))
        assert code == 200, path
    assert loads.count == 3


def test_numbers_that_do_not_exist_do_not_reload(conn, monkeypatch):
    me, idea = _issue(conn), _issue(conn, "조각", kind="idea")
    monkeypatch.setattr(around_page, "clock", lambda: 100.0)
    loads = _Loads(monkeypatch)
    around_page.reply(me)
    for iid in (99999, 88888, 99999, idea, 0, 10**30):
        assert around_page.reply(iid) is None, iid
    assert loads.count == 1


def test_requests_for_the_same_new_issue_share_one_reload(conn, monkeypatch):
    first = _issue(conn)
    monkeypatch.setattr(around_page, "clock", lambda: 100.0)
    loads = _Loads(monkeypatch)
    around_page.reply(first)
    new = _issue(conn)
    real, both, got = around_page._exists, threading.Barrier(2, timeout=10), []

    def together(iid):                      # 둘 다 옛 그림에서 못 찾은 뒤에 새로 읽게 한다
        found = real(iid)
        both.wait()
        return found

    monkeypatch.setattr(around_page, "_exists", together)
    threads = [threading.Thread(target=lambda: got.append(around_page.reply(new))) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert [g["id"] for g in got] == [new, new] and loads.count == 2
