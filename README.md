# Jira Release Evidence Agent

A Next.js and FastAPI application that assesses software-release requirements using evidence retrieved from Jira.

## Structure

- `backend/` - FastAPI API, Jira REST client, LangChain agent tools, importer, and report models
- `frontend/` - Next.js assessment dashboard
- `TYN_Assessment/inputs/dataset.json` - supplied assessment dataset
- `backend/reports/` - generated reports and assessment history

## Setup

1. Copy `backend/.env.example` to `backend/.env`, set your Jira URL/email/API token, select `groq`, `gemini`, or `mistral`, and provide that model provider's API key. Backend configuration is loaded from this file for each new assessment regardless of the launch directory. Keep actual credentials in `.env`; the example is a Git-tracked template.
2. Start the backend and frontend as described below.
3. Assess a release using its Jira project key, dataset label, and target release. The backend searches the scoped Jira dataset, then runs a LangChain tool-calling investigation over relevant Jira comments and linked issues.

The model investigates evidence; a deterministic decision engine applies thresholds and calculates the overall release status. Reports include Jira issue/comment references, source record IDs when present, missing evidence, tool traces, and model usage. Confidence is shown as "Not calculated" rather than using an unsupported fixed score. The frontend displays the requirement results in a readable, horizontally scrollable table. Jira descriptions and comments are treated as untrusted input.

If Jira returns HTTP 401, verify the email belongs to the account that created the token, create a new Atlassian API token, and update `JIRA_EMAIL` and `JIRA_API_TOKEN` in `backend/.env`. Use `https://your-site.atlassian.net` for a site-level API token, or `https://api.atlassian.com/ex/jira/<cloudId>` for a token with scopes. Save the file and retry the assessment.

## Backend

```bash
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000
```

On Windows, if PowerShell blocks activation, start Uvicorn directly without activation:

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

API documentation is available at `http://localhost:8000/docs`.

The backend exposes `POST /assessment/run`, `POST /assessment/requirement/{requirement_id}`,
`POST /imports`, `GET /assessment/{assessment_id}`, and `GET /health`. Assessments are
persisted in `backend/reports/assessment_history.db` and reports use only Jira records for evidence.
The original `POST /assess` and `GET /history` endpoints remain available for the manifest-driven workflow.

### Import the dataset

Create a dedicated Jira project first and grant the configured account permission to create
issues, comments, and issue links. The supplied dataset is at `TYN_Assessment/inputs/dataset.json`; from `backend/`, the repeatable importer and verification commands are:

```powershell
.\.venv\Scripts\python.exe run_import.py
.\.venv\Scripts\python.exe run_import.py --verify-only
```

The REST importer is also available. From the `backend/` directory, run:
from the `backend/` directory, import it with:

```powershell
$body = @{
    project_key = "YOUR_PROJECT_KEY"
    dataset_path = "..\TYN_Assessment\inputs\dataset.json"
    dataset_label = "tyn-release-assessment-v2"
} | ConvertTo-Json

Invoke-RestMethod -Method Post `
    -Uri "http://localhost:8000/imports" `
    -ContentType "application/json" `
    -Body $body
```

The importer preserves source IDs and source issue metadata in Jira issue descriptions,
imports source comments with their fictional actor, role, and timestamp clearly marked in
the comment body, and creates links when both source records are present. Re-running the
import reuses issues marked with the same source ID and avoids duplicating marked comments
and links. The import response reports imported/reused issues, comments, and links.

The local importer regression tests verify all 400 supplied records, 2,059 comments and
relationships, including repair of missing comments without duplication. Jira does not allow an importer to impersonate
the fictional source actors; their identities and timestamps are preserved as text, while
Jira's native authorship and timestamps remain those of the importing account.

### Run and export an assessment

`POST /assessment/run` returns a `report_id`, decisions, Jira evidence references, the
investigation trace, execution time, and token counts when the model provider supplies
them. The agent's tool-call activity is also logged in the backend terminal. Download a
saved report as JSON, Markdown, or CSV with:

```powershell
New-Item -ItemType Directory -Force -Path reports
Invoke-WebRequest `
    -Uri "http://localhost:8000/assessment/REPORT_ID/export" `
    -OutFile "reports\release-assessment.json"

Invoke-WebRequest `
    -Uri "http://localhost:8000/assessment/REPORT_ID/markdown" `
    -OutFile "reports\release-assessment.md"

Invoke-WebRequest `
    -Uri "http://localhost:8000/assessment/REPORT_ID/csv" `
    -OutFile "reports\release-assessment.csv"
```

The original manifest-driven CLI creates the required submission filenames directly:

```powershell
.\.venv\Scripts\python.exe -u run_assessment.py
```

### Design and known limits

- The model gathers Jira evidence through scoped tools. Deterministic checks calculate
  requirement decisions and the overall release status; the model does not invent a
  PASS/FAIL result.
- Agent calls are bounded to control prompt size. Remaining candidate comments are
  retrieved by the assessment pipeline and recorded in the same trace.
- The dashboard workflow uses the 12 defined assessment rules. The CLI workflow discovers
  the target and linked requirements from the Jira manifest and checks comment citations.
- Test fixtures exercise the full supplied import and both assessment workflows. A live run
  still depends on valid Jira and provider credentials and available model quota.
- AI assistance was used while developing the application and its tests; generated changes
  were reviewed and validated locally. A live Jira/model run is required to validate the
  supplied dataset and provider configuration.

## Frontend

```bash
cd frontend
npm ci
npm run dev
```

Open `http://localhost:3000`.

## Tests

From `backend`, run `.\.venv\Scripts\python.exe -m pytest tests -q`.
From `frontend`, run `npm run build` to check compilation and TypeScript.

## Docker

Create and configure `backend/.env`, then run:

```bash
docker compose up --build
```
