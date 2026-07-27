import os
import io
import pandas as pd
from fastapi import FastAPI, HTTPException, Body, UploadFile, File, Form, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List

from services.database import (
    init_db, seed_database, get_chat_history, save_chat_message, get_connection,
    get_user_settings, update_user_settings, hash_password, get_processing_tasks,
    log_processing_task, update_deals_from_df, update_work_orders_from_df,
    add_user, get_user_by_email
)
from services.data_cleaner import clean_and_sync_all, sanitize_df
from services.database import get_raw_deals, get_raw_work_orders
from services.analytics import compute_kpis, get_sector_performance
from services.monday_api import get_deals_data, get_work_orders_data
from agent.ai_agent import process_founder_query

app = FastAPI(title="Monday BI Agent Backend", version="1.0.0")

# Enable CORS for Streamlit
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Pydantic Models
class SignUpRequest(BaseModel):
    username: str
    email: str
    password: str

class LoginRequest(BaseModel):
    email: str
    password: str

class SettingsUpdateRequest(BaseModel):
    monday_api_key: Optional[str] = None
    monday_deals_boards: Optional[str] = None
    monday_wo_boards: Optional[str] = None
    llm_provider: Optional[str] = None
    llm_model: Optional[str] = None
    llm_temperature: Optional[float] = None
    gemini_api_key: Optional[str] = None


class ChatRequest(BaseModel):
    query: str
    session_id: str = "default_session"
    provider: Optional[str] = None
    username: Optional[str] = "admin"


class QueryResponse(BaseModel):
    query: str
    insights: str
    kpis: dict
    warnings: List[dict]
    provider: str
    chart_config: Optional[dict] = None


# Automatically seed on startup if database is empty
@app.on_event("startup")
def startup_event():
    init_db()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT count(*) FROM deals")
    count = cursor.fetchone()[0]
    conn.close()
    if count == 0:
        print("Empty database found. Seeding with mock deals and work orders...")
        seed_database()

# --- Authentication Endpoints ---
@app.post("/api/auth/signup")
def signup_endpoint(request: SignUpRequest):
    if not request.username or not request.email or not request.password:
        raise HTTPException(status_code=400, detail="Username, email and password are required.")
    
    success = add_user(request.username.strip(), request.email.strip(), request.password)
    if not success:
        raise HTTPException(status_code=400, detail="Username or email already exists.")
        
    return {"status": "success", "message": "User registered successfully."}

@app.post("/api/auth/login")
def login_endpoint(request: LoginRequest):
    if not request.email or not request.password:
        raise HTTPException(status_code=400, detail="Email and password are required.")
        
    settings = get_user_by_email(request.email.strip())
    if not settings:
        raise HTTPException(status_code=401, detail="Invalid email or password.")
        
    expected_hash = hash_password(request.password)
    if settings["password_hash"] != expected_hash:
        raise HTTPException(status_code=401, detail="Invalid email or password.")
        
    # Exclude password hash from response
    response_data = {k: v for k, v in settings.items() if k != "password_hash"}
    return response_data

@app.get("/api/user/settings/{username}")
def get_settings_endpoint(username: str):
    settings = get_user_settings(username)
    if not settings:
        raise HTTPException(status_code=404, detail="User not found.")
    return {k: v for k, v in settings.items() if k != "password_hash"}

@app.post("/api/user/settings/{username}")
def update_settings_endpoint(username: str, request: SettingsUpdateRequest):
    settings = get_user_settings(username)
    if not settings:
        raise HTTPException(status_code=404, detail="User not found.")
        
    update_data = {k: v for k, v in request.dict().items() if v is not None}
    if update_data:
        update_user_settings(username, update_data)
        if "llm_provider" in update_data:
            os.environ["LLM_PROVIDER"] = update_data["llm_provider"]
        if "llm_model" in update_data:
            os.environ["GEMINI_MODEL"] = update_data["llm_model"]
        if "monday_api_key" in update_data:
            os.environ["MONDAY_API_KEY"] = update_data["monday_api_key"]
            
    return {"status": "success", "message": "Settings updated successfully."}

@app.post("/api/user/profile/{username}")
def update_profile_endpoint(
    username: str, 
    profile_name: str = Form(...), 
    avatar_url: str = Form(...),
    contact_number: str = Form(...)
):
    settings = get_user_settings(username)
    if not settings:
        raise HTTPException(status_code=404, detail="User not found.")
        
    update_user_settings(username, {
        "profile_name": profile_name,
        "avatar_url": avatar_url,
        "contact_number": contact_number
    })
    return {"status": "success", "message": "Profile updated successfully."}

@app.get("/api/tasks/history")
def get_tasks_history():
    try:
        tasks_df = get_processing_tasks()
        sanitized = sanitize_df(tasks_df)
        return sanitized.to_dict(orient="records")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# --- File Ingestion Endpoints ---
@app.post("/api/data/upload")
async def upload_csv_data(
    file_type: str = Form(...),  # "deals" or "work_orders"
    file: UploadFile = File(...)
):
    try:
        contents = await file.read()
        df = pd.read_csv(io.BytesIO(contents))
        
        # Verify columns
        if file_type == "deals":
            required = ["Deal Name", "Sector", "Value", "Stage", "Expected Close Date", "Owner", "Status"]
            df.columns = [str(c).strip().title() for c in df.columns]
            missing = [c for c in required if c not in df.columns]
            if missing:
                raise HTTPException(status_code=400, detail=f"Deals CSV is missing required columns: {', '.join(missing)}")
                
            mapping = {
                "Deal Name": "deal_name",
                "Sector": "sector",
                "Value": "value",
                "Stage": "stage",
                "Expected Close Date": "expected_close_date",
                "Owner": "owner",
                "Status": "status"
            }
            df = df.rename(columns=mapping)
            update_deals_from_df(df)
            
        elif file_type == "work_orders":
            required = ["Work Order ID", "Project Name", "Sector", "Revenue", "Delivery Date", "Status", "Customer Name"]
            df.columns = [str(c).strip().title() for c in df.columns]
            missing = [c for c in required if c not in df.columns]
            if missing:
                raise HTTPException(status_code=400, detail=f"Work Orders CSV is missing required columns: {', '.join(missing)}")
                
            mapping = {
                "Work Order Id": "work_order_id",
                "Project Name": "project_name",
                "Sector": "sector",
                "Revenue": "revenue",
                "Delivery Date": "delivery_date",
                "Status": "status",
                "Customer Name": "customer_name"
            }
            df = df.rename(columns=mapping)
            update_work_orders_from_df(df)
        else:
            raise HTTPException(status_code=400, detail="Invalid file type. Select 'deals' or 'work_orders'.")
            
        cleaned_deals, cleaned_wo, warnings = clean_and_sync_all()
        
        log_processing_task(
            task_type=f"CSV Manual Upload ({file_type})",
            status="success",
            rows_processed=len(df),
            warnings_count=len(warnings),
            details=f"Manually uploaded file: {file.filename}. Found {len(warnings)} warnings."
        )
        
        return {
            "status": "success",
            "message": f"Successfully imported {len(df)} records into {file_type} board.",
            "warnings_count": len(warnings)
        }
        
    except Exception as e:
        log_processing_task(
            task_type=f"CSV Manual Upload ({file_type})",
            status="error",
            rows_processed=0,
            warnings_count=0,
            details=f"Failed to process manual upload: {str(e)}"
        )
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/data/sync/monday")
def trigger_monday_cloud_sync(username: str = "admin"):
    try:
        deals_df = get_deals_data(username)
        wo_df = get_work_orders_data(username)
        
        update_deals_from_df(deals_df)
        update_work_orders_from_df(wo_df)
        
        cleaned_deals, cleaned_wo, warnings = clean_and_sync_all()
        
        settings = get_user_settings(username)
        deals_bids = settings.get("monday_deals_boards") or ""
        wo_bids = settings.get("monday_wo_boards") or ""
        
        log_processing_task(
            task_type="Monday Cloud Sync",
            status="success",
            rows_processed=len(deals_df) + len(wo_df),
            warnings_count=len(warnings),
            details=f"Synced from Deals boards ({deals_bids}) and Work Orders boards ({wo_bids})."
        )
        
        return {
            "status": "success",
            "message": f"Successfully synchronized boards with Monday Cloud. Cleaned {len(deals_df) + len(wo_df)} records.",
            "warnings_count": len(warnings)
        }
    except Exception as e:
        log_processing_task(
            task_type="Monday Cloud Sync",
            status="error",
            rows_processed=0,
            warnings_count=0,
            details=f"Failed to sync with Monday Cloud: {str(e)}"
        )
        raise HTTPException(status_code=500, detail=str(e))

# --- Core BI & Chat Endpoints ---
@app.post("/api/chat", response_model=QueryResponse)
def chat_endpoint(request: ChatRequest):
    if not request.query.strip():
        raise HTTPException(status_code=400, detail="Query cannot be empty.")
    
    try:
        save_chat_message(request.session_id, "user", request.query)
        result = process_founder_query(request.query, provider=request.provider, username=request.username or "admin")
        save_chat_message(request.session_id, "assistant", result["insights"])
        
        return QueryResponse(
            query=result["query"],
            insights=result["insights"],
            kpis=result["kpis"],
            warnings=result["warnings"],
            provider=result["provider"],
            chart_config=result.get("chart_config")
        )

    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Internal agent error: {str(e)}")

@app.get("/api/data/raw")
def get_raw_data():
    try:
        deals_df = sanitize_df(get_raw_deals())
        wo_df = sanitize_df(get_raw_work_orders())
        return {
            "deals": deals_df.to_dict(orient="records"),
            "work_orders": wo_df.to_dict(orient="records")
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/data/clean")
def get_cleaned_data_endpoint():
    try:
        cleaned_deals, cleaned_wo, warnings = clean_and_sync_all()
        deals_sanitized = sanitize_df(cleaned_deals)
        wo_sanitized = sanitize_df(cleaned_wo)
        return {
            "deals": deals_sanitized.to_dict(orient="records"),
            "work_orders": wo_sanitized.to_dict(orient="records"),
            "warnings": warnings
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/analytics/kpis")
def get_dashboard_kpis():
    try:
        cleaned_deals, cleaned_wo, warnings = clean_and_sync_all()
        kpis = compute_kpis(cleaned_deals, cleaned_wo)
        sector_perf = get_sector_performance(cleaned_deals, cleaned_wo)
        
        sector_perf_sanitized = sanitize_df(sector_perf)
        
        return {
            "kpis": kpis,
            "sector_performance": sector_perf_sanitized.to_dict(orient="records"),
            "warnings_count": len(warnings)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/db/seed")
def reset_and_seed_db():
    try:
        seed_database()
        return {"status": "success", "message": "Database wiped and re-seeded successfully."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/chat/history/{session_id}")
def get_chat_history_endpoint(session_id: str):
    try:
        history = get_chat_history(session_id)
        return {"history": history}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
