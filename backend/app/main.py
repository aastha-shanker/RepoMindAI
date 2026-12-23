from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.health import router as health_router
from app.api.routes.query import router as query_router
from app.api.routes.repository import router as repository_router
from app.core.config import get_settings
from app.core.rate_limit import RateLimitMiddleware, SlidingWindowRateLimiter

_settings = get_settings()

app = FastAPI(
    title="RepoMind AI",
    description="AI-powered codebase intelligence platform",
    version="0.1.0"
)

rate_limiter = SlidingWindowRateLimiter(window_seconds=_settings.rate_limit_window_seconds)
app.state.rate_limiter = rate_limiter

app.add_middleware(RateLimitMiddleware, settings=_settings, limiter=rate_limiter)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_settings.cors_allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Accept"],
)

@app.get("/")
async def root():
    return {
        "message": "Welcome to RepoMind AI",
        "status": "running"
    }

app.include_router(health_router)
app.include_router(repository_router)
app.include_router(query_router)