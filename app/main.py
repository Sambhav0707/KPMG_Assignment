from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from app.routers import flags, demand, kpis, briefing

app = FastAPI(title="Restock Command Center")

# Enable CORS for local testing from any origin (e.g. file://, Live Server, etc.)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(flags.router)
app.include_router(demand.router)
app.include_router(kpis.router)
app.include_router(briefing.router)

app.mount("/frontend", StaticFiles(directory="frontend"), name="frontend")

@app.get("/health")
def health_check():
    return {"status": "ok"}
