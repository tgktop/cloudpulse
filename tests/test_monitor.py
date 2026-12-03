from __future__ import annotations

from datetime import datetime
from unittest.mock import MagicMock

import urllib3
from urllib3.exceptions import MaxRetryError, SSLError, TimeoutError as UrllibTimeoutError

from src.checker.monitor import ProbeResult, check_endpoint


def _mock_response(status: int) -> MagicMock:
    resp = MagicMock()
    resp.status = status
    resp.release_conn = MagicMock()
    return resp


def test_check_endpoint_healthy_200() -> None:
    pool = MagicMock(spec=urllib3.PoolManager)
    pool.request.return_value = _mock_response(200)

    result = check_endpoint(
        "https://example.com/health",
        latency_threshold_ms=5000.0,
        pool_manager=pool,
    )

    assert isinstance(result, ProbeResult)
    assert result.target_url == "https://example.com/health"
    assert result.is_up is True
    assert result.status_code == 200
    assert result.latency_ms >= 0.0
    assert result.latency_breached is False
    assert result.error_type is None
    assert result.error_message is None
    assert datetime.fromisoformat(result.checked_at).tzinfo is not None
    pool.request.return_value.release_conn.assert_called_once()


def test_check_endpoint_flags_latency_threshold_breach() -> None:
    pool = MagicMock(spec=urllib3.PoolManager)

    def slow_request(*args, **kwargs):  # type: ignore[no-untyped-def]
        import time

        time.sleep(0.02)
        return _mock_response(200)

    pool.request.side_effect = slow_request

    result = check_endpoint(
        "https://slow.example.com",
        latency_threshold_ms=5.0,
        pool_manager=pool,
    )

    assert result.is_up is True
    assert result.status_code == 200
    assert result.latency_ms >= 15.0
    assert result.latency_breached is True


def test_check_endpoint_handles_503_as_down() -> None:
    pool = MagicMock(spec=urllib3.PoolManager)
    pool.request.return_value = _mock_response(503)

    result = check_endpoint("https://down.example.com", pool_manager=pool)

    assert result.is_up is False
    assert result.status_code == 503
    assert result.error_type == "HTTPStatusError"
    assert "503" in (result.error_message or "")


def test_check_endpoint_handles_timeout_error() -> None:
    pool = MagicMock(spec=urllib3.PoolManager)
    pool.request.side_effect = UrllibTimeoutError("Read timed out")

    result = check_endpoint("https://timeout.example.com", pool_manager=pool)

    assert result.is_up is False
    assert result.status_code is None
    assert result.latency_breached is True
    assert result.error_type == "TimeoutError"
    assert "Read timed out" in (result.error_message or "")


def test_check_endpoint_handles_ssl_error() -> None:
    pool = MagicMock(spec=urllib3.PoolManager)
    pool.request.side_effect = SSLError("CERTIFICATE_VERIFY_FAILED")

    result = check_endpoint("https://bad-cert.example.com", pool_manager=pool)

    assert result.is_up is False
    assert result.status_code is None
    assert result.error_type == "SSLError"
    assert "CERTIFICATE_VERIFY_FAILED" in (result.error_message or "")


def test_check_endpoint_handles_max_retry_wrapping_ssl_error() -> None:
    pool = MagicMock(spec=urllib3.PoolManager)
    ssl_exc = SSLError("certificate has expired")
    pool.request.side_effect = MaxRetryError(pool, "https://expired.example.com", reason=ssl_exc)

    result = check_endpoint("https://expired.example.com", pool_manager=pool)

    assert result.is_up is False
    assert result.status_code is None
    assert result.error_type == "SSLError"
    assert "certificate has expired" in (result.error_message or "")


def test_to_dict_serializes_all_fields() -> None:
    pool = MagicMock(spec=urllib3.PoolManager)
    pool.request.return_value = _mock_response(204)

    payload = check_endpoint("https://example.com/204", pool_manager=pool).to_dict()

    assert payload["target_url"] == "https://example.com/204"
    assert payload["is_up"] is True
    assert payload["status_code"] == 204
    assert "checked_at" in payload
    assert "latency_ms" in payload