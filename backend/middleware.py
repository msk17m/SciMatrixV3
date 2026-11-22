"""HTTP Security Headers, Request-ID Correlation, and Structured Access Logging Middleware."""

import logging
import time
import uuid

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware

from backend import config

logger = logging.getLogger("scimatrix.http")


class SecurityAndObservabilityMiddleware(BaseHTTPMiddleware):
    """Attaches OWASP security headers, request correlation IDs, and structured request logs."""

    async def dispatch(self, request: Request, call_next):
        req_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        t0 = time.perf_counter()

        response = await call_next(request)
        duration_ms = round((time.perf_counter() - t0) * 1000, 2)

        response.headers["X-Request-Id"] = req_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"

        # CSP permits compiled Vite bundle, Google Fonts, PayU Hosted Checkout form POST, and optional Razorpay/Google OAuth scripts
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' https://checkout.razorpay.com https://accounts.google.com; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "img-src 'self' data: https:; "
            "frame-src https://api.razorpay.com https://checkout.razorpay.com https://accounts.google.com; "
            "form-action 'self' https://secure.payu.in https://test.payu.in; "
            "connect-src 'self' https://api.razorpay.com https://lumberjack.razorpay.com https://accounts.google.com;"
        )
        if config.COOKIE_SECURE:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

        if request.url.path.startswith("/api/"):
            logger.info(
                "%s %s -> %s (%.1f ms)",
                request.method,
                request.url.path,
                response.status_code,
                duration_ms,
                extra={
                    "request_id": req_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                },
            )
        return response

