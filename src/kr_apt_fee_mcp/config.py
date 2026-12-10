"""Runtime configuration.

Everything the server needs comes from environment variables so the same image
runs locally, on MCPize, or anywhere else.

    DATA_GO_KR_API_KEY        공공데이터포털 인증키 (the single MCPize secret)

    KR_APT_DATA_MODE          auto | live | sample | fixture     (default: auto)
    KR_APT_HTTP_TIMEOUT       seconds, default 20
    KR_APT_CACHE_TTL          seconds, default 21600 (6h)
    KR_APT_SAMPLE_DIR         directory holding the bundled sample dataset
    KR_APT_MAX_CONCURRENCY    parallel upstream calls per tool call, default 6
    KR_APT_MAX_TREND_MONTHS   hard cap for a trend request, default 12

Modes
-----
auto      live when a key exists; if the key is missing *or* the K-apt APIs are
          not yet approved for that key (공공데이터포털 returnReasonCode 30),
          answer from the bundled sample dataset and say so
          (``data_mode="sample"`` + ``fallback_reason``).
live      only data.go.kr. Missing/unapproved key surfaces as
          ``status="unavailable"`` per data block instead of sample numbers.
sample    never touch the network; always the bundled sample dataset.
fixture   same dataset as ``sample`` but with the deterministic clock the test
          suite relies on (``as_of`` is pinned to the fixture month).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

VALID_MODES = ("auto", "live", "sample", "fixture")

DATA_DIR = Path(__file__).parent / "data"
DEFAULT_SAMPLE_DIR = DATA_DIR / "samples"

# 모든 엔드포인트가 같은 게이트웨이 아래에 있다.
API_BASE = "https://apis.data.go.kr/1613000"


def _env_int(name: str, default: int, minimum: int = 0) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:  # pragma: no cover - config guard
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc
    return max(minimum, value)


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:  # pragma: no cover - config guard
        raise ValueError(f"{name} must be a number, got {raw!r}") from exc


@dataclass(frozen=True)
class Settings:
    """Resolved configuration for one server process."""

    data_go_kr_api_key: str | None = None
    data_mode: str = "auto"
    http_timeout: float = 20.0
    cache_ttl_seconds: int = 6 * 60 * 60
    max_concurrency: int = 6
    max_trend_months: int = 12
    sample_dir: Path = field(default=DEFAULT_SAMPLE_DIR)

    # ---- derived ---------------------------------------------------------
    @property
    def live_possible(self) -> bool:
        """True when a data.go.kr key is configured."""
        return bool(self.data_go_kr_api_key)

    @property
    def allow_sample_fallback(self) -> bool:
        """auto/sample/fixture fall back to the bundled dataset; live does not."""
        return self.data_mode in {"auto", "sample", "fixture"}

    @property
    def offline(self) -> bool:
        """True when the network must not be touched at all."""
        return self.data_mode in {"sample", "fixture"}

    def source_status(self) -> dict[str, str]:
        """Human/machine readable availability of every upstream."""
        if self.offline:
            return {
                "apartment_list": "sample",
                "apartment_basis": "sample",
                "common_cost": "sample",
                "individual_cost": "sample",
                "repair_reserve": "sample",
            }
        if not self.live_possible:
            return {
                "apartment_list": "unavailable",
                "apartment_basis": "unavailable",
                "common_cost": "unavailable",
                "individual_cost": "unavailable",
                "repair_reserve": "unavailable",
            }
        return {
            "apartment_list": "live",
            "apartment_basis": "live",
            "common_cost": "live",
            "individual_cost": "live",
            "repair_reserve": "live",
        }


def load_settings() -> Settings:
    """Read settings from the environment (no caching)."""
    mode = os.getenv("KR_APT_DATA_MODE", "auto").strip().lower() or "auto"
    if mode not in VALID_MODES:
        raise ValueError(f"KR_APT_DATA_MODE must be one of {', '.join(VALID_MODES)}; got {mode!r}")

    def clean(name: str) -> str | None:
        raw = os.getenv(name, "").strip()
        return raw or None

    return Settings(
        data_go_kr_api_key=clean("DATA_GO_KR_API_KEY"),
        data_mode=mode,
        http_timeout=_env_float("KR_APT_HTTP_TIMEOUT", 20.0),
        cache_ttl_seconds=_env_int("KR_APT_CACHE_TTL", 6 * 60 * 60),
        max_concurrency=_env_int("KR_APT_MAX_CONCURRENCY", 6, minimum=1),
        max_trend_months=_env_int("KR_APT_MAX_TREND_MONTHS", 12, minimum=1),
        sample_dir=Path(os.getenv("KR_APT_SAMPLE_DIR", str(DEFAULT_SAMPLE_DIR))),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings used by the tools."""
    return load_settings()
