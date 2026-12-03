from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import time
from typing import Any

import urllib3
from urllib3.exceptions import HTTPError, MaxRetryError, SSLError, TimeoutError as UrllibTimeoutError
from urllib3.util import Retry

DEFAULT_TIMEOUT_SECONDS: float = 5.0
DEFAULT_LATENCY_THRESHOLD_MS: float = 1000.0
DEFAULT_MAX_RETRIES: int = 2
DEFAULT_BACKOFF_FACTOR: float = 0.2

_RETRY_STRATEGY = Retry(
    total=DEFAULT_MAX_RETRIES,
    connect=DEFAULT_MAX_RETRIES,
    read=1,
    status=DEFAULT_MAX_RETRIES,
    status_forcelist=(429, 502, 503, 504),
    allowed_methods=frozenset({"GET", "HEAD"}),
    backoff_factor=DEFAULT_BACKOFF_FACTOR,
    raise_on_status=False,
)

_HTTP_POOL = urllib3.PoolManager(
    retries=_RETRY_STRATEGY,
    headers={"User-Agent": "CloudPulse-Monitor/1.0"},
)


@dataclass(frozen=True)
class ProbeResult:
    """Structured result for a single HTTP endpoint check."""

    target_url: str
    checked_at: str
    is_up: bool
    status_code: int | None
    latency_ms: float
    latency_breached: bool
    error_type: str | None = None
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _extract_root_error(exc: BaseException) -> str:
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        reason = getattr(current, "reason", None)
        if isinstance(reason, BaseException):
            current = reason
        else:
            break
    return f"{type(current).__name__}: {current}" if current else str(exc)


def check_endpoint(
    target_url: str,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    latency_threshold_ms: float = DEFAULT_LATENCY_THRESHOLD_MS,
    pool_manager: urllib3.PoolManager | None = None,
) -> ProbeResult:
    """Probe an HTTP/HTTPS endpoint and return uptime, latency, and error metadata."""
    checked_at = _utc_now_iso()
    http = pool_manager if pool_manager is not None else _HTTP_POOL

    start_ns = time.perf_counter_ns()
    try:
        response = http.request(
            "GET",
            target_url,
            timeout=urllib3.Timeout(connect=timeout_seconds, read=timeout_seconds),
            preload_content=False,
        )
        latency_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000, 2)
        response.release_conn()

        status_code = int(response.status)
        is_up = 200 <= status_code < 400
        latency_breached = latency_ms > latency_threshold_ms

        if is_up:
            return ProbeResult(
                target_url=target_url,
                checked_at=checked_at,
                is_up=True,
                status_code=status_code,
                latency_ms=latency_ms,
                latency_breached=latency_breached,
                error_type=None,
                error_message=None,
            )

        return ProbeResult(
            target_url=target_url,
            checked_at=checked_at,
            is_up=False,
            status_code=status_code,
            latency_ms=latency_ms,
            latency_breached=latency_breached,
            error_type="HTTPStatusError",
            error_message=f"Received unexpected HTTP status {status_code}",
        )

    except SSLError as exc:
        latency_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000, 2)
        return ProbeResult(
            target_url=target_url,
            checked_at=checked_at,
            is_up=False,
            status_code=None,
            latency_ms=latency_ms,
            latency_breached=latency_ms > latency_threshold_ms,
            error_type="SSLError",
            error_message=_extract_root_error(exc),
        )
    except UrllibTimeoutError as exc:
        latency_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000, 2)
        return ProbeResult(
            target_url=target_url,
            checked_at=checked_at,
            is_up=False,
            status_code=None,
            latency_ms=latency_ms,
            latency_breached=True,
            error_type="TimeoutError",
            error_message=_extract_root_error(exc),
        )
    except MaxRetryError as exc:
        latency_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000, 2)
        root_reason = getattr(exc, "reason", None)
        error_type = "SSLError" if isinstance(root_reason, SSLError) else (
            "TimeoutError" if isinstance(root_reason, UrllibTimeoutError) else "ConnectionError"
        )
        return ProbeResult(
            target_url=target_url,
            checked_at=checked_at,
            is_up=False,
            status_code=None,
            latency_ms=latency_ms,
            latency_breached=latency_ms > latency_threshold_ms,
            error_type=error_type,
            error_message=_extract_root_error(exc),
        )
    except HTTPError as exc:
        latency_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000, 2)
        return ProbeResult(
            target_url=target_url,
            checked_at=checked_at,
            is_up=False,
            status_code=None,
            latency_ms=latency_ms,
            latency_breached=latency_ms > latency_threshold_ms,
            error_type="HTTPError",
            error_message=_extract_root_error(exc),
        )
    except Exception as exc:  # noqa: BLE001
        latency_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000, 2)
        return ProbeResult(
            target_url=target_url,
            checked_at=checked_at,
            is_up=False,
            status_code=None,
            latency_ms=latency_ms,
            latency_breached=latency_ms > latency_threshold_ms,
            error_type=type(exc).__name__,
            error_message=_extract_root_error(exc),
        )