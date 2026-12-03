from __future__ import annotations

import json
import os
from unittest.mock import MagicMock, patch

import boto3
from moto import mock_aws
import pytest

from src.checker import handler as handler_module
from src.checker.monitor import ProbeResult
from src.notifier import alert as alert_module

TABLE_NAME = "cloudpulse-health-checks-test"
TOPIC_ARN = "arn:aws:sns:us-east-1:123456789012:cloudpulse-alerts-test"


@pytest.fixture
def aws_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_SECURITY_TOKEN", "testing")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setenv("DYNAMODB_TABLE_NAME", TABLE_NAME)
    monkeypatch.setenv("SNS_TOPIC_ARN", TOPIC_ARN)
    monkeypatch.setenv("TARGET_URLS", "https://one.example.com,https://two.example.com")
    monkeypatch.setenv("LATENCY_THRESHOLD_MS", "500")
    monkeypatch.setenv("LOG_TTL_DAYS", "14")


def _create_table() -> None:
    dynamodb = boto3.resource("dynamodb", region_name="us-east-1")
    dynamodb.create_table(
        TableName=TABLE_NAME,
        KeySchema=[
            {"AttributeName": "target_url", "KeyType": "HASH"},
            {"AttributeName": "checked_at", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "target_url", "AttributeType": "S"},
            {"AttributeName": "checked_at", "AttributeType": "S"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )


def _create_topic() -> str:
    sns = boto3.client("sns", region_name="us-east-1")
    return sns.create_topic(Name="cloudpulse-alerts-test")["TopicArn"]


@mock_aws
def test_lambda_handler_persists_healthy_checks_without_alert(aws_env: None) -> None:
    del aws_env
    _create_table()
    _create_topic()

    mock_dynamodb = boto3.resource("dynamodb", region_name="us-east-1")
    mock_sns = boto3.client("sns", region_name="us-east-1")

    healthy_results = [
        ProbeResult(
            target_url="https://one.example.com",
            checked_at="2026-12-03T03:00:00+00:00",
            is_up=True,
            status_code=200,
            latency_ms=120.5,
            latency_breached=False,
        ),
        ProbeResult(
            target_url="https://two.example.com",
            checked_at="2026-12-03T03:00:01+00:00",
            is_up=True,
            status_code=204,
            latency_ms=85.0,
            latency_breached=False,
        ),
    ]

    with (
        patch.object(handler_module, "_get_dynamodb_resource", return_value=mock_dynamodb),
        patch.object(alert_module, "_get_sns_client", return_value=mock_sns),
        patch.object(handler_module, "check_endpoint", side_effect=healthy_results),
    ):
        response = handler_module.lambda_handler({}, None)

    assert response["statusCode"] == 200
    assert response["checked_count"] == 2
    assert response["persisted_count"] == 2
    assert response["alerts_sent"] == 0

    table = mock_dynamodb.Table(TABLE_NAME)
    scan_items = table.scan()["Items"]
    assert len(scan_items) == 2

    first_item = next(i for i in scan_items if i["target_url"] == "https://one.example.com")
    assert first_item["checked_at"] == "2026-12-03T03:00:00+00:00"
    assert first_item["is_up"] is True
    assert first_item["status_code"] == 200
    assert float(first_item["latency_ms"]) == 120.5
    assert "expires_at" in first_item


@mock_aws
def test_lambda_handler_publishes_sns_alert_on_failure_and_latency_breach(
    aws_env: None,
) -> None:
    del aws_env
    _create_table()
    topic_arn = _create_topic()
    os.environ["SNS_TOPIC_ARN"] = topic_arn

    mock_dynamodb = boto3.resource("dynamodb", region_name="us-east-1")
    mock_sns = boto3.client("sns", region_name="us-east-1")

    mixed_results = [
        ProbeResult(
            target_url="https://one.example.com",
            checked_at="2026-12-03T03:05:00+00:00",
            is_up=False,
            status_code=503,
            latency_ms=210.0,
            latency_breached=False,
            error_type="HTTPStatusError",
            error_message="Received unexpected HTTP status 503",
        ),
        ProbeResult(
            target_url="https://two.example.com",
            checked_at="2026-12-03T03:05:01+00:00",
            is_up=True,
            status_code=200,
            latency_ms=950.0,
            latency_breached=True,
        ),
    ]

    with (
        patch.object(handler_module, "_get_dynamodb_resource", return_value=mock_dynamodb),
        patch.object(alert_module, "_get_sns_client", return_value=mock_sns),
        patch.object(handler_module, "check_endpoint", side_effect=mixed_results),
        patch.object(mock_sns, "publish", wraps=mock_sns.publish) as spy_publish,
    ):
        response = handler_module.lambda_handler({}, None)

    assert response["checked_count"] == 2
    assert response["persisted_count"] == 2
    assert response["alerts_sent"] == 2
    assert spy_publish.call_count == 2

    first_call_kwargs = spy_publish.call_args_list[0].kwargs
    assert first_call_kwargs["TopicArn"] == topic_arn
    assert "DOWN" in first_call_kwargs["Subject"]
    body = json.loads(first_call_kwargs["Message"])
    assert body["severity"] == "CRITICAL"
    assert body["probe"]["target_url"] == "https://one.example.com"


def test_lambda_handler_raises_when_table_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DYNAMODB_TABLE_NAME", raising=False)
    with pytest.raises(ValueError, match="DYNAMODB_TABLE_NAME"):
        handler_module.lambda_handler({}, None)


def test_publish_alert_skips_when_healthy_and_within_threshold() -> None:
    mock_sns = MagicMock()
    healthy = ProbeResult(
        target_url="https://healthy.example.com",
        checked_at="2026-12-03T03:10:00+00:00",
        is_up=True,
        status_code=200,
        latency_ms=42.0,
        latency_breached=False,
    )

    msg_id = alert_module.publish_alert(
        healthy, latency_threshold_ms=500.0, topic_arn=TOPIC_ARN, sns_client=mock_sns
    )
    assert msg_id is None
    mock_sns.publish.assert_not_called()