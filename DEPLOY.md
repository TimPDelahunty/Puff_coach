# Deployment Guide: AI Sprint Nutrition Planner

This guide explains how to deploy the AI Sprint Nutrition Planner to Google Cloud Run and set up automated meal plan generation.

## Table of Contents

1. [Local Development](#local-development)
2. [Docker Build and Test](#docker-build-and-test)
3. [Google Cloud Run Deployment](#google-cloud-run-deployment)
4. [Setting Environment Variables](#setting-environment-variables)
5. [API Endpoints](#api-endpoints)
6. [Authentication](#authentication)
7. [Cloud Scheduler Setup](#cloud-scheduler-setup)
8. [Monitoring and Logging](#monitoring-and-logging)

---

## Local Development

### Prerequisites

- Python 3.12+
- Google Cloud project with Firestore and Gemini API enabled
- Firebase service account credentials
- Telegram bot token and chat ID

### Setup

1. **Clone and enter the project directory:**
   ```bash
   cd meal_planner
   ```

2. **Create a virtual environment:**
   ```bash
   python3 -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

3. **Copy environment configuration:**
   ```bash
   cp .env.example .env
   ```

4. **Edit `.env` with your credentials:**
   ```bash
   nano .env  # or your preferred editor
   ```
   
   Required variables:
   - `GEMINI_API_KEY`: Get from [Google AI Studio](https://aistudio.google.com/app/apikey)
   - `TELEGRAM_BOT_TOKEN`: Get from [@BotFather](https://t.me/botfather) on Telegram
   - `TELEGRAM_CHAT_ID`: Your Telegram chat ID (where the bot sends messages)
   - `GOOGLE_PROJECT_ID`: Your Google Cloud project ID
   - `GOOGLE_APPLICATION_CREDENTIALS`: Path to Firebase credentials JSON

5. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

6. **Run the application:**
   ```bash
   uvicorn main:app --reload --port 8000
   ```
   
   Application will be available at `http://localhost:8000`

### Local Testing

**Test the health endpoint:**
```bash
curl http://localhost:8000/health
```

**Generate a weekly meal plan:**
```bash
curl -X POST http://localhost:8000/generate-week
```

**Send today's meals:**
```bash
curl -X POST http://localhost:8000/send-today
```

**With API key protection enabled (if `API_SECRET_KEY` is set in .env):**
```bash
curl -X POST http://localhost:8000/generate-week \
  -H "X-API-Key: your-secret-key"
```

---

## Docker Build and Test

### Build the Docker Image

```bash
docker build -t meal-planner:latest .
```

### Run Locally with Docker

```bash
docker run -d \
  --env-file .env \
  -p 8080:8080 \
  --name meal-planner \
  meal-planner:latest
```

### Test the Container

```bash
curl http://localhost:8080/health
```

### View Logs

```bash
docker logs -f meal-planner
```

### Stop the Container

```bash
docker stop meal-planner
docker rm meal-planner
```

---

## Google Cloud Run Deployment

### Prerequisites

- Google Cloud CLI (`gcloud`) installed and configured
- Docker installed locally
- Google Cloud project with billing enabled
- Firestore database created
- Gemini API enabled

### Step 1: Set Up Google Cloud

```bash
# Set your project ID
export PROJECT_ID="your-project-id"
gcloud config set project $PROJECT_ID

# Enable required APIs
gcloud services enable run.googleapis.com
gcloud services enable artifactregistry.googleapis.com
gcloud services enable firestore.googleapis.com
gcloud services enable aiplatform.googleapis.com
```

### Step 2: Create Firebase Service Account

Cloud Run should use the service account attached to the service, so a local JSON key is not required in production.

For local development only, you can either:

1. Run `gcloud auth application-default login`, or
2. Set `GOOGLE_APPLICATION_CREDENTIALS` to a local JSON file outside the Docker image.

### Step 3: Build and Push Docker Image

```bash
# Configure authentication
gcloud auth configure-docker gcr.io

# Build the image
docker build -t gcr.io/$PROJECT_ID/meal-planner:latest .

# Push to Google Container Registry
docker push gcr.io/$PROJECT_ID/meal-planner:latest
```

### Step 4: Deploy to Cloud Run

```bash
# Create/update secrets (one-time create; later add versions as needed)
echo -n "$GEMINI_API_KEY" | gcloud secrets create GEMINI_API_KEY --data-file=-
echo -n "$TELEGRAM_BOT_TOKEN" | gcloud secrets create TELEGRAM_BOT_TOKEN --data-file=-
echo -n "$TELEGRAM_CHAT_ID" | gcloud secrets create TELEGRAM_CHAT_ID --data-file=-
echo -n "$AUTOMATION_SECRET" | gcloud secrets create AUTOMATION_SECRET --data-file=-

gcloud run deploy meal-planner \
  --image gcr.io/$PROJECT_ID/meal-planner:latest \
  --platform managed \
  --region us-central1 \
  --allow-unauthenticated \
  --memory 512Mi \
  --timeout 300 \
  --set-env-vars GOOGLE_PROJECT_ID=$PROJECT_ID,API_SECRET_KEY=$API_SECRET_KEY \
  --set-secrets GEMINI_API_KEY=GEMINI_API_KEY:latest,TELEGRAM_BOT_TOKEN=TELEGRAM_BOT_TOKEN:latest,TELEGRAM_CHAT_ID=TELEGRAM_CHAT_ID:latest,AUTOMATION_SECRET=AUTOMATION_SECRET:latest
```

If you prefer Cloud Build:

```bash
gcloud builds submit --config cloudbuild.yaml --substitutions=_REGION=us-central1
```

The command will output your Cloud Run service URL, e.g.:
```
Service URL: https://meal-planner-xxxxx.run.app
```

### Step 5: Verify Deployment

```bash
SERVICE_URL=$(gcloud run services describe meal-planner --platform managed --region us-central1 --format='value(status.url)')

curl $SERVICE_URL/health

# Verify Cloud Run received required runtime configuration:
# GEMINI_API_KEY, GOOGLE_PROJECT_ID, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, AUTOMATION_SECRET
gcloud run services describe meal-planner \
  --region us-central1 \
  --format="yaml(spec.template.spec.containers[0].env)"
```

---

## Setting Environment Variables

### In Cloud Run Console

1. Go to [Cloud Run Services](https://console.cloud.google.com/run)
2. Click on `meal-planner` service
3. Click "Edit & Deploy New Revision"
4. Expand "Runtime, build, connections and security settings"
5. Add environment variables in the "Runtime" section

### Via gcloud CLI

```bash
gcloud run deploy meal-planner \
  --platform managed \
  --region us-central1 \
  --update-env-vars KEY1=VALUE1,KEY2=VALUE2
```

### Using Cloud Secret Manager

For sensitive values like API keys:

```bash
# Create secrets
echo -n "$GEMINI_API_KEY" | gcloud secrets create gemini-api-key --data-file=-
echo -n "$TELEGRAM_BOT_TOKEN" | gcloud secrets create telegram-bot-token --data-file=-

# Reference in Cloud Run
gcloud run deploy meal-planner \
  --set-secrets GEMINI_API_KEY=gemini-api-key:latest,\
TELEGRAM_BOT_TOKEN=telegram-bot-token:latest
```

---

## API Endpoints

All endpoints are protected with optional API key authentication. If `API_SECRET_KEY` environment variable is set, you must include the header `X-API-Key: <secret>` in POST requests.

### GET /

**Health check endpoint**

Request:
```bash
curl https://meal-planner-xxxxx.run.app/
```

Response:
```json
{
  "status": "AI Sprint Nutrition Planner Running"
}
```

### GET /health

**Detailed health status** (used by Cloud Run health checks)

Request:
```bash
curl https://meal-planner-xxxxx.run.app/health
```

Response:
```json
{
  "status": "healthy",
  "service": "AI Sprint Nutrition Planner",
  "version": "1.0.0",
  "telegram_configured": true
}
```

### POST /generate-week

**Generate a weekly meal plan and send shopping list**

- Calls Gemini API to generate meal plan
- Saves plan to Firestore
- Sends shopping list via Telegram

Request (without authentication):
```bash
curl -X POST https://meal-planner-xxxxx.run.app/generate-week
```

Request (with API key):
```bash
curl -X POST https://meal-planner-xxxxx.run.app/generate-week \
  -H "X-API-Key: your-secret-key"
```

Response:
```json
{
  "status": "success",
  "message": "Weekly meal plan generated and saved for 2026-07-14",
  "plan_date": "2026-07-14"
}
```

### POST /send-today

**Send today's meal plan via Telegram**

- Retrieves today's meals from Firestore
- Formats meal details
- Sends to Telegram

Request (without authentication):
```bash
curl -X POST https://meal-planner-xxxxx.run.app/send-today
```

Request (with API key):
```bash
curl -X POST https://meal-planner-xxxxx.run.app/send-today \
  -H "X-API-Key: your-secret-key"
```

Response:
```json
{
  "status": "success",
  "message": "Today's meal plan sent successfully",
  "date": "2026-07-14"
}
```

---

## Authentication

### Disabling API Key Authentication (Local Development)

By default, if `API_SECRET_KEY` is not set or is empty, authentication is disabled. This allows local development to work without passing headers.

### Enabling API Key Authentication

Set `API_SECRET_KEY` to a strong random string:

```bash
export API_SECRET_KEY=$(openssl rand -base64 32)
gcloud run deploy meal-planner --update-env-vars API_SECRET_KEY=$API_SECRET_KEY
```

### Using API Keys

Include the `X-API-Key` header in all POST requests:

```bash
curl -X POST https://meal-planner-xxxxx.run.app/generate-week \
  -H "X-API-Key: your-secret-key"
```

Unauthorized requests return:
```json
{
  "detail": "Invalid or missing API key (X-API-Key header)"
}
```
HTTP Status: 401

---

## Cloud Scheduler Setup

Use automation endpoints with the `X-Automation-Key` header.

### Automate Daily Meal Delivery (`/automation/send-today`)

Create a Cloud Scheduler job to send today's meals every morning.

#### Via Google Cloud Console

1. Go to [Cloud Scheduler](https://console.cloud.google.com/cloudscheduler)
2. Click "Create Job"
3. Configure:
   - **Name:** `send-daily-meals`
   - **Frequency:** `0 7 * * *` (7 AM every day - adjust timezone as needed)
   - **Timezone:** Select your timezone
   - **Execution timeout:** 60 seconds

4. Click "Continue"
5. Configure execution:
   - **Type:** HTTP
  - **URL:** `https://meal-planner-xxxxx.run.app/automation/send-today`
   - **HTTP method:** POST
   - **Auth header:** Add OIDC token (if Cloud Run is private)
  - **Add header:** `X-Automation-Key: <AUTOMATION_SECRET>`

6. Click "Create"

#### Via gcloud CLI

```bash
gcloud scheduler jobs create http send-daily-meals \
  --schedule="0 7 * * *" \
  --timezone="America/Chicago" \
  --uri="https://meal-planner-xxxxx.run.app/automation/send-today" \
  --http-method=POST \
  --headers="X-Automation-Key=<AUTOMATION_SECRET>" \
  --oidc-service-account-email=$(gcloud config get-value project)@appspot.gserviceaccount.com \
  --oidc-token-audience="https://meal-planner-xxxxx.run.app"
```

### Generate Weekly Meal Plan (`/automation/generate-week`)

Create a separate job for weekly plan generation:

```bash
gcloud scheduler jobs create http generate-weekly-plan \
  --schedule="0 19 * * 0" \
  --timezone="America/Chicago" \
  --uri="https://meal-planner-xxxxx.run.app/automation/generate-week" \
  --http-method=POST \
  --headers="X-Automation-Key=<AUTOMATION_SECRET>"
```

This generates a new plan every Sunday at 7 PM.

### Send Weekly Summary (`/automation/send-week-summary`)

```bash
gcloud scheduler jobs create http send-week-summary \
  --schedule="0 7 * * MON" \
  --timezone="America/Chicago" \
  --uri="https://meal-planner-xxxxx.run.app/automation/send-week-summary" \
  --http-method=POST \
  --headers="X-Automation-Key=<AUTOMATION_SECRET>"
```

### View Job Execution Logs

```bash
gcloud scheduler jobs describe send-daily-meals --format="value(status)" --location=us-central1
```

---

## Monitoring and Logging

### View Cloud Run Logs

```bash
# Stream recent logs
gcloud run services logs read meal-planner --limit 50 --follow

# Search for errors
gcloud run services logs read meal-planner --limit 100 | grep ERROR
```

### Set Up Log Alerts

Via [Google Cloud Logging](https://console.cloud.google.com/logs):

1. Go to "Logs" > "Log Explorer"
2. Filter: `resource.type="cloud_run_revision" AND resource.labels.service_name="meal-planner" AND severity="ERROR"`
3. Click "Create Alert" to get notified of errors

### Monitor Metrics

- CPU usage
- Memory usage
- Request count
- Error rates

Available in Cloud Run console > Metrics tab

### Set Up Budget Alerts

Via [Google Cloud Billing](https://console.cloud.google.com/billing):

1. Go to "Budgets and alerts"
2. Click "Create budget"
3. Set threshold (e.g., $10/month for free tier protection)
4. Configure notification email

---

## Troubleshooting

### Service won't start

Check logs for errors:
```bash
gcloud run services logs read meal-planner --limit 50
```

Common issues:
- Missing environment variables
- Invalid credentials file
- API not enabled

### Telegram messages not sending

1. Verify `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` are correct
2. Check if bot has permission to send messages
3. Look for errors in logs: `grep "Telegram" <(gcloud run services logs read meal-planner)`

### Memory or timeout issues

Increase Cloud Run resources:
```bash
gcloud run deploy meal-planner \
  --memory 1Gi \
  --timeout 600
```

### Unauthorized API access

Ensure `X-API-Key` header matches `API_SECRET_KEY`:
```bash
# Check current secret (be careful!)
gcloud run services describe meal-planner --format="value(spec.template.spec.containers[0].env)" | grep API_SECRET_KEY
```

---

## Cleanup

### Delete Cloud Run Service

```bash
gcloud run services delete meal-planner --region us-central1
```

### Delete Container Image

```bash
gcloud container images delete gcr.io/$PROJECT_ID/meal-planner:latest
```

### Delete Scheduler Jobs

```bash
gcloud scheduler jobs delete send-daily-meals
gcloud scheduler jobs delete generate-weekly-plan
```

---

## Cost Optimization

- **Free tier limits:** 2 million requests/month
- **Cloud Run pricing:** $0.40 per 1M requests after free tier
- **Firestore:** Free tier includes 50K reads/day
- **Gemini API:** Pricing varies by model

Typical monthly cost for this app: **$0-5** with light usage

---

## Support

For issues or questions:

1. Check application logs: `gcloud run services logs read meal-planner`
2. Review [Cloud Run Documentation](https://cloud.google.com/run/docs)
3. Check [Gemini API Documentation](https://ai.google.dev/documentation)
