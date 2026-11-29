from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from .config import get_settings
from .routers import auth, accounts, runs, settings, waitlist, analysis, admin, billing, team, internal


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("🚀 Chenesa API starting up...")
    yield
    print("Chenesa API shutting down.")


app = FastAPI(title="Chenesa API", version="1.0.0", lifespan=lifespan)

_s = get_settings()
_origins = [o.strip() for o in (_s.cors_origins or _s.frontend_url).split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router,      prefix="/auth",      tags=["auth"])
app.include_router(accounts.router,  prefix="/accounts",  tags=["accounts"])
app.include_router(runs.router,      prefix="/runs",      tags=["runs"])
app.include_router(settings.router,  prefix="/settings",  tags=["settings"])
app.include_router(waitlist.router,  prefix="/waitlist",  tags=["waitlist"])
app.include_router(analysis.router,  prefix="/analysis",  tags=["analysis"])
app.include_router(admin.router,     prefix="/admin",     tags=["admin"])
app.include_router(billing.router,   prefix="/billing",   tags=["billing"])
app.include_router(team.router,      prefix="/team",      tags=["team"])
app.include_router(internal.router,  prefix="/internal",  tags=["internal"])


@app.get("/health")
def health():
    return {"status": "ok", "service": "Chenesa API"}
