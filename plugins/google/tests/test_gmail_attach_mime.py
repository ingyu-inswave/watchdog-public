"""gmail.py send --attach 의 첨부 MIME 형식 — 확장자로 정한다.

모든 첨부를 application/octet-stream 으로 붙이면 받는 쪽(Gmail 웹 포함)이 PNG 를 그림으로
보이지 않는다(2026-12-04 견본 메일 실측: 인라인은 image/png, 같은 파일의 첨부는 octet-stream).
모르는 확장자만 octet-stream 으로 남긴다."""
import email
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gapi"))
import gmail

CONFIG = {"email": "me@example.com"}
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def _attachments(tmp_path, names, **kw):
    paths = []
    for n in names:
        p = tmp_path / n
        p.write_bytes(PNG if n.endswith(".png") else b"{}")
        paths.append(str(p))
    msg = gmail.build_message(CONFIG, "", "제목", "본문", attachments=paths, **kw)
    parsed = email.message_from_bytes(msg.as_bytes())
    return {part.get_filename(): part for part in parsed.walk()
            if part.get_content_disposition() == "attachment"}


def test_png_attachment_is_image_png(tmp_path):
    got = _attachments(tmp_path, ["sync-flow.png"])
    part = got["sync-flow.png"]
    assert part.get_content_type() == "image/png"
    assert part.get_payload(decode=True) == PNG


def test_known_types_follow_extension(tmp_path):
    got = _attachments(tmp_path, ["a.json", "b.zip", "c.jpg"])
    assert got["a.json"].get_content_type() == "application/json"
    assert got["b.zip"].get_content_type() == "application/zip"
    assert got["c.jpg"].get_content_type() == "image/jpeg"


def test_unknown_extension_stays_octet_stream(tmp_path):
    got = _attachments(tmp_path, ["raw.unknownext"])
    assert got["raw.unknownext"].get_content_type() == "application/octet-stream"


def test_content_type_carries_name_for_old_clients(tmp_path):
    got = _attachments(tmp_path, ["그림.png"])
    part = got["그림.png"]
    assert part.get_param("name") is not None


def test_inline_and_attachment_together(tmp_path):
    img = tmp_path / "x.png"
    img.write_bytes(PNG)
    got = _attachments(tmp_path, ["x.png"], html="<img src='cid:x'>",
                       inline_images=[("x", str(img))])
    assert got["x.png"].get_content_type() == "image/png"


def _inline(tmp_path, names, html):
    """(파싱한 HTML, 인라인 파트 목록). Gmail 웹이 초안을 다시 저장해도 남기는 것은
    Content-ID 와 X-Attachment-Id 가 같은 `ii_…` 인 파트뿐이다(2026-12-04 실측, 이슈 #2369)."""
    img = tmp_path / "x.png"
    img.write_bytes(PNG)
    msg = gmail.build_message(CONFIG, "", "제목", "본문", html=html,
                              inline_images=[(n, str(img)) for n in names])
    parsed = email.message_from_bytes(msg.as_bytes())
    body = next(p for p in parsed.walk() if p.get_content_type() == "text/html")
    parts = [p for p in parsed.walk() if p.get_content_disposition() == "inline"]
    for p in parts:
        assert p["Content-ID"] == f"<{p['X-Attachment-Id']}>"
    return body.get_payload(decode=True).decode(), [p["X-Attachment-Id"] for p in parts]


def test_inline_uses_gmail_own_shape(tmp_path):
    html, ids = _inline(tmp_path, ["sync-flow"], '<img src="cid:sync-flow">')
    assert ids == ["ii_syncflow"]
    assert html == '<img src="cid:ii_syncflow">'


def test_inline_name_that_is_prefix_of_another(tmp_path):
    html, ids = _inline(tmp_path, ["chart1", "chart10"],
                        "<img src='cid:chart10'><img src=cid:chart1>")
    assert ids == ["ii_chart1", "ii_chart10"]
    assert html == "<img src='cid:ii_chart10'><img src=cid:ii_chart1>"


def test_inline_already_gmail_shape_is_kept(tmp_path):
    html, ids = _inline(tmp_path, ["ii_logo"], '<img src="cid:ii_logo">')
    assert ids == ["ii_logo"]
    assert html == '<img src="cid:ii_logo">'


def test_inline_ids_stay_distinct_after_cleanup(tmp_path):
    """기호를 빼면 같아지거나 비는 이름도 서로 다른 그림을 가리킨다."""
    html, ids = _inline(tmp_path, ["a-b", "ab", "그림", "표"],
                        '<img src="cid:a-b"><img src="cid:ab">'
                        '<img src="cid:그림"><img src="cid:표">')
    assert len(set(ids)) == 4
    assert all(i.startswith("ii_") and i.isascii() and len(i) > 3 for i in ids)
    assert html == "".join(f'<img src="cid:{i}">' for i in ids)


def test_inline_leaves_unknown_cid_alone(tmp_path):
    html, _ = _inline(tmp_path, ["a"], '<img src="cid:a"><img src="cid:other">')
    assert html == '<img src="cid:ii_a"><img src="cid:other">'
