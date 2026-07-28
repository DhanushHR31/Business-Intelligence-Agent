# The project is deployed on Streamlit Cloud and is accessible 24/7 through its hosted URL.
# Users can use the application directly from their web browser without any local setup.
   
   https://business-intelligence-agent-uxyfs5kbq3qcafhh9xe9iu.streamlit.app/




# Monday.com AI Business Intelligence (BI) Agent

An AI-powered Business Intelligence Agent designed for founders and CEOs to query business performance directly from Monday.com boards. Built with **FastAPI** on the backend, **Streamlit** on the frontend, and powered by **Google Gemini** (with local Ollama fallback) to normalize messy records, identify operational risks, and generate strategic recommendations.

---

## Key Features

1. **AI Founder Advisor (Chat UI)**
   - Ask natural language questions like: *"Which sector generates the highest revenue?"*, *"How's our pipeline looking this quarter?"*, or *"Generate a weekly leadership update."*
   - Supported LLMs: Google Gemini (via API) or Ollama (local).
   - Zero-configuration local fallback mode uses deterministic rules and analytics if no LLM is configured.

2. **Data Resilience Engine**
   - Automatically cleans and standardizes messy fields:
     - **Sectors**: Mapped from varying strings (`energy`, `ENERGY`, `Energy Sector`, `Tesla Solar`) to canonical categories (`Energy`, `Aerospace`, `Manufacturing`, `Technology`).
     - **Dates**: Normalized from formats like `12/08/26`, `2026-08-12`, and `August 12 2026` to `YYYY-MM-DD`.
     - **Currency/Values**: Extracted from rupee strings like `₹50 Lakhs`, `1.5 Cr`, `35 Lakhs`, and `3500000` into numeric Lakhs (INR).
   - Gracefully handles missing values and records warnings in a **Data Integrity Log** so the founder is alerted of incomplete pipeline data.

3. **Performance Dashboard**
   - Zinc-inspired card layouts displaying critical metrics:
     - **Pipeline Health Score** (derived from delayed projects and incomplete data fields).
     - **Total Pipeline Value** & **Delivered Revenue**.
     - **Revenue Forecast** (computed using weighted stage-probabilities).
     - **Delayed Projects**.
   - Custom Plotly charts visualizing sector revenues, pipeline distributions, and contribution matrices.

4. **Monday.com Live Integration + SQLite Data Warehouse**
   - Fully integrates with Monday.com GraphQL API.
   - Falls back automatically to a local SQLite Data Warehouse (`monday_bi.db`) seeded with messy data for local execution and offline demonstration.

---

## Project Structure

```
Monday-Agent/
│
├── requirements.txt           # Project dependencies
├── run.py                     # Start script (spawns FastAPI and Streamlit concurrently)
├── verify_cleaning.py         # Automated verification tests for normalizers
├── .env.example               # Template environment variables
│
├── services/
│   ├── database.py            # SQLite database schema, seeding, and session queries
│   ├── data_cleaner.py        # Pandas-based cleaning pipeline and warning generator
│   ├── analytics.py           # Core business calculations, forecasts, and health scores
│   ├── leadership.py          # Deterministic weekly executive summary report builder
│   └── monday_api.py          # Monday.com GraphQL API service client
│
├── agent/
│   ├── query_parser.py        # Keyword/regex based intent extraction (fallback)
│   └── ai_agent.py            # LLM coordinator (prompts, Gemini, Ollama, and local fallbacks)
│
├── utils/
│   └── normalizer.py          # Helper regex and normalizers for dates, sectors, currencies
│
├── main.py                    # Streamlit Dashboard & Chat UI
└── app.py                     # FastAPI REST API Backend
```

---

## Installation & Setup

### Prerequisites
- Python 3.12+ (tested on Python 3.14)
- (Optional) [Ollama](https://ollama.com/) running locally for local LLM processing.
- (Optional) Google Gemini API Key.

### 1. Clone & Initialize Environment
```bash
# Create virtual environment
python -m venv .venv

# Activate virtual environment
# On Windows:
.venv\Scripts\activate
# On macOS/Linux:
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 2. Configure Environment Variables
Copy `.env.example` to `.env` and configure your API keys:
```bash
cp .env.example .env
```
Add your `GEMINI_API_KEY` to enable the Gemini Agent, or configure `MONDAY_API_KEY` to connect to active Monday.com boards.

### 3. Run Automated Normalizer Tests
Verify that the cleaning normalizers are working correctly:
```bash
python verify_cleaning.py
```

### 4. Run the Application
Launch both the FastAPI Backend and Streamlit Dashboard concurrently using the startup script:
```bash
python run.py
```
- Open **http://localhost:8501** in your browser to access the dashboard.
- Access the FastAPI Interactive Swagger docs at **http://localhost:8000/docs**.

## Usage Guide
### Sample Login Credentials
Use the default seeded admin account for local testing:
- Email: `admin@company.com`
- Password: `admin`

### Syncing Monday.com Data
1. Open the app at **http://localhost:8501**.
2. Sign in with the sample credentials.
3. Go to the **Sync Monday.com Cloud Data** section.
4. Click **Sync Monday.com Cloud Data**.
5. If the app is configured with a valid `MONDAY_API_KEY` and board IDs, it will fetch the latest records and update the local database.

### Configuring Monday.com Access
Set these variables in `.env` before running the app:
```env
MONDAY_API_KEY=your_monday_api_key_here
MONDAY_DEALS_BOARD_ID=your_deals_board_id
MONDAY_WORK_ORDERS_BOARD_ID=your_work_orders_board_id
```
If you do not provide Monday settings, the app will still run in local fallback mode using the seeded SQLite demo data.

### Viewing Normalized Data
- Open the **Ingested Monday.com Data Sets** section.
- Select a dataset such as **Executive Dashboard Overview**.
- The app will show cleaned and normalized deals/work order table data.
- Any warnings or normalization issues appear in the **Data Integrity Log** and warning count.

### Example Agent Questions
Try asking the AI assistant in the chat area:
- "What is the current pipeline health score and why?"
- "Which sector has the highest active pipeline value?"
- "Show me delayed projects and their root cause."
- "Generate a weekly executive summary for the leadership team."
- "How much revenue is forecasted for this quarter?"

### Troubleshooting
- If Monday cloud sync does not return data, verify `MONDAY_API_KEY` and board IDs in `.env`.
- If the backend is unreachable, make sure the app is started with `python run.py` and both ports are open.
- Use **http://localhost:8000/docs** to test backend endpoints directly.
