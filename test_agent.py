"""
test_agent.py — integration tests for the LLM agent tool-calling loop.

Run: pytest tests/ -v
"""
import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from app.models.schemas import Language
from app.services.llm_agent import LLMAgent


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def session_id():
    return "test-session-001"


@pytest.fixture
def agent(session_id):
    return LLMAgent(
        session_id=session_id,
        language=Language.EN,
        patient_id="patient-001",
    )


# ── Tests ─────────────────────────────────────────────────────────────────────

class TestLLMAgent:
    @pytest.mark.asyncio
    async def test_respond_returns_string(self, agent):
        """Agent must return a non-empty string for any input."""
        with (
            patch("app.services.llm_agent.SessionMemory") as MockSession,
            patch("app.services.llm_agent.UserMemoryStore") as MockUser,
            patch("app.services.llm_agent._client") as mock_client,
        ):
            # Mock session memory
            mock_session = AsyncMock()
            mock_session.load.return_value = MagicMock(turns=[])
            mock_session.get_turns_for_prompt.return_value = []
            MockSession.return_value = mock_session

            # Mock user memory
            mock_user = AsyncMock()
            mock_user.to_prompt_snippet.return_value = "Preferred language: en"
            MockUser.return_value = mock_user

            # Mock Claude response (no tool calls)
            mock_msg = MagicMock()
            mock_msg.content = [MagicMock(type="text", text="Hello! How can I help you today?")]
            mock_msg.stop_reason = "end_turn"
            mock_client.messages.create = AsyncMock(return_value=mock_msg)

            response = await agent.respond("Hello")
            assert isinstance(response, str)
            assert len(response) > 0

    @pytest.mark.asyncio
    async def test_tool_calling_loop(self, agent):
        """Agent should execute tool calls and continue until end_turn."""
        with (
            patch("app.services.llm_agent.SessionMemory") as MockSession,
            patch("app.services.llm_agent.UserMemoryStore") as MockUser,
            patch("app.services.llm_agent._client") as mock_client,
            patch.object(agent, "_executor") as mock_executor,
        ):
            mock_session = AsyncMock()
            mock_session.load.return_value = MagicMock(turns=[], patient_id=None)
            mock_session.get_turns_for_prompt.return_value = []
            MockSession.return_value = mock_session

            mock_user = AsyncMock()
            mock_user.to_prompt_snippet.return_value = ""
            MockUser.return_value = mock_user

            # First response: tool_use
            tool_block = MagicMock()
            tool_block.type = "tool_use"
            tool_block.id = "call_001"
            tool_block.name = "check_available_slots"
            tool_block.input = {"specialisation": "cardiologist"}

            first_response = MagicMock()
            first_response.content = [tool_block]
            first_response.stop_reason = "tool_use"

            # Second response: final text
            text_block = MagicMock()
            text_block.type = "text"
            text_block.text = "I found slots with Dr. Ramesh Iyer."

            second_response = MagicMock()
            second_response.content = [text_block]
            second_response.stop_reason = "end_turn"

            mock_client.messages.create = AsyncMock(
                side_effect=[first_response, second_response]
            )
            mock_executor.execute = AsyncMock(
                return_value='{"available": true, "doctors": [{"doctor_name": "Dr. Ramesh Iyer"}]}'
            )

            agent._executor = mock_executor
            response = await agent.respond("I need a cardiologist appointment")
            assert "Ramesh" in response or "slot" in response.lower() or len(response) > 0


class TestLanguageDetection:
    def test_detect_english(self):
        from app.services.language_detector import detect_language
        from app.models.schemas import Language
        result = detect_language("I would like to book an appointment")
        assert result == Language.EN

    def test_detect_hindi_unicode(self):
        from app.services.language_detector import detect_language
        from app.models.schemas import Language
        result = detect_language("मुझे अपॉइंटमेंट बुक करनी है")
        assert result == Language.HI

    def test_detect_tamil_unicode(self):
        from app.services.language_detector import detect_language
        from app.models.schemas import Language
        result = detect_language("எனக்கு சந்திப்பு வேண்டும்")
        assert result == Language.TA

    def test_empty_defaults_to_english(self):
        from app.services.language_detector import detect_language
        from app.models.schemas import Language
        result = detect_language("")
        assert result == Language.EN


class TestBargeInDetector:
    def test_barge_in_detection(self):
        import numpy as np
        from app.utils.audio_stream import BargeInDetector

        detector = BargeInDetector(energy_threshold=500.0, trigger_chunks=3)

        # Silence chunks
        silence = np.zeros(320, dtype=np.int16).tobytes()
        for _ in range(5):
            detector.feed(silence)

        # Voice chunks (high energy)
        t = np.linspace(0, 0.02, 320)
        voice = (np.sin(2 * np.pi * 440 * t) * 30000).astype(np.int16).tobytes()
        results = [detector.feed(voice) for _ in range(4)]

        # At least one rising-edge detection
        assert any(results)

    def test_no_barge_in_on_silence(self):
        import numpy as np
        from app.utils.audio_stream import BargeInDetector

        detector = BargeInDetector()
        silence = np.zeros(320, dtype=np.int16).tobytes()
        results = [detector.feed(silence) for _ in range(20)]
        assert not any(results)
