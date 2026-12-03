from __future__ import annotations

import json
import logging
import os
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from src.checker.monitor import ProbeResult

logger = logging.getLogger(__name__)

SNS_TOPIC_ARN_ENV: str = "SNS_TOPIC_ARN"

_sns_client = boto3.client("sns")


def _get_sns_client() -> Any:
    return _sns_client


def build_alert_payload(result: ProbeResult, latency_threshold_ms: float) -> dict[str, Any]:
    reasons: list[str] = []
    if not result.is_up:
        reasons.append(f"endpoint down ({result.error_type or 'unhealthy'})")
    if result.latency_breached:
        reasons.append(
            f"latency {result.latency_ms} ms exceeded threshold {latency_threshold_ms} ms"
        )

    return {
        "service": "cloudpulse",
        "severity": "CRITICAL" if not result.is_up else "WARNING",
        "reasons": reasons,
        "probe": result.to_dict(),
    }


def publish_alert(
    result: ProbeResult,
    latency_threshold_ms: float,
    topic_arn: str | None = None,
    sns_client: Any | None = None,
) -> str | None:
    """Publish an SNS alert when an endpoint is down or breaches latency threshold."""
    if result.is_up and not result.latency_breached:
        return None

    resolved_topic_arn = topic_arn if topic_arn is not None else os.getenv(SNS_TOPIC_ARN_ENV, "").strip()
    if not resolved_topic_arn:
        logger.warning("SNS topic ARN not configured; skipping alert for %s", result.target_url)
        return None

    client = sns_client if sns_client is not None else _get_sns_client()
    payload = build_alert_payload(result, latency_threshold_ms)
    status_label = "DOWN" if not result.is_up else "HIGH LATENCY"
    subject = f"[CloudPulse {status_label}] {result.target_url}"[:100]

    try:
        response = client.publish(
            TopicArn=resolved_topic_arn,
            Subject=subject,
            Message=json.dumps(payload, indent=2),
            MessageAttributes={
                "severity": {
                    "DataType": "String",
                    "StringValue": payload["severity"],
                },
                "target_url": {
                    "DataType": "String",
                    "StringValue": result.target_url,
                },
            },
        )
        message_id = response.get("MessageId")
        logger.info("Published alert %s for %s", message_id, result.target_url)
        return message_id
    except (BotoCoreError, ClientError) as exc:
        logger.error("Failed to publish SNS alert for %s: %s", result.target_url, exc)
        return None