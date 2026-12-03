from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import logging
import os
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from src.checker.monitor import (
    DEFAULT_LATENCY_THRESHOLD_MS,
    DEFAULT_TIMEOUT_SECONDS,
    ProbeResult,
    check_endpoint,
)
from src.notifier.alert import publish_alert

logger = logging.getLogger(__name__)
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)

TABLE_NAME_ENV: str = "DYNAMODB_TABLE_NAME"
TARGET_URLS_ENV: str = "TARGET_URLS"
TIMEOUT_SECONDS_ENV: str = "REQUEST_TIMEOUT_SECONDS"
LATENCY_THRESHOLD_MS_ENV: str = "LATENCY_THRESHOLD_MS"
TTL_DAYS_ENV: str = "LOG_TTL_DAYS"

_dynamodb_resource = boto3.resource("dynamodb")


def _get_dynamodb_resource() -> Any:
    return _dynamodb_resource


def _parse_target_urls(event: dict[str, Any] | None) -> list[str]:
    if isinstance(event, dict) and isinstance(event.get("target_urls"), list):
        urls = [str(u).strip() for u in event["target_urls"] if str(u).strip()]
        if urls:
            return urls

    raw_env = os.getenv(TARGET_URLS_ENV, "").strip()
    if not raw_env:
        return []

    if raw_env.startswith("["):
        parsed = json.loads(raw_env)
        if isinstance(parsed, list):
            return [str(u).strip() for u in parsed if str(u).strip()]

    return [part.strip() for part in raw_env.split(",") if part.strip()]


def _parse_float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw.strip())
        return value if value > 0 else default
    except ValueError:
        logger.warning("Invalid float for %s=%r; using default %s", name, raw, default)
        return default


def _parse_int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
        return value if value >= 0 else default
    except ValueError:
        logger.warning("Invalid int for %s=%r; using default %s", name, raw, default)
        return default


def _build_dynamodb_item(result: ProbeResult, ttl_days: int) -> dict[str, Any]:
    item: dict[str, Any] = {
        "target_url": result.target_url,
        "checked_at": result.checked_at,
        "is_up": result.is_up,
        "latency_ms": Decimal(str(result.latency_ms)),
        "latency_breached": result.latency_breached,
    }
    if result.status_code is not None:
        item["status_code"] = result.status_code
    if result.error_type is not None:
        item["error_type"] = result.error_type
    if result.error_message is not None:
        item["error_message"] = result.error_message

    if ttl_days > 0:
        checked_dt = datetime.fromisoformat(result.checked_at)
        if checked_dt.tzinfo is None:
            checked_dt = checked_dt.replace(tzinfo=timezone.utc)
        expires_at = int((checked_dt + timedelta(days=ttl_days)).timestamp())
        item["expires_at"] = expires_at

    return item


def _write_result_to_dynamodb(
    table: Any,
    result: ProbeResult,
    ttl_days: int,
) -> bool:
    item = _build_dynamodb_item(result, ttl_days)
    try:
        table.put_item(Item=item)
        return True
    except (BotoCoreError, ClientError) as exc:
        logger.error("Failed to write check result for %s: %s", result.target_url, exc)
        return False


def lambda_handler(event: dict[str, Any] | None, context: Any = None) -> dict[str, Any]:
    """AWS Lambda entry point for scheduled endpoint health checks."""
    del context

    table_name = os.getenv(TABLE_NAME_ENV, "").strip()
    if not table_name:
        raise ValueError(f"Missing required environment variable: {TABLE_NAME_ENV}")

    target_urls = _parse_target_urls(event)
    if not target_urls:
        raise ValueError(f"No target URLs configured via event or {TARGET_URLS_ENV}")

    timeout_seconds = _parse_float_env(TIMEOUT_SECONDS_ENV, DEFAULT_TIMEOUT_SECONDS)
    latency_threshold_ms = _parse_float_env(
        LATENCY_THRESHOLD_MS_ENV, DEFAULT_LATENCY_THRESHOLD_MS
    )
    ttl_days = _parse_int_env(TTL_DAYS_ENV, 30)

    table = _get_dynamodb_resource().Table(table_name)

    results_summary: list[dict[str, Any]] = []
    persisted_count = 0
    alerts_sent = 0

    for url in target_urls:
        probe_result = check_endpoint(
            target_url=url,
            timeout_seconds=timeout_seconds,
            latency_threshold_ms=latency_threshold_ms,
        )
        saved = _write_result_to_dynamodb(table, probe_result, ttl_days=ttl_days)
        if saved:
            persisted_count += 1

        alert_id = publish_alert(probe_result, latency_threshold_ms=latency_threshold_ms)
        if alert_id:
            alerts_sent += 1

        results_summary.append(
            {
                "target_url": probe_result.target_url,
                "is_up": probe_result.is_up,
                "status_code": probe_result.status_code,
                "latency_ms": probe_result.latency_ms,
                "latency_breached": probe_result.latency_breached,
                "persisted": saved,
                "alert_sent": bool(alert_id),
            }
        )

    return {
        "statusCode": 200,
        "checked_count": len(target_urls),
        "persisted_count": persisted_count,
        "alerts_sent": alerts_sent,
        "results": results_summary,
    }