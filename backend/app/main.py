import logging

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app.routers import demo, ingest, monitoring, studies, worklist

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(title="Brain MRI Triage Backend", version="0.1.0")

app.include_router(ingest.router)
app.include_router(studies.router)
app.include_router(worklist.router)
app.include_router(monitoring.router)
app.include_router(demo.router)


@app.get("/health", tags=["health"])
def healthz(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="database unavailable") from exc
    return {"status": "ok"}
