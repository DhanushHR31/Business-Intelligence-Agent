import re

class QueryIntent:
    """
    Parses a natural-language business query into structured intent.
    Supports many more query types: top deals, owner performance, stage breakdown,
    sector comparison, delayed projects, work order status, customer analysis, etc.
    """

    # All recognised intents
    INTENTS = [
        "top_deals",        # "show top deals", "largest deals", "biggest pipeline"
        "top_sectors",      # "best sector", "highest pipeline sector"
        "delayed",          # "delayed projects", "overdue", "stuck"
        "completed",        # "completed projects", "delivered", "finished"
        "active_projects",  # "active projects", "in progress"
        "closing_soon",     # "closing this month", "deals due soon"
        "owner_perf",       # "owner performance", "who is top salesperson"
        "stage_breakdown",  # "deal stages", "stage distribution"
        "customer",         # "customer", "client", "who ordered"
        "sector_compare",   # "compare sectors", "sector breakdown"
        "revenue",          # "how much revenue", "money earned"
        "pipeline",         # "pipeline", "sales forecast"
        "leadership",       # "leadership update", "summary", "overall"
        "data_quality",     # "data issues", "warnings", "missing data"
        "combined",         # fallback
    ]

    def __init__(self, query: str):
        self.raw = query.strip()
        self.query = query.strip().lower()
        self.metric = "combined"
        self.sector = None
        self.timeframe = "all"
        self.boards = ["deals", "work_orders"]
        self.top_n = 5       # for top-N queries
        self.owner = None    # specific owner filter
        self.customer = None # specific customer filter
        self.stage = None    # specific stage filter
        self.status = None   # specific status filter
        self._parse()

    def _parse(self):
        q = self.query

        # ── Sector Detection ─────────────────────────────────────────────────
        sector_map = {
            "Energy":        ["energy", "solar", "wind", "power", "oil", "powerline", "electricity", "gas"],
            "Aerospace":     ["aerospace", "aviation", "satellite", "jet", "flight", "space", "rocket"],
            "Manufacturing": ["manufacturing", "factory", "steel", "robotics", "plant", "industrial"],
            "Technology":    ["tech", "software", "it", "cloud", "digital", "saas", "iot"],
            "Mining":        ["mining", "mine", "quarry", "minerals", "coal"],
            "Construction":  ["construction", "build", "civil", "infra", "infrastructure"],
            "Healthcare":    ["health", "medical", "pharma", "hospital", "clinical"],
            "Finance":       ["finance", "fintech", "bank", "insurance", "capital"],
        }
        for sector, keywords in sector_map.items():
            if any(kw in q for kw in keywords):
                self.sector = sector
                break

        # ── Timeframe Detection ───────────────────────────────────────────────
        if "quarter" in q or "q3" in q or "q4" in q or "q1" in q or "q2" in q:
            self.timeframe = "this_quarter"
        elif "month" in q or "this month" in q or "current month" in q:
            self.timeframe = "this_month"
        elif "week" in q or "this week" in q:
            self.timeframe = "this_week"
        elif "year" in q or "annual" in q or "yearly" in q:
            self.timeframe = "this_year"

        # ── Top-N detection ──────────────────────────────────────────────────
        m = re.search(r"top[\s-]?(\d+)", q)
        if m:
            self.top_n = int(m.group(1))
        elif "top five" in q or "top 5" in q:
            self.top_n = 5
        elif "top ten" in q or "top 10" in q:
            self.top_n = 10
        elif "top three" in q or "top 3" in q:
            self.top_n = 3

        # ── Stage Filter ─────────────────────────────────────────────────────
        stage_map = {
            "lead": ["lead", "leads", "prospecting"],
            "proposal sent": ["proposal", "proposals", "proposal sent", "rfq", "rfp"],
            "negotiation": ["negotiation", "negotiating", "discuss"],
            "contract signed": ["contract", "contract signed", "signed", "won", "closed"],
        }
        for stage, kws in stage_map.items():
            if any(kw in q for kw in kws):
                self.stage = stage
                break

        # ── Intent Classification ─────────────────────────────────────────────
        if any(w in q for w in ["top deal", "biggest deal", "largest deal", "highest value deal",
                                  "most valuable deal", "largest pipeline", "biggest pipeline",
                                  "best deal", "high value"]):
            self.metric = "top_deals"
            self.boards = ["deals"]

        elif any(w in q for w in ["top sector", "best sector", "highest sector",
                                   "sector highest", "sector most", "which sector",
                                   "sector performance", "sector revenue", "sector pipeline",
                                   "sector breakdown", "sector comparison", "compare sector"]):
            self.metric = "top_sectors"
            self.boards = ["deals", "work_orders"]

        elif any(w in q for w in ["delay", "delayed", "overdue", "late", "behind", "stuck",
                                   "not delivered", "pending delivery"]):
            self.metric = "delayed"
            self.boards = ["work_orders"]

        elif any(w in q for w in ["completed", "delivered", "finished", "done", "closed project",
                                   "completed project", "complete work order"]):
            self.metric = "completed"
            self.boards = ["work_orders"]

        elif any(w in q for w in ["active project", "in progress", "ongoing", "running project",
                                   "current project", "active work"]):
            self.metric = "active_projects"
            self.boards = ["work_orders"]

        elif any(w in q for w in ["closing", "close soon", "due this month", "expire soon",
                                   "closing this month", "deals closing", "upcoming close"]):
            self.metric = "closing_soon"
            self.boards = ["deals"]

        elif any(w in q for w in ["owner", "salesperson", "sales person", "agent", "rep",
                                   "who sold", "who is", "responsible", "account manager"]):
            self.metric = "owner_perf"
            self.boards = ["deals"]
            # Try to detect specific owner code
            owner_match = re.search(r"owner[_\s]?(\w+)", q)
            if owner_match:
                self.owner = owner_match.group(1).upper()

        elif any(w in q for w in ["stage", "stages", "stage breakdown", "funnel",
                                   "pipeline stage", "where are deals", "deal distribution"]):
            self.metric = "stage_breakdown"
            self.boards = ["deals"]

        elif any(w in q for w in ["customer", "client", "who ordered", "company",
                                   "customer name", "client name", "buyer"]):
            self.metric = "customer"
            self.boards = ["work_orders"]

        elif any(w in q for w in ["data issue", "data quality", "missing", "warning",
                                   "messy data", "data problem", "data error", "incomplete"]):
            self.metric = "data_quality"
            self.boards = ["deals", "work_orders"]

        elif any(w in q for w in ["leadership", "update", "ceo", "founder", "executive",
                                   "report", "brief", "briefing"]):
            self.metric = "leadership"
            self.boards = ["deals", "work_orders"]

        elif any(w in q for w in ["revenue", "generate", "deliver", "earn", "income",
                                   "money", "amount", "total revenue", "how much", "collected"]):
            self.metric = "revenue"
            self.boards = ["work_orders"]

        elif any(w in q for w in ["pipeline", "forecast", "sales", "expect", "close",
                                   "potential", "opportunity", "deal value", "deal size"]):
            self.metric = "pipeline"
            self.boards = ["deals"]

        elif any(w in q for w in ["summary", "overview", "overall", "general", "all",
                                   "status", "how is", "how are", "what is", "tell me"]):
            self.metric = "combined"
            self.boards = ["deals", "work_orders"]

        # If sector is known but no specific metric, default to sector overview
        if self.sector and self.metric == "combined":
            self.metric = "top_sectors"

        # Ensure boards are always set
        if not self.boards:
            self.boards = ["deals", "work_orders"]

    def __repr__(self):
        return (f"QueryIntent(metric={self.metric}, sector={self.sector}, "
                f"timeframe={self.timeframe}, top_n={self.top_n}, boards={self.boards})")
