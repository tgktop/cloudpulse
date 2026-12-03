# CloudPulse

CloudPulse is a serverless website uptime and latency monitoring system built with Python, AWS EventBridge, AWS Lambda, Amazon DynamoDB, and Amazon SNS, paired with an interactive Streamlit dashboard.

## Features

* **Scheduled Probing**: Amazon EventBridge invokes the Lambda checker on a configurable schedule (`rate(5 minutes)` by default).
* **Resilient HTTP Checks**: Uses `urllib3` with bounded retries on transient errors (`429`, `502`, `503`, `504`, socket/read errors), explicit connect/read timeouts, TLS/SSL error classification, and millisecond latency timing.
* **Time-Series Storage with TTL**: Persists check logs to Amazon DynamoDB (`target_url` partition key, ISO-8601 UTC `checked_at` sort key) with `PAY_PER_REQUEST` billing and optional TTL (`expires_at`).
* **Threshold & Outage Alerting**: Publishes structured JSON alerts to Amazon SNS when an endpoint is down or exceeds `LATENCY_THRESHOLD_MS`.
* **Interactive Dashboard**: Streamlit UI (`dashboard/app.py`) displaying uptime percentage, average/P95 latency, latency trends, and check history from DynamoDB or local sample data.

## Walkthrough

### 1. Preview the Dashboard with Sample Data

From the repository root in a Linux terminal with `.venv` active:

```bash
streamlit run dashboard/app.py
```

In the sidebar:
* Keep **Data Source** on **Local Sample Data** to explore sample metrics, latency charts, and simulated failure/breach rows.
* Adjust **Time Window (hours)** or select a specific **Target Endpoint** to filter views.
* Click **Refresh Data** to clear cached records.

### 2. Run Automated Tests & Probe an Endpoint

```bash
pytest -v
python -c "from src.checker.monitor import check_endpoint; print(check_endpoint('[https://example.com](https://example.com)').to_dict())"
```

### 3. Switch to Live DynamoDB Logs

After deploying `template.yaml` with AWS SAM (see [docs/setup.md](docs/setup.md)), select **Amazon DynamoDB** in the dashboard sidebar, enter your **DynamoDB Table Name** and **AWS Region**, and click **Refresh Data**.

## Repository Structure

```text
cloudpulse/
├── .github/
│   └── workflows/
│       └── test.yml
├── dashboard/
│   └── app.py
├── docs/
│   ├── architecture.md
│   ├── context.md
│   └── setup.md
├── src/
│   ├── checker/
│   │   ├── __init__.py
│   │   ├── handler.py
│   │   └── monitor.py
│   └── notifier/
│       ├── __init__.py
│       └── alert.py
├── tests/
│   ├── __init__.py
│   ├── conftest.py
│   ├── test_handler.py
│   └── test_monitor.py
├── requirements.txt
└── template.yaml
```

## Documentation

* Problem statement and solution context: [docs/context.md](docs/context.md)
* Architecture, components, and design trade-offs: [docs/architecture.md](docs/architecture.md)
* Linux setup, testing, SAM deployment, and cleanup: [docs/setup.md](docs/setup.md)