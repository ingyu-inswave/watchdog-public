"""nameindex — 이름 색인(이슈 #1409 T3, 설계 4.3, UX 결정 8·13·14·49·50·52).

색인은 순수 객체다 — 항목 목록을 받아 짓고, 검색 경로는 읽기만 한다. 시간 단언은 두지 않는다
(지연 실측은 `tests/live/nameindex_bench.py`).
"""
import os
import random
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import namematch  # noqa: E402
import nameindex  # noqa: E402
from nameindex import Item, NameIndex  # noqa: E402


def _file(path, repo="edge", size=None):
    return Item(key=f"f:{repo}:{path}", kind="file", sub=repo, name=path.rsplit("/", 1)[-1], path=path,
                href=f"/code/{repo}/develop/blob/{path}", size=size, place=repo)


def _out(place, rel, size=None):
    return Item(key=f"x:{place}:{rel}", kind="file", sub=place, name=rel.rsplit("/", 1)[-1], path=rel,
                href=f"/f/{place}/{rel}", size=size, place=place)


def _sym(name, path, sub="T", line=1):
    return Item(key=f"s:edge:{path}:{line}:{name}", kind="name", sub=sub, name=name, path=path,
                href=f"/code/edge/develop/blob/{path}#L{line}", line=line)


def _issue(n, title):
    return Item(key=f"i:{n}", kind="rec", sub="issue", name=title, path="", href=f"/issues/{n}")


def _keys(res):
    return [h.item.key for h in res.rows]


def _ix(items, **kw):
    return NameIndex(items, built_at=1.0, asof="t0", **kw)


# ---------------------------------------------------------------- B9 정확 일치

def test_exact_name_first_regardless_of_kind():
    items = [
        _issue(7, "triage-sheet-2026-09-21.md 정리"),
        _sym("triageSheet20260921", "src/T.java", sub="M"),
        _out("documents", "plans/old/triage-sheet-2026-09-21.md.bak"),
        _out("documents", "triage-sheet-2026-09-21.md", size=10),
        _file("docs/triage-sheet-2026-09-210.md"),
    ]
    res = _ix(items).search("triage-sheet-2026-09-21.md")
    assert res.rows[0].item.key == "x:documents:triage-sheet-2026-09-21.md"
    assert res.rows[0].grade == 0
    assert all(h.grade > 0 for h in res.rows[1:])
    assert res.asof == "t0" and res.cut is False and res.note is None


def test_exact_ranks_above_shorter_prefix_and_kinds_filter():
    items = [_file("a/report.xlsx"), _issue(3, "report"), _sym("reportTask", "src/R.java", sub="M")]
    ix = _ix(items)
    assert _keys(ix.search("report"))[0] == "i:3"
    assert _keys(ix.search("report", kinds={"file"})) == ["f:edge:a/report.xlsx"]
    assert ix.search("report", kinds={"act"}).rows == []


def test_multi_word_exact_ignores_case_rule():
    ix = _ix([_file("a/foo-bar"), _file("a/foo-baz-bar")])
    res = ix.search("Foo BAR")
    assert res.rows[0].item.key == "f:edge:a/foo-bar" and res.rows[0].grade == 0


def test_line_suffix_is_passed_through():
    ix = _ix([_sym("StartManagerSpringConfig", "src/StartManagerSpringConfig.java")])
    res = ix.search("StartManagerSpringConfig:40")
    assert res.line == 40 and res.rows[0].grade == 0


# ---------------------------------------------------------------- 역색인·점진 좁히기

def test_first_letter_index_avoids_full_scan():
    # 5000 개 이름 모두에 q 가 들었지만 q 로 시작하거나 q 가 낱말 머리인 것은 60 개뿐
    items = [_out("documents", f"aaq{i:05d}.txt") for i in range(5000)]
    items += [_out("documents", f"q{i:03d}.md") for i in range(60)]
    ix = _ix(items)
    res = ix.search("q", limit=50)
    assert len(res.rows) == 50
    assert all(h.item.name.startswith("q") for h in res.rows)
    assert res.examined < 200, res.examined


def test_early_stop_matches_brute_force_ranking():
    """역색인·조기 멈춤·경로 단계가 전수 매김과 같은 상위 limit 을 낸다(정렬: 등급·빈틈·이름 길이·키)."""
    rnd = random.Random(1409)
    parts = ["Cluster", "Sse", "Emitter", "Service", "Edge", "Log", "Controller", "start", "manager",
             "spring", "config", "kit", "roundtrip", "emit", "remit", "sse", "echo", "interval", "qa"]
    dirs = ["src/main/java/com/inswave/sse", "docs/superpowers/evidence", "tools/watchdog", "emit/zone", "a/b/c"]
    items = []
    for i in range(1500):
        k = rnd.randint(1, 4)
        ws = [rnd.choice(parts) for _ in range(k)]
        sep = rnd.choice(["", "-", "_", "."])
        name = sep.join(ws) + rnd.choice(["", ".java", ".md", ".py", ""])
        if rnd.random() < 0.3:
            items.append(Item(key=f"s:claude:{i}", kind="name", sub="D", name=name,
                              path=f"{rnd.choice(dirs)}/{rnd.choice(parts)}.py", line=i))
        else:
            items.append(Item(key=f"f:claude:{i}", kind="file", sub="claude", name=name,
                              path=f"{rnd.choice(dirs)}/{name}"))
    ix = _ix(items)
    queries = ["c", "s", "e", "q", "cl", "se", "em", "CSE", "SSE", "emit", "Emit", "itter", "sse echo",
               "kit-r", "config", "conf", "sc", "ELC", "evidence", "zone", "a/b", "evidence/", "Cl*Se",
               "mit", "roundtrip.md", "xyz", "spring config"]
    for q in queries:
        for limit in (5, 50):
            nq = namematch.parse(q)
            ref = []
            for it in items:
                r = namematch.match(nq, it.name, it.path)
                if r is not None:
                    ref.append((r[0], r[1], len(it.name), it.key))
            ref.sort()
            want = [(g, gap, k) for g, gap, _l, k in ref[:limit]]
            got = [(h.grade, h.gap, h.item.key) for h in ix.search(q, limit=limit).rows
                   if h.alt is None and h.grade < namematch.GRADE_TYPO]
            assert got == want, (q, limit)
    # 글쇠마다 직전 memo 를 넘겨도(점진 좁히기) 찬 질의와 같은 결과다
    for full in ("ClusterSseEmitter", "sse echo interval", "kit-roundtrip.md", "EmitSvc", "config:12"):
        memo = None
        for k in range(1, len(full) + 1):
            q = full[:k]
            warm = ix.search(q, prev=memo, limit=20)
            assert _keys(warm) == _keys(ix.search(q, limit=20)), q
            memo = warm.memo


def test_prefilters_never_drop_a_name_match():
    """후보 거르개(부분수열·안쪽 대문자·조각 잇기)는 매처가 이름에서 맞추는(등급 0~4) 것을 버리지 않는다."""
    rnd = random.Random(54)
    bits = ["Cluster", "SSE", "sse", "Emitter", "XMLHttp", "http", "v2", "2026", "-", "_", ".", " ", "a", "ab",
            "Kit", "round", "trip", "합격", "선", "#", "IO", "io", "Config", "SMSC", "Handler"]
    names = ["".join(rnd.choice(bits) for _ in range(rnd.randint(1, 6))) for _ in range(400)]
    for name in names:
        for _ in range(12):
            k = rnd.randint(1, min(8, len(name)))
            pos = sorted(rnd.sample(range(len(name)), k))
            q = "".join(name[p] for p in pos).strip()
            q = "".join(c.swapcase() if rnd.random() < 0.3 else c for c in q).replace(" ", "")
            if not q or "*" in q or "/" in q:
                continue
            r = namematch.match(namematch.parse(q), name, "")
            if r is None or q.lower() == name.lower():      # 정확 일치는 거르개 밖(앞머리 층)에서 본다
                continue
            assert nameindex._prefilter(q)(name), (q, name)
            if 2 <= len(q) <= nameindex.CHAIN_MAX:
                assert nameindex._chainfilter(q)(name), (q, name)


def test_incremental_narrowing_uses_prev():
    # x·y·z 를 다 담았지만 순서가 틀린 이름이 많다 — 첫 질의가 그것들을 걸러 두면 다음 질의는 다시 안 본다
    items = [_out("documents", f"zyx{i:04d}w.txt") for i in range(3000)]
    items += [_out("documents", f"xyzw{i}.md") for i in range(3)]
    ix = _ix(items)
    first = ix.search("xyz")
    assert first.memo is not None
    cold = ix.search("xyzw")
    warm = ix.search("xyzw", prev=first.memo)
    assert _keys(warm) == _keys(cold) and len(warm.rows) == 3
    assert warm.examined < cold.examined / 10, (warm.examined, cold.examined)
    # 앞토막이 아니면 쓰지 않는다
    other = ix.search("wzyx", prev=first.memo)
    assert _keys(other) == _keys(ix.search("wzyx"))
    # 다른 색인 객체의 메모는 쓰지 않는다
    ix2 = _ix(items + [_out("documents", "xyzw-new.md")])
    assert "x:documents:xyzw-new.md" in _keys(ix2.search("xyzw", prev=first.memo))


def test_narrowing_keeps_line_suffix_and_new_words_correct():
    items = [_sym("Foo", "src/Foo.java"), _sym("FooBar", "src/FooBar.java"), _file("x/foo:bar.txt")]
    ix = _ix(items)
    m = ix.search("Foo:").memo
    assert _keys(ix.search("Foo:4", prev=m)) == _keys(ix.search("Foo:4"))
    m2 = ix.search("foo").memo
    assert _keys(ix.search("foo bar", prev=m2)) == _keys(ix.search("foo bar"))


# ---------------------------------------------------------------- 초성(X1)

def test_chosung_query():
    items = [_issue(1, "합격선 정하기"), _issue(2, "합동 결과"), _issue(3, "기록 정리"), _file("a/ㅎㄱㅅ.txt")]
    ix = _ix(items)
    res = ix.search("ㅎㄱㅅ")
    assert "i:1" in _keys(res)[:5]
    hit = next(h for h in res.rows if h.item.key == "i:1")
    assert hit.spans == ((0, 3),)
    assert "i:2" not in _keys(res)
    assert "i:1" in _keys(ix.search("ㅈㅎ"))          # 둘째 낱말 머리에서
    assert "i:1" not in _keys(ix.search("ㄱㅅ"))      # 낱말 속에서 시작하면 안 맞는다
    assert ix.search("ㅎ").rows == [] or "i:1" not in _keys(ix.search("ㅎ"))   # 자음 하나는 초성 질의가 아니다


def test_typing_with_prev_memo_matches_cold_search():
    """글쇠마다 직전 메모(`prev`)로 좁혀도 메모 없이 찾은 것과 같다 — 앞머리 층도 메모로 거른다(#1409 결정 이력 52).
    이름이 질의와 같은 항목은 대소문자 규칙·메모와 무관하게 남는다(`SS` 에서 떨어진 `sse` 가 `SSE` 의 등급 0)."""
    rnd = random.Random(52)
    parts = ["Edge", "edge", "Square", "square", "Sse", "sse", "Cluster", "kit", "Report", "tria", "ge", "_", "-"]
    items = [_file(f"d{i % 7}/" + "".join(rnd.choice(parts) for _ in range(rnd.randint(1, 4))) + rnd.choice(["", ".js"]))
             for i in range(800)]
    items.append(_file("x/sse"))
    ix = _ix(items)
    for q in ("EdgeSq", "edgesq", "SSE", "ClusterS", "triag", "kit-r", "Sq.js", "geS"):
        prev = None
        for i in range(1, len(q) + 1):
            res = ix.search(q[:i], limit=20, prev=prev)
            assert _keys(res) == _keys(ix.search(q[:i], limit=20)), q[:i]
            prev = res.memo
    res = ix.search("SSE", prev=ix.search("SS").memo)
    assert any(h.item.key == "f:edge:x/sse" and h.grade == 0 for h in res.rows), _keys(res)


def test_chosung_contiguous_word_beats_head_chain():
    """X1(#1409 결정 이력 54) — `ㅎㄱㅅ` 는 「합격선」 처럼 한 낱말의 이어진 초성이 여러 낱말 머리 잇기(「한투 구성 실측」)
    보다 위다. 잇기 맞춤도 결과엔 남는다."""
    items = [_issue(i, t) for i, t in enumerate(["한투 구성 실측", "하나 강의 시간", "한글 검색어", "기타 항목"])]
    items += [_issue(10 + i, f"관제소 개선 {i}") for i in range(6)]
    items.append(_issue(99, "이번 판 합격선 정하기"))
    res = _ix(items).search("ㅎㄱㅅ")
    keys = _keys(res)
    assert keys[0] == "i:99", keys
    assert {"i:0", "i:1", "i:2"} <= set(keys)


def test_chosung_candidates_come_from_jamo_bits():
    """초성 질의는 한글 이름 전부를 훑지 않고 낱자마다 비트를 AND 한 자리만 매긴다(#1409 결정 이력 52 — 한글 이름
    2천여 개를 매번 훑던 몫). 결과는 전부 훑은 것과 같다. 초성 표와 낱자 비트는 조각(`Segment`)마다 따로다(#2150)."""
    rnd = random.Random(7)
    syll = "가나다라마바사아자차카타파하합격선정기록동결과엔드포인트관리"
    items = [_issue(i, " ".join("".join(rnd.choice(syll) for _ in range(rnd.randint(1, 4)))
                                for _ in range(rnd.randint(1, 3)))) for i in range(400)]
    items += [_file(f"src/a{i}.java") for i in range(50)]
    ix = nameindex.Segment(items)
    table = ix._cho_table()
    for q in ("ㅎㄱㅅ", "ㄱㄹ", "ㅇㄷㅍ", "ㅈㄱ ㄱㄹ", "ㅋㅋㅋ"):
        need = set(q) - {" "}
        cands = list(ix._cho_cands(need))
        assert cands == [k for k, (_i, cs, _h) in enumerate(table) if need <= set(cs)], q
        assert len(cands) < len(table), q
    # 자모 밖 글자가 섞인 낱자 집합은 전부를 본다(거르기만 하는 길이라 결과는 같다)
    assert list(ix._cho_cands({"ㄱ", "a"})) == list(range(len(table)))
    assert list(ix._cho_cands({"ㅃ"})) == []


# ---------------------------------------------------------------- 자판 변환(B13)

def test_layout_fallback_and_note():
    items = [_file("bin/dev-up"), _file("bin/dev-down"), _file("docs/devtools.md"), _out("documents", "dev.txt"),
             _file("tools/develop-ci.yml"), _file("x/m58.json"), _issue(9, "핀 고정"), _file("y/vls-config.yml")]
    ix = _ix(items)
    # 원 질의 결과 0 → 바꾼 말로 찾고 안내
    res = ix.search("ㅇㄷㅍ")
    assert res.note == {"kind": "layout", "from": "ㅇㄷㅍ", "to": "dev", "primary": True}
    assert _keys(res)[:5] == _keys(ix.search("dev"))[:5]
    assert all(h.alt == "dev" for h in res.rows)
    assert _keys(ix.search("ㅡ58"))[0] == "f:edge:x/m58.json"
    # 원 결과가 있으면 원 결과가 위, 바꾼 말의 결과가 그 아래 따로
    res = ix.search("vls")
    assert res.rows[0].item.key == "f:edge:y/vls-config.yml" and res.rows[0].alt is None
    assert [h.item.key for h in res.rows if h.alt == "핀"] == ["i:9"]
    assert res.note == {"kind": "layout", "from": "vls", "to": "핀", "primary": False}
    # 앞 낱자 하나 + 영문
    assert "f:edge:bin/dev-up" in _keys(ix.search("ㅎdev-up"))


def test_chosung_query_vs_layout_rule():
    """자음 낱자만인 질의는 초성이자 자판 오타다(결정 이력 34). 바꾼 말이 같음·앞머리로 맞고 초성 쪽에 초성열 전체
    같음이 없으면 바꾼 말이 원 결과(B13 — `ㅇㄷㅍ` 상위 5 = `dev` 상위 5), 초성 결과는 그 아래 5개. 바꾼 말이
    앞머리로 안 맞으면(`ㅎㄱㅅ`→`grt`) 초성이 위(X1). 초성열 전체가 같은 제목이 있으면 그것이 위."""
    items = [_file("bin/dev-up"), _file("bin/dev-down"), _file("docs/devtools.md"), _file("tools/develop-ci.yml"),
             _file("a/devx.txt"), _file("b/dev.json"), _issue(1, "엔드포인트 관리"), _issue(2, "이번 판 합격선 정하기"),
             _file("x/agrt.txt")]
    ix = _ix(items)
    res = ix.search("ㅇㄷㅍ")
    assert _keys(res)[:5] == _keys(ix.search("dev"))[:5]
    assert res.note == {"kind": "layout", "from": "ㅇㄷㅍ", "to": "dev", "primary": True}
    assert "i:1" in _keys(res)[5:]                              # 초성 결과는 아래에 남는다
    res = ix.search("ㅎㄱㅅ")
    assert _keys(res)[0] == "i:2" and res.rows[0].alt is None   # 초성이 위
    assert "f:edge:x/agrt.txt" in _keys(res)[1:] and res.note["primary"] is False
    # 초성열 전체가 같은 제목(등급 0)이 있으면 초성이 이긴다
    ix = _ix(items + [_issue(3, "어디풀")])
    assert _keys(ix.search("ㅇㄷㅍ"))[0] == "i:3"


def test_jamo_query_keeps_layout_note_when_cut_during_chosung():
    """마감이 초성 갈래 중에 와도 자음 낱자 질의는 바꾼 말 행과 「자판 변환」 안내를 낸다 — 바꾼 말을 먼저 찾아 둔다
    (#1409 결정 이력 48·52: 기동 직후 `ㅇㄷㅍ` 가 note 없이 초성 행만 내던 것)."""
    items = [_file("bin/dev-up"), _file("bin/dev-down"), _file("docs/devtools.md"), _issue(1, "엔드포인트 관리")]
    ix = _ix(items)

    class Flip:
        on = False

        def is_set(self):
            return self.on

    c = Flip()
    real = ix._chosung

    def cut_inside(*a, **k):
        c.on = True                       # 초성 갈래가 도는 사이 마감이 왔다
        return real(*a, **k)

    ix._chosung = cut_inside
    res = ix.search("ㅇㄷㅍ", cancel=c)
    assert res.note == {"kind": "layout", "from": "ㅇㄷㅍ", "to": "dev", "primary": True}
    assert _keys(res)[:3] == _keys(_ix(items).search("dev"))[:3]


def test_layout_extra_rows_capped_at_five():
    items = [_file("a/abc.txt")] + [_issue(i, f"뮤 항목 {i}") for i in range(20)]
    res = _ix(items).search("ab")                  # ab → 뮤(두벌식), 뮤 항목 20개 가운데 5개만 붙는다
    alt_rows = [h for h in res.rows if h.alt]
    assert len(alt_rows) <= nameindex.LAYOUT_EXTRA


# ---------------------------------------------------------------- 오타(B14)

def test_typo_only_when_empty():
    items = [_sym("StartManagerSpringConfig", "src/StartManagerSpringConfig.java"), _sym("Config", "src/Config.java"),
             _sym("Configgy", "src/Configgy.java")]
    ix = _ix(items)
    res = ix.search("StartMangerSpringConfig")
    assert res.rows[0].item.name == "StartManagerSpringConfig"
    assert res.rows[0].grade == namematch.GRADE_TYPO
    assert res.note == {"kind": "typo", "from": "StartMangerSpringConfig", "to": "StartManagerSpringConfig"}
    # 결과가 있는 질의에는 섞지 않는다 — Configg 는 Configgy 에 맞고, Config(거리 1)는 안 나온다
    res = ix.search("Configg")
    assert _keys(res) == ["s:edge:src/Configgy.java:1:Configgy"] and res.note is None
    assert ix.search("Cnfg").rows == [] or all(h.grade < 6 for h in ix.search("Cnfg").rows)   # 4자는 퍼지 없음


# ---------------------------------------------------------------- 사본(B23)

def test_copies_grouped_by_name_and_size():
    items = [
        _out("downloads", "kit-roundtrip.mp4", size=100),
        _out("evidence", "2026-10-06-kit/kit-roundtrip.mp4", size=100),
        _out("documents", "kit-roundtrip.mp4", size=999),
        _out("code-cache", "snap/1/kit-roundtrip.mp4", size=100),
    ]
    ix = _ix(items, copy_places={"code-cache"})
    res = ix.search("kit-roundtrip.mp4", inc=True)
    by = {h.item.key: h for h in res.rows}
    assert set(by) == {"x:downloads:kit-roundtrip.mp4", "x:documents:kit-roundtrip.mp4"}
    main = by["x:downloads:kit-roundtrip.mp4"]
    assert main.copies == 2
    assert [c.key for c in main.copies_at] == ["x:evidence:2026-10-06-kit/kit-roundtrip.mp4",
                                               "x:code-cache:snap/1/kit-roundtrip.mp4"]
    assert by["x:documents:kit-roundtrip.mp4"].copies == 0
    # 저장소 파일이 있으면 그게 원본
    ix2 = _ix(items + [_file("docs/media/kit-roundtrip.mp4", size=100)], copy_places={"code-cache"})
    top = ix2.search("kit-roundtrip.mp4", inc=True).rows[0]
    assert top.item.key == "f:edge:docs/media/kit-roundtrip.mp4" and top.copies == 3


def test_copies_hidden_unless_inc():
    items = [_out("downloads", "kit-roundtrip.mp4", size=100), _out("code-cache", "snap/kit-roundtrip.mp4", size=100),
             _out("code-cache", "snap/only-here.md", size=5)]
    ix = _ix(items, copy_places={"code-cache"})
    res = ix.search("kit-roundtrip.mp4")
    assert _keys(res) == ["x:downloads:kit-roundtrip.mp4"] and res.rows[0].copies == 0
    assert ix.search("only-here").rows == []
    assert _keys(ix.search("only-here", inc=True)) == ["x:code-cache:snap/only-here.md"]


# ---------------------------------------------------------------- 접기(결정 13)

def test_java_file_folds_into_type():
    path = "webapp-manager/src/main/java/com/x/EdgeLogController.java"
    xml = "webapp-manager/src/main/resources/ui/WebContent/ui/dev/devList.xml"
    items = [_file(path), _sym("EdgeLogController", path), _sym("log", path, sub="M", line=40),
             _file(xml), _sym("devList", xml, sub="screen"), _file("docs/EdgeLogController.md")]
    ix = _ix(items)
    keys = _keys(ix.search("EdgeLogController"))
    assert f"f:edge:{path}" not in keys
    assert keys[0] == f"s:edge:{path}:1:EdgeLogController"
    hit = ix.search("EdgeLogController").rows[0]
    assert hit.folded.key == f"f:edge:{path}"
    # 파일 이름 그대로 치면 접힌 행이 파일의 등급(0)을 이어받는다
    hit = ix.search("EdgeLogController.java").rows[0]
    assert hit.item.key == f"s:edge:{path}:1:EdgeLogController" and hit.grade == 0
    assert all(s[1] <= len("EdgeLogController") for s in hit.spans)
    assert f"f:edge:{xml}" not in _keys(ix.search("devList"))
    # 파일만 고르면 접지 않는다
    assert f"f:edge:{path}" in _keys(ix.search("EdgeLogController", kinds={"file"}))
    # .md 는 접지 않는다
    assert "f:edge:docs/EdgeLogController.md" in keys


# ---------------------------------------------------------------- 마감·취소

def test_deadline_and_cancel_cut():
    items = [_out("documents", f"alpha beta {i:05d}.txt") for i in range(6000)]
    ix = _ix(items)
    full = ix.search("alpha beta")
    assert full.cut is False and len(full.rows) == 50
    res = ix.search("alpha beta", deadline=time.monotonic() - 1)
    assert res.cut is True and res.examined <= nameindex.CHECK_EVERY
    ev = threading.Event()
    ev.set()
    res = ix.search("alpha beta", cancel=ev)
    assert res.cut is True and res.examined <= nameindex.CHECK_EVERY
    assert res.note is None


# ---------------------------------------------------------------- 내걸기

def test_publish_current_swap():
    old = nameindex.current()
    try:
        nameindex.publish(None)
        assert nameindex.current() is None
        a, b = _ix([_file("a.txt")]), _ix([_file("b.txt")])
        nameindex.publish(a)
        assert nameindex.current() is a
        nameindex.publish(b)
        assert nameindex.current() is b and a.serial != b.serial
    finally:
        nameindex.publish(old)


def test_empty_query_and_empty_index():
    ix = _ix([])
    assert ix.search("abc").rows == [] and len(ix) == 0
    assert _ix([_file("a.txt")]).search("   ").rows == []


def test_module_is_pure():
    import ast
    src = open(nameindex.__file__, encoding="utf-8").read()
    mods = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            mods.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            mods.add((node.module or "").split(".")[0])
    assert mods <= {"bisect", "heapq", "itertools", "re", "time", "typing", "hangul", "namematch"}, mods
    assert "open(" not in src


def test_subs_filter_is_applied_inside_the_index_before_limit():
    """접두 종류 글자(`@`·`#`)의 갈래 거르기는 색인 안에서 — 상위 `limit` 에서 자른 뒤 거르면 50위 밖 맞는 행이
    사라진다(#1409 리뷰: 메서드 80개 + 화면 하나에서 `@fooBar` 0행). 거르지 않은 질의는 그대로 메서드가 다 선다."""
    items = [_sym(f"fooBar{i:03d}", f"src/A{i}.java", sub="M") for i in range(80)]
    items.append(_sym("fooBarScreenMain", "ui/main.xml", sub="screen"))
    items.append(_file("ui/fooBarNote.txt"))
    ix = _ix(items)
    got = ix.search("fooBar", subs={"S", "screen"}, limit=50)
    assert [h.item.name for h in got.rows] == ["fooBarScreenMain"]
    # 반대 상태 — 거르기가 없으면 상위 50 이 그대로(메서드가 앞), 다른 갈래 거르기는 그 갈래만
    plain = ix.search("fooBar", limit=50)
    assert len(plain.rows) == 50 and "fooBarScreenMain" not in [h.item.name for h in plain.rows]
    meth = ix.search("fooBar", subs={"M"}, limit=100)
    assert len(meth.rows) == 80 and {h.item.sub for h in meth.rows} == {"M"}
    # 캐시 열쇠에 갈래가 든다 — 같은 kinds·inc 의 다른 갈래 결과를 돌려주지 않는다
    again = ix.search("fooBar", subs={"S", "screen"}, limit=50)
    assert [h.item.name for h in again.rows] == ["fooBarScreenMain"]


def test_subs_filter_keeps_incremental_memo_valid():
    """점진 좁히기 메모(`bits`)는 거르기 전 후보다 — 갈래 거르기로 찾은 직전 메모로 거르지 않은 다음 글쇠를 찾아도
    찬 결과와 같다."""
    items = [_sym(f"fooBar{i:03d}", f"src/A{i}.java", sub="M") for i in range(80)]
    items.append(_sym("fooBarScreenMain", "ui/main.xml", sub="screen"))
    ix = _ix(items)
    first = ix.search("fooBa", subs={"screen"})
    warm = ix.search("fooBar", prev=first.memo, limit=100)
    cold = ix.search("fooBar", limit=100)
    assert _keys(warm) == _keys(cold) and len(cold.rows) == 81
