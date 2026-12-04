# tests/test_talkmedia.py — 대화 면 미디어 순수 함수(이슈 #2245 판 3, 설계 6.9)
import base64
import builtins
import json
import os

import config
import issue_file
import talk_data as tk
import talkmedia
import textlinks
import transcript
import transcript_data as td


def test_media_type_sniffs_av_only():
    assert talkmedia.media_type(b"\0\0\0\x18ftypmp42" + b"\0" * 20) == "video/mp4"
    assert talkmedia.media_type(b"\0\0\0\x14ftypqt  " + b"\0" * 20) == "video/quicktime"
    assert talkmedia.media_type(b"\0\0\0\x14ftypM4A " + b"\0" * 20) == "audio/mp4"
    assert talkmedia.media_type(b"\x1a\x45\xdf\xa3" + b"\0" * 20) == "video/webm"
    assert talkmedia.media_type(b"OggS\0\x02" + b"\0" * 20) == "audio/ogg"
    assert talkmedia.media_type(b"ID3\x04" + b"\0" * 20) == "audio/mpeg"
    assert talkmedia.media_type(b"\xff\xfb\x90\x00" + b"\0" * 20) == "audio/mpeg"
    assert talkmedia.media_type(b"\xff\xe3\x90\x00" + b"\0" * 20) == "audio/mpeg"
    assert talkmedia.media_type(b"RIFF\0\0\0\0WAVEfmt ") == "audio/wav"
    assert talkmedia.media_type(b"\x89PNG\r\n\x1a\n" + b"\0" * 20) is None
    assert talkmedia.media_type(b"%PDF-1.7") is None
    assert talkmedia.media_type(b"") is None


def test_media_type_mp4_brands_and_lookalikes():
    for brand in (b"isom", b"mp41", b"mp42", b"avc1", b"iso2", b"M4V "):
        assert talkmedia.media_type(b"\0\0\0\x18ftyp" + brand + b"\0" * 20) == "video/mp4"
    assert talkmedia.media_type(b"\0\0\0\x18ftypheic" + b"\0" * 20) is None     # 그림 형식 — 오디오·비디오만
    assert talkmedia.media_type(b"RIFF\0\0\0\0AVI LIST") is None
    assert talkmedia.media_type(b"\xff\xd8\xff\xe0" + b"\0" * 20) is None       # JPEG 머리는 FF Dx — 안 걸린다


def test_image_paths_from_bash_text():
    t = 'capture shot --out "/srv/cache/session-proof/x/after/1.png" && ls /tmp/a.JPG, /tmp/b.txt (/srv/c.webp)'
    assert talkmedia.image_paths(t) == ["/srv/cache/session-proof/x/after/1.png", "/tmp/a.JPG", "/srv/c.webp"]
    assert talkmedia.image_paths("a.png 상대 경로는 뺀다") == []
    assert len(talkmedia.image_paths(" ".join(f"/t/{i}.png" for i in range(30)))) == 12


def test_image_paths_dedupes_and_cuts_at_boundaries():
    t = "'/a/x.png' /a/x.png `/b/y.jpeg` [/c/z.gif] <'/d/w.PNG'> /e/v.png;/f/u.webp"
    assert talkmedia.image_paths(t) == ["/a/x.png", "/b/y.jpeg", "/c/z.gif", "/d/w.PNG", "/e/v.png", "/f/u.webp"]
    assert talkmedia.image_paths("/a/x.png.bak /a/x.pngx") == []
    assert talkmedia.image_paths("") == [] and talkmedia.image_paths(None) == []


def _by_rule(text):
    """규칙의 정의(`_IMAGE_PATH` 를 그대로 `finditer`) — 선형 구현과 대조할 기준."""
    out = []
    for m in talkmedia._IMAGE_PATH.finditer(text):
        if m.group(1) not in out:
            out.append(m.group(1))
            if len(out) >= talkmedia.IMAGE_MAX:
                break
    return out


def test_image_paths_matches_the_rule_on_random_text():
    """선형 구현(Task 4 고침)이 정의 정규식과 같은 답을 낸다 — 경계 글자·대소문자·겹친 확장자·유니코드 낱말 글자를 섞은 글 4000개."""
    import random
    rnd = random.Random(2245)
    parts = ["/", "/", ".", "png", "PNG", "jpg", "jpeg", "gif", "webp", "a", "é", "x", "-", "~", ":", "+", "=", "_",
             " ", "\n", '"', "'", "(", ")", ",", ";", "|", "&", "<", ">", "[", "]", "`", "0", ".bak", "/tmp/"]
    for _ in range(4000):
        t = "".join(rnd.choice(parts) for _ in range(rnd.randint(0, 40)))
        assert talkmedia.image_paths(t) == _by_rule(t), repr(t)


def test_image_paths_is_linear_on_a_long_token():
    """빈칸 없는 `x+/` 토큰(정의 정규식은 64KB 에 10초)도 바로 끝난다(Task 4 리뷰 Minor 1)."""
    import time
    for t in (("x+/" * 30000)[:65536], ("x+/" * 30000)[:65536] + ".pngx", "+/a" * 30000 + ".png"):
        t0 = time.monotonic()
        got = talkmedia.image_paths(t)
        assert time.monotonic() - t0 < 0.5
    assert got == ["/a" + "+/a" * 29999 + ".png"]


def test_place_href_inside_and_outside(monkeypatch, tmp_path):
    root = tmp_path / "place"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "a.png").write_bytes(b"\x89PNG")
    out = tmp_path / "outside"
    out.mkdir()
    (out / "b.png").write_bytes(b"\x89PNG")
    monkeypatch.setattr(config, "SEARCH_PLACES", {"p": str(root)})
    monkeypatch.setattr(config, "MERGE_REPOS", {})
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", ())
    textlinks.clear()
    try:
        assert talkmedia.place_href(str(root / "sub" / "a.png")) == "/f/p/sub/a.png"
        assert talkmedia.place_href(str(root / "sub" / "none.png")) is None      # 없는 파일
        assert talkmedia.place_href(str(out / "b.png")) is None                  # 자리 밖
        assert talkmedia.place_href("relative/a.png") is None
        assert talkmedia.place_href("") is None
    finally:
        textlinks.clear()


def test_place_href_drops_code_urls(monkeypatch, tmp_path):
    """판정 F10 — `textlinks._absolute` 가 `/code/…` 를 주는 경로(저장소 base 에 추적되는 그림, 워크트리 그림)는
    허용 자리 안이어도 None 이다. `/code` blob 은 뷰어 페이지라 `<img src>`·`data-shot` 으로 세우면 깨진 그림이 뜬다."""
    from helpers import git
    import codeview
    r = tmp_path / "r"
    (r / "docs").mkdir(parents=True)
    (r / "docs" / "a.png").write_bytes(b"\x89PNG")
    git(r, "init", "-q", "-b", "develop")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "first")
    w = r / ".worktrees" / "feat-x"
    git(r, "worktree", "add", "-q", "-b", "feat-x", str(w), "develop")
    (w / "shot.png").write_bytes(b"\x89PNG")                       # 워크트리의 미커밋 그림
    for key in list(config.MERGE_REPOS):
        monkeypatch.delitem(config.MERGE_REPOS, key)
    monkeypatch.setitem(config.MERGE_REPOS, "r", {"label": "R", "path": str(r), "base": "develop"})
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", (str(r),))
    monkeypatch.setattr(config, "SEARCH_PLACES", {"p": str(tmp_path)})   # 같은 그림이 허용 자리 안에도 있다
    monkeypatch.setattr(config, "BASE_PATH", "")
    codeview._BRANCH_MAP_CACHE.clear()
    textlinks.clear()
    try:
        # 전제: 두 경로 모두 `_absolute` 가 정말 `/code/…` 로 푼다(가드가 아니면 이것이 그대로 나간다)
        assert textlinks._absolute(str(r / "docs" / "a.png"))[0] == "/code/r/develop/blob/docs/a.png"
        assert textlinks._absolute(str(w / "shot.png"))[0] == "/code/r/feat-x/blob/shot.png"
        assert talkmedia.place_href(str(r / "docs" / "a.png")) is None
        assert talkmedia.place_href(str(w / "shot.png")) is None
        assert talkmedia.place_href(str(tmp_path / "x.png")) is None     # 없는 파일 — 대조
        (tmp_path / "x.png").write_bytes(b"\x89PNG")
        assert talkmedia.place_href(str(tmp_path / "x.png")) == "/f/p/x.png"   # 저장소 밖 자리 그림은 `/f/`
    finally:
        codeview._BRANCH_MAP_CACHE.clear()
        textlinks.clear()


def test_turns_counts_image_blocks():
    rows = [td.tool_use("Read", "t1", {"file_path": "/x/a.png"}, tk.z(0)),
            td.tool_result("t1", "", tk.z(1), images=[("image/png", "iVBORw0KGgo=")]),
            td.tool_use("Bash", "t2", None, tk.z(2)), td.tool_result("t2", "ok", tk.z(3))]
    es = [x for x in transcript.turns(rows)[0]["entries"] if x["t"] == "tool"]
    assert es[0]["imgs"] == 1 and es[0]["result"] == ""
    assert es[1]["imgs"] == 0 and es[1]["result"] == "ok"


PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 12
JPG = b"\xff\xd8\xff\xe0" + b"\0" * 12
PNG_B64 = base64.b64encode(PNG).decode()
JPG_B64 = base64.b64encode(JPG).decode()


def test_image_blocks_beyond_tail(tmp_path):
    # 앞에 그림 결과 행, 뒤에 600KB 짜리 글 행 → 꼬리 512KB 밖이어도 찾는다. api-request-blob 행은 무시
    p = tmp_path / "s.jsonl"
    rows = [td.tool_use("Read", "t9", {"file_path": "/x/a.png"}, tk.z(0)),
            td.tool_result("t9", "", tk.z(1), images=[("image/png", PNG_B64)]),
            # 실제 기록의 api-request-blob 행도 같은 id 와 그림 블록을 싣는다 — user 행만 세야 한다
            {"type": "api-request-blob", "tool_use_id": "t9", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "t9", "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": JPG_B64}}]}]}},
            td.tool_use("Bash", "t10", None, tk.z(2)),
            td.tool_result("t10", "y" * 600_000, tk.z(3)),
            td.tool_result("t11", "z" * 600_000, tk.z(4))]
    p.write_text(td.lines(rows))
    assert p.stat().st_size > 1_100_000
    assert talkmedia.image_blocks(str(p), "t9") == [(PNG, "image/png")]
    assert talkmedia.image_blocks(str(p), "nope") == []
    assert talkmedia.image_blocks(str(tmp_path / "missing.jsonl"), "t9") == []


def test_image_blocks_matches_compact_and_spaced_json(tmp_path):
    # transcript_data.lines 는 `"tool_use_id": "…"`(콜론 뒤 빈칸)로 쓰고 실제 기록은 빈칸 없이 쓴다 — 둘 다 찾는다
    row = td.tool_result("tc", "", tk.z(0), images=[("image/jpeg", JPG_B64), ("image/png", PNG_B64)])
    spaced = td.lines([row])
    compact = json.dumps(row, separators=(",", ":")) + "\n"
    assert '"tool_use_id": "tc"' in spaced and '"tool_use_id":"tc"' in compact
    for name, text in (("a", spaced), ("b", compact)):
        p = tmp_path / f"{name}.jsonl"
        p.write_text(text)
        assert talkmedia.image_blocks(str(p), "tc") == [(JPG, "image/jpeg"), (PNG, "image/png")]


def test_image_blocks_skips_broken_and_non_raster(tmp_path):
    svg = base64.b64encode(b"<svg xmlns='http://www.w3.org/2000/svg'/>").decode()
    rows = [td.tool_result("tb", "", tk.z(0), images=[("image/png", svg), ("image/png", "@@@"), ("image/png", PNG_B64)])]
    p = tmp_path / "s.jsonl"
    p.write_text('{"tool_use_id": "tb", broken\n' + td.lines(rows))
    # 선언은 image/png 인데 바이트가 SVG → 건너뛴다(깨진 줄·깨진 base64 도)
    assert talkmedia.image_blocks(str(p), "tb") == [(PNG, "image/png")]
    # 선언과 달리 바이트가 JPEG 면 형식은 바이트를 따른다
    p.write_text(td.lines([td.tool_result("tj", "", tk.z(1), images=[("image/png", JPG_B64)])]))
    assert talkmedia.image_blocks(str(p), "tj") == [(JPG, "image/jpeg")]


def test_image_blocks_only_user_tool_result(tmp_path):
    # 같은 id 가 assistant 행(tool_use)에 있고 결과는 다른 id → 그림 없음
    rows = [td.tool_use("Read", "tz", {"file_path": "/x/a.png"}, tk.z(0)),
            td.tool_result("tz2", "", tk.z(1), images=[("image/png", PNG_B64)])]
    p = tmp_path / "s.jsonl"
    p.write_text(td.lines(rows))
    assert talkmedia.image_blocks(str(p), "tz") == []


def _gal(src, cls="gal-th"):
    return f'<span class="{cls}"><img src="{src}" alt="a"></span>'


def _uri(raw, mt="image/png"):
    return f"data:{mt};base64," + base64.b64encode(raw).decode()


def test_report_shot_prefers_gal_th_then_pv_shot(tmp_path):
    def w(name, body):
        p = tmp_path / name
        p.write_text(f"<html><body>{body}</body></html>")
        return str(p)
    pv = f'<button type="button" class="pv-shot" popovertarget="x"><img src="{_uri(JPG, "image/jpeg")}" alt="p"></button>'
    pv2 = f'<button class="pv-shot"><img src="{_uri(PNG)}" alt="p"></button>'
    both = w("both.html", pv + _gal(_uri(PNG)) + _gal(_uri(JPG, "image/jpeg")))
    assert talkmedia.report_shot(both) == (PNG, "image/png")                      # gal-th 가 먼저, 그 첫 그림
    assert talkmedia.report_shot(w("pv.html", pv + pv2)) == (JPG, "image/jpeg")   # pv-shot 만 → 첫 pv-shot
    assert talkmedia.report_shot(w("none.html", "<p>캡처 없음</p>")) is None
    assert talkmedia.report_shot(w("http.html", _gal("https://h/a.png"))) is None  # data: 가 아닌 src
    assert talkmedia.report_shot(w("svg.html", _gal(_uri(b"<svg/>", "image/png")))) is None   # 선언 png·바이트 SVG
    assert talkmedia.report_shot(str(tmp_path / "missing.html")) is None


def test_report_shot_memo_follows_mtime(monkeypatch, tmp_path):
    p = tmp_path / "r.html"
    q = tmp_path / "empty.html"
    p.write_text(_gal(_uri(PNG)))
    q.write_text("<p>x</p>")
    opened = []
    real_open = builtins.open

    def counting(file, *a, **k):
        if str(file) in (str(p), str(q)):
            opened.append(str(file))
        return real_open(file, *a, **k)
    monkeypatch.setattr(builtins, "open", counting)
    assert talkmedia.report_shot(str(p)) == (PNG, "image/png")
    assert talkmedia.report_shot(str(p)) == (PNG, "image/png")
    assert opened == [str(p)]                                      # 두 번째는 메모
    p.write_text(_gal(_uri(JPG, "image/jpeg")))                    # 크기·mtime 이 바뀐다
    os.utime(p, ns=(1, 2_000_000_000))
    assert talkmedia.report_shot(str(p)) == (JPG, "image/jpeg")
    assert opened == [str(p), str(p)]
    assert talkmedia.report_shot(str(q)) is None
    assert talkmedia.report_shot(str(q)) is None                   # 그림 없다는 답도 메모
    assert opened == [str(p), str(p), str(q)]


def test_report_shot_memo_is_bounded(tmp_path):
    talkmedia._shot_memo.clear()
    try:
        for i in range(talkmedia.SHOT_MEMO_MAX + 5):
            f = tmp_path / f"{i}.html"
            f.write_text(_gal(_uri(PNG)))
            talkmedia.report_shot(str(f))
        assert len(talkmedia._shot_memo) == talkmedia.SHOT_MEMO_MAX
    finally:
        talkmedia._shot_memo.clear()


def test_report_shot_memo_is_bounded_by_bytes(monkeypatch, tmp_path):
    monkeypatch.setattr(talkmedia, "SHOT_MEMO_BYTES", 3 * len(PNG) + 1)
    talkmedia._shot_memo.clear()
    try:
        paths = []
        for i in range(5):
            f = tmp_path / f"{i}.html"
            f.write_text(_gal(_uri(PNG)))
            paths.append(str(f))
            talkmedia.report_shot(str(f))
        assert len(talkmedia._shot_memo) == 3                                  # 바이트 합이 상한 안이 되도록 오래된 것부터 버림
        assert [k[0] for k in talkmedia._shot_memo] == paths[2:]
        big = tmp_path / "big.html"
        big.write_text(_gal(_uri(PNG + b"\0" * (3 * len(PNG)))))
        before = list(talkmedia._shot_memo)
        got = talkmedia.report_shot(str(big))
        assert got is not None and got[1] == "image/png"                        # 상한보다 큰 한 장은 돌려준다
        assert list(talkmedia._shot_memo) == before                             # 메모하지 않고 다른 칸도 안 버린다
    finally:
        talkmedia._shot_memo.clear()


def test_info_face_ctx_does_not_build_sent_map(monkeypatch):
    """최종 리뷰 Minor 7 — `sent` 는 대화 면 꼴(`card`)의 도구 줄만 쓴다. 정보 면 `LogCtx` 는 짝 표를 짓지 않는다."""
    import sessionchat
    calls = []
    real = sessionchat.sent_map
    monkeypatch.setattr(sessionchat, "sent_map", lambda *a: calls.append(1) or real(*a))
    kw = dict(iid=7, chats=[], lads={}, files={3: ("a.png",)}, alive=True, keys=sessionchat._Keys())
    assert sessionchat.LogCtx(**kw).sent == {} and calls == []
    assert sessionchat.LogCtx(**kw, card=True).sent == {3: ("a.png", None, False)} and calls == [1]


def test_sent_fid(monkeypatch, tmp_path):
    monkeypatch.setattr(issue_file, "FILES_DIR", str(tmp_path))
    (tmp_path / "1896").mkdir()
    (tmp_path / "1896" / "77").write_bytes(b"x")
    assert talkmedia.sent_fid(str(tmp_path / "1896" / "77"), 1896) == 77
    assert talkmedia.sent_fid(str(tmp_path / "1896" / "77"), 1897) is None
    assert talkmedia.sent_fid("/etc/passwd", 1896) is None
    assert talkmedia.sent_fid(str(tmp_path / "1896" / ".." / "1896" / "77"), 1896) == 77   # realpath 로 푼다
    (tmp_path / "1896" / "a").write_bytes(b"x")
    assert talkmedia.sent_fid(str(tmp_path / "1896" / "a"), 1896) is None              # 숫자 아님
    # 「²」·「٣」(아라비아 숫자) 는 `str.isdigit` 이 참인데 앞은 `int()` 가 못 풀고 뒤는 풀어 낸다 — ASCII 숫자만 fid 다
    for odd in ("\u00b2", "7\u00b2", "\u0663"):
        assert talkmedia.sent_fid(str(tmp_path / "1896" / odd), 1896) is None, odd
