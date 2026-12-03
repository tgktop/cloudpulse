# Project Context: Problem & Solution

## Business Problem

Web applications, APIs, and customer-facing endpoints can fail silently or degrade slowly long before users file support tickets or before teams manually check dashboards:

- **Silent Outages & Slow Degradation:** An endpoint may return `5xx` errors, time out, hit TLS issues, or respond too slowly (`latency_breached`) while still technically reachable. Delayed detection increases downtime impact and erodes user trust.
- **Idle Cost of Always-On Monitoring:** Running dedicated servers or always-on database instances just to check endpoints every few minutes wastes money during quiet periods and adds servers that have to be patched and maintained.
- **Unbounded Log Growth:** Storing raw check history forever without expiration inflates storage costs and clutters troubleshooting over time.

## How CloudPulse Solves It

CloudPulse provides a lightweight, serverless uptime and latency monitoring pipeline built with Python and AWS:

- **Scheduled, Serverless Probing (`EventBridge` + `Lambda`):** Periodic schedules trigger `src/checker/handler.py`, which runs `src/checker/monitor.py` using `urllib3` connection pooling, bounded retries, explicit timeouts, and millisecond latency measurement—with zero idle compute cost between runs.
- **Actionable Alerting (`SNS`):** When an endpoint goes down or crosses `LATENCY_THRESHOLD_MS`, `src/notifier/alert.py` publishes a structured JSON alert to Amazon SNS so teams are notified promptly instead of discovering issues reactively.
- **Cost-Aware Time-Series Storage (`DynamoDB` + `TTL`):** Check results are stored in DynamoDB (`PAY_PER_REQUEST`) keyed by `target_url` and ISO-8601 UTC `checked_at`, with `expires_at` configured for DynamoDB TTL so old records expire automatically.
- **Operational Visibility (`Streamlit`):** `dashboard/app.py` lets engineers inspect uptime percentages, average and P95 latency, latency trends, and check history from DynamoDB—or run locally using sample data for quick inspection and demos.
- **Testability & Infrastructure as Code (`pytest`, `moto`, `SAM`):** The probing and handler logic is covered by automated unit and mocked-AWS tests, while `template.yaml` defines the AWS resources and least-privilege IAM permissions as code.