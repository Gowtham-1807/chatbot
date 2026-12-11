"""STAFF app: login + console + management API. Keep private (VPN/IP allow-list).  uvicorn app.admin_app:app --port 8001"""
from .main import build
app = build("admin")
