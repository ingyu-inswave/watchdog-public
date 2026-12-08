"""폰 알림 작은·큰 아이콘 PNG(이슈 #20072) — 고정 이름 자산 19장의 등재·존재·크기·글리프 그물."""
import os
import struct

import console

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")


def test_notif_assets_listed_and_present():
    assert len(console.NOTIF_ASSETS) == 19
    assert len(set(console.NOTIF_ASSETS)) == 19
    for name in console.NOTIF_ASSETS:
        assert console.ASSET_STATIC[name] == ("image/png", "public, max-age=86400"), name
        with open(os.path.join(ASSETS, name), "rb") as f:
            assert f.read(4) == b"\x89PNG", name


def test_notif_png_sizes():
    for name in console.NOTIF_ASSETS:
        assert name.startswith(("badge-", "notif-")), name
        with open(os.path.join(ASSETS, name), "rb") as f:
            data = f.read(24)
        w, h = struct.unpack(">II", data[16:24])
        want = 96 if name.startswith("badge-") else 192
        assert (w, h) == (want, want), name


def test_badge_glyphs_in_subset():
    with open(os.path.join(ASSETS, "msr-icons.txt"), encoding="utf-8") as f:
        have = {ln.strip() for ln in f if ln.strip() and not ln.startswith("#")}
    for g in ("assignment", "check_circle_outline", "forum", "sync", "notifications", "check"):
        assert g in have, g
