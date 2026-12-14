from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .routers import auth, cameras, dashboard, export, marking_types, marks, people, projects, sakshi, sessions, settings as settings_router, storage as storage_router, videos

app = FastAPI(title="Sakshi Verify")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"],
                   allow_headers=["*"], expose_headers=["Content-Disposition"])
for r in (auth, dashboard, projects, cameras, videos, marks, marking_types, people, sakshi, sessions, settings_router, storage_router, export):
    app.include_router(r.router, prefix="/api/verify")


@app.get("/api/verify/health")
def health():
    return {"ok": True}
