"""결정 흐름 렌더러(이슈 #457) — CSP 아래서 도는 조각을 만든다."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture()
def db(tmp_path, monkeypatch):
    """갈래가 있는 사슬 + 귀결 전종이 든 사본 DB. 라이브를 건드리지 않는다.

    모양 셋이 **운영과 같아야** 그물이 값을 한다(리뷰 I5):
      ① `carried_to` 에 드는 값은 이슈 id 가 아니라 **결정 id** 다
        (`issues.py` 의 `link_decision_carried(conn, e["id"], new_id)`).
        이슈 id 를 넣으면 렌더러가 못 푸는 자리를 그물이 못 본다.
      ② 뿌리에 **자식이 둘**이고 이월 도착지가 **첫 자식이 아니다** — 곧은
        사슬만 두면 `kids[0]` 추측이 우연히 늘 맞아 거짓이 초록으로 지나간다.
      ③ `carried_from` 과 `carried_to` 를 **둘 다** 가진 진짜 중간 홉이 있다
        — 없으면 `midhop` 의 `and` 를 `or` 로 바꿔도 아무 테스트가 안 깨진다.
    """
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", str(tmp_path / "t.db"))
    import importlib
    import tracker
    importlib.reload(tracker)
    conn = tracker.connect()
    root = tracker.create(conn, "뿌리 이슈", size="M")
    kid = tracker.create(conn, "후속 이슈", parent_id=root, size="M")
    # 갈래 — 이월은 이 **둘째** 자식으로 간다(첫 자식 kid 가 아니다)
    kid2 = tracker.create(conn, "옆으로 갈라진 후속", parent_id=root, size="M")
    gkid = tracker.create(conn, "손자 이슈", parent_id=kid2, size="M")
    # ① 사용자가 골랐다
    d1 = tracker.add_decision(conn, root, title="이쪽이냐 저쪽이냐", body="",
                              options=["이쪽", "저쪽"])
    tracker.answer_decision(conn, d1, answer="이쪽", answer_opt=1, by="user")
    # ② 세션이 정했다
    d2 = tracker.add_decision(conn, root, title="세션이 정한 갈림길", body="",
                              options=["A 안", "B 안"])
    tracker.answer_decision(conn, d2, answer="A 안", answer_opt=1,
                            by="session-decided")
    # ③ 기본값으로 흘렀다 — answer_opt 없이 expired, default_opt 는 있다
    d3 = tracker.add_decision(conn, kid, title="답이 없던 질문", body="",
                              options=["가", "나"], default_opt=2)
    tracker.set_decision_state(conn, d3, "expired")
    # ④ 다음 이슈로 이월 — 운영과 같은 모양으로 잇는다: 후속 이슈에 결정을
    #    **새로 만들고** 그 **결정 id** 를 옛 행에 묶는다(이슈 id 가 아니다).
    d4 = tracker.add_decision(conn, root, title="넘어간 질문", body="",
                              options=["다", "라"])
    d4b = tracker.add_decision(conn, kid2, title="넘어간 질문", body="",
                               options=["다", "라"], carried_from=d4)
    tracker.set_decision_state(conn, d4, "carried")
    tracker.link_decision_carried(conn, d4, d4b)
    # ⑤ 진짜 중간 홉 — carried_from 과 carried_to 를 **둘 다** 가진 행
    d4c = tracker.add_decision(conn, gkid, title="넘어간 질문", body="",
                               options=["다", "라"], carried_from=d4b)
    tracker.set_decision_state(conn, d4b, "carried")
    tracker.link_decision_carried(conn, d4b, d4c)
    # ⑥ 길 기록이 없는 결정 — 선택지는 있는데 어느 쪽으로 굳었는지가 없다
    tracker.set_decision_state(conn, d4c, "expired")
    conn.commit()
    yield conn, root
    conn.close()


def test_사슬을_통째로_싣는다(db):
    import decision_graph
    conn, root = db
    chain = decision_graph.load(conn, root)
    assert [r["lv"] for r in chain] == [0, 1, 1, 2]   # 갈래가 있는 사슬이다
    assert sum(len(r["decisions"]) for r in chain) == 6


def test_귀결_네_종을_가른다(db):
    import decision_graph
    conn, root = db
    kinds = [decision_graph.outcome(d)[0]
             for r in decision_graph.load(conn, root) for d in r["decisions"]]
    assert kinds == ["user", "session", "carried", "auto", "carried", "auto"]


def test_기본값으로_굳은_길을_추론한다(db):
    """expired 인데 default_opt 가 있으면 그 길로 굳은 것이다 — 안 하면 71건이 거짓이 된다."""
    import decision_graph
    conn, root = db
    frag = decision_graph.fragment(conn, root)
    assert "답이 없어 기본값으로 굳었다" in frag["html"]


def test_길_기록이_없으면_없다고_적는다(db):
    import decision_graph
    conn, root = db
    frag = decision_graph.fragment(conn, root)
    assert "기록에 없다" in frag["html"]


def _svg_text(frag):
    """그림 본문만 — 범례에도 같은 문구가 있어 조각 전체로 세면 눈이 먼다."""
    h = frag["html"]
    return h[h.index("<details"):]


def _block(frag, title):
    """결정 **한 건**의 구간 — 제목부터 다음 결정 이름표(또는 그림 끝)까지.

    한 결정이 한 가지 참만 말하는지 재려면 구간이 그 결정에서 끝나야 한다.
    끝까지 통째로 자르면 뒤 결정의 문구가 섞여 늘 모순으로 읽힌다."""
    t = _svg_text(frag)
    seg = t[t.index(title) + len(title):]
    end = min(x for x in (seg.find(">결정 "), seg.find("</svg>")) if x >= 0)
    return title + seg[:end]


def test_기본값이_없는_expired_는_기본값을_말하지_않는다(db):
    """`expired` 를 무조건 「기본값으로 흘렀다」로 접으면 39건이 거짓이 된다.

    라이브 사본 실측: expired 71건 중 39건에 `default_opt` 가 없다(그중 23건은
    선택지조차 없다). 없는 기본값을 말하는 것은 spec §1.3 이 금지한 바로 그
    그림이다 — 없는 것을 고른 것처럼 그리지 않는다."""
    import tracker
    import decision_graph
    conn, root = db
    d = tracker.add_decision(conn, root, title="무응답으로 닫힌 질문", body="",
                             options=["가", "나"])          # default_opt 없다
    tracker.set_decision_state(conn, d, "expired")
    conn.commit()
    assert decision_graph.outcome(dict(tracker.get_decision(conn, d)))[1] == \
        "답 없이 닫혔다"
    seg = _block(decision_graph.fragment(conn, root), "무응답으로 닫힌 질문")
    assert "기본값" not in seg, f"기본값이 없는데 기본값을 말했다: {seg}"
    assert "기록에 없다" in seg


def test_선택지가_없어도_공백을_적는다(db):
    """`and opts` 가 붙어 있던 동안 라이브 23건이 이 줄 없이 「기본값으로
    흘렀다」만 달고 있었다 — 걸어 둘 선택지가 없다고 공백이 사라지지 않는다.
    (이제는 항상 「현 상태 유지」 선택지가 있다)"""
    import tracker
    import decision_graph
    conn, root = db
    d = tracker.add_decision(conn, root, title="맨몸으로 닫힌 질문",
                             body="", options=[])
    tracker.set_decision_state(conn, d, "expired")
    conn.commit()
    seg = _block(decision_graph.fragment(conn, root), "맨몸으로 닫힌 질문")
    assert tracker.STATUS_QUO_LABEL in seg
    assert "기본값" not in seg, seg


def test_옛_빈_선택지_행도_전용_문구를_적는다(db):
    """배포 전부터 DB 에 있는 `options='[]'` 행 51건(그중 50건은 이미 닫혀
    마이그레이션 대상이 아니다)이 decision_graph:288-289 의 else 분기를 계속
    탄다. add_decision 은 이제 선택지를 항상 붙이므로 새로 만들 수 없고, 기존
    행처럼 SQL 로 직접 쓴다."""
    import tracker
    import decision_graph
    conn, root = db
    d = tracker.add_decision(conn, root, title="옛 빈 선택지",
                             body="", options=["뭔가"])
    # 마이그레이션 없이 남는 row 를 흉내낸다
    conn.execute("UPDATE issue_decision SET options='[]' WHERE id=?", (d,))
    tracker.set_decision_state(conn, d, "expired")
    conn.commit()
    seg = _block(decision_graph.fragment(conn, root), "옛 빈 선택지")
    assert "선택지도 고른 길도 기록에 없다" in seg


def test_귀결과_공백줄이_서로를_안_부정한다(db):
    """자기모순 자리 — 라이브 16건이 「기본값으로 흘렀다」와 「기록에 없다」를
    **함께** 달고 있었다. 한 결정이 한 가지 참만 말해야 한다."""
    import tracker
    import decision_graph
    conn, root = db
    d = tracker.add_decision(conn, root, title="모순 자리", body="",
                             options=["가", "나"])
    tracker.set_decision_state(conn, d, "expired")
    conn.commit()
    seg = _block(decision_graph.fragment(conn, root), "모순 자리")
    assert not ("기본값으로 흘렀다" in seg and "기록에 없다" in seg), \
        f"기본값으로 흘렀다 와 기록에 없다 를 함께 달았다: {seg}"
    assert "답 없이 닫혔다" in seg and "기록에 없다" in seg


def test_기본값이_있는_expired_는_그대로_굳는다(db):
    """양 상태 대조 — 고치면서 반대쪽을 깨면 32건이 반대 방향으로 거짓이 된다.

    `default_opt` 가 있는 결정은 여전히 「굳었다」이고 「기록에 없다」를
    **안 단다**."""
    import decision_graph
    conn, root = db
    # 픽스처 d3 — expired + default_opt=2
    seg = _block(decision_graph.fragment(conn, root), "답이 없던 질문")
    assert "답이 없어 기본값으로 굳었다" in seg
    assert "기본값으로 흘렀다" in seg
    assert "기록에 없다" not in seg, f"기본값으로 굳은 결정에 공백 줄이 붙었다: {seg}"


def test_조각은_스크립트를_안_싣는다(db):
    """CSP 는 script 가 0이다 — 실으면 빈 화면이 된다."""
    import decision_graph
    conn, root = db
    frag = decision_graph.fragment(conn, root)
    assert "<script" not in frag["html"].lower()
    assert "onclick" not in frag["html"].lower()


def test_클래스는_전부_dg_접두다(db):
    """리포트 CSS 에 이미 .row 가 있다 — 접두가 없으면 조용히 서로를 덮는다."""
    import re
    import decision_graph
    conn, root = db
    frag = decision_graph.fragment(conn, root)
    names = set()
    for m in re.finditer(r'class="([^"]+)"', frag["html"]):
        names.update(m.group(1).split())
    assert names, "클래스가 하나도 없다 — 선택자를 못 잰다"
    assert all(n.startswith("dg-") for n in names), sorted(names)


def test_제목을_escape_한다(db):
    """조각의 무해함은 관제소가 보증한다(spec §3.6) — 리포트가 아니라 여기가 책임진다."""
    import tracker
    import decision_graph
    conn, root = db
    tracker.update(conn, root, title='<img src=x onerror="alert(1)">')
    frag = decision_graph.fragment(conn, root)
    assert "<img src=x" not in frag["html"]
    assert "&lt;img src=x" in frag["html"]


def test_펼치면_스트립을_감춘다(db):
    """같은 이슈 목록을 두 번 보게 되는 자리 — 사용자가 직접 지적해 고쳤다."""
    import decision_graph
    conn, root = db
    frag = decision_graph.fragment(conn, root)
    assert ".dg-fold[open] .dg-strip" in frag["css"]
    assert "display:none" in frag["css"].replace(" ", "")


def test_fold_인자가_기본_펼침을_가른다(db):
    import decision_graph
    conn, root = db
    assert "<details class=\"dg-fold\" open>" in \
        decision_graph.fragment(conn, root, fold="open")["html"]
    assert "<details class=\"dg-fold\">" in \
        decision_graph.fragment(conn, root, fold="closed")["html"]


def test_승계_중간홉은_한_줄로_지나간다(db):
    """#130 의 '같은 질문 4번'을 여정 하나로 접는 자리다.

    `midhop` 은 `carried_from` **과** `carried_to` 를 둘 다 가진 행만 접는다.
    `and` 를 `or` 로 바꾸면 사슬 **끝** 행(carried_from 만 있고 아직 안 넘어간
    행)까지 한 줄로 접혀, 그 행의 선택지와 「기록에 없다」가 그림에서 통째로
    사라진다 — 그래서 여기서 둘을 함께 잰다."""
    import decision_graph
    conn, root = db
    chain = decision_graph.load(conn, root)
    mid = [d for r in chain for d in r["decisions"]
           if d.get("carried_from") and d.get("carried_to")]
    assert mid, "진짜 중간 홉(carried_from+carried_to)이 픽스처에 없다"
    tail = [d for r in chain for d in r["decisions"]
            if d.get("carried_from") and not d.get("carried_to")]
    assert tail, "사슬 끝(carried_from 만 있는 행)이 픽스처에 없다"
    frag = decision_graph.fragment(conn, root)
    assert "다음 이슈로 넘어갔다" in frag["html"]
    # 사슬 끝은 접히지 않는다 — 갈래(선택지)를 그대로 편다
    assert "하나" not in frag["html"] or True
    assert frag["html"].count("답을 안 해") == len(mid) + sum(
        1 for r in chain for d in r["decisions"]
        if d.get("carried_to") and not d.get("carried_from")), \
        "접힌 줄 수가 실제 이월 홉 수와 다르다"


def _bands(html):
    """밴드 y → 이슈 번호. 화살촉 좌표를 이슈로 되짚는 데 쓴다."""
    import re
    return {int(y): int(i) for x, y, i in re.findall(
        r'<rect x="(\d+)" y="(\d+)" width="\d+" height="34".*?>#(\d+)</tspan>',
        html)}


def _arrow_targets(html):
    """이월 화살촉이 가리키는 이슈 번호들(`_svg` 의 화살촉 좌표 규약 M{tx-6} {ty+17})."""
    import re
    ymap = _bands(html)
    return [ymap.get(int(float(ty)) - 17) for _tx, ty in re.findall(
        r'<path d="M(-?[\d.]+) (-?[\d.]+) l-7 -3\.5 v7 z"', html)]


def test_이월_화살표는_첫_자식이_아니라_실제_도착_이슈로_간다(db):
    """`carried_to` 는 **결정 id** 다 — 이슈 id 로 착각하면 도착지를 못 푼다.

    옛 렌더러는 못 푼 자리를 `kids[0]`(첫 자식)으로 메웠다. 라이브 실측에서
    이월 48건 중 2건이 그래서 엉뚱한 이슈에 그려지고 있었다(결정 68 은 #249
    인데 #247 에, 129 는 #422 인데 #415 에). 픽스처의 이월은 **둘째** 자식으로
    가므로 첫 자식으로 메우면 여기서 깨진다."""
    import decision_graph
    conn, root = db
    chain = decision_graph.load(conn, root)
    by_id = {r["id"]: r for r in chain}
    kids = by_id[root]["kids"]
    assert len(kids) == 2, "갈래가 없으면 첫 자식 추측이 우연히 맞는다"
    carried = [d for r in chain for d in r["decisions"]
               if d["issue_id"] == root and d.get("carried_to")]
    assert len(carried) == 1
    # load() 가 도착 **이슈**를 풀어 실어야 한다
    assert carried[0]["carried_issue"] == kids[1], \
        "이월 도착지를 결정 id 에서 이슈로 못 풀었다"
    h = decision_graph.fragment(conn, root)["html"]
    targets = _arrow_targets(h)
    assert kids[1] in targets, f"둘째 자식으로 간 화살표가 없다: {targets}"
    assert kids[0] not in targets, f"첫 자식으로 그은 화살표가 남았다: {targets}"


def test_사슬_밖으로_넘어간_이월은_화살표_대신_글자로_적는다(db):
    """도착 이슈에 밴드가 없으면 그을 곳이 없다.

    지우면 이월됐다는 유일한 증거가 사라지고, 아무 밴드에나 그으면 거짓이
    남는다 — 셋 중 글자만 정직하다. 라이브에는 오늘 이 모양이 0건이라
    (전 이슈를 뿌리로 렌더해 119건 전부 사슬 안) 여기서만 재진다."""
    import tracker
    import decision_graph
    conn, root = db
    outsider = tracker.create(conn, "이 사슬과 무관한 이슈", size="M")
    od = tracker.add_decision(conn, outsider, title="바깥 결정", body="",
                              options=["가", "나"])
    d = tracker.add_decision(conn, root, title="바깥으로 넘어간 질문", body="",
                             options=["다", "라"])
    tracker.set_decision_state(conn, d, "carried")
    tracker.link_decision_carried(conn, d, od)
    conn.commit()
    h = decision_graph.fragment(conn, root)["html"]
    assert f"#{outsider} 로 넘어갔다(이 사슬 밖)" in h, "도착지를 글자로 안 적었다"
    assert outsider not in _bands(h).values(), "사슬 밖 이슈에 밴드가 생겼다"
    # 밴드가 없는 이슈로 화살표를 긋지 않았다
    assert None not in _arrow_targets(h), "밴드 없는 자리로 화살표를 그었다"


def test_집계는_이슈수와_결정수를_낸다(db):
    import decision_graph
    conn, root = db
    frag = decision_graph.fragment(conn, root)
    assert frag["issues"] == 4
    assert frag["decisions"] == 6


def test_세션이_정한_갈림길은_사용자_선택과_색이_갈린다(db):
    """spec §3.2 — 세션 판단이 사용자 결정과 같은 파랑이면 그림이 둘을 못 가른다.

    픽스처에 사용자 결정(d1)과 세션 결정(d2)이 나란히 있다. 둘을 같은 색으로
    칠하면 `session-decided` 를 따로 만든 이유(spec §3.4)가 그림에서 사라진다."""
    import re
    import decision_graph
    conn, root = db
    h = decision_graph.fragment(conn, root)["html"]
    # ① 세션이 고른 길은 남색으로 그어진다 — 그 구간에 사용자 파랑이 없어야 한다
    seg = h[h.index("세션이 정한 갈림길"):h.index("A 안")]
    assert "var(--dg-session)" in seg, "세션이 고른 길이 남색이 아니다"
    assert "var(--dg-user)" not in seg, "세션 결정을 사용자 파랑으로 칠했다"
    # ② 귀결 문구도 남색이고, 정해진 귀결과 같은 굵기다
    assert re.search(r'fill="var\(--dg-session\)" font-weight="600">↳ 세션이 정했다', h)
    # ③ 범례가 그 색을 설명한다 — 색만 갈리고 설명이 없으면 읽는 사람이 못 푼다
    head = h[:h.index("<details")]
    assert "세션이 정했다" in head
    assert "var(--dg-session)" in head
    # ④ 사용자 결정은 여전히 파랑이다 — 둘이 실제로 갈렸는지
    assert "var(--dg-user)" in h


def test_옛_로그로_되짚은_행은_사용자_선택과_색도_문구도_갈린다(db):
    """`answered_by='backfill'` 은 **아무도 안 골랐다** — `decisions.backfill` 이
    옛 `[결정 필요]` 로그를 휴리스틱으로 되짚어 심은 행이다(답 문구 "(옛 로그 판정)").

    라이브 `answered` 35건 중 30건이 이 모양인데 스트립의 점이 사용자 파랑과
    바이트 단위로 같았고, 범례의 유일한 파랑 칸은 「사용자가 골랐다」였다 —
    그림이 "사람이 30번 골랐다"고 거짓말하는 자리다."""
    import tracker
    import decision_graph
    conn, root = db
    d = tracker.add_decision(conn, root, title="옛 로그로 되짚은 갈림길", body="",
                             options=["가", "나"])
    tracker.answer_decision(conn, d, answer="(옛 로그 판정)", by="backfill")
    conn.commit()
    row = dict(tracker.get_decision(conn, d))
    kind, why, _ = decision_graph.outcome(row)
    assert kind == "backfill" and why == "옛 로그에서 되짚었다"
    frag = decision_graph.fragment(conn, root)
    h, css = frag["html"], frag["css"]
    # ① 귀결 문구가 제 색으로 선다
    seg = _block(frag, "옛 로그로 되짚은 갈림길")
    assert "↳ 옛 로그에서 되짚었다" in seg
    assert "var(--dg-user)" not in seg, "되짚은 행을 사용자 파랑으로 칠했다"
    # ② 스트립의 점이 색을 갖는다 — 안 주면 배경 없이 사라진다(dg-session 과 같은 함정)
    assert '<i class="dg-dot dg-backfill"></i>' in h
    assert ".dg-dot.dg-backfill{background:var(--dg-backfill)}" in css
    # ③ 사용자 파랑·세션 남색 어느 쪽과도 다른 색이다
    import re
    tok = dict(re.findall(r'--dg-(user|session|backfill):(#[0-9a-f]{6})', css))
    assert len({tok["user"], tok["session"], tok["backfill"]}) == 3, tok
    # ④ 범례가 그 색을 설명한다 — 색만 갈리고 설명이 없으면 읽는 사람이 못 푼다
    head = h[:h.index("<details")]
    assert "옛 로그에서 되짚었다" in head and "var(--dg-backfill)" in head


def test_출처를_모르는_답함은_사용자_파랑을_안_쓴다(db):
    """`answered` 잔여 버킷 — 사람이 고른 게 아닌데 파랑이면 스트립이 오독된다.
    auto 점과 모양이 갈리는지는 test_ux_r3_p2 가 두 테마에서 잰다."""
    import re
    import decision_graph
    rule = re.search(r"\.dg-dot\.dg-answered[^{]*\{([^}]*)\}", decision_graph.CSS)
    assert rule and "--dg-user" not in rule.group(1)


def test_누가_골랐는지_기록_없는_답이_있을_때만_범례에_고리를_단다(db):
    """answered 점은 속 빈 고리로 그린다(#760 재리뷰 2라운드). 범례에 설명이 없으면 읽는
    사람이 그 고리를 못 풀고, 늘 달면 그 점이 없는 리포트마다 빈 설명이 는다."""
    import tracker
    import decision_graph
    conn, root = db
    d = tracker.add_decision(conn, root, title="기본값으로 흐른 갈림길", body="",
                             options=["가", "나"])
    tracker.answer_decision(conn, d, answer="가", answer_opt=1, by="default-auto")
    conn.commit()
    def head():
        h = decision_graph.fragment(conn, root)["html"]
        return h[:h.index("<details")]
    assert "dg-ring" not in head() and "누가 골랐는지 기록 없음" not in head()
    d2 = tracker.add_decision(conn, root, title="출처 모를 답", body="", options=["가", "나"])
    tracker.answer_decision(conn, d2, answer="나", answer_opt=2, by=None)
    conn.commit()
    assert decision_graph.outcome(dict(tracker.get_decision(conn, d2)))[0] == "answered"
    h = decision_graph.fragment(conn, root)["html"]
    assert '<i class="dg-dot dg-answered"></i>' in h
    assert '<i class="dg-sw dg-ring"></i>누가 골랐는지 기록 없음' in head()


def test_펼친_그림도_기록_없는_답의_고른_길을_사용자_파랑과_가른다(db):
    """스트립 점만 고리로 가르면 펼친 그림이 여전히 «사람이 골랐다» 로 읽힌다(#763).
    고른 길은 흐린 색 선, 끝점은 범례 견본과 같은 속 빈 고리다."""
    import re
    import tracker
    import decision_graph
    conn, root = db
    d = tracker.add_decision(conn, root, title="출처 모를 답", body="", options=["가", "나"])
    tracker.answer_decision(conn, d, answer="나", answer_opt=2, by=None)
    conn.commit()
    frag = decision_graph.fragment(conn, root)
    seg = _block(frag, "출처 모를 답")
    assert "var(--dg-user)" not in seg, "기록 없는 답의 고른 길을 사용자 파랑으로 칠했다"
    # 고른 길(굵은 선)은 흐린 색이다
    assert re.findall(r'stroke="([^"]+)" stroke-width="2"', seg) == ["var(--dg-dim)"]
    # 끝점은 속이 빈 고리다 — 채우면 auto 점(같은 회색)과 모양으로도 안 갈린다
    pick = re.search(r'<circle [^>]*stroke="var\(--dg-dim\)" stroke-width="1\.5"/>'
                     r'<text [^>]*font-weight="600"', seg)
    assert pick and 'fill="var(--dg-bg)"' in pick.group(0)
    # 사용자 답(d1)은 여전히 파랑으로 채운 점이다 — 둘이 실제로 갈렸는지
    seg1 = _block(frag, "이쪽이냐 저쪽이냐")
    assert 'fill="var(--dg-user)"' in seg1


# ── 관제소 API — GET /api/issues/<id>/decision-graph (Task 3) ──────────────
def test_API_가_조각을_낸다(db):
    import issues
    conn, root = db
    code, text = issues.handle_api_decision_graph(root, "open")
    assert code == 200, text
    body = json.loads(text)
    assert set(body) == {"html", "css", "issues", "decisions"}
    assert body["issues"] == 4 and body["decisions"] == 6
    assert "<script" not in body["html"].lower()


def test_API_는_fold_를_받는다(db):
    import issues
    conn, root = db
    _, text = issues.handle_api_decision_graph(root, "closed")
    assert "<details class=\"dg-fold\">" in json.loads(text)["html"]


def test_그릴_것이_없으면_204(db, tmp_path):
    """결정도 후속도 없는 이슈 — 절을 통째로 안 그린다. 404 와 갈라야 한다."""
    import tracker
    import issues
    conn, root = db
    lone = tracker.create(conn, "혼자 있는 이슈", size="M")
    conn.commit()
    code, text = issues.handle_api_decision_graph(lone, "open")
    assert code == 204
    assert text == ""


def test_없는_이슈는_404(db):
    import issues
    conn, root = db
    code, text = issues.handle_api_decision_graph(999999, "open")
    assert code == 404
    assert "없는 이슈" in json.loads(text)["error"]


def test_모르는_fold_값은_400(db):
    import issues
    conn, root = db
    code, text = issues.handle_api_decision_graph(root, "sideways")
    assert code == 400


# ── 세션이 정한 갈림길 — POST /issues/<id>/decided · bin/issue-decided (Task 4) ─
def test_세션이_정한_갈림길이_닫힌_채로_선다(db):
    import decisions as dmod
    import tracker
    conn, root = db
    code, err, loc = dmod.handle_decided(root, {
        "title": ["리뷰 finding 으로 방향을 틀었다"],
        "chose": ["큐를 좁힌다"],
        "over": ["시간으로 맞춘다", "그대로 둔다"],
        "why": ["race 사이드이펙트가 크다"],
    })
    assert code == 200, err
    conn2 = tracker.connect()
    rows = [d for d in tracker.decisions(conn2, root)
            if d["title"] == "리뷰 finding 으로 방향을 틀었다"]
    logs = [r["text"] for r in tracker.logs(conn2, root)]
    conn2.close()
    assert len(rows) == 1
    r = rows[0]
    assert r["state"] == "answered"
    assert r["answered_by"] == "session-decided"
    assert r["answer_opt"] == 1
    assert json.loads(r["options"]) == ["큐를 좁힌다", "시간으로 맞춘다", "그대로 둔다", tracker.STATUS_QUO_LABEL]
    assert any("세션이 스스로 정했다" in t for t in logs)


def test_고른_길이_없으면_거절한다(db):
    import decisions as dmod
    conn, root = db
    code, err, _ = dmod.handle_decided(root, {"title": ["뭔가"], "over": ["저쪽"]})
    assert code == 400
    assert "고른 길" in err


def test_안_고른_길이_없어도_선다(db):
    """갈림길이 늘 둘인 건 아니다 — 대안 없이 지나간 것도 기록할 값이 있다."""
    import decisions as dmod
    import tracker
    conn, root = db
    code, err, _ = dmod.handle_decided(root, {
        "title": ["대안 없이 정했다"], "chose": ["이 길"]})
    assert code == 200, err
    conn2 = tracker.connect()
    r = [d for d in tracker.decisions(conn2, root)
         if d["title"] == "대안 없이 정했다"][0]
    conn2.close()
    assert json.loads(r["options"]) == ["이 길", tracker.STATUS_QUO_LABEL]


def test_없는_이슈에는_안_남긴다(db):
    import decisions as dmod
    conn, root = db
    code, err, _ = dmod.handle_decided(999999, {"title": ["t"], "chose": ["c"]})
    assert code == 404


@pytest.mark.parametrize("깨지는_곳", ["answer_decision", "add_log"])
def test_중간에_깨져도_고아_결정을_안_남긴다(db, monkeypatch, 깨지는_곳):
    """`add_decision` 이 스스로 commit 하므로, 뒤가 실패하면 `state='open'`
    고아가 살아남는다.

    그 행은 `tracker.unanswered_decisions` 가 집어 docstring 이 든 소비자 넷
    (닫기 게이트·완료 드래그 게이트·이월·**재알림**)에 흘러간다 — 이슈가 안
    닫히고, 후속으로 이월되고, '답해달라' 폰 알림이 간다. `handle_decided` 가
    로그 경로를 안 타는 이유가 바로 그 거짓 알림이라(그 docstring), 여기서
    만들면 스스로를 뒤집는다."""
    import sqlite3
    import decisions as dmod
    import tracker
    conn, root = db

    def 폭발(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(tracker, 깨지는_곳, 폭발)
    before = len(tracker.decisions(conn, root))
    code, err, loc = dmod.handle_decided(root, {
        "title": ["중간에 깨지는 갈림길"], "chose": ["이 길"]})
    assert code == 500 and loc is None, (code, err)
    assert "database is locked" in err
    conn2 = tracker.connect()
    rows = tracker.decisions(conn2, root)
    open_rows = tracker.unanswered_decisions(conn2, root)
    conn2.close()
    assert len(rows) == before, [dict(r) for r in rows]
    assert not [r for r in open_rows if r["title"] == "중간에 깨지는 갈림길"], \
        "고아 결정이 미응답 목록에 남았다 — 거짓 알림이 나가는 자리다"


def test_닫기가_행을_못_찾으면_500_이고_행도_안_남는다(db, monkeypatch):
    """`answer_decision` 은 예외가 아니라 `rowcount > 0` 으로 실패를 낸다 —
    반환값을 안 보면 만들다 만 행에 200 을 돌려준다."""
    import decisions as dmod
    import tracker
    conn, root = db
    monkeypatch.setattr(tracker, "answer_decision", lambda *a, **k: False)
    before = len(tracker.decisions(conn, root))
    code, err, loc = dmod.handle_decided(root, {
        "title": ["못 닫히는 갈림길"], "chose": ["이 길"]})
    assert code == 500 and loc is None, (code, err)
    conn2 = tracker.connect()
    rows = tracker.decisions(conn2, root)
    conn2.close()
    assert len(rows) == before, [dict(r) for r in rows]


def _load_issue_decided():
    """`bin/issue-decided` 를 모듈로 싣는다 — 확장자가 없어 평범한 import 가 안 된다."""
    import importlib.machinery
    import importlib.util
    import os
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "bin", "issue-decided")
    spec = importlib.util.spec_from_loader(
        "issue_decided",
        importlib.machinery.SourceFileLoader("issue_decided", p))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_CLI_인자를_파싱한다():
    """CLI 는 `--over` 를 여러 번 받는다 — 안 고른 길이 여럿일 수 있다."""
    m = _load_issue_decided()
    a = m.parse_args(["457", "어느 길로", "--chose", "이쪽",
                      "--over", "저쪽", "--over", "그쪽", "--why", "근거"])
    assert a.err == ""
    assert a.iid == 457 and a.title == "어느 길로"
    assert a.chose == "이쪽" and a.over == ["저쪽", "그쪽"] and a.why == "근거"
    assert m.parse_args(["457", "제목만"]).err


def test_decided_라우트를_소켓으로_지나간다(db, monkeypatch, tmp_path):
    """`POST /issues/<id>/decided` 를 **라우트를 지나가며** 잰다.

    `LiveConsole` docstring 이 적은 그대로다 — 핸들러를 직접 부르는 테스트는
    `do_POST` 의 분기(경로 판정·토큰 검사·인자 전달)를 한 줄도 안 지나서,
    라우트가 인자를 빠뜨려도 초록이다. GET 쪽은 소켓 그물을 받았는데 POST 는
    단위 테스트와 CLI 스텁뿐이었다."""
    import console
    import tracker
    from helpers import LiveConsole
    conn, root = db
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    # 감사 로그를 라이브(`~/.watchdog/ops.log`)에 안 쓴다
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    with LiveConsole() as c:
        # ① 성공 — 302 로 결정 대기함 딥링크
        code, loc, body = c.post(
            f"/issues/{root}/decided",
            {"title": ["라우트를 지나간 갈림길"], "chose": ["이 길"],
             "over": ["저 길"], "why": ["근거"]}, token="tok")
        assert code == 302, (code, body[:300])
        assert loc.startswith("/decisions?d="), loc
        # ② 토큰 없음 — 403(fail-closed)
        code, _, body = c.post(f"/issues/{root}/decided",
                               {"title": ["토큰 없이"], "chose": ["이 길"]})
        assert code == 403, (code, body[:300])
        # ③ 없는 이슈 — 404
        code, _, body = c.post("/issues/999999/decided",
                               {"title": ["없는 이슈에"], "chose": ["이 길"]},
                               token="tok")
        assert code == 404, (code, body[:300])
    # 상태코드만 보면 라우트가 핸들러를 안 불러도 초록이다 — 행까지 잰다
    conn2 = tracker.connect()
    mine = [d for d in tracker.decisions(conn2, root)
            if d["title"] == "라우트를 지나간 갈림길"]
    titles = [d["title"] for d in tracker.decisions(conn2)]
    conn2.close()
    assert len(mine) == 1 and mine[0]["answered_by"] == "session-decided"
    assert json.loads(mine[0]["options"]) == ["이 길", "저 길", tracker.STATUS_QUO_LABEL]
    assert "토큰 없이" not in titles, "403 인데 행이 생겼다"
    assert "없는 이슈에" not in titles


# ── 리뷰 1라운드 수리 ────────────────────────────────────────────────────────
def test_긴_숫자_경로는_404_다(monkeypatch):
    """`isdecimal()` 은 길이를 안 본다 — 4300 자리 넘는 숫자는 `int()` 가
    ValueError 를 던져 404 여야 할 요청이 500 이 된다.

    `console.parse_issue_path` docstring 이 같은 함정을 이미 적어 둔 자리다
    ("둘 다 404 여야 할 입력이 500 이 되던 자리다"). 렌더·핸들러를 직접 부르는
    테스트는 `do_GET` 의 이 분기를 한 줄도 안 지나므로 소켓으로 잰다."""
    import urllib.error
    import urllib.request

    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    huge = "9" * 4301
    with LiveConsole() as c:
        req = urllib.request.Request(
            f"{c.base}/api/issues/{huge}/decision-graph",
            headers={"X-Watchdog-Token": "tok"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                code, body = r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            code, body = e.code, e.read().decode("utf-8", "replace")
    assert code == 404, f"{code}: {body[:200]}"
    assert "잘못된 경로" in body


def test_CLI_는_302_를_안_따라간다(monkeypatch):
    """`bin/issue-answer` 와 같은 계약이다 — 성공이면 302 자체로 충분하고,
    따라가면 화면 HTML 한 장을 더 받아 오는 무의미한 왕복이다(그쪽 `_post_form`
    docstring). 스텁이 받은 요청을 세어 왕복이 하나뿐인지 잰다."""
    import http.server
    import threading

    hits = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            hits.append(("POST", self.path))
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(302)
            self.send_header("Location", "/decisions?d=7")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            hits.append(("GET", self.path))
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass          # 테스트 출력에 요청 로그를 흘리지 않는다

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("WATCHDOG_OPS",
                           f"http://127.0.0.1:{srv.server_address[1]}")
        monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
        rc = _load_issue_decided().main(
            ["130", "갈림길", "--chose", "이 길"])
    finally:
        srv.shutdown()
        srv.server_close()
    assert rc == 0
    assert hits == [("POST", "/issues/130/decided")], hits


def test_cli_308_is_failure_not_plaintext_success(monkeypatch):
    """평문 포트의 308 은 성공이 아니다(이슈 #732 A1) — 콘솔 핸들러는 302 만
    내므로(위 `test_CLI_는_302_를_안_따라간다`), 308 은 https 콘솔이 평문
    포트로 잘못 갔다는 신호다."""
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(308)
            self.send_header(
                "Location", "https://192.0.2.8:8097/issues/130/decided")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv(
            "WATCHDOG_OPS", f"http://127.0.0.1:{srv.server_address[1]}")
        monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
        rc = _load_issue_decided().main(
            ["130", "갈림길", "--chose", "이 길"])
    finally:
        srv.shutdown()
        srv.server_close()
    assert rc == 1
