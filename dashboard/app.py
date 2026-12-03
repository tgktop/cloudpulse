from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError
import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="CloudPulse — Uptime & Latency Monitor",
    page_icon="📡",
    layout="wide",
)

DEFAULT_TABLE_NAME = "cloudpulse-dev-health-checks"
DEFAULT_REGION_NAME = (
    os.getenv("AWS_REGION")
    or os.getenv("AWS_DEFAULT_REGION")
    or "us-east-1"
)

_dynamodb_resource = boto3.resource("dynamodb", region_name=DEFAULT_REGION_NAME)


def _get_dynamodb_resource(region_name: str | None = None) -> Any:
    target_region = (region_name or "").strip()
    if target_region and target_region != DEFAULT_REGION_NAME:
        return boto3.resource("dynamodb", region_name=target_region)
    return _dynamodb_resource


def _generate_sample_records() -> list[dict[str, Any]]:
    """Generate realistic local sample check logs when running offline or without DynamoDB."""
    now = datetime.now(timezone.utc)
    targets = [
        ("https://example.com", 118.0, 200, True, False, None),
        ("https://api.example.org/health", 245.0, 200, True, False, None),
        ("https://slow.example.net", 1180.0, 200, True, True, None),
    ]
    rows: list[dict[str, Any]] = []
    for idx in range(36):
        ts = now - timedelta(minutes=5 * (36 - idx))
        iso_ts = ts.isoformat()
        for url, base_ms, status, up, breached, err in targets:
            jitter = ((idx * 17 + len(url) * 11) % 65) - 25
            latency = max(35.0, round(base_ms + jitter, 2))
            is_up = up
            status_code: int | None = status
            latency_breached = breached or latency > 1000.0
            error_type = err

            if url == "https://slow.example.net" and idx % 9 == 0:
                latency = 1420.0
                latency_breached = True

            if url == "https://api.example.org/health" and idx == 14:
                is_up = False
                status_code = 503
                latency = 410.0
                latency_breached = False
                error_type = "HTTPStatusError"

            rows.append(
                {
                    "target_url": url,
                    "checked_at": iso_ts,
                    "is_up": is_up,
                    "status_code": status_code,
                    "latency_ms": latency,
                    "latency_breached": latency_breached,
                    "error_type": error_type,
                }
            )
    return rows


def _normalize_record(raw: dict[str, Any]) -> dict[str, Any]:
    latency_raw = raw.get("latency_ms", 0.0)
    if isinstance(latency_raw, Decimal):
        latency_val = float(latency_raw)
    else:
        latency_val = float(latency_raw or 0.0)

    status_raw = raw.get("status_code")
    status_val = int(status_raw) if status_raw is not None and status_raw != "" else None

    return {
        "target_url": str(raw.get("target_url", "")),
        "checked_at": str(raw.get("checked_at", "")),
        "is_up": bool(raw.get("is_up", False)),
        "status_code": status_val,
        "latency_ms": latency_val,
        "latency_breached": bool(raw.get("latency_breached", False)),
        "error_type": raw.get("error_type") or None,
    }


@st.cache_data(ttl=60, show_spinner=False)
def load_dynamodb_records(table_name: str, region_name: str) -> tuple[list[dict[str, Any]], str | None]:
    """Fetch health-check records from DynamoDB for the selected table and region."""
    try:
        dynamodb = _get_dynamodb_resource(region_name)
        table = dynamodb.Table(table_name)
        items: list[dict[str, Any]] = []
        response = table.scan()
        items.extend(_normalize_record(item) for item in response.get("Items", []))
        while "LastEvaluatedKey" in response:
            response = table.scan(ExclusiveStartKey=response["LastEvaluatedKey"])
            items.extend(_normalize_record(item) for item in response.get("Items", []))
        return items, None
    except (BotoCoreError, ClientError, Exception) as exc:  # noqa: BLE001
        return [], str(exc)


def main() -> None:
    st.title("📡 CloudPulse — Uptime & Latency Dashboard")
    st.caption("View endpoint availability, latency trends, and health-check logs from DynamoDB or local sample data.")

    with st.sidebar:
        st.header("Data Source")
        source_mode = st.radio(
            "Select source",
            options=["Local Sample Data", "Amazon DynamoDB"],
            index=0,
        )
        table_name = st.text_input(
            "DynamoDB Table Name",
            value=os.getenv("DYNAMODB_TABLE_NAME", DEFAULT_TABLE_NAME),
        )
        region_name = st.text_input("AWS Region", value=DEFAULT_REGION_NAME)
        lookback_hours = st.slider("Time Window (hours)", min_value=1, max_value=168, value=24)

        if st.button("Refresh Data"):
            st.cache_data.clear()

    if source_mode == "Amazon DynamoDB":
        raw_records, error_msg = load_dynamodb_records(table_name.strip(), region_name.strip())
        if error_msg:
            st.warning(f"Could not read DynamoDB table `{table_name}`: {error_msg}. Showing local sample data instead.")
            records = [_normalize_record(r) for r in _generate_sample_records()]
        else:
            records = raw_records
    else:
        records = [_normalize_record(r) for r in _generate_sample_records()]

    if not records:
        st.info("No health-check records available yet. Run the checker or switch to Local Sample Data.")
        return

    df = pd.DataFrame(records)
    df["checked_at_dt"] = pd.to_datetime(df["checked_at"], utc=True, errors="coerce")
    df = df.dropna(subset=["checked_at_dt"]).sort_values("checked_at_dt")

    cutoff = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)
    df = df[df["checked_at_dt"] >= cutoff]

    endpoints = sorted(df["target_url"].unique().tolist())
    selected_endpoint = st.selectbox("Target Endpoint", options=["All Endpoints", *endpoints])

    filtered_df = df if selected_endpoint == "All Endpoints" else df[df["target_url"] == selected_endpoint]

    if filtered_df.empty:
        st.info("No check records fall within the selected time window and endpoint filter.")
        return

    total_checks = len(filtered_df)
    up_checks = int(filtered_df["is_up"].sum())
    uptime_pct = (up_checks / total_checks) * 100.0 if total_checks else 0.0
    avg_latency = float(filtered_df["latency_ms"].mean())
    p95_latency = float(filtered_df["latency_ms"].quantile(0.95))
    breaches = int((~filtered_df["is_up"] | filtered_df["latency_breached"]).sum())

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Uptime", f"{uptime_pct:.2f}%", delta=f"{up_checks}/{total_checks} healthy")
    col2.metric("Average Latency", f"{avg_latency:.1f} ms")
    col3.metric("P95 Latency", f"{p95_latency:.1f} ms")
    col4.metric("Failures / Breaches", str(breaches))

    st.subheader("Latency Over Time (ms)")
    chart_df = filtered_df.pivot_table(
        index="checked_at_dt",
        columns="target_url",
        values="latency_ms",
        aggfunc="mean",
    ).sort_index()
    st.line_chart(chart_df, height=320)

    st.subheader("Health-Check History")
    display_cols = [
        "checked_at",
        "target_url",
        "is_up",
        "status_code",
        "latency_ms",
        "latency_breached",
        "error_type",
    ]
    history_df = filtered_df[display_cols].sort_values("checked_at", ascending=False).reset_index(drop=True)
    st.dataframe(history_df, use_container_width=True, hide_index=True)


if __name__ == "__main__":
    main()