"""현황 점검 탭(`/infra/check`) 이슈 #2350 → #20163 — 두 열·「이름 · 값 · 상태 · 단추」 행·정상 한 행·디스크 표·맨 아래 접힌
「모든 화면」.

합격선(결정 2350.3, #20163 시안 3회차 「점검 탭 — 블록마다 무엇을 걷었나」): ① 화면 칩 묶음을 맨 아래 접힌 한 줄로 ② 점검은
늘 펼친 판 하나 — 실패는 행마다, 정상은 「정상 n」 한 행 ③ 「디스크」 — 머리 줄에 디스크마다 사용률·남은 자리(statvfs), #2325
마지막 측정의 큰 자리 다섯은 두 칸 표(주간 증가는 크기 칸 풍선), 기록이 없으면 「아직 측정 전」 한 줄 ④ 탭 줄 → 왼쪽 열 점검 ·
디스크 → 오른쪽 열 워크스페이스 · 기계 · 「슬롯 · 서버」 판(슬롯·팀 콘솔·relay 행) → 모든 화면.
"""
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import config
import console
import plugin_registry
import retention
import ui


class _FakeInfra:
    def snapshot(self):
        return None


@pytest.fixture(autouse=True)
def _frags(monkeypatch):
    monkeypatch.setitem(plugin_registry.PROVIDERS, "infra", _FakeInfra())
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "infra.hub", [("t", lambda: '<div class="card">조각-워크스페이스</div>')])
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "infra.body",
                        [("t", lambda snap, host: '<div class="card">조각-기계</div>')])
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "infra.row",
                        [("t", lambda host: ui.kv_row("조각-슬롯", "d", ui.pill("ok", "응답")))])


def _snap(*oks):
    return {"ts": int(time.time()),
            "checks": [{"name": f"c{i}", "ok": ok, "detail": "d"} for i, ok in enumerate(oks)]}


def _write_rounds(rounds):
    os.makedirs(os.path.dirname(config.RETENTION_LOG_PATH), exist_ok=True)
    with open(config.RETENTION_LOG_PATH, "w", encoding="utf-8") as f:
        for r in rounds:
            f.write(json.dumps(r) + "\n")


# ① ② ④

def _col(out, cls):
    """`<div class="ichk-l">`·`ichk-r` 열 하나의 글 — 다음 열이나 「모든 화면」 앞까지."""
    a = out.index(f'<div class="{cls}">')
    ends = [i for i in (out.find('<div class="ichk-r">', a + 1), out.find('data-infra-fold="screens"', a)) if i > 0]
    return out[a:min(ends)]


def test_order_is_checks_disk_then_machines_slots_relay_screens():
    out = console.render_dashboard(_snap(True, False), [], None)
    left, right = _col(out, "ichk-l"), _col(out, "ichk-r")
    assert 'id="checks"' in left and 'id="infra-disk"' in left
    assert left.index('id="checks"') < left.index('id="infra-disk"')
    marks = ["조각-워크스페이스", "조각-기계", "슬롯 · 서버", "조각-슬롯", "relay 트랙"]
    pos = [right.index(m) for m in marks]
    assert pos == sorted(pos), list(zip(marks, pos))
    assert out.index('class="itabs"') < out.index('<div class="ichk">') < out.index('data-infra-fold="screens"')
    # 「슬롯 · 서버」는 `infra.row` 행과 relay 행을 한 카드로 싼다
    card = right[right.index("슬롯 · 서버"):]
    assert card.index("조각-슬롯") < card.index("relay 트랙") < card.index("</section>")


def test_checks_one_panel_failures_then_ok_row():
    bad = console.render_dashboard(_snap(True, False, True, True, True, True, True), [], None)
    assert 'data-infra-fold="checks"' not in bad
    assert bad.count('class="kr bad"') == 1 and "1건 실패" in bad
    panel = bad[bad.index('id="checks"'):bad.index('id="infra-disk"')]
    assert panel.index('class="kr bad"') < panel.index(">정상 6<")
    assert '<span class="kk">c1</span><span class="kvv">d</span>' in panel
    ok = console.render_dashboard(_snap(*([True] * 7)), [], None)
    assert 'data-infra-fold="checks"' not in ok and 'class="kr bad"' not in ok
    panel = ok[ok.index('id="checks"'):ok.index('id="infra-disk"')]
    assert panel.count('class="kr"') == 1 and ">정상 7<" in panel and "모두 정상" in panel


def test_checks_ok_row_is_left_out_when_every_check_fails():
    out = console.render_dashboard(_snap(False, False), [], None)
    panel = out[out.index('id="checks"'):out.index('id="infra-disk"')]
    assert panel.count('class="kr bad"') == 2 and ">정상 " not in panel


@pytest.mark.parametrize("detail, want", [
    ("ntfy 정상", "ntfy"),
    ("WG 정상", "WG"),
    ("디스크 여유", "디스크 여유"),
    ("백업 정상 — 최신 스냅샷 11시간 전", "백업(최신 스냅샷 11시간 전)"),
    ("TLS 인증서 정상(만료까지 744일)", "TLS 인증서(만료까지 744일)"),
    ("보관 측정 정상 — 마지막 측정 11시간 전", "보관 측정(마지막 측정 11시간 전)"),
])
def test_ok_short(detail, want):
    assert console.ok_short(detail) == want


def test_ok_row_joins_short_details_and_falls_back_to_name():
    snap = {"ts": int(time.time()), "checks": [
        {"name": "ntfy", "ok": True, "detail": "ntfy 정상"},
        {"name": "backup_state", "ok": True, "detail": "백업 정상 — 최신 스냅샷 11시간 전"},
        {"name": "x", "ok": True, "detail": ""}]}
    out = console.render_dashboard(snap, [], None)
    assert "ntfy · 백업(최신 스냅샷 11시간 전) · x" in out


def test_tab_bar_counts_failures_and_says_30s():
    out = console.render_dashboard(_snap(True, False), [], None)
    tabs = out[out.index('class="itabs"'):]
    tabs = tabs[:tabs.index("</div>")]
    assert re.search(r'href="/infra/check" aria-current="page"[^>]*>점검 <i class="mk dg"[^>]*></i><span class="tc">1</span>', tabs)
    assert re.search(r'<span class="tsub">30초 갱신 · \d\d:\d\d:\d\d 값</span>', tabs)
    assert '<p class="sub">' not in out                     # 시각은 탭 줄 오른쪽 — 쪽 머리 부제는 비운다
    assert '<meta name="wd-refresh" content="30">' in out
    assert '<span class="tc">' not in console.render_dashboard(_snap(True), [], None)


def test_relay_row_has_no_cost():
    out = console.render_dashboard(_snap(True), [{"name": "smoke", "cost_usd": 3.557}], None)
    assert "트랙 1(smoke)" in out and "$" not in out
    assert ('<div class="kr"><span class="kk">relay 트랙</span><span class="kvv">트랙 1(smoke)</span>'
            '<span class="ks"><span class="pill idle">멈춤</span></span>') in out


def test_relay_branches_are_rows():
    """오류·안 씀·미조회·없음 갈래도 행이다 — 글은 그대로."""
    for tracks, err, words, kind in ((None, "ssh 끊김", "relay 상태를 물어보지 못했다", "kr bad"),
                                     (console.RELAY_OFF, None, "relay 를 쓰지 않는 자리다", "kr"),
                                     (console.NOT_ASKED, None, "이 화면은 relay 를 조회하지 않았다", "kr"),
                                     ([], None, "등록된 트랙이 없다", "kr")):
        row = console._track_summary(tracks, err)
        assert row.startswith(f'<div class="{kind}"><span class="kk">relay 트랙</span>') and words in row, row
    assert "ssh 끊김" in console._track_summary(None, "ssh 끊김")


def test_kv_row_escapes_and_columns():
    row = ui.kv_row("<x>", "d", ui.pill("ok", "정상"))
    assert row == ('<div class="kr"><span class="kk">&lt;x&gt;</span><span class="kvv">d</span>'
                   '<span class="ks"><span class="pill ok">정상</span></span><span class="ka"></span></div>')
    sub = ui.kv_row("슬롯", "<b>", "", '<a class="btn">끄기</a>', bad=True, sub=True, title='a"b')
    assert sub.startswith('<div class="kr bad sub"><span class="kk" title="a&quot;b">슬롯</span>'
                          '<span class="kvv">&lt;b&gt;</span>')
    assert sub.endswith('<span class="ka"><a class="btn">끄기</a></span></div>')


def test_all_screens_fold_holds_every_chip_of_the_screen_list():
    """접힌 「모든 화면」은 지금 칩 목록(`screen_tiles`) 그대로다 — 개수와 주소가 같다."""
    out = console.render_dashboard(_snap(True), [], None)
    fold = out[out.index('data-infra-fold="screens"'):]
    fold = fold[:fold.index("</details>")]
    want = re.findall(r'<a class="chip" href="([^"]+)"', console.screen_tiles())
    got = re.findall(r'<a class="chip" href="([^"]+)"', fold)
    assert want and got == want
    assert f">{len(want)}개<" in fold
    # 칩 묶음은 맨 위에 펼친 카드로 서지 않는다.
    assert '<span class="card-title">화면</span>' not in out


def test_without_provider_still_orders_and_folds_screens(monkeypatch):
    monkeypatch.delitem(plugin_registry.PROVIDERS, "infra", raising=False)
    for given in (None, _snap(True)):
        out = console.render_dashboard(given, [], None)
        assert (out.index('id="infra-disk"') < out.index("조각-워크스페이스") < out.index("조각-슬롯")
                < out.index('data-infra-fold="screens"'))
        assert "조각-기계" not in out and 'id="checks"' not in out
        assert '<span class="tc">' not in out                # 점검을 모르면 탭 줄에 수가 없다


def test_fold_state_survives_meta_refresh_via_script():
    out = console.render_dashboard(_snap(True), [], None)
    assert "wd:infra-fold" in out and 'http-equiv="refresh"' in out


# ③

def test_disk_without_measurement_says_not_measured_yet():
    out = console.render_disk()
    assert "아직 측정 전" in out and "03:50" in out
    assert re.search(r"사용 \d+% · [^<]+ 남음", out)          # statvfs 사용률은 측정 없이도 머리 줄에 선다
    assert 'href="/retention"' in out
    assert '<table class="kt">' not in out


def test_disk_top_five_by_size_with_weekly_growth():
    now = int(time.time())
    week = retention.WEEK_SEC
    old = {"ts": now - week - 60, "places": {"a": {"path": "/x/a", "bytes": 100}},
           "unlisted": [{"path": "/x/u1", "bytes": 900}], "df": [{"path": "/"}]}
    sizes = {"a": 300, "b": 50, "c": 700, "d": 10}
    last = {"ts": now, "places": {k: {"path": f"/x/{k}", "bytes": v} for k, v in sizes.items()}
            | {"gone": {"path": "/x/gone", "bytes": None}},
            "unlisted": [{"path": "/x/u1", "bytes": 1000}, {"path": "/x/u2", "bytes": 20}], "df": [{"path": "/"}]}
    _write_rounds([old, {"ts": now - 30, "error": "실패 줄"}, last])
    out = console.render_disk()
    names = re.findall(r'<tr><td>(/x/[^< ]+)', out)
    assert names == ["/x/u1", "/x/c", "/x/a", "/x/b", "/x/u2"]
    assert 'title="주간 +100B"' in out          # u1: 1000 − 900 (대장 밖 자리도 경로로 맞춘다) — 크기 칸 풍선
    assert 'title="주간 +200B"' in out          # a: 300 − 100
    assert "아직 측정 전" not in out
    assert time.strftime("%m-%d %H:%M", time.localtime(now)) + " 측정" in out


def test_disk_members_row_shows_label_and_count_not_the_parent_as_owner():
    """항목 자리의 기록 경로는 부모 폴더뿐이다 — 그대로 찍으면 부모 전체가 그 크기로 읽힌다."""
    now = int(time.time())
    _write_rounds([{"ts": now, "df": [{"path": "/"}], "unlisted": [{"path": "/x/c/other", "bytes": 400}],
                    "places": {"m": {"path": "/x/c", "bytes": 900, "members": 3, "label": "캐시 항목"},
                               "old": {"path": "/x/c", "bytes": 100}}}])
    out = console.render_disk()
    rows = re.findall(r"<tr>(.*?)</tr>", out)
    first = rows[0]
    assert "캐시 항목" in first and "/x/c 안 3개" in first and ">/x/c <" not in first
    assert rows[-1].startswith("<td>/x/c")                       # 필드가 없던 줄은 전과 같다
    assert "안 3개" not in rows[-1]


def test_disk_head_line_and_two_column_table(monkeypatch):
    monkeypatch.setattr(retention, "df_rows", lambda paths: [
        {"path": "/", "pct": 77, "used": 77, "size": 100, "avail": 2048},
        {"path": "/data", "pct": console.DISK_WARN_PCT, "used": 5, "size": 10, "avail": 5},
        {"path": "/mnt/hp", "pct": console.DISK_WARN_PCT + 1, "used": 9, "size": 10, "avail": 1}])
    _write_rounds([{"ts": int(time.time()), "places": {"a": {"path": "/x/a", "bytes": 300}},
                    "unlisted": [{"path": "/x/u", "bytes": 500}], "df": [{"path": "/"}]}])
    out = console.render_disk()
    assert 'id="infra-disk"' in out and "디스크 — 어디가 찼나" in out
    head = out[out.index("디스크 — 어디가 찼나"):out.index('<table class="kt">')]
    assert f"/ 사용 77% · {retention.fmt_bytes(2048)} 남음" in head
    assert head.count('class="dk hot"') == 1                     # 문턱(DISK_WARN_PCT)을 넘은 것만 주의 표지
    hot = head[head.index('class="dk hot"'):]
    assert hot.index("warning") < hot.index(f"/mnt/hp 사용 {console.DISK_WARN_PCT + 1}%") < hot.index("</span></span>")
    rows = re.findall(r"<tr>(.*?)</tr>", out)
    assert len(rows) == 2 and all(r.count("<td") == 2 for r in rows)
    assert out.count("대장") == out.count('<span class="tag">대장 밖</span>') == 1
    assert "보관 현황에서 모두 보기" in out and 'href="/retention"' in out


def test_recent_rounds_reads_only_enough_tail(monkeypatch):
    """끝 조각이 기간을 못 덮으면 넓혀 읽는다 — 첫 조각이 작아도 7일 전 회차까지 닿는다."""
    now = 10 ** 9
    rounds = [{"ts": now - d * retention.DAY, "places": {}, "pad": "x" * 500} for d in range(60, -1, -1)]
    _write_rounds(rounds)
    got = retention.recent_rounds(retention.WEEK_SEC, chunk=1024)
    assert min(r["ts"] for r in got) <= now - retention.WEEK_SEC
    assert max(r["ts"] for r in got) == now
    assert len(got) < len(rounds)
    assert retention.recent_rounds(retention.WEEK_SEC) == rounds   # 큰 조각은 한 번에 다 읽는다


def test_disk_mounts_lists_real_disks_only(tmp_path):
    """측정 자리가 없는 디스크도 행으로 선다(독립 확인 1회차 — 타워 `/mnt/hparchive` 가 빠졌다). loop·snap·부팅은 뺀다."""
    m = tmp_path / "mounts"
    m.write_text("\n".join([
        "/dev/nvme0n1p2 / ext4 rw 0 0",
        "/dev/loop1 /snap/core20/2922 squashfs ro 0 0",
        "/dev/nvme0n1p1 /boot/efi vfat rw 0 0",
        "/dev/sda4 /mnt/hparchive ext4 rw 0 0",
        "/dev/sdb1 /mnt/my\\040disk ext4 rw 0 0",
        "tmpfs /run tmpfs rw 0 0",
        "proc /proc proc rw 0 0"]))
    assert console.disk_mounts(str(m)) == ["/", "/mnt/hparchive", "/mnt/my disk"]
    assert console.disk_mounts(str(tmp_path / "없음")) == []


def test_disk_mounts_skip_wsl2_kernel_headers():
    """WSL2 의 `/proc/mounts` 실물(이슈 #20576) — 커널 헤더 볼륨은 늘 100% 라 디스크로 세지 않는다. `/usr` 를 따로 나눈 디스크는 센다."""
    text = ("/dev/sdb /usr/src/linux-headers-6.18.58.1-microsoft-standard-WSL2 ext4 ro,relatime 0 0\n"
            "/dev/sdd / ext4 rw,relatime,discard 0 0\nC:\\134 /mnt/c 9p rw 0 0\n/dev/sde /usr ext4 rw 0 0\n")
    assert retention.mounts_in(text) == ["/", "/usr"]


def test_disk_section_includes_every_mounted_disk(monkeypatch):
    seen = []
    monkeypatch.setattr(console, "disk_mounts", lambda: ["/", "/mnt/archive"])
    monkeypatch.setattr(retention, "df_rows", lambda paths: seen.append(list(paths)) or [])
    console.render_disk()
    assert seen and seen[0][:2] == ["/", "/mnt/archive"]
