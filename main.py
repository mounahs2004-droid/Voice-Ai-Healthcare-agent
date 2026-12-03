"""
main.py — FastAPI application factory with lifespan, CORS, and route registration.
"""
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.db.database import init_db
from app.memory.redis_store import get_redis
from app.routes import appointments, campaign, voice

log = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("startup", env=settings.app_env)
    # Initialise DB tables
    await init_db()
    # Warm Redis connection
    await get_redis()
    # Seed demo data in development
    if settings.app_env == "development":
        await _seed_demo_data()
    yield
    log.info("shutdown")


async def _seed_demo_data() -> None:
    """Insert demo doctors + slots so the agent has something to book."""
    from datetime import datetime, timezone, timedelta
    from app.db.database import get_db
    from app.models.db_models import DoctorORM, PatientORM
    from sqlalchemy import select

    async with get_db() as db:
        result = await db.execute(select(DoctorORM).limit(1))
        if result.scalar_one_or_none():
            return  # Already seeded

        now = datetime.now(timezone.utc)
        slots = [
            (now + timedelta(days=d, hours=h)).isoformat()
            for d in range(1, 8) for h in [9, 11, 14, 16]
        ]

        doctors = [
            DoctorORM(name="Dr. Priya Sharma", specialisation="General Physician", available_slots=slots[:14]),
            DoctorORM(name="Dr. Ramesh Iyer", specialisation="Cardiologist", available_slots=slots[4:18]),
            DoctorORM(name="Dr. Sunita Rao", specialisation="Dermatologist", available_slots=slots[8:22]),
            DoctorORM(name="Dr. Arjun Mehta", specialisation="Orthopaedist", available_slots=slots[2:16]),
        ]
        db.add_all(doctors)

        patients = [
            PatientORM(name="Ravi Kumar", phone="+919876543210", preferred_language="hi"),
            PatientORM(name="Meena Selvam", phone="+919123456789", preferred_language="ta"),
            PatientORM(name="Anita Patel", phone="+919000000001", preferred_language="en"),
        ]
        db.add_all(patients)
        log.info("demo_data_seeded")


def create_app() -> FastAPI:
    app = FastAPI(
        title="Healthcare Voice AI Agent",
        description="Real-time multilingual voice agent for clinical appointment booking",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # API routes
    app.include_router(voice.router, prefix="/api")
    app.include_router(appointments.router, prefix="/api")
    app.include_router(campaign.router, prefix="/api")

    @app.get("/health")
    async def health():
        return {"status": "ok", "env": settings.app_env}

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
