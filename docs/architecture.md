# CloudPulse Architecture

CloudPulse is a serverless website uptime and latency monitoring system built on AWS event-driven services and paired with a Python Streamlit dashboard (`dashboard/app.py`).

## Business & Operational Value

- **Faster Incident Response:** Automated checks and immediate SNS alerts surface endpoint outages and latency degradation before users report widespread issues.
- **Pay-Per-Use Cost Efficiency:** Serverless execution (`Lambda`, `EventBridge`, `DynamoDB` on-demand billing) avoids paying for idle servers or always-on database instances between check intervals.
- **Low Operational Overhead:** Managed AWS services and DynamoDB TTL expiration eliminate routine server patching, cron maintenance, and manual log cleanup.
- **Developer Maintainability:** Clear separation across HTTP probing (`monitor.py`), orchestration and persistence (`handler.py`), alerting (`alert.py`), infrastructure (`template.yaml`), and visualization (`dashboard/app.py`) keeps code modular, testable, and easy to extend.

## System Architecture

```mermaid
flowchart LR
    EB["EventBridge Schedule\n(e.g., rate(5 minutes))"] --> LMB["AWS Lambda\nChecker Function\n(Python 3.13)"]
    LMB -->|"HTTPS GET + retries\n& latency timing"| WEB["Target Endpoints"]
    LMB -->|"PutItem (target_url,\nchecked_at, expires_at)"| DDB[("Amazon DynamoDB\nHealth Checks Table\n(PAY_PER_REQUEST + TTL)")]
    LMB -->|"Publish on outage or\nlatency breach"| SNS["Amazon SNS\nAlerts Topic"]
    DDB -.->|"Read logs (boto3)\nor local sample data"| DASH["Streamlit Dashboard\n(dashboard/app.py)"]
```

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

## Core Components

- **Amazon EventBridge Scheduler (`template.yaml`)**: Invokes the Lambda checker on a configurable schedule (`rate(5 minutes)` by default).
- **AWS Lambda Checker (`src/checker/handler.py` & `src/checker/monitor.py`)**:
  - Reuses module-level `boto3` clients/resources and a shared `urllib3.PoolManager` across warm invocations.
  - Applies bounded retries (`urllib3.util.Retry`) on transient errors (`429`, `502`, `503`, `504`, socket/read errors) with explicit connect and read timeouts.
  - Classifies `200`–`399` responses as healthy while capturing status errors, TLS/SSL failures, timeouts, and latency threshold breaches.
- **Amazon DynamoDB (`HealthChecksTable`)**:
  - Uses `target_url` (partition key) and `checked_at` (ISO-8601 UTC sort key) so per-endpoint history queries are direct and ordered by timestamp.
  - Uses `PAY_PER_REQUEST` billing and enables TTL on `expires_at` so old check records expire automatically.
- **Amazon SNS (`AlertsTopic` & `src/notifier/alert.py`)**:
  - Publishes structured JSON payloads and message attributes (`severity`, `target_url`) when an endpoint is down or exceeds `latency_threshold_ms`.
- **Streamlit Dashboard (`dashboard/app.py`)**:
  - Displays uptime percentages, latency trends, and check history from DynamoDB or local sample records.

## Security & Reliability Controls

- **Least-Privilege IAM**: The Lambda role is restricted to `dynamodb:PutItem` on `HealthChecksTable` and `sns:Publish` on `AlertsTopic` (plus standard CloudWatch Logs permissions).
- **Bounded Execution Time**: Explicit per-request timeouts and capped retry counts keep Lambda runtime predictable even when target endpoints hang or fail.

## Key Design Choices & Trade-Offs

| Area | Chosen Design | Alternative | Rationale |
| :--- | :--- | :--- | :--- |
| **Compute** | AWS Lambda + EventBridge | Always-on EC2 / container worker | Zero idle cost and no host maintenance; fits periodic health checks well. |
| **Storage** | DynamoDB (`PAY_PER_REQUEST` + TTL) | Managed relational database (RDS) | Avoids fixed instance costs and simplifies append-only per-endpoint time-series writes with automatic TTL retention. |
| **HTTP Client** | `urllib3` with `Retry` | `requests` / `httpx` | Keeps deployment dependencies minimal while providing connection pooling, backoff retries, and granular timeout/SSL handling. |
| **Alerting** | Direct SNS publish from Lambda | SQS / EventBridge fan-out | Keeps the alerting path simple and low-latency for small-to-medium endpoint lists; extra queueing can be added later if needed. |
| **Dashboard** | Standalone Streamlit app (`dashboard/app.py`) | Always-on hosted web service | Keeps UI deployment flexible and cost-light while supporting both live DynamoDB queries and offline sample data. |

## Future Scaling Considerations

- **Parallel Endpoint Probing:** For larger target lists, switch from sequential checks inside a single Lambda to concurrent requests (`asyncio`/`ThreadPoolExecutor`) or fan-out across parallel Lambda invocations via SQS/EventBridge to avoid execution timeout limits.
- **Alert Deduplication & Cooldowns:** Track recent alert state in DynamoDB (or use CloudWatch Alarms) to enforce cooldown windows so flapping endpoints do not trigger repeated SNS notifications.
- **Targeted DynamoDB Queries:** Replace broad table scans in the dashboard with per-endpoint `Query` operations on `target_url` and `checked_at` to keep read latency and RCU consumption low as check history grows.
