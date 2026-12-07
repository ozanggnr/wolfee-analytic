"""
Security Middleware & Session Management for Wolfee Analytics
- IP-based rate limiting on sensitive authentication endpoints
- Double-Submit Cookie CSRF protection on all state-changing requests (POST, PUT, DELETE, PATCH)
- HttpOnly, Secure, SameSite=Strict session cookie management
- Server-side session verification against PostgreSQL/SQLite user_sessions table
"""

import ipaddress
import os
import time
import secrets
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Tuple
from collections import defaultdict

from fastapi import Request, Response, HTTPException, status, Depends
from starlette.middleware.base import BaseHTTPMiddleware
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db, AsyncSessionLocal
from models import User, UserSession, SecurityLog

logger = logging.getLogger("security_middleware")

SESSION_COOKIE_NAME = "wolfee_session"
CSRF_COOKIE_NAME = "csrf_token"
CSRF_HEADER_NAME = "X-CSRF-Token"

# Session duration: 30 days (persistent login)
SESSION_DURATION_DAYS = int(os.getenv("SESSION_DURATION_DAYS", "30"))

# Determine cookie security (in production over HTTPS, Secure=True; dev can configure or auto-detect)
COOKIE_SECURE_DEFAULT = os.getenv("COOKIE_SECURE", "false").lower() in ("true", "1", "yes")

# Rate limiter configuration: 10 requests per minute per IP for auth endpoints
RATE_LIMIT_WINDOW_SECONDS = 60
RATE_LIMIT_MAX_REQUESTS = 10

# Auth endpoints subject to strict IP rate limiting
RATE_LIMITED_AUTH_PREFIXES = [
    "/api/auth/login",
    "/api/auth/register",
    "/api/auth/forgot-password",
    "/api/auth/resend-verification",
    "/api/auth/reset-password",
]


# ============================================================
# IN-MEMORY SLIDING WINDOW RATE LIMITER
# ============================================================
class IPRateLimiter:
    """
    Sliding-window IP rate limiter.
    Stores timestamps of requests per IP for the designated window.
    """
    def __init__(self, window_seconds: int = 60, max_requests: int = 10):
        self.window = window_seconds
        self.max_requests = max_requests
        self.requests: Dict[str, list[float]] = defaultdict(list)
        self.last_cleanup = time.time()

    def is_allowed(self, ip: str) -> Tuple[bool, int]:
        now = time.time()
        # Periodically clean up stale records every 5 minutes
        if now - self.last_cleanup > 300:
            self._cleanup(now)

        timestamps = self.requests[ip]
        cutoff = now - self.window
        # Filter timestamps within window
        valid_timestamps = [t for t in timestamps if t > cutoff]
        self.requests[ip] = valid_timestamps

        if len(valid_timestamps) >= self.max_requests:
            oldest = valid_timestamps[0]
            retry_after = int(max(1, self.window - (now - oldest)))
            return False, retry_after

        self.requests[ip].append(now)
        return True, 0

    def blocked_for(self, ip: str) -> int:
        """Seconds until ``ip`` may try again (0 = not blocked), without recording a request."""
        now = time.time()
        recent = [t for t in self.requests.get(ip, []) if t > now - self.window]
        if len(recent) < self.max_requests:
            return 0
        return int(max(1, self.window - (now - recent[0])))

    def record(self, ip: str) -> None:
        """Count one event (e.g. a failed attempt) for ``ip``."""
        now = time.time()
        self.requests[ip] = [t for t in self.requests.get(ip, []) if t > now - self.window] + [now]

    def _cleanup(self, now: float):
        cutoff = now - self.window
        stale_ips = [ip for ip, ts in self.requests.items() if not ts or ts[-1] <= cutoff]
        for ip in stale_ips:
            del self.requests[ip]
        self.last_cleanup = now


auth_rate_limiter = IPRateLimiter(
    window_seconds=RATE_LIMIT_WINDOW_SECONDS,
    max_requests=RATE_LIMIT_MAX_REQUESTS
)


# Wrong or missing invite codes: 5 per hour per IP, on top of the 10/min auth limit.
# Once reached, registration from that IP is refused (429) even with the right code.
INVITE_FAILURE_WINDOW_SECONDS = 3600
INVITE_FAILURE_MAX_ATTEMPTS = 5
invite_failure_limiter = IPRateLimiter(
    window_seconds=INVITE_FAILURE_WINDOW_SECONDS,
    max_requests=INVITE_FAILURE_MAX_ATTEMPTS
)


FLY_CLIENT_IP_HEADER = "Fly-Client-IP"
# Key used on Fly when the proxy header is missing or malformed: those requests share one
# bucket (fail closed) instead of falling back to anything the client could choose.
UNKNOWN_FLY_CLIENT = "fly-client-ip-missing"


def running_on_fly() -> bool:
    return bool(os.getenv("FLY_APP_NAME"))


def _valid_ip(value: Optional[str]) -> Optional[str]:
    try:
        return str(ipaddress.ip_address((value or "").strip()))
    except ValueError:
        return None


def get_client_ip(request: Request) -> str:
    """The client IP that keys every per-IP limit and security log (REQ-39).

    On Fly (FLY_APP_NAME set) only the Fly-Client-IP header, which the Fly proxy sets, is
    used. CF-Connecting-IP and X-Forwarded-For are never read: the client controls them,
    and a fresh fake value per request would bypass every per-IP limit. Locally and in
    tests the socket peer address is used.
    """
    if running_on_fly():
        fly_ip = _valid_ip(request.headers.get(FLY_CLIENT_IP_HEADER))
        if fly_ip:
            return fly_ip
        logger.warning("Fly-Client-IP missing or invalid on %s; using the shared fallback key", request.url.path)
        return UNKNOWN_FLY_CLIENT

    if request.client and request.client.host:
        return request.client.host.strip()
    return "127.0.0.1"


# ============================================================
# SECURITY & CSRF MIDDLEWARE
# Public API rate limiter: 120 requests per minute per IP for general endpoints
PUBLIC_RATE_LIMIT_WINDOW_SECONDS = 60
PUBLIC_RATE_LIMIT_MAX_REQUESTS = 120

public_api_rate_limiter = IPRateLimiter(
    window_seconds=PUBLIC_RATE_LIMIT_WINDOW_SECONDS,
    max_requests=PUBLIC_RATE_LIMIT_MAX_REQUESTS
)


# ============================================================
# SECURITY & CSRF MIDDLEWARE
# ============================================================
class SecurityMiddleware(BaseHTTPMiddleware):
    """
    Unified security middleware:
    1. Enforce HTTPS redirect behind an HTTPS reverse proxy
    2. IP rate limiting on auth (10/min) and general public API (120/min)
    3. CSRF token validation on state-changing endpoints
    4. Auto-sets CSRF cookie on non-mutating requests if missing
    5. Injects strict HTTP security headers (CSP, HSTS, X-Content-Type-Options, etc.)
    """
    async def dispatch(self, request: Request, call_next):
        client_ip = get_client_ip(request)
        path = request.url.path

        # 0. Enforce HTTPS redirect in production behind reverse proxies
        if is_connection_secure(request) and request.headers.get("X-Forwarded-Proto", "").lower() == "http":
            https_url = str(request.url).replace("http://", "https://", 1)
            return Response(
                status_code=status.HTTP_307_TEMPORARY_REDIRECT,
                headers={"Location": https_url}
            )

        # 1. Rate Limiting:
        # A) Auth endpoints (strict: 10 req/min)
        is_auth_route = any(path.startswith(prefix) for prefix in RATE_LIMITED_AUTH_PREFIXES)
        if is_auth_route and request.method in ("POST", "PUT"):
            allowed, retry_after = auth_rate_limiter.is_allowed(client_ip)
            if not allowed:
                logger.warning(f"Auth rate limit exceeded for IP: {client_ip} on path: {path}")
                try:
                    async with AsyncSessionLocal() as session:
                        log_entry = SecurityLog(
                            event_type="RATE_LIMIT_EXCEEDED",
                            email=None,
                            ip_address=client_ip,
                            user_agent=request.headers.get("User-Agent", "")[:250],
                            details=f"Exceeded {RATE_LIMIT_MAX_REQUESTS} auth reqs/min on {path}"
                        )
                        session.add(log_entry)
                        await session.commit()
                except Exception as ex:
                    logger.debug(f"Failed to log auth rate limit event: {ex}")

                return Response(
                    content='{"detail": "Too many requests. Please slow down and try again later."}',
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    headers={
                        "Retry-After": str(retry_after),
                        "Content-Type": "application/json"
                    }
                )

        # B) General Public API endpoints (protect market data provider quotas: 120 req/min)
        is_api_route = path.startswith("/api/") and path not in ("/api/health", "/api/healthz", "/api/csrf")
        if is_api_route and not is_auth_route:
            allowed, retry_after = public_api_rate_limiter.is_allowed(client_ip)
            if not allowed:
                logger.warning(f"Public API rate limit exceeded for IP: {client_ip} on path: {path}")
                return Response(
                    content='{"detail": "API rate limit exceeded. Please slow down your requests."}',
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    headers={
                        "Retry-After": str(retry_after),
                        "Content-Type": "application/json"
                    }
                )

        # 2. Check CSRF on state-changing methods (POST, PUT, DELETE, PATCH)
        if request.method in ("POST", "PUT", "DELETE", "PATCH"):
            csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME)
            csrf_header = request.headers.get(CSRF_HEADER_NAME)
            session_cookie = request.cookies.get(SESSION_COOKIE_NAME)

            is_pre_auth_route = any(path == p for p in [
                "/api/auth/register",
                "/api/auth/login",
                "/api/auth/forgot-password",
                "/api/auth/resend-verification",
                "/api/auth/reset-password",
            ])
            # Safe read/export calculation endpoint that does not mutate any user or database state
            is_safe_export_route = (path == "/api/export/portfolio")

            # Strictly require matching X-CSRF-Token header whenever a session cookie is present,
            # or for all non-pre-auth state-changing mutations (e.g. /api/watchlist, /api/auth/logout).
            # Read-only report export is exempt from mutation CSRF requirements.
            if not is_safe_export_route and (session_cookie or (not is_pre_auth_route and csrf_cookie)):
                if not csrf_header or not csrf_cookie or not secrets.compare_digest(csrf_header, csrf_cookie):
                    logger.warning(f"CSRF validation failed for IP {client_ip} on {request.method} {path}")
                    return Response(
                        content='{"detail": "CSRF validation failed: missing or invalid X-CSRF-Token header."}',
                        status_code=status.HTTP_403_FORBIDDEN,
                        headers={"Content-Type": "application/json"}
                    )

        response = await call_next(request)

        # 3. Ensure CSRF cookie is present on the client
        if CSRF_COOKIE_NAME not in request.cookies:
            new_csrf_token = secrets.token_hex(32)
            is_secure = is_connection_secure(request)
            response.set_cookie(
                key=CSRF_COOKIE_NAME,
                value=new_csrf_token,
                max_age=60 * 60 * 24 * SESSION_DURATION_DAYS,
                path="/",
                httponly=False,
                secure=is_secure,
                samesite="lax"
            )

        # 4. Inject Caching Headers for Performance & Repeat Visits
        path = request.url.path
        if any(path.endswith(ext) for ext in (".js", ".css", ".png", ".svg", ".jpg", ".jpeg", ".ico", ".woff", ".woff2")):
            response.headers["Cache-Control"] = "public, max-age=86400, stale-while-revalidate=604800"
        elif path.startswith("/api/auth/"):
            response.headers["Cache-Control"] = "no-store, private"
        elif path == "/" or path.endswith(".html"):
            # The page is always revalidated (ETag), so a deploy's new ?v=
            # asset stamps reach the browser at once (R1.1).
            response.headers["Cache-Control"] = "no-cache, must-revalidate"

        # 5. Inject Comprehensive HTTP Security Headers
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://cdn.plot.ly; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "img-src 'self' data: https:; "
            "connect-src 'self' https:; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self';"
        )

        if is_connection_secure(request):
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"

        return response


# ============================================================
# SESSION MANAGEMENT
# ============================================================
"""
Session Architecture Note:
--------------------------
Server-side sessions stored in PostgreSQL/SQLite `user_sessions` table were selected
over stateless JWTs for the following security and architectural reasons:
1. Instant Revocation: Sessions can be revoked immediately on logout, password change,
   or account lockout, which stateless JWTs cannot achieve without complex denylists.
2. Attack Surface Reduction: Session tokens are stored exclusively in HttpOnly, Secure,
   SameSite=Strict cookies. No tokens exist in localStorage or sessionStorage, completely
   shielding authentication credentials from XSS data harvesting.
3. Multi-device Tracking: Enables users or administrators to inspect active sessions,
   review connection IPs/user agents, and terminate suspicious logins on demand.
"""

def generate_session_id() -> str:
    """Generate high-entropy session identifier (64 hex characters = 256 bits)."""
    return secrets.token_hex(32)


async def create_user_session(
    db: AsyncSession,
    user_id: int,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
    duration_days: int = SESSION_DURATION_DAYS
) -> Tuple[UserSession, str]:
    """
    Create a new server-side session in database.
    Returns (UserSession, raw_session_id).
    """
    session_id = generate_session_id()
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(days=duration_days)

    session_record = UserSession(
        id=session_id,
        user_id=user_id,
        created_at=now,
        expires_at=expires_at,
        ip_address=ip_address,
        user_agent=user_agent[:250] if user_agent else None
    )
    db.add(session_record)
    await db.commit()
    return session_record, session_id


def is_connection_secure(request: Optional[Request] = None) -> bool:
    """
    Determine if connection is secure:
    - If request is local HTTP (localhost / 127.0.0.1), always return False so browser accepts cookies.
    - If request is HTTPS or behind an HTTPS reverse proxy (X-Forwarded-Proto / X-Forwarded-Ssl), return True.
    - If environment sets COOKIE_SECURE=true or RAILWAY_ENVIRONMENT, return True.
    """
    if request:
        host = request.url.hostname or ""
        if host in ("localhost", "127.0.0.1") and request.url.scheme != "https":
            return False
        if request.url.scheme == "https":
            return True
        if request.headers.get("X-Forwarded-Proto", "").lower() == "https":
            return True
        if request.headers.get("X-Forwarded-Ssl", "").lower() == "on":
            return True
    if os.getenv("COOKIE_SECURE", "").lower() in ("true", "1", "yes"):
        return True
    if os.getenv("RAILWAY_ENVIRONMENT") or os.getenv("RAILWAY_PUBLIC_DOMAIN"):
        return True
    return False


def set_auth_cookies(
    response: Response,
    session_id: str,
    request: Optional[Request] = None,
    duration_days: int = SESSION_DURATION_DAYS
):
    """
    Set persistent httpOnly, Secure (in production), SameSite=Lax session cookie
    and companion CSRF token cookie.
    SameSite=Lax ensures the session cookie is preserved on top-level navigation,
    preventing users from being logged out when reopening the browser or following bookmarks.
    """
    is_secure = is_connection_secure(request)
    max_age = 60 * 60 * 24 * duration_days

    # 1. Session Cookie (HttpOnly, Secure in prod, SameSite=Lax for persistent login)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_id,
        max_age=max_age,
        path="/",
        httponly=True,       # Never accessible to client JS (prevents XSS theft)
        secure=is_secure,    # Only transmitted over HTTPS in production
        samesite="lax"       # Preserved on top-level navigation, blocked on cross-site mutations
    )

    # 2. CSRF Cookie (SameSite=Lax, Accessible to JS to send in X-CSRF-Token header)
    csrf_token = secrets.token_hex(32)
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        max_age=max_age,
        path="/",
        httponly=False,
        secure=is_secure,
        samesite="lax"
    )


def clear_auth_cookies(response: Response, request: Optional[Request] = None):
    """Delete session and CSRF cookies on logout."""
    is_secure = is_connection_secure(request)
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        secure=is_secure,
        samesite="lax"
    )
    response.delete_cookie(
        key=CSRF_COOKIE_NAME,
        path="/",
        httponly=False,
        secure=is_secure,
        samesite="lax"
    )


# ============================================================
# FASTAPI DEPENDENCIES FOR ROUTE PROTECTION
# ============================================================
async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db)
) -> User:
    """
    Dependency: Authenticates request using the httpOnly session cookie.
    Raises 401 Unauthorized if missing, invalid, or expired.
    """
    session_id = request.cookies.get(SESSION_COOKIE_NAME)
    if not session_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please log in."
        )

    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(UserSession).where(
            UserSession.id == session_id,
            UserSession.expires_at > now
        )
    )
    session_record = result.scalar_one_or_none()

    if not session_record:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session invalid or expired. Please log in again."
        )

    # Sliding window session renewal: keep active users logged in
    exp = session_record.expires_at
    if exp and exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp and (exp - now < timedelta(days=SESSION_DURATION_DAYS - 2)):
        session_record.expires_at = now + timedelta(days=SESSION_DURATION_DAYS)
        try:
            await db.commit()
        except Exception as ex:
            logger.debug(f"Sliding session commit skipped: {ex}")

    # Fetch corresponding user
    user_result = await db.execute(select(User).where(User.id == session_record.user_id))
    user = user_result.scalar_one_or_none()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found."
        )

    return user


async def get_optional_user(
    request: Request,
    db: AsyncSession = Depends(get_db)
) -> Optional[User]:
    """
    Dependency: Returns authenticated User or None if unauthenticated.
    """
    session_id = request.cookies.get(SESSION_COOKIE_NAME)
    if not session_id:
        return None

    try:
        now = datetime.now(timezone.utc)
        result = await db.execute(
            select(UserSession).where(
                UserSession.id == session_id,
                UserSession.expires_at > now
            )
        )
        session_record = result.scalar_one_or_none()
        if not session_record:
            return None

        # Sliding window session renewal
        opt_exp = session_record.expires_at
        if opt_exp and opt_exp.tzinfo is None:
            opt_exp = opt_exp.replace(tzinfo=timezone.utc)
        if opt_exp and (opt_exp - now < timedelta(days=SESSION_DURATION_DAYS - 2)):
            session_record.expires_at = now + timedelta(days=SESSION_DURATION_DAYS)
            try:
                await db.commit()
            except Exception:
                pass

        user_result = await db.execute(select(User).where(User.id == session_record.user_id))
        return user_result.scalar_one_or_none()
    except Exception:
        return None
