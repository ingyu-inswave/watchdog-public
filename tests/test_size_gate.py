"""#703 — 크기 게이트(spec §6.1.1). 게이트는 출처를 안 본다."""
import ast
import pathlib
import re

import issues
import tracker
from helpers import module_sources


def test_create_without_size_is_rejected(conn):
    assert tracker.create(conn, "크기 없는 이슈") is None


def test_create_with_size_succeeds(conn):
    assert tracker.create(conn, "크기 있는 이슈", size="M") is not None


def test_gate_ignores_src_web(conn):
    """웹이라고 봐주지 않는다."""
    tracker.set_src("web", "빠른등록 폼")
    try:
        assert tracker.create(conn, "웹에서 크기 없이") is None
    finally:
        tracker.clear_src()


def test_gate_ignores_src_cli(conn):
    tracker.set_src("cli", "issue-new")
    try:
        assert tracker.create(conn, "CLI 에서 크기 없이") is None
    finally:
        tracker.clear_src()


def test_gate_ignores_src_child(conn):
    """후속이 적체의 66% 다 — 여기가 빠지면 게이트가 무의미해진다."""
    assert tracker.create(conn, "후속인데 크기 없이", src=("child", "#1 후속")) is None


def test_idea_is_exempt(conn):
    """인박스 담기(kind='idea')는 issue_task 뷰 밖이라 판정 큐에 안 든다.

    면제 조건은 출처가 아니라 kind 다 — 출처로 가르면 두 번 어긋난다."""
    assert tracker.create(conn, "생각거리", kind="idea") is not None


def test_promote_fills_empty_size(conn):
    """조각(kind='idea')은 size 없이 태어나는 게 정상이지만, 승격 순간
    size 게이트 대상(issue_task 뷰, kind<>'idea')으로 넘어간다 — 거기서도
    비어 있으면 "size 빈 이슈 = 게이트 이전 소급분" 불변식이 게이트
    이후에도 계속 깨진다(독립 리뷰 지적, tracker.promote 는 UPDATE 라
    create 의 게이트가 원천적으로 안 닿는다)."""
    idea_iid = tracker.create(conn, "크기 없는 조각", kind="idea")
    row = conn.execute("SELECT size FROM issue WHERE id=?",
                       (idea_iid,)).fetchone()
    assert row["size"] is None
    assert tracker.promote(conn, idea_iid)
    row = conn.execute("SELECT size, kind FROM issue WHERE id=?",
                       (idea_iid,)).fetchone()
    assert row["kind"] == "normal"
    assert row["size"] == "M"


def test_promote_keeps_existing_size(conn):
    """조각도 size 를 받을 수 있다(드문 경로) — 승격이 그 값을 M 으로
    덮어쓰면 안 된다."""
    idea_iid = tracker.create(conn, "크기 있는 조각", kind="idea", size="L")
    assert tracker.promote(conn, idea_iid)
    row = conn.execute("SELECT size FROM issue WHERE id=?",
                       (idea_iid,)).fetchone()
    assert row["size"] == "L"


def test_bad_size_still_rejected(conn):
    assert tracker.create(conn, "이상한 크기", size="XL") is None


def test_merge_register_inherits_largest_source_size(conn):
    """병합 이슈는 원본 중 가장 큰 size 를 쓴다 — brief 표에 없던 14번째
    자리(tracker.py:3461, merge_register 내부의 맨 `create(`). AST 그물이
    실측으로 잡아 표를 교정했다."""
    a = tracker.create(conn, "원본1", size="S")
    b = tracker.create(conn, "원본2", size="L")
    new_id, err = tracker.merge_register(conn, [a, b], "병합", "")
    assert err is None
    row = conn.execute("SELECT size FROM issue WHERE id=?",
                       (new_id,)).fetchone()
    assert row["size"] == "L"


def _legacy_sizeless(conn, title="레거시"):
    """게이트 이전에 만들어졌던 것처럼 size 가 NULL 인 판정 큐 행(kind<>'idea')
    을 흉내낸다. create() 는 게이트 때문에 이 조합을 직접 못 만드니 일단
    만든 뒤 지운다 — test_migrate_old_db_gains_new_columns 의 raw-SQL 레거시
    흉내와 같은 수법이다."""
    iid = tracker.create(conn, title, size="M")
    conn.execute("UPDATE issue SET size=NULL WHERE id=?", (iid,))
    conn.commit()
    return iid


def _edit_size(html):
    """편집 폼의 크기 고르개만 — 「후속 등록」 탭의 크기 칸이 DOM 에서 앞에 선다(이슈 #20621, 기록이 본문 앞)."""
    return html.split('<div class="pane edit">')[1].split('name="size"')[1].split("</select>")[0]


def test_legacy_row_edit_form_shows_blank_size_selected(conn):
    """size 없는 판정 큐 행을 열면 크기 select 에 미지정이 뜨고 그게
    선택돼 있다 — 라운드 2 가 이걸 빼고 'M' 을 미리 골라 버렸었다(독립
    리뷰, 라운드 3)."""
    iid = _legacy_sizeless(conn)
    _code, html = issues.render_issue_detail("tok", iid)
    block = _edit_size(html)
    assert '<option value="" selected>' in block
    assert '<option value="M" selected>' not in block


def test_triaged_row_edit_form_has_no_blank_size_option(conn):
    """이미 크기가 있는 행은 미지정 옵션 자체가 없다 — 라운드 2 가 막은
    "판정 지우기"가 라운드 3 으로 되살아나면 안 된다."""
    iid = tracker.create(conn, "판정됨", size="S")
    _code, html = issues.render_issue_detail("tok", iid)
    block = _edit_size(html)
    assert '<option value=""' not in block


def test_legacy_row_survives_unrelated_edit_with_size_untouched(conn):
    """size=None 행을 열어 제목만 고쳐 저장해도 size 는 그대로 None 이다
    — 라운드 2 가 새로 낸 회귀(독립 리뷰, 시뮬레이션으로 확인됨):
    handle_update 가 폼을 통째로 다시 제출하는데 select 가 'M' 을 미리
    골라 뒀던 탓에 사용자가 고른 적 없는 값이 저장됐었다.

    렌더가 미리 고른(selected) 값을 실제로 뽑아 그대로 되제출한다 —
    "사용자가 셀렉트를 안 건드리면 브라우저는 selected 옵션을 보낸다"를
    흉내내는 것이 이 테스트의 요점이다. size='' 를 직접 박아 넣으면 이
    회귀를 통과시켜 버린다(render 가 무엇을 고르든 상관없어져 라운드 3
    수정 전에도 GREEN 이 됐다 — 실측으로 확인)."""
    iid = _legacy_sizeless(conn)
    _code, html = issues.render_issue_detail("tok", iid)
    block = _edit_size(html)
    m = re.search(r'<option value="([^"]*)" selected', block)
    preselected_size = m.group(1) if m else ""
    code, _body, _loc = issues.handle_update(
        iid, {"title": ["새 제목"], "kind": ["normal"],
              "size": [preselected_size]})
    assert code == 200
    row = tracker.get(conn, iid)
    assert row["title"] == "새 제목"
    assert row["size"] is None


def test_triaged_row_size_is_a_noop_but_rest_of_update_applies(conn):
    """size='' 는 그 필드만 흘리는 no-op 이지 update 전체를 막는 게
    아니다(라운드 2 의 요점) — 같이 보낸 title 은 저장되고 size 는
    원래 값(S)을 유지한다. 이걸 안 잠그면 다음 사람이 이 가드를
    "거절"로 단순화해도 다른 테스트가 안 잡는다(독립 리뷰, 라운드 2
    커버리지 구멍)."""
    iid = tracker.create(conn, "원제목", size="S")
    ok = tracker.update(conn, iid, title="바뀐 제목", size="")
    assert ok is True
    row = tracker.get(conn, iid)
    assert row["title"] == "바뀐 제목"
    assert row["size"] == "S"


def test_form_size_beats_factory_default(conn):
    """폼·CLI 가 실은 size 가 공장값을 이긴다.

    이 테스트가 없으면 handle_create 가 폼 값을 버려도 AST 그물은 초록이다
    (`size=` 는 있으니까). `bin/issue-new --size L` 이 조용히 M 이 되는
    결함이 정확히 그 모양이었다."""
    tracker.set_src("cli", "issue-new")
    try:
        code, *_ = issues.handle_create({"title": ["큰 일"], "size": ["L"]})
    finally:
        tracker.clear_src()
    row = conn.execute(
        "SELECT size FROM issue WHERE title='큰 일'").fetchone()
    assert row["size"] == "L"


def test_handoff_explicit_size_wins_over_parent(conn):
    """handle_handoff_api 도 같은 결함 모양이었다 — 시그니처에 size 가 아예
    없어 bin/issue-followup --size 를 보내도 서버가 안 읽었다(brief 표 밖,
    console.py 배선까지 함께 고친 자리)."""
    parent_id = tracker.create(conn, "부모", size="S")
    code, text = issues.handle_handoff_api(parent_id, "명시 크기 후속", "",
                                           size="L")
    assert code == 200
    m = re.match(r"followup #(\d+)", text)
    assert m
    row = conn.execute("SELECT size FROM issue WHERE id=?",
                       (int(m.group(1)),)).fetchone()
    assert row["size"] == "L"


def test_handoff_omitted_size_inherits_parent(conn):
    """size 를 안 주면 부모 크기를 승계한다 — _spawn_child 와 같은 계약."""
    parent_id = tracker.create(conn, "부모2", size="L")
    code, text = issues.handle_handoff_api(parent_id, "승계 후속", "")
    assert code == 200
    m = re.match(r"followup #(\d+)", text)
    assert m
    row = conn.execute("SELECT size FROM issue WHERE id=?",
                       (int(m.group(1)),)).fetchone()
    assert row["size"] == "L"


# --- 공급 전수: 새 호출부가 생겨도 잡히는 그물 ---

def test_every_create_call_supplies_size():
    """`tracker.create(` 를 부르는 비테스트 코드는 전부 size 를 싣거나
    kind='idea'(또는 `tracker.CHAT_KIND`) 여야 한다.

    이 그물이 없으면 다음에 누가 create 호출부를 하나 더 만들 때 그 경로가
    조용히 409 로 죽는다 — 야간 배치처럼 사람이 안 보는 자리면 며칠 뒤에야
    안다. 거절만 재고 공급을 안 재면 게이트가 멀쩡히 도는 채로 등록이
    통째로 막힌다(spec §13)."""
    missing = []
    for path in map(pathlib.Path, module_sources()):
        if path.name.startswith("test_"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        # 제 모듈에 `def create` 가 있으면 맨 이름 `create(` 는 그 함수다(plainchat.create — 안에서 tracker.create 를 따로 부른다, 이슈 #20544)
        own = any(isinstance(n, ast.FunctionDef) and n.name == "create" for n in tree.body)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            if own and isinstance(fn, ast.Name):
                continue
            name = (fn.attr if isinstance(fn, ast.Attribute)
                    else getattr(fn, "id", ""))
            if name != "create":
                continue
            if isinstance(fn, ast.Attribute) and not (
                    isinstance(fn.value, ast.Name) and fn.value.id == "tracker"):
                continue
            kws = {k.arg for k in node.keywords if k.arg}
            # 조각(kind='idea')과 일반 대화(`tracker.CHAT_KIND`, 이슈 #20544)는 `HIDDEN_KINDS` 라 게이트 밖이다 —
            # 대화가 이슈로 바뀔 때 크기를 채운다(승격과 같은 길). 리터럴 'idea' 와 이름 CHAT_KIND 둘만 안다.
            idea = any(k.arg == "kind"
                       and (isinstance(k.value, ast.Constant) and k.value.value == "idea"
                            or isinstance(k.value, ast.Attribute) and k.value.attr == "CHAT_KIND"
                            and isinstance(k.value.value, ast.Name) and k.value.value.id == "tracker")
                       for k in node.keywords)
            if "size" not in kws and not idea:
                missing.append(f"{path.name}:{node.lineno}")
    assert not missing, (
        "size 를 안 싣는 tracker.create 호출부: " + ", ".join(missing))
