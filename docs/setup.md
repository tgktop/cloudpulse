# Local Testing & AWS Deployment Guide

Run all commands in this guide from a **Linux terminal** (such as Debian or Ubuntu).

## 1. Verify Your Environment & Clone the Repository

Check that Python 3.11+ (this project is tested with Python 3.13), `pip`, and `git` are installed:

```bash
python3 --version
pip --version
git --version
```

Clone the `cloudpulse` repository and enter the project directory:

```bash
git clone [https://github.com/tgktop/cloudpulse.git](https://github.com/tgktop/cloudpulse.git)
cd cloudpulse
```

## 2. Local Virtual Environment Setup

From the `cloudpulse` repository root in your Linux terminal, create and activate a virtual environment and install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
python --version
```

## 3. Running Automated Tests & Probing an Endpoint

Run `pytest` (uses `moto` to mock DynamoDB and SNS locally without requiring AWS credentials):

```bash
pytest -v
```

Test `check_endpoint` directly against a live endpoint:

```bash
python -c "from src.checker.monitor import check_endpoint; print(check_endpoint('[https://example.com](https://example.com)').to_dict())"
```

## 4. Running the Streamlit Dashboard

Start the dashboard from the repository root with `.venv` active:

```bash
streamlit run dashboard/app.py
```

Use **Local Sample Data** in the sidebar for offline inspection, or switch to **Amazon DynamoDB** once your stack is deployed.

## 5. Validating and Deploying with AWS SAM

Prerequisites:
- AWS CLI configured (`aws configure`)
- AWS SAM CLI (`sam`) installed

Validate `template.yaml`:

```bash
sam validate --lint
```

Build and deploy the stack:

```bash
sam build
sam deploy \
  --stack-name cloudpulse-dev \
  --resolve-s3 \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides \
    TargetUrls="[https://example.com](https://example.com),[https://httpbin.org/status/200](https://httpbin.org/status/200)" \
    ScheduleExpression="rate(5 minutes)" \
    LatencyThresholdMs="1000" \
    LogTtlDays="30"
```

If you specify `AlertEmail="you@example.com"`, confirm the subscription link sent to that email address to receive alerts.

## 6. Cleaning Up AWS Resources

Remove the CloudFormation/SAM stack when finished testing:

```bash
sam delete --stack-name cloudpulse-dev
```