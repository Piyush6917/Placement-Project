# InsightIQ — Company Intelligence Platform

InsightIQ is a full-stack company research platform that turns a company name, website, and optional country into a structured, evidence-backed research report.

It combines web search, company identity resolution, page extraction, AI-assisted analysis, and persistent report storage. Reports can be reopened later from the Reports library without running the research process again.

## Live Application

 **Working URL:** https://placement-project-eta.vercel.app
- **Frontend:** https://placement-project-eta.vercel.app
- **Backend API:** https://insightiq-api-fupi.onrender.com
- **API health check:** https://insightiq-api-fupi.onrender.com/health

> The frontend and backend are deployed separately. The frontend uses `VITE_API_URL` to communicate with the backend.

## Features

- **Company research:** Submit a company name and optionally provide its website and country.
- **Company identity resolution:** Resolve the intended company from web-search candidates with AI-assisted comparison.
- **Structured research:** Organize findings into sections:
  - Company overview
  - Products and services
  - Business model and customers
  - Founders and leadership
  - Funding and financials
  - Recent news
  - Competitors
  - Risks and red flags
- **Evidence-backed claims:** Store research claims with supporting sources and evidence references.
- **Source discovery and extraction:** Search the web and extract useful page content for analysis.
- **Research reports library:** List saved reports and reopen report details after a browser refresh.
- **Evidence and source views:** Explore claims, citations, and source records associated with reports.
- **Research activity:** View the status of research jobs submitted during the current browser session.
- **Backend connection status:** The frontend checks whether the API is reachable and displays its connection state.

## Technology Stack

| Layer | Technologies |
|---|---|
| Frontend | React, TypeScript, Vite, CSS |
| UI icons | Lucide React |
| Backend | Python, FastAPI |
| Database layer | SQLAlchemy |
| Databases | SQLite for local development; PostgreSQL (Neon) in production |
| AI integration | Google Gemini via the official `google-genai` SDK |
| Web search | Tavily |
| Page extraction | Trafilatura, Beautiful Soup |
| Deployment | Vercel (frontend), Render (backend), Neon (PostgreSQL) |

## Architecture

```text
                    ┌──────────────────────────────┐
                    │       React + Vite UI        │
                    │  Research / Reports /        │
                    │  Evidence / Sources          │
                    └──────────────┬───────────────┘
                                   │ HTTPS / REST
                                   ▼
                    ┌──────────────────────────────┐
                    │        FastAPI Backend       │
                    │                              │
                    │  Research API and            │
                    │  orchestration               │
                    └───────┬──────────────┬───────┘
                            │              │
                            ▼              ▼
                  ┌────────────────┐  ┌────────────────┐
                  │ Tavily Search  │  │ Gemini AI      │
                  │ Web discovery  │  │ Identity and   │
                  │                │  │ AI-assisted    │
                  └───────┬────────┘  │ analysis       │
                          │           └────────────────┘
                          ▼
                  ┌────────────────┐
                  │ Page extraction│
                  │ and source     │
                  │ processing     │
                  └───────┬────────┘
                          │
                          ▼
                  ┌──────────────────────────────┐
                  │ SQLAlchemy persistence       │
                  │ SQLite (local) / Neon        │
                  │ PostgreSQL (production)     │
                  └──────────────────────────────┘
```

At a high level, the frontend submits a research request to FastAPI. The backend resolves the company, gathers web sources, extracts relevant content, runs the research workflow, and persists the resulting report data. The frontend then displays the report and can retrieve saved reports from the database.

## Repository Structure

The repository is organized into separate frontend and backend applications:

```text
Placement-Project/
├── backend/
│   ├── app/
│   │   ├── agents/
│   │   ├── api/
│   │   ├── core/
│   │   ├── database/
│   │   ├── models/
│   │   ├── repositories/
│   │   └── services/
│   ├── tests/
│   ├── requirements.txt
│   └── ...
│
├── frontend/
│   ├── src/
│   │   ├── App.tsx
│   │   ├── App.css
│   │   ├── index.css
│   │   └── main.tsx
│   ├── index.html
│   ├── package.json
│   └── ...
│
└── README.md
```

The exact contents may evolve as the project is maintained.

## Run Locally

### Prerequisites

- Python 3.11 or a compatible supported Python version
- Node.js and npm
- Git
- A Gemini API key
- A Tavily API key
- SQLite for local development, or a PostgreSQL connection string if using PostgreSQL locally

### 1. Clone the repository

```bash
git clone https://github.com/Piyush6917/Placement-Project.git
cd Placement-Project
```

### 2. Configure the backend

Open a terminal in the backend directory:

```bash
cd backend
python -m venv .venv
```

Activate the virtual environment.

**Windows PowerShell:**

```powershell
.\.venv\Scripts\Activate.ps1
```

Install dependencies:

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Create a `.env` file in `backend/` and configure the required values:

```env
GEMINI_API_KEY=your_gemini_api_key
TAVILY_API_KEY=your_tavily_api_key
GEMINI_MODEL=your_configured_gemini_model
DATABASE_URL=sqlite:///./company_intelligence.db
```

Use the database URL format expected by the backend configuration. For PostgreSQL, provide your PostgreSQL connection URL instead of the SQLite example.

Start the API:

```bash
python -m uvicorn app.main:app --reload
```

The local API is expected at:

```text
http://127.0.0.1:8000
```

Health check:

```text
http://127.0.0.1:8000/health
```

### 3. Configure the frontend

Open a second terminal:

```bash
cd frontend
npm install
```

Create `frontend/.env.local`:

```env
VITE_API_URL=http://127.0.0.1:8000
```

Start the frontend:

```bash
npm run dev
```

Vite will print the local development URL in the terminal (commonly `http://localhost:5173`).

## API Endpoints

The following core endpoints are used by the application:

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Check backend health |
| `POST` | `/api/v1/research/orchestrate` | Submit a company research request |
| `GET` | `/api/v1/research/reports` | List saved research reports |
| `GET` | `/api/v1/research/reports/{run_id}` | Retrieve a saved report |

### Research request example

```http
POST /api/v1/research/orchestrate
Content-Type: application/json
```

```json
{
  "company_name": "Example Company",
  "website": "https://example.com",
  "country": "United States"
}
```

The `website` and `country` fields may be `null` when they are not supplied.

## Environment Variables

Never commit real credentials or production connection strings.

| Variable | Used by | Description |
|---|---|---|
| `GEMINI_API_KEY` | Backend | Google Gemini API credential |
| `TAVILY_API_KEY` | Backend | Tavily search API credential |
| `GEMINI_MODEL` | Backend | Gemini model configured for the application |
| `DATABASE_URL` | Backend | Database connection URL |
| `VITE_API_URL` | Frontend | Base URL of the FastAPI backend |

The backend may use additional settings depending on its current configuration. Check `backend/app/core/config.py` before adding or changing deployment variables.

## Deployment

The production deployment is split across three services:

| Component | Provider | URL |
|---|---|---|
| Frontend | Vercel | https://placement-project-eta.vercel.app |
| Backend | Render | https://insightiq-api-fupi.onrender.com |
| PostgreSQL database | Neon | Configured through the backend `DATABASE_URL` |

### Deployment configuration

- Set `VITE_API_URL` in Vercel to the deployed backend URL.
- Configure the backend's database URL and API credentials in Render environment variables.
- Configure the backend CORS allowlist to permit the deployed frontend origin.
- Keep secrets in provider environment settings, not in source control.

## Data and Persistence Notes

- Local development can use SQLite.
- Production uses PostgreSQL hosted on Neon.
- Saved reports are loaded through the report-list and report-detail API endpoints.
- The Reports library is persistent; research activity shown in the History view is session-based.
- The historical report records were restored to the production database. The original local SQLite database and its backup should be retained as backups unless they are deliberately archived elsewhere.

## Testing

Run backend tests from the `backend/` directory:

```bash
python -m pytest -q
```

For a Python syntax/import check:

```bash
python -m compileall app
```

Run frontend scripts from `frontend/`:

```bash
npm run
```

Use the scripts listed by the local `package.json` for the available frontend checks and production build.

## Security

- Do not commit `.env`, `.env.local`, API keys, database passwords, or private connection strings.
- Keep `.env` files excluded through `.gitignore`.
- Use separate credentials for local development and production where practical.
- Rotate any credential that has been exposed.
- Treat web search results and extracted website content as untrusted input.

## Current Scope and Limitations

- Research activity/history in the History view is session-based; the saved Reports library is persistent.
- Historical reports may show a warning where older conflict-detection results were not persisted. The application should not interpret missing historical conflict data as zero conflicts.
- Research quality and completeness depend on the availability and reliability of external search results, accessible source pages, and configured AI services.

## Future Improvements

Potential next steps include:

- Persisting research job activity across browser sessions.
- Adding user authentication and workspace-level access control.
- Adding scheduled re-research and report change tracking.
- Improving report export and sharing workflows.
- Adding automated deployment checks and operational monitoring.

## Author

**Piyush Pandey**

- GitHub: [@Piyush6917](https://github.com/Piyush6917)
- Project repository: [Placement-Project](https://github.com/Piyush6917/Placement-Project)

---

If you find a problem or want to suggest an improvement, open an issue in the repository.
