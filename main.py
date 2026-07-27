import streamlit as st
import pandas as pd
import requests
import plotly.graph_objects as go
import json
import os
import hashlib
from datetime import datetime
from dotenv import load_dotenv

# Try importing services directly as local fallback
try:
    from services.database import (
        get_raw_deals, get_raw_work_orders, get_chat_history, get_warnings, seed_database,
        get_user_settings, update_user_settings, get_processing_tasks, log_processing_task,
        update_deals_from_df, update_work_orders_from_df, add_user, get_user_by_email,
        hash_password
    )
    from services.data_cleaner import clean_and_sync_all
    from services.analytics import compute_kpis, get_sector_performance
    from services.monday_api import get_deals_data, get_work_orders_data
    from agent.ai_agent import process_founder_query
    LOCAL_FALLBACK_AVAILABLE = True
except ImportError:
    LOCAL_FALLBACK_AVAILABLE = False

load_dotenv()

# Backend URL
BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000")

# Define metric_card early to avoid NameError
def metric_card(label, value, delta=None, delta_type="up"):
    cls = f"delta-{delta_type}"
    delta_html = f'<div class="metric-delta {cls}">{delta}</div>' if delta else ""
    st.markdown(f"""
    <div class="metric-card">
        <div class="metric-label">{label}</div>
        <div class="metric-value">{value}</div>
        {delta_html}
    </div>
    """, unsafe_allow_html=True)

# Dynamically render charts based on chat query text to help user understand the data easily
def render_dynamic_chart(query: str, df: pd.DataFrame, is_deals: bool):
    q_lower = query.lower()
    try:
        if is_deals:
            if "sector" in q_lower or "industry" in q_lower:
                st.markdown("##### Visual Analysis: Expected Value by Business Sector (Lakhs)")
                sector_sums = df.groupby("sector")["value_lakhs"].sum().reset_index()
                fig = go.Figure(go.Bar(
                    x=sector_sums["sector"],
                    y=sector_sums["value_lakhs"],
                    marker_color="#2563eb"
                ))
                fig.update_layout(yaxis_title="Lakhs", **PLOT_LAYOUT)
                st.plotly_chart(fig, use_container_width=True)
            elif "stage" in q_lower or "pipeline" in q_lower:
                st.markdown("##### Visual Analysis: Deals Stage Distribution (Lakhs)")
                stage_sums = df.groupby("stage")["value_lakhs"].sum().reset_index()
                fig = go.Figure(go.Pie(
                    labels=stage_sums["stage"],
                    values=stage_sums["value_lakhs"],
                    hole=.4,
                    marker=dict(colors=['#2563eb', '#3b82f6', '#60a5fa', '#93c5fd', '#bfdbfe'])
                ))
                fig.update_layout(**PLOT_LAYOUT)
                st.plotly_chart(fig, use_container_width=True)
            elif "owner" in q_lower or "salesperson" in q_lower or "agent" in q_lower:
                st.markdown("##### Visual Analysis: Expected Value by Owner (Lakhs)")
                owner_sums = df.groupby("owner")["value_lakhs"].sum().reset_index()
                fig = go.Figure(go.Bar(
                    x=owner_sums["owner"],
                    y=owner_sums["value_lakhs"],
                    marker_color="#16a34a"
                ))
                fig.update_layout(yaxis_title="Lakhs", **PLOT_LAYOUT)
                st.plotly_chart(fig, use_container_width=True)
            elif "status" in q_lower:
                st.markdown("##### Visual Analysis: Deals Status Distribution (Lakhs)")
                status_sums = df.groupby("status")["value_lakhs"].sum().reset_index()
                fig = go.Figure(go.Pie(
                    labels=status_sums["status"],
                    values=status_sums["value_lakhs"],
                    hole=.4,
                    marker=dict(colors=['#16a34a', '#dc2626', '#d97706'])
                ))
                fig.update_layout(**PLOT_LAYOUT)
                st.plotly_chart(fig, use_container_width=True)
        else: # Work Orders
            if "sector" in q_lower or "industry" in q_lower:
                st.markdown("##### Visual Analysis: Work Orders Revenue by Business Sector (Lakhs)")
                sector_sums = df.groupby("sector")["revenue_lakhs"].sum().reset_index()
                fig = go.Figure(go.Bar(
                    x=sector_sums["sector"],
                    y=sector_sums["revenue_lakhs"],
                    marker_color="#16a34a"
                ))
                fig.update_layout(yaxis_title="Lakhs", **PLOT_LAYOUT)
                st.plotly_chart(fig, use_container_width=True)
            elif "status" in q_lower or "progress" in q_lower or "delay" in q_lower:
                st.markdown("##### Visual Analysis: Work Orders Status Distribution (Lakhs)")
                status_sums = df.groupby("status")["revenue_lakhs"].sum().reset_index()
                fig = go.Figure(go.Pie(
                    labels=status_sums["status"],
                    values=status_sums["revenue_lakhs"],
                    hole=.4,
                    marker=dict(colors=['#16a34a', '#dc2626', '#d97706'])
                ))
                fig.update_layout(**PLOT_LAYOUT)
                st.plotly_chart(fig, use_container_width=True)
            elif "customer" in q_lower or "client" in q_lower:
                st.markdown("##### Visual Analysis: Revenue by Customer (Lakhs)")
                cust_sums = df.groupby("customer_name")["revenue_lakhs"].sum().reset_index()
                fig = go.Figure(go.Bar(
                    x=cust_sums["customer_name"],
                    y=cust_sums["revenue_lakhs"],
                    marker_color="#2563eb"
                ))
                fig.update_layout(yaxis_title="Lakhs", **PLOT_LAYOUT)
                st.plotly_chart(fig, use_container_width=True)
    except Exception as e:
         st.error(f"Failed to generate dynamic chart: {e}")

# Helper to render the LLM agent-generated chart config
def render_agent_chart(config: dict):
    if not config:
        return
    try:
        chart_type = config.get("type", "bar").lower()
        title = config.get("title", "AI Data Visualization")
        labels = config.get("labels", [])
        values = config.get("values", [])
        x_label = config.get("x_label", "")
        y_label = config.get("y_label", "")
        
        if not labels or not values:
            return
            
        fig = go.Figure()
        if chart_type == "bar":
            fig.add_trace(go.Bar(
                x=labels,
                y=values,
                marker_color="#2563eb"
            ))
            fig.update_layout(
                xaxis_title=x_label,
                yaxis_title=y_label,
                **PLOT_LAYOUT
            )
        elif chart_type == "pie":
            fig.add_trace(go.Pie(
                labels=labels,
                values=values,
                hole=.4,
                marker=dict(colors=['#2563eb', '#3b82f6', '#60a5fa', '#93c5fd', '#bfdbfe'])
            ))
            fig.update_layout(**PLOT_LAYOUT)
        elif chart_type == "line":
            fig.add_trace(go.Scatter(
                x=labels,
                y=values,
                mode="lines+markers",
                line=dict(color="#16a34a", width=3),
                marker=dict(size=8)
            ))
            fig.update_layout(
                xaxis_title=x_label,
                yaxis_title=y_label,
                **PLOT_LAYOUT
            )
            
        st.markdown(f"""
        <div class="chart-wrap">
            <div class="chart-title">{title}</div>
        """, unsafe_allow_html=True)
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        st.markdown("</div>", unsafe_allow_html=True)
    except Exception as e:
        st.error(f"Error rendering chart: {e}")

# 1. Page Config
st.set_page_config(
    page_title="Monday BI Agent Executive Portal",
    page_icon="o",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Default to "light" theme for a clean, premium white dashboard
if "theme" not in st.session_state:
    st.session_state.theme = "light"
if "logged_in" not in st.session_state:
    st.session_state.logged_in = False
if "username" not in st.session_state:
    st.session_state.username = None
if "user_profile" not in st.session_state:
    st.session_state.user_profile = {}
if "chart_cache" not in st.session_state:
    st.session_state.chart_cache = {}

if "auth_mode" not in st.session_state:
    st.session_state.auth_mode = "login"

def toggle_theme():
    st.session_state.theme = "dark" if st.session_state.theme == "light" else "light"

IS_DARK = st.session_state.theme == "dark"

# Theme colors (Zinc inspired)
vars_light = {
    "bg": "#ffffff",
    "bg-subtle": "#f4f4f5",
    "card": "#ffffff",
    "card-hover": "#fafafa",
    "border": "#e4e4e7",
    "border-subtle": "#f4f4f5",
    "text": "#09090b",
    "text-muted": "#71717a",
    "text-dim": "#a1a1aa",
    "green": "#16a34a",
    "green-muted": "rgba(22,163,74,0.08)",
    "red": "#dc2626",
    "red-muted": "rgba(220,38,38,0.08)",
    "amber": "#d97706",
    "amber-muted": "rgba(217,119,6,0.08)",
    "shadow": "0 1px 3px rgba(0,0,0,0.05), 0 1px 2px rgba(0,0,0,0.03)"
}

vars_dark = {
    "bg": "#09090b",
    "bg-subtle": "#0c0c0f",
    "card": "#0c0c0f",
    "card-hover": "#131316",
    "border": "#1e1e24",
    "border-subtle": "#16161a",
    "text": "#fafafa",
    "text-muted": "#71717a",
    "text-dim": "#52525b",
    "green": "#22c55e",
    "green-muted": "rgba(34,197,94,0.12)",
    "red": "#ef4444",
    "red-muted": "rgba(239,68,68,0.12)",
    "amber": "#f59e0b",
    "amber-muted": "rgba(245,158,11,0.12)",
    "shadow": "none"
}

v = vars_dark if IS_DARK else vars_light

# Inject Custom CSS for the white dashboard
st.markdown(f"""
<style>
:root {{
    --bg: {v['bg']};
    --bg-subtle: {v['bg-subtle']};
    --card: {v['card']};
    --card-hover: {v['card-hover']};
    --border: {v['border']};
    --border-subtle: {v['border-subtle']};
    --text: {v['text']};
    --text-muted: {v['text-muted']};
    --text-dim: {v['text-dim']};
    --accent: #2563eb;
    --accent-muted: #1d4ed8;
    --green: {v['green']};
    --green-muted: {v['green-muted']};
    --red: {v['red']};
    --red-muted: {v['red-muted']};
    --amber: {v['amber']};
    --amber-muted: {v['amber-muted']};
    --shadow: {v['shadow']};
    --radius: 12px;
}}

/* Hide Default Streamlit UI elements */
header[data-testid="stHeader"], footer, [data-testid="stToolbar"],
[data-testid="stDecoration"], [data-testid="stStatusWidget"], .stDeployButton {{
    display: none !important;
}}

html, body, [data-testid="stAppViewContainer"], [data-testid="stApp"], .main, .block-container, section[data-testid="stMain"] {{
    background-color: var(--bg) !important;
    color: var(--text) !important;
    font-family: 'DM Sans', -apple-system, sans-serif !important;
}}

.block-container {{
    padding: 1.5rem 2rem 2rem !important;
    max-width: 1440px !important;
}}

/* Pill Navigation Tabs */
button[data-baseweb="tab"] {{
    background: transparent !important;
    color: var(--text-muted) !important;
    font-size: 0.85rem !important;
    font-weight: 600 !important;
    padding: 0.6rem 1.2rem !important;
    border: 1px solid transparent !important;
    border-radius: 8px !important;
    transition: all 0.2s ease !important;
}}
button[data-baseweb="tab"]:hover {{
    color: var(--text) !important;
    background: var(--bg-subtle) !important;
}}
button[data-baseweb="tab"][aria-selected="true"] {{
    color: var(--text) !important;
    background: var(--card) !important;
    border-color: var(--border) !important;
    box-shadow: var(--shadow) !important;
}}
[data-baseweb="tab-highlight"], [data-baseweb="tab-border"] {{
    display: none !important;
}}
[data-baseweb="tab-list"] {{
    gap: 6px !important;
    background: var(--bg-subtle) !important;
    border: 1px solid var(--border) !important;
    border-radius: 12px !important;
    padding: 4px;
    margin-bottom: 1.5rem !important;
}}

/* KPI Card & Layout elements */
.metric-card {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 1.25rem 1.5rem;
    box-shadow: var(--shadow);
    margin-bottom: 1rem;
    transition: transform 0.15s ease, box-shadow 0.15s ease;
}}
.metric-card:hover {{
    transform: translateY(-2px);
    box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.05), 0 2px 4px -1px rgba(0, 0, 0, 0.03);
}}
.metric-label {{
    font-size: 0.75rem;
    color: var(--text-muted);
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-bottom: 4px;
}}
.metric-value {{
    font-size: 1.85rem;
    font-weight: 800;
    color: var(--text);
    letter-spacing: -0.03em;
}}
.metric-delta {{
    font-size: 0.75rem;
    font-weight: 600;
    margin-top: 0.4rem;
    padding: 2px 8px;
    border-radius: 6px;
    display: inline-flex;
    align-items: center;
    gap: 3px;
}}
.delta-up {{ color: var(--green); background: var(--green-muted); }}
.delta-down {{ color: var(--red); background: var(--red-muted); }}
.delta-warn {{ color: var(--amber); background: var(--amber-muted); }}

.chart-wrap {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 1.25rem;
    box-shadow: var(--shadow);
    margin-bottom: 1rem;
}}
.chart-title {{
    font-size: 0.9rem;
    font-weight: 700;
    color: var(--text);
    margin-bottom: 2px;
}}
.chart-subtitle {{
    font-size: 0.75rem;
    color: var(--text-muted);
    margin-bottom: 1rem;
}}

/* Data Grid Tables */
.data-table-container {{
    overflow-x: auto;
    margin-top: 0.5rem;
    border: 1px solid var(--border);
    border-radius: 8px;
}}
.data-table {{
    width: 100%;
    border-collapse: separate;
    border-spacing: 0;
    font-size: 0.825rem;
    background: var(--card);
}}
.data-table th {{
    text-align: left;
    padding: 0.75rem 1rem;
    color: var(--text-muted);
    font-weight: 600;
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    border-bottom: 1px solid var(--border);
    background: var(--bg-subtle);
}}
.data-table td {{
    padding: 0.75rem 1rem;
    color: var(--text);
    border-bottom: 1px solid var(--border-subtle);
}}
.data-table tr:last-child td {{
    border-bottom: none;
}}
.data-table tr:hover td {{
    background: var(--bg-subtle);
}}

.badge {{
    display: inline-block;
    padding: 2px 9px;
    border-radius: 6px;
    font-size: 0.72rem;
    font-weight: 600;
}}
.badge-green {{ color: var(--green); background: var(--green-muted); }}
.badge-red {{ color: var(--red); background: var(--red-muted); }}
.badge-amber {{ color: var(--amber); background: var(--amber-muted); }}
.badge-blue {{ color: var(--accent); background: rgba(37,99,235,0.08); }}

/* Chat Interface Styling */
.chat-container {{
    max-height: 480px;
    overflow-y: auto;
    padding-right: 8px;
    margin-bottom: 1rem;
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 1rem;
    background: var(--bg-subtle);
}}
.chat-message {{
    padding: 0.85rem 1.1rem;
    border-radius: 8px;
    margin-bottom: 0.75rem;
    border: 1px solid var(--border);
    font-size: 0.85rem;
    line-height: 1.5;
}}
.message-user {{
    background: var(--card);
    border-left: 4px solid var(--accent);
    box-shadow: var(--shadow);
}}
.message-assistant {{
    background: var(--card);
    border-left: 4px solid var(--green);
    box-shadow: var(--shadow);
}}
.message-sender {{
    font-size: 0.68rem;
    font-weight: 700;
    color: var(--text-muted);
    text-transform: uppercase;
    margin-bottom: 4px;
}}
.warning-log {{
    padding: 10px 14px;
    background: var(--amber-muted);
    border: 1px solid var(--amber);
    color: var(--amber);
    font-size: 0.78rem;
    border-radius: 8px;
    margin-bottom: 12px;
}}
.warning-header {{
    font-weight: 700;
    display: flex;
    align-items: center;
    gap: 6px;
    margin-bottom: 4px;
}}

/* Glassmorphic Login Layout */
.login-wrap {{
    max-width: 440px;
    margin: 4rem auto;
    padding: 2.5rem 3rem;
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 16px;
    box-shadow: 0 10px 25px -5px rgba(0, 0, 0, 0.05), 0 8px 10px -6px rgba(0, 0, 0, 0.03);
}}
.login-title {{
    font-size: 1.55rem;
    font-weight: 800;
    letter-spacing: -0.04em;
    color: var(--text);
    margin-bottom: 0.25rem;
    text-align: center;
}}
.login-subtitle {{
    font-size: 0.8rem;
    color: var(--text-muted);
    text-align: center;
    margin-bottom: 2rem;
}}

/* Sidebar styling overrides */
[data-testid="stSidebar"] {{
    background-color: var(--bg-subtle) !important;
    border-right: 1px solid var(--border) !important;
}}
.sidebar-profile {{
    padding: 1.5rem 0.5rem;
    text-align: center;
    border-bottom: 1px solid var(--border);
    margin-bottom: 1.5rem;
}}
.profile-avatar {{
    width: 72px;
    height: 72px;
    border-radius: 50%;
    border: 3px solid var(--border);
    margin-bottom: 0.6rem;
    box-shadow: var(--shadow);
}}
.profile-name {{
    font-size: 0.9rem;
    font-weight: 700;
    color: var(--text);
}}
.profile-title {{
    font-size: 0.75rem;
    color: var(--text-muted);
}}
</style>
""", unsafe_allow_html=True)

# Plotly styling config
PLOT_LAYOUT = dict(
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(0,0,0,0)",
    font=dict(family="DM Sans, sans-serif", color="#09090b" if not IS_DARK else "#fafafa", size=11),
    margin=dict(l=40, r=10, t=25, b=30),
    xaxis=dict(
        gridcolor="rgba(0,0,0,0.06)" if not IS_DARK else "rgba(255,255,255,0.06)",
        zerolinecolor="rgba(0,0,0,0.06)" if not IS_DARK else "rgba(255,255,255,0.06)",
        tickfont=dict(size=10, color="#71717a" if not IS_DARK else "#fafafa"),
    ),
    yaxis=dict(
        gridcolor="rgba(0,0,0,0.06)" if not IS_DARK else "rgba(255,255,255,0.06)",
        zerolinecolor="rgba(0,0,0,0.06)" if not IS_DARK else "rgba(255,255,255,0.06)",
        tickfont=dict(size=10, color="#71717a" if not IS_DARK else "#fafafa"),
    ),
)

# API communication / Fallback Logic
def backend_request(method, endpoint, json_data=None, files=None, data=None):
    try:
        url = f"{BACKEND_URL}{endpoint}"
        if method == "GET":
            response = requests.get(url, timeout=5)
        elif method == "POST":
            if files or data:
                response = requests.post(url, files=files, data=data, timeout=25)
            else:
                response = requests.post(url, json=json_data, timeout=25)
                
        if response.status_code == 200:
            return response.json()
        else:
            st.error(f"Backend returned error {response.status_code}: {response.text}")
    except requests.exceptions.RequestException:
        if LOCAL_FALLBACK_AVAILABLE:
            if endpoint == "/api/analytics/kpis":
                deals_df, wo_df, warnings = clean_and_sync_all()
                kpis = compute_kpis(deals_df, wo_df)
                sector_perf = get_sector_performance(deals_df, wo_df)
                return {
                    "kpis": kpis,
                    "sector_performance": sector_perf.to_dict(orient="records"),
                    "warnings_count": len(warnings)
                }
            elif endpoint == "/api/data/clean":
                deals_df, wo_df, warnings = clean_and_sync_all()
                return {
                    "deals": deals_df.to_dict(orient="records"),
                    "work_orders": wo_df.to_dict(orient="records"),
                    "warnings": warnings
                }
            elif endpoint == "/api/data/raw":
                deals_raw = get_raw_deals()
                wo_raw = get_raw_work_orders()
                return {
                    "deals": deals_raw.to_dict(orient="records"),
                    "work_orders": wo_raw.to_dict(orient="records")
                }
            elif endpoint == "/api/data/sync/monday":
                deals_df = get_deals_data(st.session_state.username if 'username' in st.session_state else 'admin')
                wo_df = get_work_orders_data(st.session_state.username if 'username' in st.session_state else 'admin')
                update_deals_from_df(deals_df)
                update_work_orders_from_df(wo_df)
                cleaned_deals, cleaned_wo, warnings = clean_and_sync_all()
                return {
                    "status": "success",
                    "message": f"Successfully synchronized boards with Monday Cloud. Cleaned {len(deals_df) + len(wo_df)} records.",
                    "warnings_count": len(warnings)
                }
            elif endpoint == "/api/db/seed":
                seed_database()
                return {"status": "success", "message": "Local Database Seeded"}
            elif endpoint.startswith("/api/chat/history/"):
                session_id = endpoint.split("/")[-1]
                history = get_chat_history(session_id)
                return {"history": history}
            elif endpoint == "/api/chat":
                result = process_founder_query(json_data["query"], provider=json_data.get("provider"))
                return result
            elif endpoint == "/api/tasks/history":
                tasks_df = get_processing_tasks()
                return tasks_df.to_dict(orient="records")
            elif endpoint.startswith("/api/user/settings/"):
                username = endpoint.split("/")[-1]
                settings = get_user_settings(username)
                return {k: v for k, v in settings.items() if k != "password_hash"}
            elif endpoint == "/api/auth/login":
                email = json_data["email"]
                pword = json_data["password"]
                settings = get_user_by_email(email)
                if settings and settings["password_hash"] == hash_password(pword):
                    return {k: v for k, v in settings.items() if k != "password_hash"}
            elif endpoint == "/api/auth/signup":
                uname = json_data["username"]
                email = json_data["email"]
                pword = json_data["password"]
                success = add_user(uname, email, pword)
                if success:
                    return {"status": "success"}
        else:
            st.error("Backend is unreachable, and Local Python modules could not be loaded!")
    return None

# ================= ENTRANCE: LOGIN / SIGNUP SCREEN =================
if not st.session_state.logged_in:
    if st.session_state.auth_mode == "login":
        st.markdown("""
        <div class="login-wrap">
            <div class="login-title">Monday BI Agent Portal</div>
            <div class="login-subtitle">Sign in to access corporate boards and intelligence.</div>
        """, unsafe_allow_html=True)
        
        with st.form("login_form"):
            email = st.text_input("Email ID", value="admin@company.com")
            password = st.text_input("Password", type="password", value="admin")
            submit_login = st.form_submit_button("Sign In", use_container_width=True)
            
        st.markdown("""
            <div style="font-size: 0.72rem; color: var(--text-dim); text-align: center; margin-top: 1rem;">
                Default Credentials: <strong>admin@company.com</strong> / <strong>admin</strong>
            </div>
        </div>
        """, unsafe_allow_html=True)
        
        # Toggle link
        col_tog1, col_tog2 = st.columns([8, 4])
        with col_tog1:
            st.write("Need an account?")
        with col_tog2:
            if st.button("Sign Up", key="link_signup"):
                st.session_state.auth_mode = "signup"
                st.rerun()
                
        if submit_login:
            if email.strip() and password.strip():
                res = backend_request("POST", "/api/auth/login", {"email": email, "password": password})
                if res:
                    st.session_state.logged_in = True
                    st.session_state.username = res.get("username")
                    st.session_state.user_profile = res
                    st.success("Successfully logged in!")
                    st.rerun()
                else:
                    st.error("Invalid email or password.")
            else:
                st.error("Email and Password are required.")
    else:
        st.markdown("""
        <div class="login-wrap">
            <div class="login-title">Register BI Account</div>
            <div class="login-subtitle">Create a profile to query consolidated business data.</div>
        """, unsafe_allow_html=True)
        
        with st.form("signup_form"):
            new_username = st.text_input("Username")
            new_email = st.text_input("Email ID")
            new_password = st.text_input("Password", type="password")
            submit_signup = st.form_submit_button("Sign Up", use_container_width=True)
            
        st.markdown("</div>", unsafe_allow_html=True)
        
        col_tog1, col_tog2 = st.columns([8, 4])
        with col_tog1:
            st.write("Already have an account?")
        with col_tog2:
            if st.button("Sign In", key="link_login"):
                st.session_state.auth_mode = "login"
                st.rerun()
                
        if submit_signup:
            if new_username.strip() and new_email.strip() and new_password.strip():
                res = backend_request("POST", "/api/auth/signup", {
                    "username": new_username.strip(),
                    "email": new_email.strip(),
                    "password": new_password
                })
                if res:
                    st.success("User registered! Please sign in.")
                    st.session_state.auth_mode = "login"
                    st.rerun()
                else:
                    st.error("Failed to register. Username or email might be taken.")
            else:
                st.error("All fields are required.")
    st.stop()

# ================= SIGNED IN INTERFACE =================

# Retrieve User Details
profile = st.session_state.user_profile
profile_name = profile.get("profile_name", "Founder User")
avatar_url = profile.get("avatar_url", "https://api.dicebear.com/7.x/bottts/svg?seed=admin")
contact_number = profile.get("contact_number", "")
user_email = profile.get("email", "")

# Render Sidebar with User Profile and Logout
with st.sidebar:
    st.markdown(f"""
    <div class="sidebar-profile">
        <div class="profile-name">{profile_name}</div>
        <div class="profile-title">Logged in as @{st.session_state.username}</div>
    </div>
    """, unsafe_allow_html=True)
    
    st.markdown("### LLM Preferences")
    sel_provider = st.selectbox(
        "Active AI Provider",
        ["gemini", "ollama", "local"],
        format_func=lambda x: "Google Gemini (Cloud)" if x == "gemini" else ("Ollama (Local LLM)" if x == "ollama" else "Rule-based & Analytics"),
        index=["gemini", "ollama", "local"].index(profile.get("llm_provider", "gemini"))
    )
    
    # Models list based on provider
    if sel_provider == "gemini":
        model_options = ["gemini-1.5-flash", "gemini-2.5-flash", "gemini-1.5-pro"]
        gemini_key = st.text_input(
            "Gemini API Key",
            value=profile.get("gemini_api_key") or "",
            type="password",
            help="Enter your Google Gemini API Key. Stored securely in SQLite database."
        )
        if gemini_key != profile.get("gemini_api_key"):
            profile["gemini_api_key"] = gemini_key
            backend_request("POST", f"/api/user/settings/{st.session_state.username}", {
                "gemini_api_key": gemini_key
            })
            st.success("Gemini API Key saved!")
            st.rerun()
    elif sel_provider == "ollama":
        model_options = ["llama3", "mistral", "codellama", "phi3"]
    else:
        model_options = ["deterministic-local-rules"]
        
    sel_model = st.selectbox(
        "AI Model",
        model_options,
        index=model_options.index(profile.get("llm_model")) if profile.get("llm_model") in model_options else 0
    )
    
    if sel_provider != profile.get("llm_provider") or sel_model != profile.get("llm_model"):
        profile["llm_provider"] = sel_provider
        profile["llm_model"] = sel_model
        backend_request("POST", f"/api/user/settings/{st.session_state.username}", {
            "llm_provider": sel_provider,
            "llm_model": sel_model
        })
        st.success("LLM preference updated!")
        
    st.markdown("---")
    if st.button("Logout", use_container_width=True):
        st.session_state.logged_in = False
        st.session_state.username = None
        st.session_state.user_profile = {}
        st.rerun()

# 3. Create Three Primary Operation Tabs
tab_task, tab_history, tab_user = st.tabs([
    "Task Ingestion",
    "Task History",
    "User Profile"
])

# ================= TAB 1: TASK INGESTION =================
with tab_task:
    st.markdown("### Task Ingestion and Executive Dashboard")
    st.markdown("Sync datasets from Monday.com cloud using pre-integrated credentials or manually upload offline files.")
    
    # 1. Trigger Synchronization Form (Pre-configured credentials)
    st.markdown("#### Cloud Ingestion Task")
    col_sync_info, col_sync_btn = st.columns([8, 4])
    with col_sync_info:
        st.markdown(f"""
        <div style="font-size: 0.825rem; color: var(--text-muted); border-left: 3px solid var(--accent); padding-left: 8px;">
            <strong>Integrated Connection:</strong> Monday.com API Key is pre-set.<br/>
            <strong>Deals Board:</strong> 5030222800 | <strong>Work Orders Board:</strong> 5030222896
        </div>
        """, unsafe_allow_html=True)
    with col_sync_btn:
        if st.button("Sync Monday.com Cloud Data", use_container_width=True, type="primary"):
            with st.spinner("Connecting to Monday Cloud..."):
                if LOCAL_FALLBACK_AVAILABLE:
                    sync_res = backend_request("POST", "/api/data/sync/monday")
                else:
                    sync_res = backend_request("POST", f"/api/data/sync/monday?username={st.session_state.username}")
                if sync_res:
                    st.success(sync_res["message"])
                    st.rerun()

    # Manual file upload option collapsed by default
    with st.expander("Manually Upload Offline CSV Files (Alternative)"):
        col_up_l, col_up_r = st.columns(2)
        with col_up_l:
            st.markdown("###### Upload Deals CSV")
            uploaded_deals_file = st.file_uploader("Choose Deals CSV File", type="csv", key="deals_upload")
            if uploaded_deals_file:
                if st.button("Import Deals CSV", use_container_width=True):
                    files = {"file": (uploaded_deals_file.name, uploaded_deals_file.getvalue(), "text/csv")}
                    res = backend_request("POST", "/api/data/upload", files=files, data={"file_type": "deals"})
                    if res:
                        st.success(res["message"])
                        st.rerun()
        with col_up_r:
            st.markdown("###### Upload Work Orders CSV")
            uploaded_wo_file = st.file_uploader("Choose Work Orders CSV File", type="csv", key="wo_upload")
            if uploaded_wo_file:
                if st.button("Import Work Orders CSV", use_container_width=True):
                    files = {"file": (uploaded_wo_file.name, uploaded_wo_file.getvalue(), "text/csv")}
                    res = backend_request("POST", "/api/data/upload", files=files, data={"file_type": "work_orders"})
                    if res:
                        st.success(res["message"])
                        st.rerun()

    st.markdown("---")
    
    # 2. Dataset Selection Dropdown
    st.markdown("#### Ingested Monday.com Data Sets")
    dataset_choice = st.selectbox(
        "Open a Data Set to view preprocessing details, data grid, and query the AI agent:",
        ["Executive Dashboard Overview", "Deals Dataset (Board: 5030222800)", "Work Orders Dataset (Board: 5030222896)"],
        index=0
    )
    
    clean_data_res = backend_request("GET", "/api/data/clean")
    deals_data_list = clean_data_res.get("deals", []) if clean_data_res else []
    wo_data_list = clean_data_res.get("work_orders", []) if clean_data_res else []
    warning_logs = clean_data_res.get("warnings", []) if clean_data_res else []

    if dataset_choice == "Executive Dashboard Overview":
        # KPI metrics panel (Always visible so CEO has live metrics)
        kpi_res = backend_request("GET", "/api/analytics/kpis")
        if kpi_res:
            kpis = kpi_res["kpis"]
            sector_data = pd.DataFrame(kpi_res["sector_performance"])
        
        # KPI Cards
        c1, c2, c3, c4, c5 = st.columns(5)
        with c1:
            health = kpis["pipeline_health_score"]
            status_type = "up" if health >= 85 else ("warn" if health >= 65 else "down")
            metric_card("Pipeline Health", f"{health}/100", delta=f"{100-health}% deducted", delta_type=status_type)
        with c2:
            metric_card("Sales Pipeline", f"Rs {kpis['pipeline_value_lakhs']:.1f} Lakhs", f"{kpis['active_deals']} Open Deals", "up")
        with c3:
            metric_card("Delivered Revenue", f"Rs {kpis['delivered_revenue_lakhs']:.1f} Lakhs", f"{kpis['completed_projects']} Completed WO", "up")
        with c4:
            metric_card("Projected Forecast", f"Rs {kpis['revenue_forecast_lakhs']:.1f} Lakhs", f"Weighted: Rs {kpis['weighted_pipeline_lakhs']:.1f}L", "up")
        with c5:
            delayed = kpis["delayed_projects"]
            status_type = "down" if delayed > 0 else "up"
            metric_card("Delayed Projects", f"{delayed} Delayed", "Action needed" if delayed > 0 else "On Track", status_type)
            
        # Charts section
        col_c1, col_c2 = st.columns(2)
        with col_c1:
            st.markdown("""
            <div class="chart-wrap">
                <div class="chart-title">Revenue and Pipeline by Business Sector</div>
                <div class="chart-subtitle">Delivered Revenue (Completed) vs Expected Revenue (Sales Pipeline) in Lakhs</div>
            """, unsafe_allow_html=True)
            
            if not sector_data.empty:
                fig = go.Figure()
                fig.add_trace(go.Bar(
                    x=sector_data['sector'],
                    y=sector_data['delivered_revenue'],
                    name='Delivered Revenue',
                    marker_color='#16a34a'
                ))
                fig.add_trace(go.Bar(
                    x=sector_data['sector'],
                    y=sector_data['pipeline_value'],
                    name='Expected (Pipeline)',
                    marker_color='#2563eb'
                ))
                fig.update_layout(
                    barmode='group',
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                    **PLOT_LAYOUT
                )
                st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
            else:
                st.info("No sector data available.")
            st.markdown("</div>", unsafe_allow_html=True)
            
        with col_c2:
            st.markdown("""
            <div class="chart-wrap">
                <div class="chart-title">Pipeline Value by Stage</div>
                <div class="chart-subtitle">Distribution of open deals in Lakhs</div>
            """, unsafe_allow_html=True)
            
            clean_data = backend_request("GET", "/api/data/clean")
            if clean_data and clean_data["deals"]:
                deals_df = pd.DataFrame(clean_data["deals"])
                if not deals_df.empty:
                    open_deals = deals_df[deals_df["status"].str.lower() == "open"]
                    if not open_deals.empty:
                        stage_sums = open_deals.groupby("stage")["value_lakhs"].sum().reset_index()
                        fig2 = go.Figure(go.Pie(
                            labels=stage_sums["stage"],
                            values=stage_sums["value_lakhs"],
                            hole=.4,
                            marker=dict(colors=['#2563eb', '#3b82f6', '#60a5fa', '#93c5fd', '#bfdbfe'])
                        ))
                        fig2.update_layout(
                            legend=dict(orientation="h", yanchor="bottom", y=-0.1, xanchor="center", x=0.5),
                            **PLOT_LAYOUT
                        )
                        st.plotly_chart(fig2, use_container_width=True, config={"displayModeBar": False})
                    else:
                        st.info("No open deals in pipeline.")
                else:
                    st.info("No deals available.")
            else:
                st.info("No deals available.")
            st.markdown("</div>", unsafe_allow_html=True)
            
    if dataset_choice == "Executive Dashboard Overview":
        # Render the overall business KPI summary and charts
        kpi_res = backend_request("GET", "/api/analytics/kpis")
        if kpi_res:
            kpis = kpi_res["kpis"]
            sector_data = pd.DataFrame(kpi_res["sector_performance"])
            
            # KPI Cards
            c1, c2, c3, c4, c5 = st.columns(5)
            with c1:
                health = kpis["pipeline_health_score"]
                status_type = "up" if health >= 85 else ("warn" if health >= 65 else "down")
                metric_card("Pipeline Health", f"{health}/100", delta=f"{100-health}% deducted", delta_type=status_type)
            with c2:
                metric_card("Sales Pipeline", f"Rs {kpis['pipeline_value_lakhs']:.1f} Lakhs", f"{kpis['active_deals']} Open Deals", "up")
            with c3:
                metric_card("Delivered Revenue", f"Rs {kpis['delivered_revenue_lakhs']:.1f} Lakhs", f"{kpis['completed_projects']} Completed WO", "up")
            with c4:
                metric_card("Projected Forecast", f"Rs {kpis['revenue_forecast_lakhs']:.1f} Lakhs", f"Weighted: Rs {kpis['weighted_pipeline_lakhs']:.1f}L", "up")
            with c5:
                delayed = kpis["delayed_projects"]
                status_type = "down" if delayed > 0 else "up"
                metric_card("Delayed Projects", f"{delayed} Delayed", "Action needed" if delayed > 0 else "On Track", status_type)
                
            # Charts
            col_c1, col_c2 = st.columns(2)
            with col_c1:
                st.markdown("""
                <div class="chart-wrap">
                    <div class="chart-title">Revenue and Pipeline by Business Sector</div>
                    <div class="chart-subtitle">Delivered Revenue (Completed) vs Expected Revenue (Sales Pipeline) in Lakhs</div>
                """, unsafe_allow_html=True)
                
                if not sector_data.empty:
                    fig = go.Figure()
                    fig.add_trace(go.Bar(
                        x=sector_data['sector'],
                        y=sector_data['delivered_revenue'],
                        name='Delivered Revenue',
                        marker_color='#16a34a'
                    ))
                    fig.add_trace(go.Bar(
                        x=sector_data['sector'],
                        y=sector_data['pipeline_value'],
                        name='Expected (Pipeline)',
                        marker_color='#2563eb'
                    ))
                    fig.update_layout(
                        barmode='group',
                        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                        **PLOT_LAYOUT
                    )
                    st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
                else:
                    st.info("No sector data available.")
                st.markdown("</div>", unsafe_allow_html=True)
                
            with col_c2:
                st.markdown("""
                <div class="chart-wrap">
                    <div class="chart-title">Pipeline Value by Stage</div>
                    <div class="chart-subtitle">Distribution of open deals in Lakhs</div>
                """, unsafe_allow_html=True)
                
                if deals_data_list:
                    deals_df = pd.DataFrame(deals_data_list)
                    if not deals_df.empty:
                        open_deals = deals_df[deals_df["status"].str.lower() == "open"]
                        if not open_deals.empty:
                            stage_sums = open_deals.groupby("stage")["value_lakhs"].sum().reset_index()
                            fig2 = go.Figure(go.Pie(
                                labels=stage_sums["stage"],
                                values=stage_sums["value_lakhs"],
                                hole=.4,
                                marker=dict(colors=['#2563eb', '#3b82f6', '#60a5fa', '#93c5fd', '#bfdbfe'])
                            ))
                            fig2.update_layout(
                                legend=dict(orientation="h", yanchor="bottom", y=-0.1, xanchor="center", x=0.5),
                                **PLOT_LAYOUT
                            )
                            st.plotly_chart(fig2, use_container_width=True, config={"displayModeBar": False})
                        else:
                            st.info("No open deals in pipeline.")
                    else:
                        st.info("No deals available.")
                else:
                    st.info("No deals available.")
                st.markdown("</div>", unsafe_allow_html=True)
                
        # General Executive Chat
        st.markdown("---")
        with st.expander("Query AI Agent Advisor"):
            if "session_id" not in st.session_state:
                st.session_state.session_id = f"session_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            
            chat_col_left, chat_col_right = st.columns([8, 4])
            with chat_col_left:
                hist_data = backend_request("GET", f"/api/chat/history/{st.session_state.session_id}")
                chat_history = hist_data.get("history", []) if hist_data else []
                
                if not chat_history:
                    st.markdown("""
                    <div class="chat-container">
                        <div class="chat-message message-assistant">
                            <div class="message-sender">BI Agent</div>
                            Welcome, Founder. Ask me any question, or select one of the options below:
                        </div>
                    </div>
                    """, unsafe_allow_html=True)
                else:
                    for msg in chat_history:
                        sender = "Founder" if msg["role"] == "user" else "BI Agent"
                        cls = "message-user" if msg["role"] == "user" else "message-assistant"
                        if msg["role"] == "user":
                            st.markdown(f"""
                            <div class="chat-container" style="margin-bottom: -15px;">
                                <div class="chat-message {cls}">
                                    <div class="message-sender">{sender}</div>
                                    {msg['content'].replace(chr(10), '<br>')}
                                </div>
                            </div>
                            """, unsafe_allow_html=True)
                        else:
                            st.markdown(f"""
                            <div class="chat-container" style="margin-bottom: -8px;">
                                <div style="font-size:0.75rem; font-weight:700; color:var(--accent); letter-spacing:0.5px; margin-bottom:4px; padding-left:2px;">BI Agent</div>
                            </div>
                            """, unsafe_allow_html=True)
                            with st.container():
                                st.markdown(msg["content"])
                                cfg = st.session_state.chart_cache.get(msg["content"])
                                if cfg:
                                    render_agent_chart(cfg)
                
                q_cols = st.columns(3)
                quick_query = None
                with q_cols[0]:
                    if st.button("Generate leadership update", use_container_width=True):
                        quick_query = "Generate a leadership update."
                with q_cols[1]:
                    if st.button("Highest revenue sector", use_container_width=True):
                        quick_query = "Which sector generates the highest revenue?"
                with q_cols[2]:
                    if st.button("List delayed projects", use_container_width=True):
                        quick_query = "Which projects are delayed?"
                
                with st.form("chat_form_task", clear_on_submit=True):
                    user_input = st.text_input("Ask a question:", placeholder="e.g. How is our pipeline looking this quarter?")
                    submit_chat = st.form_submit_button("Send Query", use_container_width=True)
                    
                final_query = quick_query or (user_input if submit_chat and user_input.strip() else None)
                if final_query:
                    with st.spinner("BI Agent analyzing Monday boards..."):
                        response = backend_request("POST", "/api/chat", {
                            "query": final_query,
                            "session_id": st.session_state.session_id,
                            "provider": sel_provider,
                            "username": st.session_state.username
                        })
                        if response:
                            insights = response["insights"]
                            if response.get("chart_config"):
                                st.session_state.chart_cache[insights] = response["chart_config"]
                            st.rerun()

            with chat_col_right:
                st.markdown("###### Data Warnings")
                if warning_logs:
                    st.markdown(f"""
                    <div class="warning-log">
                        <div class="warning-header">Data Cleaning Notice ({len(warning_logs)} issues)</div>
                        Normalizations applied. Date mapping and missing expected close fields have been completed.
                    </div>
                    """, unsafe_allow_html=True)
                    for w in warning_logs[:3]:
                        badge_type = "badge-red" if w["warning_type"] == "Missing Value" else "badge-amber"
                        st.markdown(f"""
                        <div style="font-size:0.75rem; border-bottom:1px solid var(--border-subtle); padding:6px 0;">
                            <span class="badge {badge_type}">{w['warning_type']}</span> 
                            <strong>{w['table_name']}.{w['column_name']}</strong>: {w['description']}
                        </div>
                        """, unsafe_allow_html=True)
                else:
                    st.success("No active data warnings. All Monday.com records are complete and standard!")

    elif dataset_choice == "Deals Dataset (Board: 5030222800)":
        st.markdown("### Deals Dataset Inspection")
        
        # Preprocessing Results Panel
        st.markdown("#### Preprocessing and Data Cleaning Summary")
        c_p1, c_p2, c_p3 = st.columns(3)
        with c_p1:
            st.info(f"Source: Monday.com Board 5030222800")
        with c_p2:
            st.success(f"Status: Normalised & Saved")
        with c_p3:
            st.metric("Total Records Ingested", len(deals_data_list))
            
        st.markdown("""
        <div style="background: var(--bg-subtle); padding: 12px 16px; border-radius: 8px; border: 1px solid var(--border); font-size: 0.8rem; line-height: 1.5; margin-bottom: 15px;">
            <strong>AI Preprocessing Actions Applied:</strong><br/>
            - Cleaned and normalized messy Sector strings (e.g., mapped 'aerospace', 'AEROSPACE' to 'Aerospace').<br/>
            - Converted close dates ('12/08/26', 'August 12 2026') to clean ISO date format YYYY-MM-DD.<br/>
            - Normalized numeric value strings ('50 Lakhs', '1.5 Cr') into floating point numbers in Lakhs.<br/>
            - Defaulted missing stages to 'Lead' and flagged unresolved columns.
        </div>
        """, unsafe_allow_html=True)
        
        # Specific table warnings
        deals_warnings = [w for w in warning_logs if w["table_name"] == "deals"]
        if deals_warnings:
            with st.expander(f"Inspect Ingestion Warnings ({len(deals_warnings)} issues)"):
                for w in deals_warnings:
                    st.markdown(f"- **{w['column_name'].upper()}** (Record ID {w['record_id']}): {w['description']}")
                    
        # Data Grid with Raw vs Cleaned Tabs
        st.markdown("#### Complete Dataset View")
        deals_tabs = st.tabs(["Cleaned Preprocessed Data (Fixed)", "Raw Ingested Data (Messy/Original)"])
        
        with deals_tabs[0]:
            st.markdown("##### Cleaned Preprocessed Deals Dataset")
            if deals_data_list:
                df_deals = pd.DataFrame(deals_data_list)
                if "id" in df_deals.columns:
                    df_deals = df_deals.drop(columns=["id"])
                st.dataframe(df_deals, use_container_width=True)
            else:
                st.warning("No Deals data available. Run cloud sync first.")
                df_deals = pd.DataFrame()
                
        with deals_tabs[1]:
            st.markdown("##### Raw Ingested Deals Dataset (Original Messy Data)")
            raw_res = backend_request("GET", "/api/data/raw")
            if raw_res and "deals" in raw_res:
                df_deals_raw = pd.DataFrame(raw_res["deals"])
            else:
                df_deals_raw = get_raw_deals()
                
            if not df_deals_raw.empty:
                if "id" in df_deals_raw.columns:
                    df_deals_raw = df_deals_raw.drop(columns=["id"])
                st.dataframe(df_deals_raw, use_container_width=True)
            else:
                st.info("No raw deals data available in SQLite yet.")

            
        # Chat Advisor for Deals Dataset
        st.markdown("---")
        st.markdown("#### Query AI Agent on Deals Dataset")
        st.markdown("Ask the agent questions about expected deal sizes, stages, or sales owners. A visual chart will render automatically based on the results.")
        
        if "deals_chat_history" not in st.session_state:
            st.session_state.deals_chat_history = []
        if "last_deals_query" not in st.session_state:
            st.session_state.last_deals_query = ""
            
        # Render historical chat
        for msg in st.session_state.deals_chat_history:
            sender = "Founder" if msg["role"] == "user" else "BI Agent"
            cls = "message-user" if msg["role"] == "user" else "message-assistant"
            if msg["role"] == "user":
                st.markdown(f"""
                <div class="chat-message {cls}">
                    <div class="message-sender">{sender}</div>
                    {msg['content'].replace(chr(10), '<br>')}
                </div>
                """, unsafe_allow_html=True)
                # Fallback dynamic chart if no agent chart follows
                idx = st.session_state.deals_chat_history.index(msg)
                has_agent_chart = False
                if idx + 1 < len(st.session_state.deals_chat_history):
                    assistant_msg = st.session_state.deals_chat_history[idx + 1]
                    if assistant_msg["content"] in st.session_state.chart_cache:
                        has_agent_chart = True
                if not has_agent_chart:
                    render_dynamic_chart(msg["content"], df_deals, is_deals=True)
            else:
                st.markdown('<div style="font-size:0.75rem; font-weight:700; color:var(--accent); letter-spacing:0.5px; margin:8px 0 4px 2px;">BI Agent</div>', unsafe_allow_html=True)
                with st.container():
                    st.markdown(msg["content"])
                    cfg = st.session_state.chart_cache.get(msg["content"])
                    if cfg:
                        render_agent_chart(cfg)
                
        with st.form("deals_chat_form", clear_on_submit=True):
            deals_q = st.text_input("Ask a question about Deals Board:", placeholder="e.g. Which sector has the highest pipeline value?")
            submit_deals_chat = st.form_submit_button("Ask Agent")
            
        if submit_deals_chat and deals_q.strip():
            st.session_state.deals_chat_history.append({"role": "user", "content": deals_q.strip()})
            st.session_state.last_deals_query = deals_q.strip()
            
            with st.spinner("AI Agent analyzing deals data..."):
                response = backend_request("POST", "/api/chat", {
                    "query": f"In the Deals board data set: {deals_q.strip()}",
                    "session_id": f"deals_chat_{st.session_state.username}",
                    "provider": sel_provider,
                    "username": st.session_state.username
                })
                if response:
                    insights = response["insights"]
                    st.session_state.deals_chat_history.append({"role": "assistant", "content": insights})
                    if response.get("chart_config"):
                        st.session_state.chart_cache[insights] = response["chart_config"]
                    st.rerun()


    elif dataset_choice == "Work Orders Dataset (Board: 5030222896)":
        st.markdown("### Work Orders Dataset Inspection")
        
        # Preprocessing Results Panel
        st.markdown("#### Preprocessing and Data Cleaning Summary")
        c_p1, c_p2, c_p3 = st.columns(3)
        with c_p1:
            st.info(f"Source: Monday.com Board 5030222896")
        with c_p2:
            st.success(f"Status: Normalised & Saved")
        with c_p3:
            st.metric("Total Records Ingested", len(wo_data_list))
            
        st.markdown("""
        <div style="background: var(--bg-subtle); padding: 12px 16px; border-radius: 8px; border: 1px solid var(--border); font-size: 0.8rem; line-height: 1.5; margin-bottom: 15px;">
            <strong>AI Preprocessing Actions Applied:</strong><br/>
            - Cleaned and normalized Sector tags.<br/>
            - Converted delivery dates ('15/07/2026', 'July 10 2026') to clean ISO date format YYYY-MM-DD.<br/>
            - Standardized work order status codes (Completed, In Progress, Delayed).<br/>
            - Parsed expected monetary revenue columns to floats in Lakhs.
        </div>
        """, unsafe_allow_html=True)
        
        # Specific table warnings
        wo_warnings = [w for w in warning_logs if w["table_name"] == "work_orders"]
        if wo_warnings:
            with st.expander(f"Inspect Ingestion Warnings ({len(wo_warnings)} issues)"):
                for w in wo_warnings:
                    st.markdown(f"- **{w['column_name'].upper()}** (Record ID {w['record_id']}): {w['description']}")
                    
        # Data Grid with Raw vs Cleaned Tabs
        st.markdown("#### Complete Dataset View")
        wo_tabs = st.tabs(["Cleaned Preprocessed Data (Fixed)", "Raw Ingested Data (Messy/Original)"])
        
        with wo_tabs[0]:
            st.markdown("##### Cleaned Preprocessed Work Orders Dataset")
            if wo_data_list:
                df_wo = pd.DataFrame(wo_data_list)
                if "id" in df_wo.columns:
                    df_wo = df_wo.drop(columns=["id"])
                st.dataframe(df_wo, use_container_width=True)
            else:
                st.warning("No Work Orders data available. Run cloud sync first.")
                df_wo = pd.DataFrame()
                
        with wo_tabs[1]:
            st.markdown("##### Raw Ingested Work Orders Dataset (Original Messy Data)")
            raw_res = backend_request("GET", "/api/data/raw")
            if raw_res and "work_orders" in raw_res:
                df_wo_raw = pd.DataFrame(raw_res["work_orders"])
            else:
                df_wo_raw = get_raw_work_orders()
                
            if not df_wo_raw.empty:
                if "id" in df_wo_raw.columns:
                    df_wo_raw = df_wo_raw.drop(columns=["id"])
                st.dataframe(df_wo_raw, use_container_width=True)
            else:
                st.info("No raw work orders data available in SQLite yet.")

            
        # Chat Advisor for Work Orders Dataset
        st.markdown("---")
        st.markdown("#### Query AI Agent on Work Orders Dataset")
        st.markdown("Ask the agent questions about delivery dates, delays, or sector revenues. A visual chart will render automatically based on the results.")
        
        if "wo_chat_history" not in st.session_state:
            st.session_state.wo_chat_history = []
        if "last_wo_query" not in st.session_state:
            st.session_state.last_wo_query = ""
            
        # Render historical chat
        for msg in st.session_state.wo_chat_history:
            sender = "Founder" if msg["role"] == "user" else "BI Agent"
            cls = "message-user" if msg["role"] == "user" else "message-assistant"
            if msg["role"] == "user":
                st.markdown(f"""
                <div class="chat-message {cls}">
                    <div class="message-sender">{sender}</div>
                    {msg['content'].replace(chr(10), '<br>')}
                </div>
                """, unsafe_allow_html=True)
                # Fallback dynamic chart if no agent chart follows
                idx = st.session_state.wo_chat_history.index(msg)
                has_agent_chart = False
                if idx + 1 < len(st.session_state.wo_chat_history):
                    assistant_msg = st.session_state.wo_chat_history[idx + 1]
                    if assistant_msg["content"] in st.session_state.chart_cache:
                        has_agent_chart = True
                if not has_agent_chart:
                    render_dynamic_chart(msg["content"], df_wo, is_deals=False)
            else:
                st.markdown('<div style="font-size:0.75rem; font-weight:700; color:var(--accent); letter-spacing:0.5px; margin:8px 0 4px 2px;">BI Agent</div>', unsafe_allow_html=True)
                with st.container():
                    st.markdown(msg["content"])
                    cfg = st.session_state.chart_cache.get(msg["content"])
                    if cfg:
                        render_agent_chart(cfg)
                
        with st.form("wo_chat_form", clear_on_submit=True):
            wo_q = st.text_input("Ask a question about Work Orders Board:", placeholder="e.g. Which projects are currently delayed?")
            submit_wo_chat = st.form_submit_button("Ask Agent")
            
        if submit_wo_chat and wo_q.strip():
            st.session_state.wo_chat_history.append({"role": "user", "content": wo_q.strip()})
            st.session_state.last_wo_query = wo_q.strip()
            
            with st.spinner("AI Agent analyzing work orders data..."):
                response = backend_request("POST", "/api/chat", {
                    "query": f"In the Work Orders board data set: {wo_q.strip()}",
                    "session_id": f"wo_chat_{st.session_state.username}",
                    "provider": sel_provider,
                    "username": st.session_state.username
                })
                if response:
                    insights = response["insights"]
                    st.session_state.wo_chat_history.append({"role": "assistant", "content": insights})
                    if response.get("chart_config"):
                        st.session_state.chart_cache[insights] = response["chart_config"]
                    st.rerun()


# ================= TAB 2: TASK HISTORY =================
with tab_history:
    st.markdown("### Task Processing History")
    st.markdown("Audit log of ingestion triggers, rows parsed, warnings raised, and execution statuses.")
    
    tasks_res = backend_request("GET", "/api/tasks/history")
    if tasks_res:
        tasks_df = pd.DataFrame(tasks_res)
        
        rows_html = ""
        for _, row in tasks_df.iterrows():
            status_badge = f'<span class="badge badge-green">Success</span>' if row['status'] == "success" else f'<span class="badge badge-red">Error</span>'
            rows_html += f"""
            <tr>
                <td style="font-family:'JetBrains Mono'; font-size:0.75rem;">{row['timestamp']}</td>
                <td style="font-weight:700; color:var(--text);">{row['task_type']}</td>
                <td>{status_badge}</td>
                <td style="font-family:'JetBrains Mono'; font-weight:700;">{row['rows_processed']}</td>
                <td style="font-family:'JetBrains Mono'; font-weight:700; color:var(--red);">{row['warnings_count']}</td>
                <td style="color:var(--text-muted); font-size:0.78rem;">{row['details']}</td>
            </tr>
            """
            
        st.markdown(f"""
        <div class="data-table-container">
            <table class="data-table">
                <thead>
                    <tr>
                        <th>Timestamp</th>
                        <th>Task Type</th>
                        <th>Status</th>
                        <th>Rows Processed</th>
                        <th>Warnings Raised</th>
                        <th>Task Details</th>
                    </tr>
                </thead>
                <tbody>
                    {rows_html}
                </tbody>
            </table>
        </div>
        """, unsafe_allow_html=True)
    else:
        st.info("No task runs logged yet.")

# ================= TAB 3: USER PROFILE =================
with tab_user:
    st.markdown("### User Profile and Settings")
    st.markdown("Manage user credentials, personal profile details, and restore template databases.")
    
    c_profile_l, c_profile_r = st.columns(2)
    
    with c_profile_l:
        st.markdown("##### Edit Profile Details")
        with st.form("profile_form"):
            profile_name_inp = st.text_input("Display Name", value=profile_name)
            email_inp = st.text_input("Email ID", value=user_email, disabled=True)
            contact_number_inp = st.text_input("Contact Number", value=contact_number)
            avatar_url_inp = st.text_input("Avatar URL", value=avatar_url)
            save_profile = st.form_submit_button("Save Profile Info", use_container_width=True)
            
        if save_profile:
            res = backend_request("POST", f"/api/user/profile/{st.session_state.username}", None, None, {
                "profile_name": profile_name_inp,
                "avatar_url": avatar_url_inp,
                "contact_number": contact_number_inp
            })
            if res:
                st.success("Profile saved successfully!")
                profile["profile_name"] = profile_name_inp
                profile["avatar_url"] = avatar_url_inp
                profile["contact_number"] = contact_number_inp
                st.session_state.user_profile = profile
                st.rerun()
                
    with c_profile_r:
        st.markdown("##### Restore Seed Templates")
        st.markdown("Wipe the local SQLite database and restore default messy rows to showcase data cleaning capabilities.")
        if st.button("Reset and Seed Database", use_container_width=True):
            res = backend_request("POST", "/api/db/seed")
            if res:
                st.success("Local SQLite database re-seeded successfully.")
                st.rerun()
