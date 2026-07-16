# AI Sprint Nutrition Meal Planner Automation

An intelligent meal planning system powered by Google Gemini 2.5 Flash API that generates personalized nutrition meal plans and sends them via Telegram bot notifications.

## Architecture

- **Backend**: Python FastAPI
- **LLM**: Google Gemini 2.5 Flash API
- **Database**: Google Firestore
- **Notifications**: Telegram Bot
- **Deployment**: Google Cloud Run

## Project Structure

```
meal_planner/
├── main.py                 # FastAPI application entry point
├── gemini.py               # Gemini API integration
├── firestore.py            # Firestore database management
├── telegram.py             # Telegram bot notifications
├── config.py               # Configuration management
├── requirements.txt        # Python dependencies
├── Dockerfile              # Cloud Run deployment
├── .env                    # Environment variables (not committed)
├── .gitignore              # Git ignore rules
├── README.md               # This file
├── prompts/
│   └── dietician.txt       # Dietician system prompts
└── models/
    └── meal_plan.py        # Data models for meal plans
```

## Prerequisites

- Python 3.10 or higher
- pip package manager
- Google Cloud account with Firestore and Gemini API enabled
- Telegram Bot Token

## Installation

1. **Clone the repository**
   ```bash
   git clone <repository-url>
   cd meal_planner
   ```

2. **Create a virtual environment**
   ```bash
   python -m venv venv
   ```

3. **Activate the virtual environment**
   - On Linux/macOS:
     ```bash
     source venv/bin/activate
     ```
   - On Windows:
     ```bash
     venv\Scripts\activate
     ```

4. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

## Local Development

### Configuration

1. **Create a `.env` file** in the project root with the required variables:
   ```
   GEMINI_API_KEY=your_gemini_api_key_here
   GOOGLE_PROJECT_ID=meal-planner-502305
   API_SECRET_KEY=your_public_api_key_here (optional for public endpoints)
   AUTOMATION_SECRET=your_scheduler_secret_here (required for automation endpoints)
   TELEGRAM_BOT_TOKEN=your_telegram_token_here (optional)
   TELEGRAM_CHAT_ID=your_chat_id_here (optional)
   ```

2. **Set up Firestore authentication**
   - For local development, either run `gcloud auth application-default login` or point `GOOGLE_APPLICATION_CREDENTIALS` to a local service-account JSON file
   - For Cloud Run, use the service account attached to the service; no JSON file is needed in the container
   - If you keep a local JSON file in `credentials/`, the app can still auto-detect it for development

### Comprehensive Local Testing Workflow

#### Step 1: Verify Environment Setup
```bash
# Activate virtual environment
source venv/bin/activate

# Verify Python packages are installed
pip install -r requirements.txt
```

#### Step 2: Test Individual Components

**Test Gemini API Connection:**
```bash
python test_connection.py
```
Expected output: `Gemini connection successful`

**Test Firestore Connection:**
```bash
python test_firestore.py
```
Expected output: `Firestore connection successful`

#### Step 3: Start the FastAPI Server
```bash
# Run with auto-reload for development
uvicorn main:app --reload --port 8000
```

The API will be available at:
- **Base URL**: http://localhost:8000
- **Interactive API Docs**: http://localhost:8000/docs
- **Alternative Docs**: http://localhost:8000/redoc

#### Step 4: Test Endpoints

**Health Check:**
```bash
curl http://localhost:8000/
```
Response: `{"status":"AI Sprint Nutrition Planner Running"}`

**Detailed Health Check:**
```bash
curl http://localhost:8000/health
```
Response: Service status and configuration details

**Generate Weekly Meal Plan:**
```bash
curl -X POST http://localhost:8000/generate-week
```

**Get Today's Meal Plan:**
```bash
curl -X POST http://localhost:8000/send-today
```

#### Step 5: View API Documentation

Open your browser to: http://localhost:8000/docs

Here you can:
- See all available endpoints
- View request/response schemas
- Test endpoints directly from the UI

### Important Notes

- **Telegram is optional**: The application will start and work without Telegram credentials
- **Firestore is required**: `GOOGLE_PROJECT_ID` is required; credentials are provided by ADC in Cloud Run or by local developer auth
- **Gemini API is required**: GEMINI_API_KEY must be set for meal plan generation
- **Authentication**: Cloud Run uses Application Default Credentials; local development can use ADC or an optional `credentials/` JSON file
- **Automation endpoints authentication**: `/automation/*` requires `AUTOMATION_SECRET` and header `X-Automation-Key`
- **Logging**: All operations are logged to console with timestamps and status indicators

### Firestore JSON Serialization

Automation API responses are automatically serialized to handle Firestore objects:

- **DatetimeWithNanoseconds**: Converted to ISO 8601 strings (e.g., `"2026-07-15T00:49:59.312000Z"`)
- **datetime objects**: Converted to ISO 8601 format
- **Nested structures**: Recursively serialized (dicts, lists, tuples)
- **Firestore DocumentSnapshot**: Extracted to dict and serialized
- **Firestore DocumentReference**: Converted to path string

This ensures JSON responses from automation endpoints (`/automation/generate-week`, `/automation/send-today`, `/automation/send-week-summary`) never fail with `TypeError: Object of type DatetimeWithNanoseconds is not JSON serializable`.

To validate serialization in development:
```bash
python test_firestore_serializer.py
```

### Running Locally

```bash
# Start the FastAPI development server with auto-reload
uvicorn main:app --reload --port 8000
```

The API will be available at `http://localhost:8000`
API documentation will be at `http://localhost:8000/docs`

## Deployment

### Google Cloud Run

Use the following production-ready sequence.

```bash
# 1) Set project and region
export PROJECT_ID="your-project-id"
export REGION="us-central1"
export SERVICE_NAME="meal-planner"

gcloud config set project "$PROJECT_ID"

# 2) Create secrets (run once; use versions for updates)
printf "%s" "<your-gemini-api-key>" | gcloud secrets create GEMINI_API_KEY --data-file=-
printf "%s" "<your-telegram-bot-token>" | gcloud secrets create TELEGRAM_BOT_TOKEN --data-file=-
printf "%s" "<your-telegram-chat-id>" | gcloud secrets create TELEGRAM_CHAT_ID --data-file=-
printf "%s" "<your-automation-secret>" | gcloud secrets create AUTOMATION_SECRET --data-file=-

# 3) Build container
gcloud builds submit --tag "gcr.io/$PROJECT_ID/$SERVICE_NAME"

# 4) Deploy Cloud Run with Secret Manager bindings
gcloud run deploy "$SERVICE_NAME" \
   --image "gcr.io/$PROJECT_ID/$SERVICE_NAME" \
   --platform managed \
   --region "$REGION" \
   --allow-unauthenticated \
   --set-env-vars "GOOGLE_PROJECT_ID=$PROJECT_ID" \
   --set-secrets "GEMINI_API_KEY=GEMINI_API_KEY:latest,TELEGRAM_BOT_TOKEN=TELEGRAM_BOT_TOKEN:latest,TELEGRAM_CHAT_ID=TELEGRAM_CHAT_ID:latest,AUTOMATION_SECRET=AUTOMATION_SECRET:latest"
```

### Verify Cloud Run received required configuration

Required runtime config:

- `GEMINI_API_KEY`
- `GOOGLE_PROJECT_ID`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `AUTOMATION_SECRET`

Verify with:

```bash
gcloud run services describe "$SERVICE_NAME" \
   --region "$REGION" \
   --format="yaml(spec.template.spec.containers[0].env)"
```

You should see env entries for:

- `GOOGLE_PROJECT_ID` (plain env)
- `GEMINI_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `AUTOMATION_SECRET` (secretKeyRef)

### Cloud Scheduler Automation Requirements

For Cloud Scheduler jobs calling automation routes:

- Required Cloud Run env var: `AUTOMATION_SECRET`
- Required request header: `X-Automation-Key: <AUTOMATION_SECRET>`

Protected automation routes:

- `POST /automation/generate-week`
- `POST /automation/send-today`
- `POST /automation/send-week-summary`

Create scheduler jobs:

```bash
export SERVICE_URL="$(gcloud run services describe $SERVICE_NAME --region $REGION --format='value(status.url)')"
export SCHEDULER_SA="cloud-scheduler-invoker@$PROJECT_ID.iam.gserviceaccount.com"

# Optional: create scheduler service account (once)
gcloud iam service-accounts create cloud-scheduler-invoker --display-name="Cloud Scheduler Invoker"

# Allow scheduler SA to invoke Cloud Run
gcloud run services add-iam-policy-binding "$SERVICE_NAME" \
   --region "$REGION" \
   --member "serviceAccount:$SCHEDULER_SA" \
   --role "roles/run.invoker"

# Weekly generation (example: Sunday 18:00)
gcloud scheduler jobs create http mealplanner-generate-week \
   --location "$REGION" \
   --schedule "0 18 * * 0" \
   --uri "$SERVICE_URL/automation/generate-week" \
   --http-method POST \
   --headers "X-Automation-Key=<your-automation-secret>" \
   --oidc-service-account-email "$SCHEDULER_SA"

# Daily send (required: 06:30 Australia/Melbourne)
gcloud scheduler jobs create http mealplanner-send-today \
   --location "$REGION" \
   --schedule "30 6 * * *" \
   --time-zone "Australia/Melbourne" \
   --uri "$SERVICE_URL/automation/send-today" \
   --http-method POST \
   --headers "X-Automation-Key=<your-automation-secret>" \
   --oidc-service-account-email "$SCHEDULER_SA"

# Weekly summary (example: Monday 07:00)
gcloud scheduler jobs create http mealplanner-send-week-summary \
   --location "$REGION" \
   --schedule "0 7 * * 1" \
   --time-zone "Australia/Melbourne" \
   --uri "$SERVICE_URL/automation/send-week-summary" \
   --http-method POST \
   --headers "X-Automation-Key=<your-automation-secret>" \
   --oidc-service-account-email "$SCHEDULER_SA"

# Weekly generation (example: Sunday 18:00 Australia/Melbourne)
gcloud scheduler jobs create http mealplanner-generate-week \
   --location "$REGION" \
   --schedule "0 18 * * 0" \
   --time-zone "Australia/Melbourne" \
   --uri "$SERVICE_URL/automation/generate-week" \
   --http-method POST \
   --headers "X-Automation-Key=<your-automation-secret>" \
   --oidc-service-account-email "$SCHEDULER_SA"
```

### Telegram coaching interactions

The API now supports interaction endpoints for Telegram-driven coaching actions
without regenerating entire weeks:

- `POST /telegram/replace-meal`
- `POST /telegram/suggest-recipe`
- `POST /telegram/feedback`
- `POST /telegram/webhook`

These actions reuse existing FastAPI + Firestore + Telegram services and apply
feedback to future meal slots only.

### Test automation endpoints manually

```bash
curl -X POST "$SERVICE_URL/automation/generate-week" \
   -H "X-Automation-Key: <your-automation-secret>"

curl -X POST "$SERVICE_URL/automation/send-today" \
   -H "X-Automation-Key: <your-automation-secret>"

curl -X POST "$SERVICE_URL/automation/send-week-summary" \
   -H "X-Automation-Key: <your-automation-secret>"
```

## Dependencies

- **google-genai**: Google Gemini AI API client
- **google-cloud-firestore**: Firestore database client
- **python-telegram-bot**: Telegram Bot API wrapper
- **fastapi**: Modern web framework for building APIs
- **uvicorn**: ASGI server for running FastAPI
- **python-dotenv**: Load environment variables from .env file
- **pydantic**: Data validation and parsing

## License

MIT
# Meal_Dietician
