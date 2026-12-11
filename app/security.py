import time, threading
from datetime import datetime, timedelta, timezone
import bcrypt, jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session
from .config import settings
from .db import get_db
from .models import AdminUser

def hash_password(p: str) -> str:
    return bcrypt.hashpw(p.encode()[:72], bcrypt.gensalt(12)).decode()

def verify_password(p: str, h: str) -> bool:
    try:
        return bcrypt.checkpw(p.encode()[:72], h.encode())
    except ValueError:
        return False

def make_token(user: AdminUser) -> str:
    exp = datetime.now(timezone.utc) + timedelta(hours=8)
    return jwt.encode({"sub": str(user.id), "role": user.role, "exp": exp}, settings.secret_key, algorithm="HS256")

bearer = HTTPBearer(auto_error=False)

def current_admin(cred: HTTPAuthorizationCredentials = Depends(bearer), db: Session = Depends(get_db)) -> AdminUser:
    if not cred:
        raise HTTPException(401, "Not authenticated")
    try:
        data = jwt.decode(cred.credentials, settings.secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired token")
    user = db.get(AdminUser, int(data["sub"]))
    if not user:
        raise HTTPException(401, "Unknown user")
    return user

def require_admin(user: AdminUser = Depends(current_admin)) -> AdminUser:
    if user.role != "admin":
        raise HTTPException(403, "Admin role required")
    return user

def client_ip(request: Request) -> str:
    if settings.trusted_proxy:
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"

class RateLimiter:
    """Sliding-window limiter, in-process. Use Redis/nginx limit_req for multi-instance."""
    def __init__(self, limit: int, window: int = 60):
        self.limit, self.window, self.hits, self.lock = limit, window, {}, threading.Lock()

    def check(self, key: str) -> bool:
        now = time.time()
        with self.lock:
            q = [t for t in self.hits.get(key, []) if now - t < self.window]
            if len(q) >= self.limit:
                self.hits[key] = q
                return False
            q.append(now)
            self.hits[key] = q
            if len(self.hits) > 50000:
                self.hits = {k: v for k, v in self.hits.items() if v and now - v[-1] < self.window}
            return True

chat_limiter = RateLimiter(settings.rate_limit_per_min)
login_limiter = RateLimiter(10, 300)
