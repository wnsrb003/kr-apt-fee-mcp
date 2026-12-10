"""Runtime wiring (settings, HTTP client, K-apt client, sample dataset)."""

from __future__ import annotations

import httpx

from .config import Settings, get_settings
from .http import HttpClient
from .kapt import KaptClient
from .samples import SampleStore


class Runtime:
    def __init__(self, settings: Settings, http: HttpClient, kapt: KaptClient, samples: SampleStore) -> None:
        self.settings = settings
        self.http = http
        self.kapt = kapt
        self.samples = samples

    async def aclose(self) -> None:
        await self.http.aclose()


def build_runtime(
    settings: Settings | None = None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Runtime:
    settings = settings or get_settings()
    http = HttpClient(timeout=settings.http_timeout, transport=transport)
    return Runtime(
        settings=settings,
        http=http,
        kapt=KaptClient(settings, http),
        samples=SampleStore(settings.sample_dir),
    )


_runtime: Runtime | None = None


def get_runtime() -> Runtime:
    global _runtime
    if _runtime is None:
        _runtime = build_runtime()
    return _runtime


def set_runtime(runtime: Runtime | None) -> None:
    """Replace the process runtime (tests, reloads)."""
    global _runtime
    _runtime = runtime


async def reset_runtime() -> None:
    global _runtime
    if _runtime is not None:
        await _runtime.aclose()
    _runtime = None
