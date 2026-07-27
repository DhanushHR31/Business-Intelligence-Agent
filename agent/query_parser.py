import re

class QueryIntent:
    def __init__(self, query: str):
        self.query = query.strip().lower()
        self.metric = "unknown"  # revenue, pipeline, operations, leadership, sector_performance, combined, unknown
        self.sector = None       # Energy, Aerospace, Manufacturing, Technology, None
        self.timeframe = "all"   # this_quarter, this_month, all
        self.boards = []         # deals, work_orders, or both
        
        self._parse()
        
    def _parse(self):
        # 1. Detect Sector
        if any(w in self.query for w in ["energy", "solar", "wind", "power", "oil"]):
            self.sector = "Energy"
        elif any(w in self.query for w in ["aerospace", "aviation", "satellite", "jet", "flight"]):
            self.sector = "Aerospace"
        elif any(w in self.query for w in ["manufacturing", "factory", "steel", "robotics", "plant"]):
            self.sector = "Manufacturing"
        elif any(w in self.query for w in ["tech", "software", "it", "cloud", "digital"]):
            self.sector = "Technology"
            
        # 2. Detect Timeframe
        if "quarter" in self.query or "q3" in self.query or "this quarter" in self.query:
            self.timeframe = "this_quarter"
        elif "month" in self.query or "this month" in self.query:
            self.timeframe = "this_month"
            
        # 3. Detect Metric & Boards
        if "leadership" in self.query or "update" in self.query or "summary" in self.query:
            self.metric = "leadership"
            self.boards = ["deals", "work_orders"]
        elif "performance" in self.query or "fastest" in self.query or "growing" in self.query:
            self.metric = "sector_performance"
            self.boards = ["deals", "work_orders"]
        elif ("revenue" in self.query or "generate" in self.query or "deliver" in self.query or "earn" in self.query) and ("pipeline" in self.query or "expect" in self.query):
            self.metric = "combined"
            self.boards = ["deals", "work_orders"]
        elif "pipeline" in self.query or "forecast" in self.query or "sales" in self.query or "expect" in self.query or "close" in self.query:
            self.metric = "pipeline"
            self.boards = ["deals"]
        elif "revenue" in self.query or "generate" in self.query or "deliver" in self.query or "earn" in self.query:
            self.metric = "revenue"
            self.boards = ["work_orders"]
        elif "delayed" in self.query or "delay" in self.query or "project" in self.query or "operation" in self.query or "work order" in self.query:
            self.metric = "operations"
            self.boards = ["work_orders"]
            
        # Fallback boards if a sector is requested
        if not self.boards:
            self.boards = ["deals", "work_orders"]
            self.metric = "combined"
            
    def __repr__(self):
        return f"QueryIntent(metric={self.metric}, sector={self.sector}, timeframe={self.timeframe}, boards={self.boards})"
