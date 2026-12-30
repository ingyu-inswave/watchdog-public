"""새 이슈 창의 셋째 채운 갈래 `seed=`(이슈 #20856 설계 4.2)와 이슈 상세의 「온 곳」(4.3). 제공자는 가짜다."""
import threading
import time

import pytest

import issues
import newissue
import plugin_registry
import tracker

from test_newissue_2344 import no_launch  # noqa: F401 — 픽스처를 다시 쓴다

REF = "u-20261230-091500-ab-0123456789,u-20261230-091500-ab-abcdef0123"
TEXT = "폰 불편\n## 제목이 <잘린다>\n두 줄까지"


class Fake:
    def __init__(self):
        self.filed = {}             # ref → 이슈 번호
        self.asked, self.items = [], []
        self.delay = 0.0
        self.got = {"text": TEXT, "line": "정리한 것 2건을 이슈 하나로", "n": 2}

    def fill(self, ref):
        self.asked.append(ref)
        time.sleep(self.delay)
        if ref in self.filed:
            return {"why": f"이미 이슈 #{self.filed[ref]} 로 만들었다", "issue": self.filed[ref]}
        return dict(self.got)

    def made(self, ref, iid):
        self.filed[ref] = iid

    def origin(self, iid):
        return list(self.items)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setitem(plugin_registry.PROVIDERS, "issue_seed", f)
    return f


@pytest.fixture
def none(monkeypatch):
    monkeypatch.delitem(plugin_registry.PROVIDERS, "issue_seed", raising=False)


def _frag(**kw):
    return newissue.frag("TOK", {k: [v] for k, v in kw.items()})


def _post(text=TEXT, seed=REF, **kw):
    fields = {"fmt": ["json"], "back": ["/thoughts"], "text": [text], "seed": [seed],
              **{k: [v] for k, v in kw.items()}}
    return newissue.handle_post(fields, [])[:2]


def _count(conn):
    return conn.execute("SELECT COUNT(*) FROM issue_task").fetchone()[0]


# ── 조각 ───────────────────────────────────────────────────────────────────

def test_조각이_채워진다(fake):
    code, html = _frag(back="/thoughts", seed=REF)
    assert code == 200 and fake.asked == [REF]
    assert f'data-ni-preset="seed/{REF}"' in html and f'name="seed" value="{REF}"' in html
    assert "## 제목이 &lt;잘린다&gt;" in html and "<잘린다>" not in html and "제목: 폰 불편" in html
    line = html[html.index('<p class="ni-seed" data-ni-from>'):]
    line = line[:line.index("</p>")]
    assert "정리한 것 2건을 이슈 하나로" in line
    assert 'type="button"' in line and "data-ni-each" in line and "따로 만들기" in line
    assert 'data-ni-act="refine"' not in html and "data-ni-where" not in html and "다듬어 담기" not in html
    assert 'data-ni-act="toclaude"' in html and 'data-ni-act="launch"' in html and "data-ni-then" not in html


def test_하나면_따로_만들기가_없다(fake):
    fake.got = {"text": "하나", "line": "정리한 것에서 왔다", "n": 1}
    html = _frag(back="/thoughts", seed=REF)[1]
    assert "정리한 것에서 왔다" in html and "data-ni-each" not in html


def test_하나씩_만드는_차례를_말한다(fake):
    tracker.setting_set(c := tracker.connect(), "newissue.after_launch", "talk")
    c.close()
    fake.got = {"text": "하나", "line": "정리한 것에서 왔다", "n": 1}
    rest = "u-20261230-091500-ab-1111111111,u-20261230-091500-ab-2222222222"
    html = _frag(back="/thoughts", seed=REF, then=rest, of="3")[1]
    assert f'data-ni-then="{rest}"' in html and "3건을 하나씩 만든다 · 1번째" in html
    assert "띄워도 이 화면에 머문다" in html          # 마지막이 아니면 대화로 안 간다
    last = _frag(back="/thoughts", seed=REF, of="3")[1]
    assert "3건을 하나씩 만든다 · 3번째" in last and "data-ni-then" not in last and "뜨면 대화 면으로 간다" in last


@pytest.mark.parametrize("then, of", [('"><script>', ""), ("a b", "x"), ("a,,b", "0"), ("", "999"), ("", "99")])
def test_틀린_then_과_of_는_버린다(fake, then, of):
    html = _frag(back="/thoughts", seed=REF, then=then, of=of)[1]
    assert "data-ni-then" not in html and "하나씩 만든다" not in html and "<script>" not in html.split("<style>")[0]


def test_씨앗_값은_이스케이프한다(fake):
    html = _frag(back="/thoughts", seed='"><img src=x>')[1]
    assert "<img src=x>" not in html


def test_제공자가_없으면_404(none, conn):
    code, html = _frag(back="/thoughts", seed=REF)
    assert code == 404 and 'role="alert"' in html and "<form" not in html
    code, got = _post()
    assert code == 400 and not got["ok"] and got["why"] and _count(conn) == 0


def test_못_채우면_까닭이다(fake):
    fake.got = {"why": "지웠거나 다시 쓴 글이다", "issue": None}
    code, html = _frag(back="/thoughts", seed=REF)
    assert code == 404 and "지웠거나 다시 쓴 글이다" in html and "<form" not in html
    assert _post()[0] == 400
    fake.filed[REF] = 7
    code, html = _frag(back="/thoughts", seed=REF)
    assert code == 409 and "#7" in html and 'data-filed="7"' in html and "<form" not in html


def test_제공자의_예외는_한_줄이고_글을_안_싣는다(fake, conn, capsys):
    def boom(ref):
        raise RuntimeError("비밀 녹음 글")
    fake.fill = boom
    code, html = _frag(back="/thoughts", seed=REF)
    assert code == 500 and "비밀" not in html
    code, got = _post()
    assert code == 500 and not got["ok"] and "비밀" not in got["why"] and _count(conn) == 0
    assert "비밀" not in capsys.readouterr().err


# ── 담기 ───────────────────────────────────────────────────────────────────

def test_담으면_번호를_돌려준다(fake, conn):
    code, got = _post(text="고친 제목\n고친 본문", where_path="/memos/x", where_title="메모")
    assert code == 200 and got["ok"] and "warn" not in got and got["issue"] == fake.filed[REF]
    row = tracker.get(conn, got["issue"])
    assert (row["title"], row["body"]) == ("고친 제목", "고친 본문")      # 본문은 창의 글뿐이다
    assert "메모" not in (row["tags"] or "")


def test_이미_간_것은_409_와_번호(fake, conn):
    first = _post()[1]["issue"]
    code, got = _post()
    assert code == 409 and not got["ok"] and got["filed"] == first and f"#{first}" in got["why"] and _count(conn) == 1


def test_거절은_이미_간_것이_어느_것인지_말한다(fake, conn):
    a, b = REF.split(",")
    fake.got = {"why": "이미 이슈 #7 로 만든 것이 있다", "issue": 7, "gone": [b]}
    code, html = _frag(back="/thoughts", seed=REF)
    assert code == 409 and f'data-filed="7" data-gone="{b}"' in html
    code, got = _post()
    assert code == 409 and (got["filed"], got["gone"]) == (7, [b])
    fake.got["gone"] = ['"><img src=x>']
    assert "<img" not in _frag(back="/thoughts", seed=REF)[1]
    del fake.got["gone"]
    assert "data-gone" not in _frag(back="/thoughts", seed=REF)[1] and "gone" not in _post()[1]


def test_없는_글의_거절도_어느_것인지_말한다(fake, conn):
    """이슈가 된 것이 아니라 지운 것 — 409 가 아니고, 화면이 그것만 고른 데서 빼도록 목록은 같이 간다."""
    a, b = REF.split(",")
    fake.got = {"why": "지웠거나 다시 써서 없다", "issue": None, "gone": [b]}
    code, html = _frag(back="/thoughts", seed=REF)
    assert code == 404 and f'data-gone="{b}"' in html and "data-filed" not in html
    code, got = _post()
    assert code == 400 and got["gone"] == [b] and "filed" not in got and _count(conn) == 0


def test_창_둘이_함께_담아도_하나다(fake, conn):
    fake.delay = 0.2
    out = []
    threads = [threading.Thread(target=lambda: out.append(_post()[0])) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(out) == [200, 409] and _count(conn) == 1


def test_같은_제목_둘은_이슈가_둘이다(fake, conn):
    a = _post(seed="u-a-1111111111")[1]["issue"]
    b = _post(seed="u-a-2222222222")[1]["issue"]
    assert a != b and _count(conn) == 2
    assert fake.filed == {"u-a-1111111111": a, "u-a-2222222222": b}


def test_씨앗이_없는_담기는_10초_가드가_그대로다(conn):
    fields = {"fmt": ["json"], "back": ["/issues"], "text": ["같은 제목"]}
    a = newissue.handle_post(dict(fields), [])[1]["issue"]
    assert newissue.handle_post(dict(fields), [])[1]["issue"] == a and _count(conn) == 1


def test_표시를_못_적어도_이슈는_남는다(fake, conn, capsys):
    def boom(ref, iid):
        raise OSError("비밀 녹음 글")
    fake.made = boom
    code, got = _post()
    assert code == 200 and got["ok"] and got["warn"] == "이슈는 만들었고 아이디어 쪽 표시만 못 했다"
    assert tracker.get(conn, got["issue"]) is not None and "비밀" not in capsys.readouterr().err


@pytest.mark.parametrize("kw", [{"refine": "1"}, {"factory": "[]"}, {"to": "keeper"}])
def test_다듬어_담기와_함께면_거절(fake, conn, kw):
    code, got = _post(**kw)
    assert code == 400 and not got["ok"] and _count(conn) == 0 and not fake.filed


def test_빈_씨앗은_거절(fake, conn):
    code, got = _post(seed="")
    assert code == 400 and _count(conn) == 0


def test_JS_없는_길도_만들지_않는_답이_있다(fake, conn):
    fake.filed[REF] = 7
    code, body, loc = newissue.handle_post({"text": [TEXT], "seed": [REF]}, [])
    assert code == 409 and "/issues/7" in body and not loc and _count(conn) == 0


# ── 씨앗 없는 창 ───────────────────────────────────────────────────────────

def test_씨앗이_없으면_창이_종전과_같다(monkeypatch):
    monkeypatch.delitem(plugin_registry.PROVIDERS, "issue_seed", raising=False)
    before = (_frag(back="/merge"), newissue.sheet("TOK", "/issues", {}), newissue.sheet("TOK", "/issues", {}, win=True))
    monkeypatch.setitem(plugin_registry.PROVIDERS, "issue_seed", f := Fake())
    after = (_frag(back="/merge"), newissue.sheet("TOK", "/issues", {}), newissue.sheet("TOK", "/issues", {}, win=True))
    assert before == after and not f.asked
    for mark in ("ni-seed", "data-ni-then", 'name="seed"', "data-ni-each"):
        assert mark not in before[0][1], mark


# ── 온 곳 ──────────────────────────────────────────────────────────────────

def test_이슈_상세에_온_곳이_선다(fake, conn):
    iid = tracker.create(conn, "온 곳", size="S")
    row = tracker.get(conn, iid)
    bare = issues._src_frag(row)
    assert "온 곳" not in bare
    fake.items = [{"label": "폰 <불편>", "href": "/memos/20261230-091500-ab"}, {"label": "지운 녹음", "href": ""}]
    got = issues._src_frag(row)
    assert got == bare + (' · 온 곳 <a href="/memos/20261230-091500-ab">폰 &lt;불편&gt;</a> · 지운 녹음')
    page = issues.render_issue_detail("TOK", iid)
    assert "온 곳 <a" in str(page)


def test_온_곳은_제공자가_없거나_죽으면_없다(fake, conn, capsys, monkeypatch):
    row = tracker.get(conn, tracker.create(conn, "온 곳", size="S"))
    bare = issues._src_frag(row)

    def boom(iid):
        raise RuntimeError("비밀 녹음 글")
    fake.origin = boom
    assert issues._src_frag(row) == bare and "비밀" not in capsys.readouterr().err
    fake.origin = lambda iid: [{"label": "x"}]                    # 꼴이 틀려도 쪽은 선다
    assert issues._src_frag(row) == bare
    monkeypatch.delitem(plugin_registry.PROVIDERS, "issue_seed")
    assert issues._src_frag(row) == bare


def test_상세_한_장에_온_곳은_한_번_읽는다(fake, conn):
    iid = tracker.create(conn, "온 곳", size="S")
    fake.items = [{"label": "메모", "href": "/memos/20261230-091500-ab"}]
    asked = []
    fake.origin = lambda n: asked.append(n) or list(fake.items)
    page = str(issues.render_issue_detail("TOK", iid))
    assert asked == [iid] and page.count("온 곳 <a") == 2       # 머리의 ⋯ 안과 기록의 등록 줄
