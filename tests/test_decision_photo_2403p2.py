"""결정 답 그림 판 2(이슈 #2403, 결정 2403.3 — 덧붙임 ①②) — 공유 결정 판의 블록마다 사진 줄(판단 27 덧붙임)과 기록의 그림 줄
(판단 25: 결정 화면 「되돌릴 수 있음」·「전체」 보기, 정보 면 기록, `[결정]` 로그 줄). 판의 동작(고르기·갈래·XHR 보내기)은
web/decpanel.js 몫이라 여기서는 마크업과 순수 함수만 잰다 — 순수 함수의 규칙은 tests/test_decpanel_js.py 가 node 위에서 잰다."""
import inspect
import re

import pytest

import batch
import decision_panel as dp
import decisions as dmod
import flow_view
import issue_file
import issues
import now_view
import timeline
import tracker
import ui
from tests.test_decision_answer_image_2394 import PNG, _img
from tests.test_decision_panel import ISSUE, SEED, _render, _row


@pytest.fixture()
def conn(monkeypatch, tmp_path):
    monkeypatch.setattr(issue_file, "FILES_DIR", str(tmp_path / "files"))
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


ONE = "[결정 필요] 화면 머리 색 — 1) 그대로 2) 강조색 · 기본값(답 없으면): 2"


# ── 판 사진 줄(Task A) ─────────────────────────────────────────────────────

def test_one_decision_panel_shows_photo_row_in_its_block():
    """결정 하나 — 블록 끝에 「사진」 줄(접지 않는다), 사진·카메라 고르기 둘. 판은 복제본이라 id·for 가 없다."""
    h = _render([_row(ONE)])
    blk = re.search(r'<fieldset class="dp-d".*?</fieldset></fieldset>', h, re.S).group(0)
    pics = re.search(r'<fieldset class="dp-q dp-pics" data-dp-pics><legend>사진</legend>.*?</fieldset>', blk, re.S).group(0)
    assert pics.count('type="file"') == 2 and pics.count("data-dp-pick") == 2
    assert 'accept="image/*,.heic,.heif" multiple' in pics and 'accept="image/*" capture="environment"' in pics
    for slot in ("data-dp-tray hidden", "data-dp-cap", "data-dp-tiles", "data-dp-mode hidden", "data-dp-prog",
                 "data-dp-msg"):
        assert slot in pics, slot
    assert " id=" not in pics and " for=" not in pics
    assert "dp-phd" not in h and dp.PANEL_PICS_FOLD not in h
    # 글은 판의 「글 덧붙이기」 그대로 — 블록마다 글 칸을 새로 두지 않는다
    assert h.count('name="note"') == 1 and "<textarea" not in pics
    # 사진 줄은 블록 안, 「보낼 답」 줄은 판 끝
    assert h.index("data-dp-pics") < h.index('class="dp-note"') < h.index("data-send")


def test_many_decisions_fold_photo_row_per_block():
    """결정 여럿 — 블록마다 접힌 「사진 붙이기」(그 블록 안에서 펴진다). 사진이 어느 결정에 붙나를 자리로 답한다."""
    h = _render([_row(ONE, did=11, seq=1), _row(SEED, did=12, seq=2)])
    blocks = re.findall(r'<fieldset class="dp-d" data-did="(\d+)".*?(?=<fieldset class="dp-d"|<details class="dp-note")', h, re.S)
    assert blocks == ["11", "12"]
    for did in ("11", "12"):
        blk = h[h.index(f'data-did="{did}"'):]
        blk = blk[:blk.index("</details>") + len("</details>")]
        assert '<details class="dp-phd dp-pics" data-dp-pics><summary>' in blk and f"{dp.PANEL_PICS_FOLD}</summary>" in blk
    assert h.count('<details class="dp-phd') == 2 and "<legend>사진</legend>" not in h


def test_card_drawer_and_panel_share_pick_tiles():
    """대화 카드 [+] 서랍과 판 사진 줄은 같은 고르기 칸(`pick_tiles`)을 쓴다 — 클래스·data 이름만 다르다."""
    assert dp.pick_tiles("dc", "data-dc-pick").replace("dc-", "dp-").replace("data-dc-pick", "data-dp-pick") \
        == dp.pick_tiles("dp", "data-dp-pick")
    src = inspect.getsource(dp._card_ans)
    assert 'pick_tiles("dc", "data-dc-pick")' in src and 'type="file"' not in src
    assert 'pick_tiles("dp", "data-dp-pick")' in inspect.getsource(dp._pics)


def test_status_quo_dimming_skips_the_photo_row():
    """현 상태 유지를 켜면 위 물음이 흐려진다 — 사진 줄(`dp-pics`)은 흐리지 않는다(서버 미리 고름·스크립트 둘 다)."""
    sq = "[결정 필요] 남길까 — 1) 넣는다 2) 뺀다 · 기본값(답 없으면): 3"
    r = _row(sq)
    m = dp.model(r)
    if m["sq_prop"]:
        h = _render([r])
        assert 'class="dp-q dp-pics' in h and 'class="dp-q off dp-pics' not in h
    assert ".dp-q:not(.dp-or):not(.dp-pics)" in ui.DECPANEL_JS


def test_pages_with_the_panel_load_the_shared_sender_first():
    """공유 판을 싣는 두 화면(지금·이슈 흐름)과 대화 화면은 보내기 공용(web/decsend.js)을 판·카드보다 먼저 싣는다."""
    h = now_view.render_page("T")
    assert h.index(f"<script>{ui.DECSEND_JS}</script>") < h.index(f"<script>{ui.DECPANEL_JS}</script>")
    src = inspect.getsource(flow_view)
    assert "<script>{ui.DECSEND_JS}</script><script>{ui.DECPANEL_JS}</script>" in src


def test_panel_photo_css_uses_shell_tokens_only():
    """새 색 값 없이 셸 토큰만(판 사진 줄·그림 줄) · 터치에서 빼기 누름 자리 44px · 갈래 단추가 없다."""
    css = ui.CSS
    a = css.index("/* 판 사진 줄(이슈 #2403 판 2")
    b = css.index("/* 그림 덮개(#2245 판 3")
    block = re.sub(r"/\*.*?\*/", "", css[a:b], flags=re.S)
    assert re.search(r"#[0-9a-fA-F]{3,8}\b", block) is None and "rgb(" not in block
    assert "@media (pointer:coarse){.dp-pic .x{top:-18px;right:-18px;width:44px;height:44px}}" in block
    assert ".dp-pic{position:relative;flex:none;width:72px;height:72px}" in block
    assert ".dgot>.dgot-x{border:1px dashed var(--control-border)" in block
    # 숨긴 자리(갈래 줄 `.dp .dp-mode{display:flex}` 등)가 `hidden` 을 이긴 사본 콘솔 실측 — 숨김 규칙이 더 세다
    assert ".dp .dp-pics [hidden]{display:none}" in block


# ── 기록 그림 줄(Task B) ─────────────────────────────────────────────────

def _answered(conn, n, *, delete=()):
    iid = tracker.create(conn, "그림 줄 시험", size="S")
    did = tracker.add_decision(conn, iid, title="어느 쪽", body="b", options=["가", "나"])
    code, _b, _l = dmod.handle_answer(did, {"opt": ["1"]}, [_img(f"p{i}.png", PNG) for i in range(n)])
    assert code == 200
    fids = [f for _n, f in dmod.answer_images(tracker.get_decision(conn, did)["answer"])]
    for k in delete:
        issue_file.delete(conn, iid, fids[k])
    return iid, did, fids


def test_got_strip_marks_deleted_attachments_dashed(conn):
    """지워진 첨부는 링크 대신 점선 칸(덮개 목록에 들지 않는다)과 줄 아래 「지워진 그림 n장 — 이슈 첨부에서 지웠다」. 첨부가
    있는지는 DB 로 잰다(`gone_fids`)."""
    iid, did, fids = _answered(conn, 3, delete=(1,))
    ans = tracker.get_decision(conn, did)["answer"]
    gone = dmod.gone_fids(conn, iid, ans)
    assert gone == {fids[1]}
    got = dmod.answer_got_html(iid, ans, gone)
    assert got.count('class="tm-shot"') == 2 and got.count('class="dgot-x"') == 1
    assert f'/file/{fids[1]}/img' not in got
    assert got.endswith('</div><p class="dgot-gone">지워진 그림 1장 — 이슈 첨부에서 지웠다</p>')
    assert "dgot-gone" not in dmod.answer_got_html(iid, ans)          # 모르면 그대로 칸


def test_got_strip_plus_n_from_six(conn):
    iid, did, _f = _answered(conn, 7)
    row = tracker.get_decision(conn, did)
    got = dmod.answer_strip(row)
    assert got.count(" hidden") == 2 and '<span class="n">+3</span>' in got
    # 첫 장 이름에 꼬리 머리가 붙지 않는다(칸의 aria-label — 사본 콘솔 실측에서 「답 그림 7장(Read 도구로…): p0.png」이었다)
    assert [n for n, _f in dmod.answer_images(row["answer"])][:2] == ["p0.png", "p1.png"]
    assert "Read 도구로" not in got


def test_decisions_record_views_show_count_text_and_strip(conn):
    """「전체」 보기의 답한 행 — 답 글은 「· 그림 n장」, 48px 줄은 `<p>` 밖, 지워진 칸·줄, 덮개 스크립트를 싣는다. 열림 보기는
    목록만이라 덮개를 싣지 않는다."""
    iid, did, fids = _answered(conn, 2, delete=(0,))
    h = dmod.render_page("tok", {"f": ["all"]})
    row = re.search(rf'<div class="row drow" id="d{did}".*?</div></div>', h, re.S).group(0)
    assert "1) 가 · 그림 2장 (" in row and "그림 1</a>" not in row
    assert '</p><div class="dgot" data-flow>' in row and 'class="dgot-x"' in row
    assert "지워진 그림 1장 — 이슈 첨부에서 지웠다" in h
    assert issue_file.path_for(iid, fids[1]) not in h
    assert f"<script>{ui.TALKMEDIA_JS}</script>" in h
    assert f"<script>{ui.TALKMEDIA_JS}</script>" not in dmod.render_page("tok", {})


def test_revert_view_row_has_strip(conn):
    iid = tracker.create(conn, "자동 확정 그림", size="S")
    did = tracker.add_decision(conn, iid, title="자동", body="b", options=["가", "나"])
    fid = issue_file.save(conn, iid, "a.png", PNG, "")
    tail = dmod.answer_images_suffix([("a.png", fid, issue_file.path_for(iid, fid))])
    tracker.answer_decision(conn, did, answer="1) 가" + tail, answer_opt=1, by="default-auto")
    conn.commit()
    h = dmod.render_page("tok", {"f": ["revert"]})
    assert "1) 가 · 그림 1장 (" in h and f'data-shot="/issues/{iid}/file/{fid}/img"' in h


def test_timeline_strip_sits_outside_the_fold_with_deleted_marks(conn):
    """정보 면 기록 — 물음 상자 접이(`details.tdq`) 밖에 그림 줄, `events` 가 지워진 첨부를 DB 로 잰다."""
    iid, did, fids = _answered(conn, 2, delete=(1,))
    evs = timeline.events(conn, iid)
    (q,) = [e for e in evs if e["kind"] == "dec_q"]
    assert q["rows"][0]["_gone"] == {fids[1]}
    h = timeline._dec_q("tok", iid, q, lambda lid: "")
    w = re.search(r'<div class="tdq-w">.*?</div>(?=</div>)', h, re.S).group(0)
    assert w.index("</details>") < w.index('<div class="dgot" data-flow>')
    assert "가 · 그림 2장</span></summary>" in w and 'class="dgot-x"' in w and "지워진 그림 1장" in w


def test_decision_log_line_shows_count_only():
    """`[결정]` 로그 줄은 글 「— 답 그림 n장」만(경로 꼬리 안 보이게) — 저장 글은 그대로, 다른 줄·사람 글은 손대지 않는다."""
    tail = dmod.answer_images_suffix([("a.png", 3, "/x/files/9/3"), ("b.png", 4, "/x/files/9/4")])
    line = f"[결정] 어느 쪽 → 1) 가{tail}"
    assert dmod.log_line_text(line) == "[결정] 어느 쪽 → 1) 가 — 답 그림 2장"
    assert dmod.log_line_text(f"[기본값 적용] 어느 쪽 → 1) 가 (자동 기본값){tail}") \
        == "[기본값 적용] 어느 쪽 → 1) 가 (자동 기본값) — 답 그림 2장"
    assert dmod.log_line_text("[결정] 어느 쪽 → A안 — 답 그림 보고 정함") == "[결정] 어느 쪽 → A안 — 답 그림 보고 정함"
    assert dmod.log_line_text(f"그냥 글{tail}") == f"그냥 글{tail}"


def test_issue_timeline_log_item_hides_the_path_tail(conn):
    iid, did, fids = _answered(conn, 2)
    (e,) = [x for x in tracker.logs(conn, iid) if x["text"].startswith("[결정]")]
    h = issues._log_item("tok", iid, "/issues", f"/issues/{iid}", e, 0)
    assert "— 답 그림 2장" in h and issue_file.path_for(iid, fids[0]) not in h
    # 고치기 폼은 저장 글 그대로
    form = issues._log_item("tok", iid, "/issues", f"/issues/{iid}", e, e["id"])
    assert issue_file.path_for(iid, fids[0]) in form


def test_issue_and_flow_pages_load_the_overlay():
    assert "<script>{ui.TALKMEDIA_JS}</script>" in inspect.getsource(issues)
    assert "<script>{ui.TALKMEDIA_JS}</script>" in inspect.getsource(flow_view)


def test_got_strip_tiles_shrink_to_row_width():
    """폰 390 정보 면 기록에서 다섯째 「+N」 칸이 카드 끝 밖으로 20px 넘쳤다(판 2 독립 확인 2회차, 판 3 사본 콘솔 실측) —
    칸은 48px 기본에서 정사각형 그대로 줄어든다. 고정 폭(flex:none·width:48px)으로 되돌리면 다시 넘친다."""
    css = re.sub(r"/\*.*?\*/", "", ui.CSS, flags=re.S)
    rule = re.search(r"\.dgot>a\.tm-shot,\.dgot>\.dgot-x\{([^}]*)\}", css).group(1)
    assert "flex:0 1 48px" in rule and "min-width:0" in rule and "aspect-ratio:1/1" in rule
    assert "flex:none" not in rule and "width:48px" not in rule
    import pathlib
    talk = (pathlib.Path(__file__).resolve().parents[1] / "web" / "talk.css").read_text(encoding="utf-8")
    t = re.search(r"#sessionchat\.talk \.dgot>a\.tm-shot\{([^}]*)\}", talk).group(1)
    assert "flex:0 1 48px" in t and "aspect-ratio:1/1" in t and "width:48px" not in t


def test_panel_photo_row_carries_limits_and_tray_lines():
    """판 사진 줄(이슈 #2403 판 3, 판단 23 = 2회차 판단 11·12) — 상한 값은 서버 상수를 사진 줄에 싣고, 막는 줄(초점을 받는다)이
    그림 줄 맨 위, HEIC 알림 줄이 그 아래·「n / 20장」 줄 위. 결정이 여럿이어도 블록마다 같은 꼴."""
    for rows in ([_row(ONE)], [_row(ONE, did=11, seq=1), _row(SEED, did=12, seq=2)]):
        h = _render(rows)
        trays = re.findall(r'<div class="dp-tray" data-dp-tray hidden[^>]*>.*?<div class="dp-tiles"', h, re.S)
        assert len(trays) == len(rows)
        for t in trays:
            assert f'data-max-n="{issue_file.MAX_UPLOAD_FILES}" data-max-bytes="{issue_file.MAX_UPLOAD_BYTES}"' in t
            assert t.index("data-dp-lim") < t.index("data-dp-heic") < t.index("data-dp-cap")
            assert re.search(r'<p class="dp-alert bad dp-lim" data-dp-lim role="alert" tabindex="-1" hidden>'
                             r'<span class="msr"[^>]*>warning</span>', t)
            assert re.search(r'<p class="dp-alert info" data-dp-heic hidden><span class="msr"[^>]*>info</span>', t)
