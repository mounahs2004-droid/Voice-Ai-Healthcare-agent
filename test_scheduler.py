"""
test_scheduler.py — unit tests for conflict detection and slot logic.
"""
import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4


class TestConflictResolver:
    @pytest.mark.asyncio
    async def test_finds_alternatives_near_taken_slot(self):
        from app.services.conflict_resolver import ConflictResolver

        resolver = ConflictResolver()
        now = datetime.now(timezone.utc)
        doctor_id = uuid4()

        # Create mock DB and doctor
        mock_db = AsyncMock()
        future_slots = [
            (now + timedelta(days=1, hours=h)).isoformat()
            for h in [9, 11, 14, 16]
        ]
        mock_doctor = MagicMock()
        mock_doctor.id = doctor_id
        mock_doctor.available_slots = future_slots

        with (
            patch("app.services.conflict_resolver.queries.get_doctor_by_id",
                  AsyncMock(return_value=mock_doctor)),
            patch("app.services.conflict_resolver.queries.slot_is_taken",
                  AsyncMock(return_value=False)),
        ):
            requested = now + timedelta(days=1, hours=10)
            alts = await resolver.find_alternatives(mock_db, doctor_id, requested)
            assert len(alts) > 0
            # All alternatives are in the future
            for alt in alts:
                assert datetime.fromisoformat(alt).replace(tzinfo=timezone.utc) > now

    @pytest.mark.asyncio
    async def test_excludes_taken_slots(self):
        from app.services.conflict_resolver import ConflictResolver

        resolver = ConflictResolver()
        now = datetime.now(timezone.utc)
        doctor_id = uuid4()
        mock_db = AsyncMock()

        future_slots = [(now + timedelta(days=1, hours=h)).isoformat() for h in [9, 11]]
        mock_doctor = MagicMock()
        mock_doctor.id = doctor_id
        mock_doctor.available_slots = future_slots

        with (
            patch("app.services.conflict_resolver.queries.get_doctor_by_id",
                  AsyncMock(return_value=mock_doctor)),
            patch("app.services.conflict_resolver.queries.slot_is_taken",
                  AsyncMock(return_value=True)),   # all taken
        ):
            alts = await resolver.find_alternatives(mock_db, doctor_id, now + timedelta(days=1, hours=10))
            assert alts == []


class TestSchedulerService:
    @pytest.mark.asyncio
    async def test_cannot_book_past_slot(self):
        from app.services.scheduler import SchedulerService
        from app.models.schemas import AppointmentCreate, Language

        svc = SchedulerService()
        past_slot = datetime(2020, 1, 1, 10, 0, tzinfo=timezone.utc)

        req = AppointmentCreate(
            patient_id=uuid4(),
            doctor_id=uuid4(),
            slot=past_slot,
            language=Language.EN,
        )

        with patch("app.services.scheduler.get_db") as mock_ctx:
            mock_ctx.return_value.__aenter__ = AsyncMock(return_value=AsyncMock())
            mock_ctx.return_value.__aexit__ = AsyncMock(return_value=None)
            with pytest.raises(ValueError, match="past"):
                await svc.book(req)

    @pytest.mark.asyncio
    async def test_cannot_book_taken_slot(self):
        from app.services.scheduler import SchedulerService
        from app.models.schemas import AppointmentCreate, Language

        svc = SchedulerService()
        future_slot = datetime.now(timezone.utc) + timedelta(days=1)

        req = AppointmentCreate(
            patient_id=uuid4(),
            doctor_id=uuid4(),
            slot=future_slot,
            language=Language.EN,
        )

        mock_db = AsyncMock()
        with (
            patch("app.services.scheduler.get_db") as mock_ctx,
            patch("app.services.scheduler.queries.slot_is_taken", AsyncMock(return_value=True)),
        ):
            mock_ctx.return_value.__aenter__ = AsyncMock(return_value=mock_db)
            mock_ctx.return_value.__aexit__ = AsyncMock(return_value=None)
            with pytest.raises(ValueError, match="taken"):
                await svc.book(req)
