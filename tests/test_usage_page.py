"""usage_page — 토큰 사용량 화면 `/usage`(이슈 #20436 판 3 작업 3).

작은 가짜 DB 로만 잰다. 화면의 큰 수는 `usagecalc.report` 와 맞아야 하고, 모르는 값은 0 이 아니라 까닭이 선다.
지금은 2026-12-15 17:26, 공장값 기간은 12-09 부터다(앞 기간은 12-02 부터). out 100만이면 opus 20달러, sonnet 10달러다."""
import json
import datetime as dt
import html as html_
import re

import pytest

import config
import console
import defaults
import desk
import pace
import plugin_registry
import stages
import tracker
import ui
import usage_page as up
import usagecalc as uc
import usagescan
import usageshare
import usagewin
import view
from helpers import LiveConsole
from test_usagecalc import M, ODD, SONNET, issue, old_row, sess, use
from test_pace import sample, write_log
from test_usagecalc import u  # noqa: F401 — 가짜 사용량 DB
from test_usagewin import NOW, acct, at, epoch, log, make_issue, publish

NOW7 = ("2026-12-09T00", "2026-12-15T18")
IN, BEFORE = "2026-12-14T09", "2026-12-07T09"                          # 이번 7일과 앞 7일의 한 칸


@pytest.fixture
def show(u, conn, monkeypatch):  # noqa: F811
    """질의 → 본문 HTML. 화면이 실제로 여는 길(`usagewin.open_book`)을 지난다."""
    monkeypatch.setattr(config, "USAGE_DB_PATH", u.execute("PRAGMA database_list").fetchone()[2])
    monkeypatch.setattr(usagewin, "_now", lambda: NOW)
    u.execute("UPDATE meta SET v = '2026-12-15T16:50:00' WHERE k = 'scanned_at'")
    usagewin.clear_cache()

    def go(**q):
        u.commit()
        conn.commit()
        usagewin.clear_cache()
        code, html = up.render_page({k: [str(v)] for k, v in q.items()})
        assert code == 200
        return html.split('<div class="us">', 1)[1]
    yield go
    usagewin.clear_cache()


def text(html):
    return re.sub(r"\s+", " ", html_.unescape(re.sub(r"<[^>]+>", " ", html)))


def hrefs(html):
    return [html_.unescape(x) for x in re.findall(r'href="([^"]*)"', html.split("</main>")[0])]


def big(html):
    return re.search(r'class="us-big">환산 ([^<]*)<', html)[1]


def report(u, conn, issues=(), span=NOW7):  # noqa: F811
    return uc.report(u, conn, *span, issues=issues)


# ── 큰 수가 리포트와 같다 ────────────────────────────────

def crowd(u, conn):  # noqa: F811
    """이슈 둘과 이슈 없는 세션 하나 — 주 세션과 하위, 모델 둘, 긴 맥락, 머지 수리."""
    a = make_issue(conn, "c0000001", "큰 일", created="2026-12-14T08:00:00", launch_by="")
    sess(conn, a, "c0000002", created="2026-12-14T10:00:00", origin="repair")
    b = make_issue(conn, "c0000003", "작은 일", created="2026-12-13T08:00:00")
    use(u, "c0000001", hour=IN, band=2, out=3 * M, cr=M)
    use(u, "c0000001", agent="x", hour=IN, band=3, out=2 * M)
    use(u, "c0000002", hour=IN)
    use(u, "c0000003", hour="2026-12-13T09", model=SONNET)
    use(u, "c0000009", hour=IN, entry="sdk-cli", model=SONNET)
    return a, b


def test_세_탭과_상세의_큰_수가_리포트와_같다(show, u, conn):
    a, _b = crowd(u, conn)
    got = report(u, conn, (a,))
    whole = up.usd(got["total"]["usd"])
    assert whole == "$140"
    assert big(show()) == whole and big(show(tab="split")) == whole
    impl = next(x for x in got["axes"]["역할"] if x["name"] == "구현")
    assert big(show(tab="split", by="role", pick="구현")) == up.usd(impl["usd"]) == "$40"
    cut = text(show(tab="cut"))
    assert "맥락 20만을 넘긴 주 세션 $60" in cut and "맥락 20만을 넘긴 하위 에이전트 $40" in cut
    use_ = got["picked"][0]["use"]
    detail = text(show(issue=a))
    assert f'최근 7일 환산 {up.usd2(use_["total"]["usd"])}' in detail and f'머지 수리 {up.usd2(use_["repair_sum"]["usd"])} 1번' in detail
    assert f'한 회차 {up.usd2(use_["rounds_sum"]["usd"] / use_["rounds"])}' in detail


def test_상세의_전체는_처음부터의_합이고_7일_상세가_그리로_보낸다(show, u, conn):
    a = make_issue(conn, "c0000001", "오래된 일", created="2026-11-01T08:00:00")
    use(u, "c0000001", hour="2026-11-02T09")
    use(u, "c0000001", hour=IN)
    seven = show(issue=a)
    assert "최근 7일 환산 $20.00" in text(seven) and "처음부터 합치면 1회차에 $40.00 다." in text(seven)
    assert f"/usage?issue={a}&days=all" in hrefs(seven)
    assert "전체 환산 $40.00" in text(show(issue=a, days="all"))


# ── 앞 기간과 견주기 ─────────────────────────────────────

@pytest.mark.parametrize("before, now, said", [
    (1, 2, "앞 7일 $20보다 $20(100%) 늘었다"), (2, 1, "앞 7일 $40보다 $20(50%) 줄었다"), (2, 2, "앞 7일 $40과 비슷하다"),
])
def test_늘었다_줄었다_비슷하다(show, u, conn, before, now, said):
    make_issue(conn, "c0000001", created="2026-12-07T08:00:00")
    make_issue(conn, "c0000002", created="2026-12-14T08:00:00")
    use(u, "c0000001", hour=BEFORE, out=before * M)
    use(u, "c0000002", hour=IN, out=now * M)
    assert said in text(show())


def test_늘어난_까닭은_가장_큰_몫을_말하고_넷을_펼친다(show, u, conn):
    make_issue(conn, "c0000001", created="2026-12-07T08:00:00")
    use(u, "c0000001", hour=BEFORE)
    for bg in ("c0000002", "c0000003", "c0000004"):
        make_issue(conn, bg, created="2026-12-14T08:00:00")
        use(u, bg, hour=IN)
    got = text(show())
    assert "가장 큰 까닭은 이슈 수다. 1개에서 3개로 늘었고 그 몫이 $40다." in got
    assert "늘어난 까닭 나눠 보기" in got and "앞 7일과의 차이 +$40" in got


def test_앞_기간이_비었거나_못_센_것이_많으면_견주지_않는다(show, u, conn):
    make_issue(conn, "c0000002", created="2026-12-14T08:00:00")
    use(u, "c0000002", hour=IN)
    assert "앞 7일에는 센 것이 없어 견주지 않는다." in text(show())
    make_issue(conn, "c0000001", created="2026-12-07T08:00:00")
    make_issue(conn, "c0000003", created="2026-12-07T08:00:00")                        # 기록이 없다
    use(u, "c0000001", hour=BEFORE)
    assert "앞 7일은 2회차 가운데 1회차의 기록이 없어 견주지 않는다." in text(show())


def test_앞_기간이_단가_모르는_모델뿐이면_견주지_않는다(show, u, conn):
    make_issue(conn, "c0000001", created="2026-12-07T08:00:00")
    make_issue(conn, "c0000002", created="2026-12-14T08:00:00")
    use(u, "c0000001", hour=BEFORE, model=ODD)
    use(u, "c0000002", hour=IN)
    got = text(show())
    assert "앞 7일에 쓴 모델의 단가를 몰라 견주지 않는다." in got and "비슷하다" not in got


# ── 묵음·센 적 없음·빈 기간·단가 모름·못 센 회차(Review Focus 1) ──

def test_세_시간이_넘으면_묵은_자료라고_알린다(show, u, conn):
    crowd(u, conn)
    assert "자료다." not in text(show())
    u.execute("UPDATE meta SET v = '2026-12-15T14:26:00' WHERE k = 'scanned_at'")
    got = show()
    assert "3시간 전 자료다. 오늘 14시 26분 뒤에 쓴 것은 빠져 있다." in text(got) and "/batch" in hrefs(got)


def test_못_읽은_기록과_덜_끝난_셈을_따로_알린다(show, u, conn):
    crowd(u, conn)
    u.execute("INSERT OR REPLACE INTO meta(k, v) VALUES ('errors', '2'), ('partial', '1')")
    got = text(show())
    assert "대화 기록 2개를 못 읽었다." in got and "지난번 셈이 시간 안에 못 끝났다." in got


def test_한_번도_안_모았으면_0이_아니라_그렇게_적는다(show, u, conn, monkeypatch, tmp_path):
    u.execute("DELETE FROM meta")
    assert "아직 한 번도 세지 않았다" in text(show())
    monkeypatch.setattr(config, "USAGE_DB_PATH", str(tmp_path / "none.db"))
    for q in ({}, {"tab": "cut"}, {"tab": "split"}, {"issue": 1}):
        got = text(show(**q))
        assert "아직 한 번도 세지 않았다" in got and "$" not in got
    monkeypatch.setattr(usagewin, "scan_running", lambda: True)
    assert "지금 처음으로 세고 있다" in text(show())


def test_자료를_못_열면_까닭을_적는다(show, monkeypatch, tmp_path):
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"not a database" * 200)
    monkeypatch.setattr(config, "USAGE_DB_PATH", str(bad))
    assert "모아 둔 자료를 못 열었다" in text(show())


def test_빈_기간은_쓴_것이_없다고_적고_30일로_보낸다(show, u, conn):
    make_issue(conn, "c0000001", created="2026-11-20T08:00:00")
    use(u, "c0000001", hour="2026-11-20T09")
    for q in ({}, {"tab": "cut"}, {"tab": "split"}):
        got = show(**q)
        assert "최근 7일에는 쓴 것이 없다" in text(got) and "$" not in text(got)
        assert any("days=30" in h for h in hrefs(got))
    assert big(show(days=30)) == "$20"


def test_단가_모르는_모델만_쓴_기간은_0달러가_아니다(show, u, conn):
    a = make_issue(conn, "c0000001", "모를 일", created="2026-12-14T08:00:00")
    use(u, "c0000001", hour=IN, model=ODD)
    use(u, "c0000001", hour=IN, model=ODD, agent="x")
    for q in ({}, {"tab": "split"}, {"tab": "split", "by": "model"}, {"tab": "cut"}, {"issue": a}, {"tab": "split", "by": "day"}):
        got = text(show(**q))
        assert "gpt-9의 단가를 모른다." in got, q
        assert not re.search(r"\$0(?!\.\d*[1-9])", got), (q, got)
    assert big(show()) == "단가 모름"


def test_단가를_아는_몫이_섞이면_이상을_붙인다(show, u, conn):
    a = make_issue(conn, "c0000001", created="2026-12-14T08:00:00")
    use(u, "c0000001", hour=IN)
    use(u, "c0000001", hour=IN, model=ODD, agent="x")
    assert big(show()) == "$20 이상" and big(show(tab="split")) == "$20 이상"
    assert "최근 7일 환산 $20.00 이상" in text(show(issue=a))


def test_못_센_회차는_수와_까닭을_적는다(show, u, conn):
    a = make_issue(conn, "c0000001", "반쯤 센 일", created="2026-12-14T08:00:00")
    sess(conn, a, "c0000002", created="2026-12-14T09:00:00")
    b = make_issue(conn, "c0000003", "하나도 못 센 일", created="2026-12-14T08:00:00")
    use(u, "c0000001", hour=IN)
    first = text(show())
    assert "못 센 회차 2개가 있어 실제는 이보다 많다." in first and "1회차 × $20 + 못 센 1" in first
    assert big(show()) == "$20 이상" and "센 회차 없음 + 못 센 1" in first
    lost = text(show(issue=b))
    assert "이 기간에 돈 회차 1개를 하나도 못 세어 얼마를 썼는지 모른다." in lost and "$0" not in lost


def test_옛_회차는_하위_수를_지어내지_않는다(show, u, conn):
    a = make_issue(conn, "c0000001", "옛 일", created="2026-12-12T08:00:00")
    usagescan.import_old(u, [old_row("c0000001", at="2026-12-12T10:20:30")])
    got = text(show(issue=a))
    assert "하위 에이전트 $1.50" in got and "하위 1개" not in got and "하위 0개" not in got


# ── 계정(Review Focus 2) ────────────────────────────────

def test_스냅숏이_없으면_계정_카드가_없다(show, u, conn):
    crowd(u, conn)
    got = show()
    assert "계정 주간 한도" not in text(got) and "us-lim" not in got and "us-solo" in got


def test_스냅숏이_낡으면_값_없이_그렇게_적는다(show, u, conn, monkeypatch):
    crowd(u, conn)
    log(monkeypatch, [])
    publish([acct("a", 37, "2026-12-18T00:00:00+09:00", active=True)], ts=epoch(NOW) - 7200)
    got = text(show())
    assert "계정 사용률을 2시간째 못 받았다. 마지막 값은 오늘 15시 것이라 보이지 않는다." in got and "37%" not in got


def test_계정_카드는_모름과_이상과_풀림을_적는다(show, u, conn, monkeypatch):
    crowd(u, conn)
    use(u, "c0000009", hour="2026-12-11T10", entry="sdk-cli")                          # 첫 기록 앞
    log(monkeypatch, [(at("2026-12-13T00:00:00"), "a")])
    publish([acct("a", 40, "2026-12-18T00:00:00+09:00", active=True), acct("b", 100, "2026-12-17T00:00:00+09:00"),
             acct("c", None, None), acct("d", 100, "2026-12-15T17:25:30+09:00")])
    got = text(show())
    assert "이 PC에서 쓴 것 환산 $140 이상" in got and "12-13 00:00 앞은 어느 계정이었는지 적어 두지 않아 모른다." in got
    assert "언제 풀리는지 모른다" in got and "사용률 모름" in got
    assert "12-15(화) 17시에 풀렸다. 새 사용률은 아직 못 받았다" in got
    assert "다른 계정 3개 가운데 1개는 다 썼다. 먼저 풀리는 것은 b, 12-17(목) 0시다." in got     # 이미 풀린 d 는 다 쓴 계정이 아니다
    assert got.count("다 썼다") >= 2


def test_계정_카드는_단가_모르는_몫을_0달러나_낮은_값으로_안_낸다(show, u, conn, monkeypatch):
    """아는 몫만 더하던 계정 몫이 단가 모르는 모델만 쓰면 $0, 섞이면 「이상」 없는 낮은 값이었다(#20436 리뷰)."""
    make_issue(conn, "c0000001", "모를 일", created="2026-12-14T08:00:00")
    use(u, "c0000001", hour=IN, model=ODD)
    log(monkeypatch, [(at("2026-12-13T00:00:00"), "a")])
    publish([acct("a", 40, "2026-12-18T00:00:00+09:00", active=True)])
    got = text(show())
    assert "이 PC에서 쓴 것은 단가 모름" in got and "이 PC에서 쓴 것 환산 $0" not in got
    use(u, "c0000001", hour=IN)
    usagewin.clear_cache()
    got = text(show())
    assert re.search(r"이 PC에서 쓴 것 환산 \$[\d,]+ 이상", got), got


def test_폰_계정_접이는_숨은_h2_를_먼저_둬_제목_차례가_안_건너뛴다(show, u, conn, monkeypatch):
    """접근성 트리(라이브 하네스 a11y 390): 접이엔 카드 제목 h2 가 없어 계정 이름 h3 이 h1 바로 아래로 떨어졌다."""
    crowd(u, conn)
    log(monkeypatch, [])
    publish([acct("a", 40, "2026-12-18T00:00:00+09:00", active=True)])
    got = show()
    fold = got.split('<details class="us-fold">', 1)[1].split("</details>", 1)[0]
    levels = re.findall(r"<h([1-6])[ >]", fold)
    assert levels[:2] == ["2", "3"] and 'class="us-vh">계정 주간 한도</h2>' in fold
    wide = got.split('aria-labelledby="us-lmh"', 1)[1].split("</section>", 1)[0]
    assert wide.count("<h2") == 1                       # 넓은 카드는 제 h2 가 이미 있다 — 숨은 것은 접이에만


def test_상세의_되돌아가기_줄은_오른쪽으로_삐져나오지_않는다():
    """라이브 하네스 matrix 1280·768: 줄 꼴(.us-row 의 width:100%+16px)을 빌린 되돌아가기가 .us 폭보다 8px 넓었다."""
    assert ".us-back.us-row{display:inline-flex;gap:2px;width:fit-content;max-width:100%;" in ui.USAGE_CSS     # 줄 꼴의 격자가 화살표와 글을 두 칸으로 가르지 않게


# ── 주소(Review Focus 3·4) ──────────────────────────────

def test_엉뚱한_값은_공장값으로_떨어지고_글자는_이스케이프된다(show, u, conn):
    crowd(u, conn)
    plain = show()
    for q in ({"days": 999}, {"issue": "abc"}, {"tab": "<b>"}, {"days": "all"}, {"issue": "٣"}, {"issue": "9" * 40}, {"n": "7"}):
        assert show(**q) == plain, q
    assert show(tab="split", by="<i>") == show(tab="split")
    bad = show(tab="split", by="role", pick="<script>alert(1)</script>")
    assert "<script>alert(1)" not in bad and "「&lt;script&gt;alert(1)&lt;/script&gt;」에 쓴 것이 없다" in bad
    assert show(tab="split", by="day", pick="<script>") == show(tab="split", by="day")
    assert "#999999 이슈가 없다" in text(show(issue=999999))


def test_제목과_모델_이름도_이스케이프된다(show, u, conn):
    a = make_issue(conn, "c0000001", "<img src=x onerror=1>", created="2026-12-14T08:00:00")
    use(u, "c0000001", hour=IN, model="<u>m", effort="<s>e")
    for q in ({}, {"issue": a}, {"tab": "split", "by": "effort"}, {"tab": "split", "by": "model"}):
        got = show(**q)
        assert "<img" not in got and "<u>m" not in got and "<s>e" not in got


def test_설정_기본값이_첫_기간이고_그_값일_때만_주소에서_뺀다(show, u, conn):
    crowd(u, conn)
    assert "최근 7일에 쓴 양" in text(show())
    per = {"7일": None, "14일": "14", "30일": "30"}

    def links(html):
        bar = re.search(r'aria-label="기간">(.*?)</div>', html)[1]
        return {t: (re.search(r"days=(\d+)", h) or [None, None])[1] for h, t in re.findall(r'href="([^"]*)"[^>]*>([^<]*)<', bar)}
    assert links(show()) == per
    tracker.setting_set(conn, "usage.period", "14")
    got = show()
    assert "최근 14일에 쓴 양" in text(got) and links(got) == {"7일": "7", "14일": None, "30일": "30"}
    seven = show(days=7)
    assert "최근 7일에 쓴 양" in text(seven)
    assert all("days=7" in h for h in hrefs(seven) if h.startswith("/usage") and "days=14" not in h and "days=30" not in h
               and h not in ("/usage",))


def test_상세는_온_자리로_그_줄에_돌아간다(show, u, conn):
    a, _b = crowd(u, conn)
    start = show(tab="split", by="role", pick="구현", days=14)
    assert f'id="i{a}"' in start
    link = next(h for h in hrefs(start) if f"issue={a}" in h)
    q = dict(x.split("=") for x in link.partition("?")[2].split("&"))
    assert (q["tab"], q["by"], q["days"]) == ("split", "role", "14")
    back = re.search(r'class="us-back us-row" href="([^"]*)"', show(issue=a, tab="split", by="role", pick="구현", days=14))[1]
    assert html_.unescape(back).endswith(f"days=14#i{a}") and "tab=split" in back and "issue=" not in back


def test_되돌아가는_곳은_계정_메뉴가_있으면_그_칸_없으면_대시보드(monkeypatch):
    rows = [("/issues", "이슈", "a"), ("/dashboard", "대시보드", "b")]
    monkeypatch.setattr(desk, "menu_rows", lambda: list(rows))
    assert up.home() == ("/dashboard", "대시보드")
    rows.append(("/infra/claude", "Claude 계정", "c"))
    assert up.home() == ("/infra/claude", "Claude 계정")
    assert stages.of(up.PATH, desk.menu_rows()).parent == "/infra/claude"     # 폰 뒤로 단추도 같은 규칙


def test_폰_뒤로_단추는_목록이면_부모_상세면_온_목록의_그_줄이고_본문_링크는_감춘다(show, u, conn):
    a, _b = crowd(u, conn)
    parent, name = up.home()
    show()                                                             # 자료 자리·센 때를 맞춘다
    ui.set_request_path(up.PATH)
    try:
        top = up.render_page({"issue": [str(a)], "tab": ["split"], "days": ["14"]})[1]
    finally:
        ui.set_request_path(None)
    back = re.search(r'class="stg-back" href="([^"]*)"', top)[1]
    assert html_.unescape(back) == f"/usage?tab=split&days=14#i{a}"
    ui.set_request_path(up.PATH)
    try:
        plain = up.render_page({"days": ["14"]})[1]
    finally:
        ui.set_request_path(None)
    assert re.search(r'class="stg-back" href="([^"]*)"', plain)[1] == parent
    assert f'aria-label="뒤로 — {name}"' in plain
    css = ui.USAGE_CSS
    assert "@media (max-width:1179px) and (pointer:coarse){body:has(.top>.stg-back) .us-back{display:none}}" in css
    assert "body.stage .us-back:not(.us-row){display:none}" in css


def test_옛_주소는_질의_없이_넘기고_새_주소는_200이다(show, u, conn):
    crowd(u, conn)
    u.commit()
    with LiveConsole() as live:
        code, where, _ = live.get_raw("/ai/usage?days=30&p=claude")
        assert (code, where) == (302, "/usage")
        code, html = live.get("/usage?tab=cut&days=14")
    assert code == 200 and "줄일 곳" in html and "최근 14일" in html
    assert console.ABSORBED["/ai/usage"] == up.PATH


# ── 판단 문서의 문구와 값 고르기 ─────────────────────────

def test_controller_가_고친_문구가_선다(show, u, conn):
    a = make_issue(conn, "c0000010", "많이 돈 일", created="2026-12-14T08:00:00")
    for i in range(10):
        if i:
            sess(conn, a, f"c000001{i}", created=f"2026-12-14T08:{i:02d}:00")
        use(u, f"c000001{i}", hour=IN, band=2)
    cut = text(show(tab="cut"))
    assert "아직 열려 있고 10회차 이상 돈 이슈 1개" in cut and "넘긴 이슈" not in cut
    detail = text(show(issue=a))
    assert "맥락 20만을 넘긴 요청에 100%를 썼다" in detail and "요청이 100%다" not in detail
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (a,))
    done = text(show(issue=a))
    assert "완료한 이슈라 지금 줄일 것은 없다." in done and "지금 설정" not in done
    assert "회차 이상 돈 이슈" not in text(show(tab="cut"))


def test_줄일_곳은_지금_설정_값과_그_설정으로_가는_길을_단다(show, u, conn):
    crowd(u, conn)
    got = show(tab="cut")
    assert "/settings#sec-g-launch" in hrefs(got) and "/settings#sec-g-subctx" in hrefs(got)
    assert "지금 설정 250k 토큰" in text(got)


def test_가르기는_값마다_줄이고_누르면_그_값의_이슈가_선다(show, u, conn):
    a, b = crowd(u, conn)
    got = text(show(tab="split", by="model"))
    assert "모델로 가르기" in got and re.search(r"opus \$120 86%", got)
    picked = show(tab="split", by="model", pick="sonnet")
    assert f'id="i{b}"' in picked and f'id="i{a}"' not in picked
    assert "이슈 없이 쓴 것 $10" in text(picked) and "합계 $20" in text(picked)
    assert "필터 풀기" in picked


def test_목록은_10개이고_50개까지_펼친다(show, u, conn):
    for i in range(12):
        bg = f"c00001{i:02d}"
        make_issue(conn, bg, f"일 {i}", created="2026-12-14T08:00:00")
        use(u, bg, hour=IN)
    got = show()
    assert got.count('<li id="i') == 10 and "그 밖 이슈 2개" in text(got) and "위 12개까지 보기" in text(got)
    more = show(n=50)
    assert more.count('<li id="i') == 12 and "위 10개만 보기" in text(more) and "그 밖 이슈" not in text(more)


def test_보는_저장소는_거르지_않고_그_몫으로_가는_길만_둔다(show, u, conn, monkeypatch):
    crowd(u, conn)
    whole = big(show())
    monkeypatch.setattr(ui, "shown_scope", lambda: "claude")
    got = show()
    assert big(got) == whole and "몫만 보기" in text(got)
    assert any("by=repo" in h and "pick=claude" in h for h in hrefs(got))


# ── 글자 ────────────────────────────────────────────────

def test_금액과_조사():
    assert [up.usd(x) for x in (0, .2, -.2, 1234.6, -12)] == ["$0", "$1 밑", "$1 밑", "$1,235", "−$12"]
    assert [x + up.ro(x) for x in ("모델", "effort", "누구 몫", "맥락 길이", "2481", "260", "36")] == [
        "모델로", "effort로", "누구 몫으로", "맥락 길이로", "2481로", "260으로", "36으로"]
    assert up.josa("구현", "이", "가") == "이" and up.josa("조사", "이", "가") == "가"


# ── 팀 탭(이슈 #20436 판 4 작업 5) ──────────────────────
# 서버는 부르지 않는다 — `usageshare.fetch` 를 대역으로 갈고 받은 기간을 적어 둔다. 지금이 12-15 라 7일 탭의 받기는
# 12-02 부터 12-16 앞까지, 가운데는 12-09 다. 사람 줄의 견줌은 탭과 상관없이 늘 12-09 앞뒤 7일이다(「지난주」, 처분 F12).

COLS = ["login", "date"] + list(usageshare.ROW_KEYS)
REAL_CLOSED = usageshare.closed_reason
BANNED = re.compile(r"가장 많|등수|순위|\d+위\b|평균")
NOTE = "많이 쓴 것과 일을 못한 것은 다르다. 금액순으로 세우거나 사람 사이 평균을 내지 않는다."


def srow(login, date, usd, *, model="claude-opus-5-5", sub=0, repo="edge", issue=None, out=1000, lost=0):
    return [login, date, model, sub, repo, issue, "", 0, 0, 0, out, usd, 1, lost]


def team_body(t1, t2, visibility="senders"):
    """사람 셋 — 나(보냄), 김보라(12-10까지 보냄, 못 센 회차 둘), 박철수(안 보냄). 이번 7일에 둘이 썼고 앞 7일은 나만 있다."""
    rows = [srow("me", "2026-12-14", 20.0, issue=t1), srow("me", "2026-12-14", 10.0, model="claude-sonnet-5-5", sub=1, repo=""),
            srow("me", "2026-12-05", 5.0, issue=t1), srow("bkim", "2026-12-10", 8.0, issue=t2),
            srow("bkim", "2026-12-11", 0.0, model="", out=0, lost=2)]
    people = [{"login": "me", "name": "이인규", "state": "sent", "last": "2026-12-15"},
              {"login": "cpark", "name": "박철수", "state": "none", "last": ""},
              {"login": "bkim", "name": "김보라", "state": "stopped", "last": "2026-12-10"}]
    if visibility == "totals":
        people = []
        for r in rows:
            r[0] = ""
    return {"visibility": visibility, "me": "me", "team": 3, "counted": 2, "counted_before": 1, "people": people,
            "cols": COLS, "rows": rows}


@pytest.fixture
def team(show, conn, monkeypatch):
    """팀 탭 보기 — 보내기 켬, 팀 서버 있음, 답은 `team_body`. `.calls` 는 받은 기간들, `.answer["v"]` 를 갈면 답이 바뀐다."""
    t1 = make_issue(conn, "c0000101", "팀 일 <하나>", created="2026-12-14T08:00:00")
    t2 = t1 + 999                                                       # 내 이슈 DB 에 없는 팀 번호 — 번호만 선다
    tracker.setting_set(conn, usageshare.SETTING, usageshare.SEND)
    monkeypatch.setattr(usageshare, "closed_reason", lambda: "")
    calls, answer = [], {"v": (200, team_body(t1, t2))}

    def fake_fetch(since, mid, until):
        calls.append((since, mid, until))
        return answer["v"]
    monkeypatch.setattr(usageshare, "fetch", fake_fetch)

    def see(**q):
        return show(tab="team", **q)
    see.t1, see.t2, see.calls, see.answer = t1, t2, calls, answer
    return see


def banned(html):
    """금지 말 그물 — 사람 카드 끝 안내 한 문장만 빼고 잰다."""
    return BANNED.findall(text(html).replace(NOTE, ""))


def person(html, name):
    return next(text(li) for li in re.findall(r'<li class="us-pad us-who">.*?</li>', html, re.S) if name in li)


def test_팀_탭은_끝_탭이고_다른_탭에서도_간다(show, u, conn):
    assert up.TABS[-1] == ("team", "팀")
    assert "/usage?tab=team" in hrefs(show())


def test_꺼짐은_서버를_부르지_않고_설정과_지우기로_간다(show, conn, monkeypatch):
    called = []
    monkeypatch.setattr(usageshare, "fetch", lambda *a: called.append(a) or (200, {}))
    monkeypatch.setattr(usageshare, "closed_reason", lambda: called.append("closed") or "")
    got = show(tab="team")
    assert called == []
    said = text(got)
    assert "팀 사용량은 팀 설정에 따라 본다" in said and "공장값은 보낸 사람끼리" in said
    assert "보낸 사람끼리 본다" not in said                                # 팀 설정이 「관리자만」일 수 있다(처분 F13)
    assert "올린다" in said and "안 올린다" in said and "끄면 그날부터 안 올라가고, 올린 것은 지울 수 있다" in said
    assert "/settings#sec-g-ui" in hrefs(got) and "지금 설정 보내지 않음" in said
    assert "/usage?tab=team&clear=1" in hrefs(got)
    assert "익명" not in said and not banned(got)


def test_내_기간이_비어도_팀_칸은_선다(team):
    got = text(team())
    assert "팀이 무엇에 썼나" in got and "쓴 것이 없다" not in got


@pytest.mark.parametrize("case, said", [
    ("unset", "팀 서버에 잇지 않은 관제소다"),
    ("copy", "사본 콘솔이라 팀 서버를 부르지 않는다"),
    ((404, {"error": "not_found"}), "팀 서버가 아직 사용량을 받지 않는 판이다"),
    ((0, {"error": "unreachable", "message": "연결 거절"}), "팀 서버에 닿지 못했다(연결 거절)"),
    ((401, {"error": "no_token"}), "포털 「내 연결 토큰」에서 새로 받는다"),
    ((426, {"error": "too_old"}), "이 관제소의 판이 낮아 팀 서버가 받지 않았다"),
    ((403, {"error": "usage_hidden", "visibility": "totals", "sent": False}), "최근 이틀 안에 보낸 합계가 없다"),
    ((403, {"error": "usage_hidden", "visibility": "admins", "sent": True}), "팀 설정이 「관리자만」이라 관리자만 본다"),
])
def test_닫힌_까닭_여덟_갈래는_200_과_그_글이다(team, monkeypatch, case, said):
    closed = case in ("unset", "copy")
    if closed:
        monkeypatch.setattr(usageshare, "closed_reason", REAL_CLOSED)
        monkeypatch.setattr(usageshare.teamapi, "url", lambda: "" if case == "unset" else "https://team.example")
        monkeypatch.setattr(usageshare.teamapi, "is_copy", lambda db, base=None: True)
    else:
        team.answer["v"] = case
    got = team()                                                        # `show` 가 200 을 잰다
    whole = text(got)
    assert said in whole and "팀이 무엇에 썼나" not in whole and not banned(got)
    assert len(team.calls) == (0 if closed else 1)
    if not closed and case[0] == 403 and case[1]["visibility"] != "admins":
        assert "/batch" in hrefs(got) and "배치 화면에서 「토큰 사용량 팀에 보내기」를 지금 실행한다" in whole
    assert "/settings#sec-g-ui" in hrefs(got) and "/usage?tab=team&clear=1" in hrefs(got)    # 어느 닫힘에도 끄기·지우기(처분 T5-extra)
    assert "보내기 끄기" in whole and "올린 것 지우기" in whole


def test_보낸_사람끼리_설정에서도_이틀_안에_보낸_것이_없다는_갈래다(team):
    team.answer["v"] = (403, {"error": "usage_hidden", "visibility": "senders", "sent": False})
    said = text(team())
    assert "최근 이틀 안에 보낸 합계가 없다" in said and "첫 보내기" not in said    # 주말 뒤 보낸 적 있는 사람에게도 맞는 글


@pytest.mark.parametrize("body", [b"<html>", {"rows": []}, {"cols": COLS, "rows": [[1]], "people": None}, ["x"]])
def test_200_이어도_꼴이_다른_답은_읽지_못했다는_한_장이다(team, body):
    team.answer["v"] = (200, body)
    got = team()                                                        # `show` 가 200 을 잰다
    said = text(got)
    assert "팀 사용량을 못 받았다" in said and "팀 서버 답을 읽지 못했다" in said and "팀이 무엇에 썼나" not in said
    assert "/usage?tab=team&clear=1" in hrefs(got)


def test_보통_본문은_무엇에_썼나가_먼저고_사람은_이름순이다(team):
    got = team()
    said = text(got)
    assert team.calls == [("2026-12-02", "2026-12-09", "2026-12-16")]
    assert said.index("팀이 무엇에 썼나") < said.index("이름순")
    assert "최근 7일 · 3명 중 2명 몫" in said and "환산 $38 이상" in said
    assert "보내지 않은 사람 몫이 빠져 있어 팀 전체 값이 아니다" in said and "못 센 회차 2" in said
    assert "개인 저장소 $10" in said and "edge $28 이상" in said
    assert "모델 opus $28 sonnet $10" in said                             # 못 센 회차는 모델을 몰라 모델 묶음에 없다
    assert f"#{team.t1} 팀 일 <하나> $20" in said and f"#{team.t2} $8" in said
    assert f"/issues/{team.t1}" in hrefs(got) and f"/issues/{team.t2}" in hrefs(got)
    assert "팀 일 &lt;하나&gt;" in got                                   # 내 이슈 DB 의 제목도 이스케이프한다
    assert re.findall(r'<b class="us-name">([^<]*)</b>', got) == ["김보라", "박철수", "나 · 이인규"]
    me, kim, park = person(got, "이인규"), person(got, "김보라"), person(got, "박철수")
    assert "보냄" in me and "최근 7일 $30 · 지난주 $5" in me and f"팀 이슈 위 셋 #{team.t1} $20" in me
    assert "12-10까지 보냄" in kim and "최근 7일 $8 이상 · 지난주는 안 보냄" in kim and f"#{team.t2} $8" in kim
    assert "안 보냄 — 0이라는 뜻이 아니다" in park and "$0" not in park
    assert NOTE in said and not banned(got)
    assert "us-danger" not in got and "us-ok" not in got                 # 사람 칸에 빨강·초록 칠이 없다
    assert "익명" not in said


def test_사람_줄의_견줌은_탭이_14일이어도_지난주다(team):
    got = team(days=14)
    assert team.calls == [("2026-11-18", "2026-12-02", "2026-12-16")]
    assert "최근 14일 · 3명 중 2명 몫" in text(got)
    assert "최근 14일 $35 · 최근 7일 $30 · 지난주 $5" in person(got, "이인규")
    team(days=30)
    assert team.calls[-1] == ("2026-10-17", "2026-11-16", "2026-12-16")


def test_사람_줄의_최근_7일이_비면_14일_30일_탭에서_안_보냄이라_적는다(team):
    body = team_body(team.t1, team.t2)
    body["rows"] = [r for r in body["rows"] if r[0] != "me"] + [srow("me", "2026-12-05", 5.0, issue=team.t1)]
    team.answer["v"] = (200, body)
    for days in (14, 30):
        me = person(team(days=days), "이인규")
        assert f"최근 {days}일 $5 · 최근 7일은 안 보냄 · 지난주 $5" in me


def span_body(t1, t2, visibility="senders"):
    """새 서버 꼴 — 사람마다 첫 날·끝 날과 partial. 나는 두 기간을 다 덮고, 김보라는 12-10 부터만 보냈다."""
    body = team_body(t1, t2, visibility)
    spans = {"me": ("2026-11-20", "2026-12-15"), "bkim": ("2026-12-10", "2026-12-11"), "cpark": ("", "")}
    for p in body["people"]:
        p["first_day"], p["last_day"] = spans[p["login"]]
    body["partial"], body["partial_before"] = 1, 0
    return body


def test_기간을_다_보내지_않은_사람은_이상과_며칠치만이고_합계에도_적는다(team):
    team.answer["v"] = (200, span_body(team.t1, team.t2))
    got = team()
    said = text(got)
    assert "보낸 사람 가운데 1명은 최근 7일 가운데 며칠만 보내서 그 몫이 일부다 — 팀 전체 값이 아니다" in said
    assert "환산 $38 이상" in said
    kim, me = person(got, "김보라"), person(got, "이인규")
    assert "최근 7일 $8 이상 · 2일치만 보냄 · 지난주는 안 보냄" in kim     # 12-10 ~ 12-11, 끝이 12-14 앞이라 끝도 비었다
    assert "일치" not in me and "이상" not in me
    got = team(days=14)
    kim = person(got, "김보라")
    assert "최근 14일 $8 이상 · 2일치만 보냄 · 최근 7일 $8 이상(2일치) · 지난주는 안 보냄" in kim


def test_다_덮었으면_며칠치_글도_partial_글도_없다(team):
    body = span_body(team.t1, team.t2)
    body["people"][2]["first_day"], body["people"][2]["last_day"] = "2026-11-20", "2026-12-14"
    body["partial"] = 0
    team.answer["v"] = (200, body)
    said = text(team())
    assert "며칠만" not in said and "일치" not in said


def test_합계만은_서버_partial_로_합계_글을_단다(team):
    body = span_body(team.t1, team.t2, "totals")
    team.answer["v"] = (200, body)
    said = text(team())
    assert "보낸 사람 가운데 1명은 최근 7일 가운데 며칠만 보내서" in said and "환산 $38 이상" in said


def test_옛_서버_본문은_며칠치를_지어내지_않는다(team):
    said = text(team())                                                  # team_body 는 first_day·partial 이 없는 옛 꼴
    assert "며칠만" not in said and "일치" not in said


def test_합계만이면_사람별로_나누지_않는다(team):
    team.answer["v"] = (200, team_body(team.t1, team.t2, "totals"))
    got = team()
    said = text(got)
    assert "팀 설정이 「합계만」이라 사람별로 나누지 않는다" in said
    assert "이인규" not in said and "김보라" not in said and "환산 $38 이상" in said
    assert "/usage?tab=team&clear=1" in hrefs(got) and not banned(got)


def test_키보드_차례는_탭_기간_첫_카드_사람_지우기다(team):
    got = re.sub(r'<section class="card us-card us-pc".*?</section>', "", team(), flags=re.S)       # 띠(판 2 에서 설정 링크가 선다)는 따로 잰다
    kinds = []
    for h in hrefs(got):
        kind = ("clear" if "clear=1" in h else "usage" if h.startswith("/usage") else "issue" if h.startswith("/issues/")
                else "setting" if h.startswith("/settings") else "other")
        if kind != "other" and (not kinds or kinds[-1] != kind):          # 되돌아가기와 셸 링크는 뺀다
            kinds.append(kind)
    assert kinds == ["usage", "issue", "setting", "clear"]               # 탭·기간 → 이슈 링크 → 보내기 끄기 → 지우기
    card, people = got.index('id="us-th"'), got.index('id="us-ph"')
    at = [m.start() for m in re.finditer(r'href="/issues/', got)]
    assert card < at[0] < people < at[-1]                                # 첫 카드 링크 → 사람 줄 링크


def tabs_of(page):
    return page.split('aria-label="볼 것"', 1)[1].split("</div>", 1)[0]


def test_지우기_확인_카드는_폼_토큰과_확인을_싣는다(team, monkeypatch):
    team()                                                               # 픽스처의 설정 쓰기를 커밋한다
    monkeypatch.setattr(usageshare, "fetch", lambda *a: pytest.fail("확인 카드는 서버를 부르지 않는다"))
    code, page = up.render_page({"tab": ["team"], "clear": ["1"]}, "tok")
    assert code == 200
    said = text(page)
    assert "팀 서버에서 내가 올린 합계를 모두 지운다. 보내기가 켜져 있으면 다음 보내기 때 다시 올라간다" in said
    assert f'action="{up.CLEAR_PATH}"' in page and up.CLEAR_PATH == "/usage/clear"
    assert '<input type="hidden" name="token" value="tok">' in page and '<input type="hidden" name="confirm" value="1">' in page
    assert "그만두기" in said and "/usage?tab=team" in hrefs(page)
    assert "clear=1" not in tabs_of(page)                                 # 탭 링크가 확인 상태를 잇지 않는다
    spans = [h for h in hrefs(page) if "days=" in h and "tab=team" in h]
    assert spans and not [h for h in spans if "clear=1" in h]             # 기간 단추도 확인 상태를 잇지 않는다


def test_clear_는_팀_탭에서만_받는다():
    assert up._read({"clear": ["1"]}, 7)["clear"] is False
    assert up._read({"tab": ["team"], "clear": ["1"]}, 7)["clear"] is True
    assert up._read({"tab": ["team"], "clear": ["yes"]}, 7)["clear"] is False


@pytest.fixture
def live_tok(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        yield c


def test_지우기_POST_는_토큰과_확인을_거친다(live_tok, monkeypatch):
    cleared = []
    monkeypatch.setattr(usageshare, "clear", lambda: cleared.append(1) or (True, "팀 서버에서 내가 올린 3줄을 지웠다"))
    code, _loc, _b = live_tok.post(up.CLEAR_PATH, {"confirm": "1"}, token="nope")
    assert code == 403 and cleared == []
    code, _loc, _b = live_tok.post(up.CLEAR_PATH, {"confirm": "0"}, token="tok")
    assert code == 400 and cleared == []
    code, _loc, body = live_tok.post(up.CLEAR_PATH, {"confirm": "1"}, token="tok")
    assert code == 200 and cleared == [1]
    assert "팀 서버에서 내가 올린 3줄을 지웠다" in text(body) and "/usage?tab=team" in hrefs(body)


def test_지우기_실패는_까닭을_200_으로_적는다(live_tok, monkeypatch):
    monkeypatch.setattr(usageshare, "clear", lambda: (False, "팀 서버에 닿지 못했다(연결 거절)"))
    code, _loc, body = live_tok.post(up.CLEAR_PATH, {"confirm": "1"}, token="tok")
    assert code == 200 and "팀 서버에 닿지 못했다(연결 거절)" in text(body) and "못 지웠다" in text(body)


# ── 처리량 띠(이슈 #20511 판 1) ───────────────────────────

def kst(hours):
    return (NOW + dt.timedelta(hours=hours)).replace(tzinfo=usagewin.KST).isoformat()


def band(html):
    """띠 한 덩이를 태그 없이 — 태그 자리에 빈칸을 넣지 않는다."""
    part = html.split('id="pace"', 1)[1].split("</section>", 1)[0]
    return re.sub(r"\s+", " ", html_.unescape(re.sub(r"<[^>]+>", "", part)))


def pool_case(monkeypatch, *, a_logs=((-3, 26), (0, 38))):
    log(monkeypatch, [])
    publish([acct("a", 38, kst(150), active=True), acct("b", 100, kst(2)), acct("c", 100, kst(70)), acct("d", 100, kst(3))])
    write_log([sample("a", epoch(NOW) + h * 3600, p) for h, p in a_logs])     # publish 가 덧붙인 표본을 덮어쓴다


def test_띠_여유면_지금_속도와_써도_되는_속도를_문장으로(show, u, conn, monkeypatch):
    crowd(u, conn)
    pool_case(monkeypatch)
    got = band(show())
    assert "자동 전환 계정 4개는 다 차기 전에 풀린다" in got and "지금 시간당 4.0%씩 쓴다. 오늘 19시에 b가 풀릴 때까지 시간당 31%를 써도 안 찬다." in got
    assert "자동 전환 계정 4개 가운데 3개는 다 썼고, 지금은 a 하나로 돈다." in got and "a 38%, 오늘 19시에 46%쯤" in got
    assert "5시간 창 모름 — 계정 값에 5시간 사용이 아직 없다" in got and "배" not in got          # 배수를 화면에 안 쓴다(판단 14)


def test_띠_둘째_문장은_활성이_다_썼으면_남은_계정을_댄다(show, u, conn, monkeypatch):
    crowd(u, conn)
    log(monkeypatch, [])
    publish([acct("a", 100, kst(150), active=True), acct("b", 20, kst(100)), acct("c", 100, kst(70)), acct("d", 100, kst(3))])
    write_log([sample(n, epoch(NOW) + h * 3600, p) for n, a, b in (("a", 100, 100), ("b", 14, 20)) for h, p in ((-3, a), (0, b))])
    got = band(show())
    assert "자동 전환 계정 4개 가운데 3개는 다 썼고, 지금은 b 하나로 돈다." in got and "지금은 a 하나로" not in got


def test_띠는_네_탭에_서고_이슈_상세에는_없다(show, u, conn, monkeypatch):
    a, _ = crowd(u, conn)
    pool_case(monkeypatch)
    for tab in ("", "cut", "split", "team"):
        assert 'id="pace"' in show(tab=tab), tab
    assert 'id="pace"' not in show(issue=a)


def test_띠_받는_곳이_없으면_흐린_한_줄(show, u, conn):
    crowd(u, conn)
    got = show()
    assert "계정 사용률을 받는 곳이 없다" in band(got) and 'data-state="none"' in got and "us-pc-bar" not in got


def test_띠_표본이_없으면_재는_중이고_막대는_지금만(show, u, conn, monkeypatch):
    crowd(u, conn)
    pool_case(monkeypatch, a_logs=())
    got = show()
    assert "속도를 재는 중" in band(got) and "us-pc-now" in got and "us-pc-proj" not in got


def test_띠_곧_참과_다_참(show, u, conn, monkeypatch):
    crowd(u, conn)
    log(monkeypatch, [])
    publish([acct("a", 95, kst(70), active=True)])
    write_log([sample("a", epoch(NOW) - 3 * 3600, 85), sample("a", epoch(NOW), 95)])
    got = band(show())
    assert "a는 풀리기 전에 다 찬다 — 오늘 19시쯤" in got and "밑이어야 한다" in got      # 남은 5%p 를 시간당 3.3%p 로 1.5시간 → 18:56 → 19시쯤
    publish([acct("a", 100, kst(5), active=True), acct("b", 100, kst(2))])
    got = band(show())
    assert "다 찼다 — 오늘 19시에 b가 풀린다" in got and "자동 전환 계정 2개가 모두 100%다." in got


def test_제목은_어느_계정_이야기인지_말한다():
    """시각은 풀 남은 양을 합친 셈이다 — 주어가 없으면 바로 아래 첫 행이 차는 때로 읽힌다(이슈 #20548)."""
    at = epoch(NOW) + 3600
    one = dict(active="edge<1", pool=("edge<1",), eta=at)
    many = dict(one, pool=("edge<1", "b", "c"), switch=True)
    assert up.pace_title(pace.Verdict("soon", **many), NOW) == "자동 전환 계정 3개를 합치면 풀리기 전에 다 찬다 — 오늘 18시쯤"
    assert up.pace_title(pace.Verdict("room", **many), NOW) == "자동 전환 계정 3개는 다 차기 전에 풀린다"
    assert up.pace_title(pace.Verdict("soon", **one), NOW) == "edge&lt;1은 풀리기 전에 다 찬다 — 오늘 18시쯤"
    assert up.pace_title(pace.Verdict("soon", **dict(one, switch=True)), NOW) == "edge&lt;1은 풀리기 전에 다 찬다 — 오늘 18시쯤"    # 켜졌어도 셈한 계정이 하나면 이름
    assert up.pace_title(pace.Verdict("room", **one), NOW) == "edge&lt;1은 다 차기 전에 풀린다"


def test_띠_토큰_속도는_접이_안(show, u, conn, monkeypatch):
    crowd(u, conn)
    pool_case(monkeypatch)
    use(u, "c0000005", hour="2026-12-15T14", out=3 * M)                           # opus 출력 300만 = $60, 세 칸으로 나눔
    got = band(show())
    assert "이 PC 토큰은 시간당 106만, 환산 $21이다 — 14~16:50 평균이고 다른 PC 몫은 없다." in got


def test_어림_시각은_30분을_더해_시로():
    assert up.about(NOW.replace(hour=18, minute=56), NOW) == "오늘 19시"
    assert up.about(NOW.replace(hour=18, minute=29), NOW) == "오늘 18시"
    assert up.about(NOW.replace(hour=23, minute=40), NOW) == "내일 0시"


def test_띠와_계정_카드는_같은_때를_같은_시로_말한다(show, u, conn, monkeypatch):
    crowd(u, conn)
    log(monkeypatch, [])
    publish([acct("a", 95, kst(70), active=True)])
    write_log([sample("a", epoch(NOW) - 3 * 3600, 85), sample("a", epoch(NOW), 95)])        # 18:56 에 다 찬다
    html = show()
    assert "a는 풀리기 전에 다 찬다 — 오늘 19시쯤" in band(html) and "오늘 19시쯤 100%" in band(html)
    assert "지금 속도면 오늘 19시쯤 다 찬다" in text(html)
    pool_case(monkeypatch)                                                                # edge 하나만 보면 — 접이와 계정 카드
    html = show()
    assert "a 하나만 보면 지금 속도로 내일 9시쯤 다 찬다" in band(html)                      # 17:26 + 15.5시간 = 08:56
    assert "지금 속도면 내일 9시쯤 다 찬다" in text(html)


def test_5시간_창_판정은_같은_값을_두_번_두지_않는다(show, u, conn, monkeypatch):
    crowd(u, conn)
    log(monkeypatch, [])
    publish([dict(acct("a", 40, kst(100), active=True), session_pct=92, session_resets_at=kst(1))])
    write_log([sample("a", epoch(NOW) - 3 * 3600, 40), sample("a", epoch(NOW) - 2 * 3600, 40, session=70),
               sample("a", epoch(NOW), 40, session=92)])
    html = show()
    got = band(html.split('id="pace-pick"')[0])                                    # 판(판 2)은 띠 왼쪽 글을 다시 싣는다 — 띠 몸만 센다
    assert 'data-state="soon_session"' in html and "a의 5시간 창이 오늘 18시쯤 찬다 — 18:26에 풀린다" in got
    assert got.count("92%") == 1 and got.count("11%") == 1 and got.count("18:26") == 1, got


# ── 처리량 단계 고르기(이슈 #20511 판 2) ───────────────────
PNOW = 1_800_000_000


def test_pace_post_sets_the_level_and_goes_back_to_where_it_came(conn, monkeypatch):
    monkeypatch.setattr(pace, "verdict", lambda now=None: pace.Verdict("none"))
    assert up.handle_pace({"level": ["stop"], "back": ["/usage?tab=cut&days=14"]}, now=PNOW) == (303, "/usage?tab=cut&days=14#pace")
    assert defaults.get(conn, "launch.pace") == "stop" and pace.read_changes()[-1].why == pace.HAND_WHY
    assert up.handle_pace({"level": ["auto"], "why": ["undo"], "back": ["/infra/claude"]}, now=PNOW + 60) == (303, "/infra/claude#pace")
    assert pace.read_changes()[-1].why == pace.UNDO_WHY


@pytest.mark.parametrize("back", ["https://evil.example/usage", "//evil/usage", "/usage/clear", "/settings", "/usage\r\nX: y", "", "/usage\\x", "/usage?a=\x01b", "/usage?a=\x7f"])
def test_pace_post_back_only_to_the_two_screens(back):
    assert up.pace_back(back) == "/usage#pace"


def test_pace_post_locked_by_the_team_is_a_readable_409(conn, monkeypatch):
    monkeypatch.setattr(pace, "verdict", lambda now=None: pace.Verdict("none"))
    conn.execute("INSERT INTO setting(key,value,updated) VALUES('team.srv.cs.launch.pace', ?, 't')",
                 (json.dumps({"value": "mid", "mode": "lock", "by": "a", "at": "t", "seq": 1}),))
    conn.commit()
    assert up.handle_pace({"level": ["stop"]}, now=PNOW) == (409, "팀이 잠갔다")
    assert pace.read_changes() == []


def _lock_pace(conn, value="mid"):
    conn.execute("INSERT OR REPLACE INTO setting(key,value,updated) VALUES('team.srv.cs.launch.pace', ?, 't')",
                 (json.dumps({"value": value, "mode": "lock", "by": "a", "at": "t", "seq": 1}),))
    conn.commit()


@pytest.mark.parametrize("rows", [False, True])
def test_pace_form_locked_turns_the_buttons_off_and_links_to_the_setting(conn, monkeypatch, rows):
    """띠(데스크톱)와 판(폰) 둘 다 — 잠기면 단계 단추가 `disabled` 로 꺼지고 「팀이 잠갔다 — 설정에서 보기」 한 줄이 선다. 안 잠겼으면 종전 글자 그대로."""
    monkeypatch.setattr(pace, "verdict", lambda now=None: pace.Verdict("none"))
    plain = up.pace_form(pace.current(conn, PNOW), "tok", "/usage", rows=rows)
    assert "disabled" not in plain and "tlock" not in plain and plain.count("<button") == 5
    _lock_pace(conn)
    cur = pace.current(conn, PNOW)
    assert cur.locked is True
    got = up.pace_form(cur, "tok", "/usage", rows=rows)
    assert got.count("<button") == 5 and got.count(" disabled") == 5
    assert got.count('href="' + ui.url("/settings?at=launch.pace") + '"') == 1 and "팀이 잠갔다 — 설정에서 보기" in got
    assert got.endswith("</div>" + view.lock_link("launch.pace") + "</form>") and got.startswith(plain.split(">")[0])


def test_pace_undo_button_is_off_when_locked(conn, monkeypatch):
    monkeypatch.setattr(pace, "verdict", lambda now=None: pace.Verdict("none"))
    pace.choose(conn, "stop", now=PNOW)
    cur = pace.current(conn, PNOW + 5)
    when = usagewin._naive_kst(PNOW + 5)
    h = up.pace_hist(cur, when, "tok", "/usage")
    assert 'class="us-pk-undo"' in h and "disabled" not in h
    _lock_pace(conn, "stop")
    cur = pace.current(conn, PNOW + 5)
    assert 'class="us-pk-undo" disabled' in up.pace_hist(cur, when, "tok", "/usage")


def test_pace_script_reloads_when_the_team_locked_in_between():
    """그새 잠기면 서버가 409 로 거절한다 — 스크립트는 새로 읽어 꺼진 단추와 링크를 보인다(폼을 그대로 다시 보내지 않는다)."""
    js = ui.PACE_JS
    assert "r.status === 409" in js and js.index("r.status === 409") < js.index("throw new Error(String(r.status))")
    assert "location.reload()" in js.split("r.status === 409")[1].split("\n")[0]


def test_pace_post_refuses_unknown_levels(conn):
    assert up.handle_pace({"level": ["fast"]}, now=PNOW)[0] == 400
    assert pace.read_changes() == []


def test_pace_route_needs_the_form_token_and_no_session_head(live_tok, conn, monkeypatch):
    monkeypatch.setattr(pace, "verdict", lambda now=None: pace.Verdict("none"))
    assert live_tok.post(up.PACE_PATH, {"level": "low", "back": "/usage?tab=cut"}, token="bad")[0] == 403
    code, _h, _t = live_tok.request("POST", up.PACE_PATH, {"Content-Type": "application/x-www-form-urlencoded", "X-Watchdog-Src": "cli"},
                                    b"token=tok&level=low")
    assert code == 403 and defaults.get(conn, "launch.pace") == "auto"
    code, loc, _b = live_tok.post(up.PACE_PATH, {"level": "low", "back": "/usage?tab=cut"}, token="tok")
    assert (code, loc) == (303, "/usage?tab=cut#pace") and defaults.get(conn, "launch.pace") == "low"
    assert live_tok.post(up.PACE_PATH, {"level": "fast"}, token="tok")[0] == 400


def test_조각은_화면의_띠와_같고_기간을_세지_않는다(show, u, conn, monkeypatch):
    """이슈 #20541 — 고른 뒤 갈아 끼울 띠만 낸다. 화면 전체를 그리면 분이 바뀔 때마다 기간 일곱 벌을 다시 세어 몇 초가 걸린다."""
    crowd(u, conn)
    pool_case(monkeypatch)
    html = show(tab="cut", days="14")
    back = re.search(r'name="back" value="([^"]*)"', html)[1].replace("&amp;", "&")
    usagewin.clear_cache()
    monkeypatch.setattr(usagewin, "Win", lambda *a, **k: pytest.fail("띠 조각이 기간을 셌다"))
    part = up.pace_part(back + "#pace", "")                                            # `show` 는 토큰 없이 그린다
    assert part.startswith("<section") and 'id="pace-pick"' in part and part in html


def test_한도_화면의_조각은_한_줄과_판이다(monkeypatch):
    monkeypatch.setattr(pace, "limit_line", lambda: '<a class="card pace-ln">줄</a>')
    assert up.pace_part("/infra/claude#pace", "tok") == '<a class="card pace-ln">줄</a>'


def test_part_를_실으면_303_대신_띠_조각을_바로_준다(live_tok, conn, monkeypatch):
    monkeypatch.setattr(pace, "verdict", lambda now=None: pace.Verdict("none"))
    code, loc, body = live_tok.post(up.PACE_PATH, {"level": "low", "back": "/usage?tab=cut", "part": "1"}, token="tok")
    assert code == 200 and not loc and defaults.get(conn, "launch.pace") == "low"
    assert 'id="pace"' in body and re.search(r'value="low"[^>]*aria-pressed="true"', body) and "<html" not in body
    monkeypatch.setattr(up, "pace_part", lambda back, token: 1 / 0)                     # 조각을 못 그려도 고름은 섰다 — 303 길로
    assert live_tok.post(up.PACE_PATH, {"level": "stop", "back": "/usage", "part": "1"}, token="tok")[:2] == (303, "/usage#pace")
    assert defaults.get(conn, "launch.pace") == "stop"


def test_스크립트는_조각을_달라고_보낸다():
    assert "fd.set('part', '1')" in up.ui.PACE_JS


def test_띠_오른쪽_칸은_다섯_단계와_자동이_고른_까닭(show, u, conn, monkeypatch):
    crowd(u, conn)
    pool_case(monkeypatch)
    html = show()
    got = band(html)
    right = html.split('class="us-pc-r"', 1)[1].split("</form>", 1)[0]
    assert re.findall(r'name="level" value="(\w+)"', right) == ["auto", "stop", "low", "mid", "high"]
    assert re.search(r'value="auto"[^>]*aria-pressed="true"[^>]*>자동 · 보통</button>', right)          # 판단 10
    assert "자동이 보통을 골랐다 — 아직 바꾼 적이 없어 설정 기준값 그대로다. 자동 발사 동시 3 · 바로 띄우기 2 (기준 3·2)" in got
    assert "단계가 처음 바뀌면 여기에 시각·까닭·자동인지 손인지가 남는다." in got and "최근 바뀜 0건" not in got   # 빈 이력은 머리 없이(판단 21)
    assert f'action="{up.PACE_PATH}"' in html and '<input type="hidden" name="back" value="/usage">' in html
    assert 'class="us-pc-tap" href="#pace-pick" data-pact="pace"' in html and "처리량 자동 · 보통" in got and 'id="pace-pick"' in html


def test_단계_판은_사람이_정한_수를_말하고_그_칸으로_간다(show, u, conn, monkeypatch):
    """이슈 #20610 — 띠 단추 설명과 폰 판 줄이 정한 수를 말하고, 고치는 자리 링크가 띠와 판에 하나씩 선다."""
    crowd(u, conn)
    pool_case(monkeypatch)
    tracker.setting_set(conn, "launch.queue_high", "12")
    tracker.setting_set(conn, "launch.spawn_low", "1")
    html = show()
    assert 'title="자동 발사 12 · 바로 띄우기 4 — 높음에 정한 수(기준 밑으로 안 간다)"' in html
    rows = re.sub(r"<[^>]+>", " ", html.split('id="pace-pick"', 1)[1].split("</form>", 1)[0])
    assert "자동 발사 12 · 바로 띄우기 4" in rows and "자동 발사 2 · 바로 띄우기 1" in rows and "자동 발사 3 · 바로 띄우기 2" in rows
    link = 'href="/settings?at=launch.queue_high"'
    assert html.count(link) == 2 and html.index("</form>", html.index('id="pace-pick"')) < html.rindex(link) < html.index("<h3>최근 바뀜")


def test_띠_손으로_멈추면_표지와_되돌리기(show, u, conn, monkeypatch):
    crowd(u, conn)
    pool_case(monkeypatch)
    t = int(epoch(NOW)) - 74 * 60                                              # 17:26 의 74분 앞 = 16:12
    pace._append(pace.Change(t - 3600, "auto", "mid", "high", "auto", "auto", "넉넉하다"), now=t)
    pace._append(pace.Change(t, "hand", "high", "stop", "auto", "stop", pace.HAND_WHY), now=t)
    tracker.setting_set(conn, "launch.pace", "stop")
    html = show()
    got = band(html)
    assert ("손으로 멈췄다 — 16:12부터, 「자동」을 고를 때까지 그대로다. 자동 발사·바로 띄우기 모두 0이라 승인된 일은 대기열에서 "
            "기다리고, 사람이 누른 띄우기는 그대로 뜬다.") in got                                  # 판단 37
    assert "처리량 멈춤 손으로 16:12부터" in got                                                  # 폰 카드 줄(판단 32)
    assert "최근 바뀜 2건" in got and "자동(높음)에서 멈춤으로" in got and "보통에서 높음으로 — 넉넉하다" in got
    assert html.index("자동(높음)에서 멈춤으로") < html.index("보통에서 높음으로")                    # 새 것부터
    assert re.search(r'name="level" value="auto">되돌리기</button>', html) and '<input type="hidden" name="why" value="undo">' in html
    assert "us-pc-pin us-pc-warn" in html                                                       # 멈춤은 노랑(판단 32)
    pick = re.sub(r"<[^>]+>", "", html.split('id="pace-pick"', 1)[1].split("</section>", 1)[0])
    assert pick.count("손으로 멈췄다 — 16:12부터, 「자동」을 고를 때까지 그대로다.") == 1          # 판에도 같은 까닭(시안 ⑤) — 한 번


def test_판의_까닭_글은_손_단계일_때만(show, u, conn, monkeypatch):
    crowd(u, conn)
    pool_case(monkeypatch)
    pick = lambda h: h.split('id="pace-pick"', 1)[1].split("</section>", 1)[0]
    assert 'class="us-pk-cap"' not in pick(show())                                              # 자동 — 줄의 「지금 ○○」가 말한다
    t = int(epoch(NOW)) - 30 * 60
    pace._append(pace.Change(t, "hand", "mid", "low", "auto", "low", pace.HAND_WHY), now=t)
    tracker.setting_set(conn, "launch.pace", "low")
    got = re.sub(r"<[^>]+>", "", pick(show()))
    assert got.count("손으로 낮음을 골랐다") == 1 and "16:56부터" in got


def test_판은_길게_누른_손가락을_시트에_넘기고_시트_안에서_안쪽_여백을_든다():
    js, css = ui.PACE_JS, ui.PACE_CSS
    assert "ln.addEventListener('pointerdown', function(e){ pid = e.pointerId; }, true)" in js and "fired = open(pid)" in js
    assert "if (hold != null) o.hold = hold;" in js and "open(null)" in js                     # 카드·「이 화면」 칸은 hold 없이
    assert '<div class="us us-pk us-pk-sh">' in js and ".us.us-pk-sh{padding:0 16px}" in css   # 단계 줄은 margin:0 -16px 로 끝까지
    assert "text-decoration:none}" in css.split(".us-pk-x{", 1)[1].split("\n.", 1)[0]          # 닫기 × 밑줄 없음
    assert ".us-pk-fine>span{display:inline-flex;align-items:center;gap:4px}" in css           # 「5시간 창 모름」 아이콘 틈


def test_최근_바뀜은_다섯_줄_뒤를_접는다(show, u, conn, monkeypatch):
    crowd(u, conn)
    pool_case(monkeypatch)
    t = int(epoch(NOW)) - 7 * 3600
    for i in range(7):
        a, b = ("mid", "high") if i % 2 == 0 else ("high", "mid")
        pace._append(pace.Change(t + i * 3600, "auto", a, b, "auto", "auto", f"까닭 {i}"), now=t + i * 3600)
    got = band(show())
    assert "최근 바뀜 7건" in got and "8일 치 7건 모두" in got


def test_줄일_곳_세션이_연_이슈는_처리량_단계도_가리킨다():
    import inspect
    assert '("launch.spawn_cap", "launch.spawn_high", "launch.pace")' in inspect.getsource(up.Page.cut)               # 판단 44


def test_한_번도_안_센_관제소에도_띠가_선다(conn, monkeypatch):
    monkeypatch.setattr(usagewin, "open_book", lambda now=None: None)
    monkeypatch.setattr(usagewin, "_now", lambda: NOW)
    code, html = up.render_page({})
    assert code == 200 and 'id="pace"' in html and html.index('id="pace"') < html.index("아직 한 번도 세지 않았다")
    assert ui.PACE_CSS in html


def test_띠가_서면_이_화면_칸과_스크립트를_싣는다(show, u, conn, monkeypatch):
    a, _ = crowd(u, conn)
    pool_case(monkeypatch)
    seen = []
    real = up.ui.page
    monkeypatch.setattr(up.ui, "page", lambda *x, **k: seen.append(k.get("acts")) or real(*x, **k))
    _code, page = up.render_page({})
    assert seen[-1] == (("pace", "처리량 단계", "speed", "pace"),) and ui.PACE_JS in page      # 판단 42
    _code, page = up.render_page({"issue": [str(a)]})
    assert seen[-1] == () and ui.PACE_JS not in page                                             # 이슈 상세에는 띠가 없다


def test_t_키는_처리량_단계_단추로():
    import keytable
    assert [(r.keys, r.when) for r in keytable.ROWS if r.by == ("web/pace.js",)] == [(("t",), "#pace")]


def test_speed_아이콘은_폰트와_사전에_있다():
    import iconwords
    import pathlib
    names = pathlib.Path(up.__file__).with_name("assets").joinpath("msr-icons.txt").read_text(encoding="utf-8").split()
    assert "speed" in names and "speed" in iconwords.ICONS


# ── API 모델의 실제 금액 한 줄(이슈 #20686) ─────────────────

REAL = '<p class="real-line">실제로 낸 돈</p>'


@pytest.fixture
def real(monkeypatch):
    """`usage.real` 자리의 대역(과 「API 로만 돈」 세션 하나를 말하는 `usage.told`). 받은 값을 모아 낸다. `real.off()` 는 플러그인을 안 켠 관제소."""
    class Real(list):
        def off(self):
            for slot in ("usage.real", "usage.told"):
                monkeypatch.setitem(plugin_registry.FRAGMENTS, slot, [])

        def on(self):
            def frag(since, until, iid, label):
                self.append((since, until, iid, label))
                return REAL
            monkeypatch.setitem(plugin_registry.FRAGMENTS, "usage.real", [("apirun", frag)])
            monkeypatch.setitem(plugin_registry.FRAGMENTS, "usage.told", [("apirun", lambda conn, bgs: {"c0000013"} & set(bgs))])
    got = Real()
    got.on()
    return got


def only_adds(show, real, **q):
    """조각이 있는 화면 — 그 줄을 빼면 조각이 없는 화면과 한 글자도 다르지 않다."""
    real.off()
    before = show(**q)
    real.on()
    got = show(**q)
    assert got.count(REAL) == 1 and got.replace(REAL, "") == before, q
    return got


def test_합계_카드_끝에_실제_금액_한_줄이_선다(show, u, conn, real):
    crowd(u, conn)
    for days in (7, 30):
        got = only_adds(show, real, days=days)
        assert f"공식 API 단가로 바꾼 값이다.</p>{REAL}</section>" in got
        assert real[-1] == (*usagewin.window(NOW, days)[:2], None, f"최근 {days}일")


def test_줄일_곳과_가르기와_팀_탭에는_없다(show, u, conn, real):
    crowd(u, conn)
    for tab in ("cut", "split", "team"):
        assert REAL not in show(tab=tab), tab
    assert not real


def test_센_Claude_칸이_없으면_빈_화면_글_앞에_선다(show, u, conn, real):
    for q in ({}, {"days": 30}):
        got = only_adds(show, real, **q)
        assert got.index(REAL) < got.index("에는 쓴 것이 없다")
    for tab in ("cut", "split"):
        assert REAL not in show(tab=tab), tab


@pytest.mark.parametrize("book", ["없음", "안_셈"])
def test_셈_책이_없거나_안_셌어도_빈_화면_앞에_선다(show, u, conn, real, monkeypatch, tmp_path, book):
    if book == "없음":
        monkeypatch.setattr(config, "USAGE_DB_PATH", str(tmp_path / "none.db"))
    else:
        u.execute("DELETE FROM meta")
    for q, iid, days in (({}, None, 7), ({"days": 30}, None, 30), ({"issue": 5}, 5, 7)):
        got = only_adds(show, real, **q)
        assert got.index(REAL) < got.index("아직 한 번도 세지 않았다")
        assert real[-1] == (*usagewin.window(NOW, days)[:2], iid, f"최근 {days}일")
    got = only_adds(show, real, issue=5, days="all")
    assert real[-1] == (*usagewin.window(NOW, None)[:2], 5, "전체")
    for tab in ("cut", "split", "team"):
        assert REAL not in show(tab=tab), tab


def test_이슈_상세의_네_갈래_모두에_선다(show, u, conn, real):
    a, _ = crowd(u, conn)                                                                 # 칸 있음
    old = make_issue(conn, "c0000011", "지난 일", created="2026-11-20T08:00:00")           # 이 기간에 없음
    use(u, "c0000011", hour="2026-11-20T09")
    lost = make_issue(conn, "c0000012", "못 센 일", created="2026-12-14T08:00:00")         # 하나도 못 셈
    none = issue(conn, "회차 없는 일")                                                      # 센 회차 없음
    for iid, said in ((a, "환산"), (lost, "하나도 못 세어")):
        got = only_adds(show, real, issue=iid)
        assert said in text(got) and f'{REAL}<p class="us-acts">' in got, said
        assert real[-1] == (*usagewin.window(NOW, 7)[:2], iid, "최근 7일")
    # 실제 금액이 서면 「쓴 것이 없다」는 거짓이라 Claude 의 몫이라고 말한다
    for iid, plain, said in ((old, "에는 이 이슈에 쓴 것이 없다", "에는 이 이슈에서 Claude로 쓴 것이 없다"),
                             (none, "이 이슈는 센 회차가 없다", "이 이슈에서 Claude로 돈 회차는 없다")):
        got = show(issue=iid)
        assert said in text(got) and f'{REAL}<p class="us-acts">' in got and plain not in text(got)
    real.off()
    assert "에는 이 이슈에 쓴 것이 없다" in text(show(issue=old)) and "이 이슈는 센 회차가 없다" in text(show(issue=none))


def test_이슈_상세의_전체_기간도_실제_금액을_묻는다(show, u, conn, real):
    a, _ = crowd(u, conn)
    only_adds(show, real, issue=a, days="all")
    assert real[-1] == (*usagewin.window(NOW, None)[:2], a, "전체")


def test_API_로만_돈_이슈는_못_센_회차가_아니라_센_회차_없음과_실제_금액이다(show, u, conn, real):
    iid = make_issue(conn, "c0000013", "API 로만", created="2026-12-14T08:00:00")
    tracker.bg_launch_add(conn, "c0000013", driver="api")
    got = show(issue=iid)
    assert "Claude로 돈 회차는 없다" in text(got) and "못 세어" not in text(got) and REAL in got
    real.off()                                                          # 줄이 설 수 없으면 못 센 회차로 남긴다
    assert "하나도 못 세어" in text(show(issue=iid))
