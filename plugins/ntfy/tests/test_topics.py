import os, sys
_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심(config) — 플러그인→핵심 import 는 허용
import topics


def test_topics_are_stable_set():
    assert topics.TOPICS == {"ask": "claude-ask", "watch": "claude-watch"}


def test_subscribe_urls_cover_all_topics():
    urls = topics.subscribe_urls("http://192.0.2.9:24680")
    assert urls["watch"] == "http://192.0.2.9:24680/claude-watch"
    assert set(urls) == set(topics.TOPICS)
