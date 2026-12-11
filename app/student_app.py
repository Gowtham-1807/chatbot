"""PUBLIC student app: chat, feedback, widget. Contains NO admin routes.  uvicorn app.student_app:app --port 8000"""
from .main import build
app = build("student")
