"""#703 — 리포트의 판정 한 문장을 컬럼으로 올린다(spec §6.4)."""
import issue_report
import tracker


def _html(meta=""):
    # 원안은 non-ASCII("본문")를 b'...' 바이트 리터럴 안에 직접 박아
    # SyntaxError 였다(bytes 리터럴은 ASCII 만 허용) — 문자열로 합친 뒤
    # 한 번에 encode 한다. 순수 ASCII 조각은 encode 해도 같은 바이트라
    # 최종 산출물은 원안과 동일하다.
    return ('<!doctype html><html><head>'
            '<meta name="generator" content="diff-report">'
            + meta
            + '</head><body>본문</body></html>').encode("utf-8")


def test_extracts_verdict_from_meta():
    data = _html('<meta name="dr-verdict" content="4화면 실 API 붙였고 probe 통과">')
    assert issue_report.extract_verdict(data) == "4화면 실 API 붙였고 probe 통과"


def test_missing_meta_is_empty_not_error():
    """옛 리포트에는 마커가 없다 — 빈 값으로 두되 업로드는 막지 않는다."""
    assert issue_report.extract_verdict(_html()) == ""


def test_unescapes_html_entities():
    """저장 때 html.escape 했으니 읽을 때 되돌린다."""
    data = _html('<meta name="dr-verdict" content="A &amp; B &lt;정리&gt;">')
    assert issue_report.extract_verdict(data) == "A & B <정리>"


def test_ignores_other_meta():
    data = _html('<meta name="description" content="딴 것">')
    assert issue_report.extract_verdict(data) == ""


def test_plain_text_report_is_empty():
    """--plain 손수 리포트는 HTML 이 아니다 — 빈 값으로 자연히 통과한다."""
    assert issue_report.extract_verdict(b"# \xea\xb7\xb8\xeb\x83\xa5 \xea\xb8\x80") == ""


def test_save_stores_verdict(conn, tmp_path):
    """서버가 저장한다 — CLI 가 아니라(D3).

    CLI 에서 뽑으면 curl 업로드가 그 경로를 통째로 비껴간다. 필수화를 서버가
    거는 것과 같은 논거다."""
    iid = tracker.create(conn, "이슈", size="M")
    data = _html('<meta name="dr-verdict" content="판정 한 문장">')
    rid = issue_report.save(conn, iid, "리포트", data)
    row = conn.execute(
        "SELECT verdict FROM issue_report WHERE id=?", (rid,)).fetchone()
    assert row["verdict"] == "판정 한 문장"
