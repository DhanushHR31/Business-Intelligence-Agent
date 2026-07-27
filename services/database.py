import sqlite3
import pandas as pd
from datetime import datetime
import os
import hashlib

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "monday_bi.db")

def get_connection():
    return sqlite3.connect(DB_PATH)

def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()

def init_db():
    conn = get_connection()
    cursor = conn.cursor()
    
    # Create Deals Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS deals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        deal_name TEXT,
        sector TEXT,
        value TEXT,
        stage TEXT,
        expected_close_date TEXT,
        owner TEXT,
        status TEXT
    )
    """)
    
    # Create Work Orders Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS work_orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        work_order_id TEXT,
        project_name TEXT,
        sector TEXT,
        revenue TEXT,
        delivery_date TEXT,
        status TEXT,
        customer_name TEXT
    )
    """)
    
    # Create Data Warnings Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS data_warnings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        table_name TEXT,
        record_id INTEGER,
        column_name TEXT,
        warning_type TEXT,
        description TEXT,
        timestamp TEXT
    )
    """)
    
    # Create Chat History Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS chat_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id TEXT,
        role TEXT,
        content TEXT,
        timestamp TEXT
    )
    """)
    
    # Create Processing Tasks History Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS processing_tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT,
        task_type TEXT,
        status TEXT,
        rows_processed INTEGER,
        warnings_count INTEGER,
        details TEXT
    )
    """)
    
    # Create User Settings Table (Updated with email, contact_number, and gemini_api_key)
    cursor.execute("PRAGMA table_info(user_settings)")
    columns = [col[1] for col in cursor.fetchall()]
    
    if columns:
        if "email" not in columns:
            cursor.execute("DROP TABLE user_settings")
            columns = []
        elif "gemini_api_key" not in columns:
            cursor.execute("ALTER TABLE user_settings ADD COLUMN gemini_api_key TEXT")
            columns.append("gemini_api_key")
        
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS user_settings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE,
        email TEXT UNIQUE,
        password_hash TEXT,
        profile_name TEXT,
        contact_number TEXT,
        avatar_url TEXT,
        monday_api_key TEXT,
        monday_deals_boards TEXT,
        monday_wo_boards TEXT,
        llm_provider TEXT,
        llm_model TEXT,
        llm_temperature REAL,
        gemini_api_key TEXT
    )
    """)
    
    # Seed default user if not exists
    cursor.execute("SELECT count(*) FROM user_settings WHERE username = 'admin'")
    if cursor.fetchone()[0] == 0:
        admin_pass_hash = hash_password("admin")
        cursor.execute("""
        INSERT INTO user_settings (
            username, email, password_hash, profile_name, contact_number, avatar_url, 
            monday_api_key, monday_deals_boards, monday_wo_boards, 
            llm_provider, llm_model, llm_temperature, gemini_api_key
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            "admin", "admin@company.com", admin_pass_hash, "Dhruva Founder", 
            "+91 98765 43210", "https://api.dicebear.com/7.x/bottts/svg?seed=dhruva", 
            os.getenv("MONDAY_API_KEY", ""), 
            os.getenv("MONDAY_DEALS_BOARD_ID", ""), 
            os.getenv("MONDAY_WORK_ORDERS_BOARD_ID", ""), 
            os.getenv("LLM_PROVIDER", "gemini"), 
            os.getenv("GEMINI_MODEL", "gemini-1.5-flash"), 
            0.2,
            os.getenv("GEMINI_API_KEY", "")
        ))

        
    conn.commit()
    conn.close()

def add_user(username: str, email: str, password_plain: str) -> bool:
    """Registers a new user into SQLite database."""
    conn = get_connection()
    cursor = conn.cursor()
    pass_hash = hash_password(password_plain)
    
    try:
        cursor.execute("""
        INSERT INTO user_settings (
            username, email, password_hash, profile_name, contact_number, avatar_url, 
            monday_api_key, monday_deals_boards, monday_wo_boards, 
            llm_provider, llm_model, llm_temperature
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            username, email, pass_hash, f"{username.title()} User",
            "", f"https://api.dicebear.com/7.x/bottts/svg?seed={username}",
            "", "", "", "gemini", "gemini-1.5-flash", 0.2
        ))
        conn.commit()
        success = True
    except sqlite3.IntegrityError:
        success = False
    finally:
        conn.close()
    return success

def get_user_by_email(email: str) -> dict:
    conn = get_connection()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM user_settings WHERE email = ?", (email,))
    row = cursor.fetchone()
    conn.close()
    if row:
        return dict(row)
    return {}

def get_user_settings(username: str = "admin") -> dict:
    conn = get_connection()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM user_settings WHERE username = ?", (username,))
    row = cursor.fetchone()
    conn.close()
    if row:
        return dict(row)
    return {}

def update_user_settings(username: str, data: dict):
    conn = get_connection()
    cursor = conn.cursor()
    
    # Exclude id and username from updates
    fields = [f"{k} = ?" for k in data.keys() if k not in ["id", "username"]]
    values = [data[k] for k in data.keys() if k not in ["id", "username"]]
    values.append(username)
    
    query = f"UPDATE user_settings SET {', '.join(fields)} WHERE username = ?"
    cursor.execute(query, values)
    conn.commit()
    conn.close()

def seed_database():
    init_db()
    conn = get_connection()
    cursor = conn.cursor()
    
    # Clear existing data
    cursor.execute("DELETE FROM deals")
    cursor.execute("DELETE FROM work_orders")
    cursor.execute("DELETE FROM data_warnings")
    
    # Mock Deals (Messy data)
    deals_data = [
        ("Tesla Project", "Energy", "50 Lakhs", "Negotiation", "25-08-2026", "Dhruva", "Open"),
        ("Skyline Satellite", "aerospace", "1.5 Cr", "Proposal Sent", "12/08/26", "Amit", "Open"),
        ("Tata Steel Plant", "manufacturing", "80 Lakhs", "Negotiation", "August 12 2026", "Rajesh", "Open"),
        ("Solar Grid Expansion", "Energy Sector", "1.2 Cr", "Contract Signed", "2026-09-30", "Dhruva", "Closed Won"),
        ("NextGen Fighter Jet Part", "AEROSPACE", "2.5 Cr", "Lead", "15/11/2026", "Sarah", "Open"),
        ("Alpha Robotics", "Manufacturing", None, "Proposal Sent", "2026-10-15", "Amit", "Open"),
        ("CleanWind Farm", "energy", "65 Lakhs", "Negotiation", None, "Dhruva", "Open"),
        ("IT Cloud Migration", "Technology", "45 Lakhs", "Lead", "2026-07-28", "Sneha", "Open"),
        ("AI Core Implementation", "TECH", "1.1 Cr", "Contract Signed", "2026-07-20", "Sneha", "Closed Won"),
        ("Unspecified Deal", None, "20 Lakhs", "Lead", "2026-12-01", "Unassigned", "Open"),
        ("Legacy Plant Upgrade", "Manufacturing", "90 Lakhs", "Negotiation", "invalid-date-here", "Rajesh", "Open"),
        ("SuperNova Space Capsule", "Aerospace Sector", "3.8 Cr", "Negotiation", "2026-08-10", "Sarah", "Open")
    ]
    
    cursor.executemany("""
    INSERT INTO deals (deal_name, sector, value, stage, expected_close_date, owner, status)
    VALUES (?, ?, ?, ?, ?, ?, ?)
    """, deals_data)
    
    # Mock Work Orders (Messy data)
    work_orders_data = [
        ("WO-123", "Tesla Solar", "Energy", "35 Lakhs", "15/07/2026", "Completed", "Tesla India"),
        ("WO-124", "Skyline Launch Support", "aerospace", "60 Lakhs", "20-08-2026", "In Progress", "ISRO"),
        ("WO-125", "Tata Machinery Supply", "manufacturing", "45 Lakhs", "2026-09-01", "Delayed", "Tata Motors"),
        ("WO-126", "Wind Turbine Install", "energy", "30 Lakhs", "July 10 2026", "Completed", "CleanWind Corp"),
        ("WO-127", "NextGen Jet Prototype", "AEROSPACE", None, "2026-10-01", "In Progress", "HAL"),
        ("WO-128", "Cloud Backend Setup", "Technology", "15 Lakhs", "2026-07-15", "Completed", "TechCorp"),
        ("WO-129", "AI Model Training", "TECH", "40 Lakhs", None, "In Progress", "DeepMind Partner"),
        ("WO-130", "Legacy Line Retrofit", "Manufacturing", "25 Lakhs", "2026-07-05", "Completed", "BHEL"),
        ("WO-131", "Solar Battery Pack", "Tesla Solar", "20 Lakhs", "2026-07-18", "Completed", "Tesla India"),
        ("WO-132", "Unassigned Project", None, "10 Lakhs", "2026-08-15", "In Progress", "Unknown Corp")
    ]
    
    cursor.executemany("""
    INSERT INTO work_orders (work_order_id, project_name, sector, revenue, delivery_date, status, customer_name)
    VALUES (?, ?, ?, ?, ?, ?, ?)
    """, work_orders_data)
    
    conn.commit()
    conn.close()
    
    log_processing_task(
        task_type="Database Seeding",
        status="success",
        rows_processed=len(deals_data) + len(work_orders_data),
        warnings_count=0,
        details="Restored SQLite local database to standard messy seeding state."
    )

def log_processing_task(task_type: str, status: str, rows_processed: int, warnings_count: int, details: str):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
    INSERT INTO processing_tasks (timestamp, task_type, status, rows_processed, warnings_count, details)
    VALUES (?, ?, ?, ?, ?, ?)
    """, (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), task_type, status, rows_processed, warnings_count, details))
    conn.commit()
    conn.close()

def get_processing_tasks() -> pd.DataFrame:
    conn = get_connection()
    df = pd.read_sql_query("SELECT * FROM processing_tasks ORDER BY id DESC", conn)
    conn.close()
    return df

def update_deals_from_df(df: pd.DataFrame):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM deals")
    
    for _, row in df.iterrows():
        cursor.execute("""
        INSERT INTO deals (deal_name, sector, value, stage, expected_close_date, owner, status)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            row.get("deal_name"), row.get("sector"), row.get("value"), 
            row.get("stage"), row.get("expected_close_date"), row.get("owner"), row.get("status")
        ))
        
    conn.commit()
    conn.close()

def update_work_orders_from_df(df: pd.DataFrame):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM work_orders")
    
    for _, row in df.iterrows():
        cursor.execute("""
        INSERT INTO work_orders (work_order_id, project_name, sector, revenue, delivery_date, status, customer_name)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            row.get("work_order_id"), row.get("project_name"), row.get("sector"), 
            row.get("revenue"), row.get("delivery_date"), row.get("status"), row.get("customer_name")
        ))
        
    conn.commit()
    conn.close()

def get_raw_deals() -> pd.DataFrame:
    conn = get_connection()
    df = pd.read_sql_query("SELECT * FROM deals", conn)
    conn.close()
    return df

def get_raw_work_orders() -> pd.DataFrame:
    conn = get_connection()
    df = pd.read_sql_query("SELECT * FROM work_orders", conn)
    conn.close()
    return df

def log_warning(table_name: str, record_id: int, column_name: str, warning_type: str, description: str):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
    INSERT INTO data_warnings (table_name, record_id, column_name, warning_type, description, timestamp)
    VALUES (?, ?, ?, ?, ?, ?)
    """, (table_name, record_id, column_name, warning_type, description, datetime.now().isoformat()))
    conn.commit()
    conn.close()

def clear_warnings():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM data_warnings")
    conn.commit()
    conn.close()

def get_warnings() -> pd.DataFrame:
    conn = get_connection()
    df = pd.read_sql_query("SELECT * FROM data_warnings ORDER BY timestamp DESC", conn)
    conn.close()
    return df

def save_chat_message(session_id: str, role: str, content: str):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
    INSERT INTO chat_history (session_id, role, content, timestamp)
    VALUES (?, ?, ?, ?)
    """, (session_id, role, content, datetime.now().isoformat()))
    conn.commit()
    conn.close()

def get_chat_history(session_id: str):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT role, content FROM chat_history WHERE session_id = ? ORDER BY id ASC", (session_id,))
    history = cursor.fetchall()
    conn.close()
    return [{"role": r, "content": c} for r, c in history]

# Initialize DB on import
init_db()
