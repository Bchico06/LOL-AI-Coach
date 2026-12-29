"""Tests for Sprint 12 (Cache/Benchmark), Sprint 13 (Profiles), Sprint 15 (Updater)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import httpx
import pytest

from backend.config import ConfigLoader
from backend.utils.cache import TTLCache
from backend.utils.performance import CycleProfiler
from backend.utils.updater import AutoUpdater, parse_semver
from scripts.benchmark import run_benchmark
from scripts.setup_models import (
    _safe_extract_piper_zip,
    build_arg_parser,
    check_environment,
)


class _MutableClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_ttl_cache_hits_expiry_lru_and_stats() -> None:
    """TTLCache handles expiration, LRU eviction, get_or_set, and stats."""
    clock = _MutableClock(10.0)
    cache: TTLCache[str, int] = TTLCache(max_size=2, ttl_seconds=5.0, clock=clock)

    assert cache.get("missing") is None
    assert cache.get_or_set("a", lambda: 1) == 1
    assert cache.get("a") == 1

    cache.set("b", 2)
    cache.set("c", 3)  # evicts least recently used entry ('a')
    assert cache.get("a") is None
    assert cache.get("b") == 2
    assert cache.get("c") == 3

    clock.advance(6.0)
    assert cache.get("b") is None

    cache.set("x", 99)
    cache.invalidate("x")
    assert cache.get("x") is None

    stats = cache.stats()
    assert stats.hits >= 3
    assert stats.misses >= 3
    assert 0.0 < stats.hit_rate < 1.0

    cache.clear()
    assert cache.stats().size == 0


def test_cycle_profiler_and_benchmark_under_300ms() -> None:
    """CycleProfiler calculates stage metrics and benchmark passes <300 ms budget."""
    profiler = CycleProfiler(window_size=50)
    with profiler.measure("sample"):
        _ = sum(range(100))
    profiler.record("fast", 1.5)
    profiler.record("fast", 2.5)

    summary = profiler.summary("fast")
    assert summary is not None
    assert summary.count == 2
    assert summary.min_ms == 1.5
    assert summary.max_ms == 2.5
    assert profiler.within_budget(300.0) is True

    bench_profiler = run_benchmark(iterations=25, budget_ms=300.0)
    assert bench_profiler.within_budget(300.0) is True
    total = bench_profiler.summary("total_cycle")
    assert total is not None
    assert total.p95_ms < 300.0


def test_config_profiles_merge_overrides() -> None:
    """ConfigLoader loads performance, balanced, and detailed profiles cleanly."""
    profiles = ConfigLoader.list_profiles("config")
    assert {"balanced", "detailed", "performance"}.issubset(set(profiles))

    perf = ConfigLoader.load("config/settings.yaml", profile="performance")
    assert perf.app.profile == "performance"
    assert perf.vision.max_image_width == 512
    assert perf.capture.capture_hud is False

    detailed = ConfigLoader.load("config/settings.yaml", profile="detailed")
    assert detailed.app.profile == "detailed"
    assert detailed.capture.fps == 2
    assert detailed.capture.capture_scoreboard is True

    with pytest.raises(FileNotFoundError):
        ConfigLoader.load("config/settings.yaml", profile="nonexistent_profile")


def test_auto_updater_semver_and_github_release_check(tmp_path: Path) -> None:
    """AutoUpdater parses semver tags and detects newer GitHub releases safely."""
    assert parse_semver("v1.2.3") == (1, 2, 3)
    assert parse_semver("1.0.0") < parse_semver("v1.1.0")
    assert parse_semver("invalid") == (0, 0, 0)

    def handler(request: httpx.Request) -> httpx.Response:
        if "newer" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "tag_name": "v1.2.0",
                    "html_url": "https://github.com/test/newer/releases/v1.2.0",
                    "body": "Release notes",
                },
            )
        if "same" in str(request.url):
            return httpx.Response(200, json={"tag_name": "v1.0.0"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)

    updater_new = AutoUpdater(
        current_version="1.0.0",
        github_repo="test/newer",
        http_client=httpx.Client(transport=transport),
    )
    info = updater_new.check_for_updates()
    assert info is not None
    assert info.update_available is True
    assert info.latest_version == "1.2.0"

    updater_same = AutoUpdater(
        current_version="1.0.0",
        github_repo="test/same",
        http_client=httpx.Client(transport=transport),
    )
    same_info = updater_same.check_for_updates()
    assert same_info is not None
    assert same_info.update_available is False

    updater_missing = AutoUpdater(
        current_version="1.0.0",
        github_repo="test/none",
        http_client=httpx.Client(transport=transport),
    )
    assert updater_missing.check_for_updates() is None


def test_setup_models_checks_environment_and_extracts_safely(tmp_path: Path) -> None:
    """setup_models detects local Piper files and extracts archives safely."""
    status_empty = check_environment(
        models_dir=tmp_path,
        llama_endpoint="http://127.0.0.1:1",
        ollama_endpoint="http://127.0.0.1:1",
    )
    assert status_empty.piper_binary_ready is False
    assert status_empty.piper_voice_ready is False

    # Create a safe archive and extract it
    zip_path = tmp_path / "piper.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("piper/piper.exe", b"fake-exe")
        zf.writestr("piper/espeak-ng-data/phontab", b"data")

    piper_dir = tmp_path / "piper"
    _safe_extract_piper_zip(zip_path, piper_dir)
    assert (piper_dir / "piper.exe").is_file()
    assert (piper_dir / "espeak-ng-data" / "phontab").is_file()

    (piper_dir / "es_AR-daniela-high.onnx").write_bytes(b"onnx")
    (piper_dir / "es_AR-daniela-high.onnx.json").write_text("{}", encoding="utf-8")

    status_ready = check_environment(
        models_dir=tmp_path,
        llama_endpoint="http://127.0.0.1:1",
        ollama_endpoint="http://127.0.0.1:1",
    )
    assert status_ready.piper_binary_ready is True
    assert status_ready.piper_voice_ready is True

    # Reject zip-slip traversal paths
    bad_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../escape.txt", b"bad")
    with pytest.raises(ValueError):
        _safe_extract_piper_zip(bad_zip, piper_dir)

    args = build_arg_parser().parse_args(["--check", "--voice", "es_AR-daniela-high"])
    assert args.check is True
    assert args.voice == "es_AR-daniela-high"
