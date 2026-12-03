# 🏥 Aarogya — Real-Time Multilingual Voice AI Agent

> Clinical appointment booking via natural voice conversations in **English · हिंदी · தமிழ்**  
> Target latency: **< 450 ms** end-to-end (speech-end → first audio byte)

---

## Table of Contents

1. [Quick Start](#quick-start)
2. [Architecture Overview](#architecture-overview)
3. [Project Structure](#project-structure)
4. [Component Breakdown](#component-breakdown)
5. [Memory Design](#memory-design)
6. [Latency Breakdown](#latency-breakdown)
7. [Tool-Calling & Agent Reasoning](#tool-calling--agent-reasoning)
8. [Multilingual Support](#multilingual-support)
9. [Outbound Campaign Mode](#outbound-campaign-mode)
10. [Conflict Resolution](#conflict-resolution)
11. [Barge-In Handling](#barge-in-handling)
12. [Horizontal Scalability](#horizontal-scalability)
13. [Tradeoffs & Known Limitations](#tradeoffs--known-limitations)
14. [API Reference](#api-reference)

---

## Quick Start

### Prerequisites

- Python 3.12+, Node 20+, Docker + Docker Compose
- API keys: Anthropic, Deepgram, ElevenLabs
- Optional: Twilio (for outbound calls)

### 1. Clone & configure

```bash
git clone <repo-url>
cd voice-ai-healthcare-agent
cp .env.example .env
# Fill in your API keys in .env
```

### 2. Start with Docker Compose

```bash
cd infra
docker-compose up --build
```

Services started:
| Service | URL |
|---------|-----|
| Backend API | http://localhost:8000 |
| Frontend UI | http://localhost:5173 |
| API Docs | http://localhost:8000/docs |
| Redis | localhost:6379 |
| PostgreSQL | localhost:5432 |

### 3. Run without Docker (development)

```bash
# Backend
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# Frontend (new terminal)
cd frontend
npm install
npm run dev

# Celery worker (new terminal)
cd backend
celery -A app.workers.queue.celery_app worker --loglevel=info

# Celery beat (new terminal)
celery -A app.workers.queue.celery_app beat --loglevel=info
```

### 4. Run tests

```bash
cd backend
pytest tests/ -v
```

---

## Architecture Overview

```
┌──────────┐    WebSocket (PCM audio)    ┌──────────────────────────────────────┐
│  Browser │ ◄──────────────────────────►│          FastAPI Backend              │
│  React   │    MP3 audio stream         │                                      │
│  WebAudio│                             │  STT (Deepgram) → LLM Agent (Claude)  │
└──────────┘                             │  → TTS (ElevenLabs) → WS back         │
                                         │                                      │
                                         │  Tool calls → PostgreSQL             │
                                         │  Memory     → Redis (TTL)            │
                                         │  Campaigns  → Celery + Twilio        │
                                         └──────────────────────────────────────┘
```

See [`docs/architecture.svg`](docs/architecture.svg) for the full diagram.

---

## Project Structure

```
voice-ai-healthcare-agent/
├── backend/app/
│   ├── main.py                  # FastAPI factory + lifespan + demo seeding
│   ├── config.py                # Pydantic-settings (all env vars)
│   ├── routes/
│   │   ├── voice.py             # WebSocket + TwiML outbound endpoint
│   │   ├── appointments.py      # CRUD REST API
│   │   └── campaign.py          # Campaign trigger + status
│   ├── services/
│   │   ├── llm_agent.py         # Core Claude agent with tool-calling loop
│   │   ├── stt_service.py       # Deepgram Nova-2 (streaming + REST)
│   │   ├── tts_service.py       # ElevenLabs v2 (streaming)
│   │   ├── language_detector.py # lingua → langdetect → Unicode heuristic
│   │   ├── scheduler.py         # Appointment orchestration + memory update
│   │   ├── conflict_resolver.py # Alternative slot finder
│   │   └── campaign_service.py  # Outbound campaign + Twilio
│   ├── agents/
│   │   ├── tool_registry.py     # 7 Anthropic tool definitions
│   │   ├── tool_executor.py     # Dispatches tool calls to real DB logic
│   │   └── prompts.py           # System prompt templates (EN / HI / TA)
│   ├── memory/
│   │   ├── session_memory.py    # Short-term (per-call) in Redis, TTL 1h
│   │   ├── user_memory.py       # Long-term (cross-session) in Redis, TTL 30d
│   │   └── redis_store.py       # Async Redis JSON helpers
│   ├── models/
│   │   ├── schemas.py           # Pydantic v2 models
│   │   └── db_models.py         # SQLAlchemy ORM tables
│   ├── db/
│   │   ├── database.py          # Async engine + session factory
│   │   └── queries.py           # Typed async query helpers
│   ├── utils/
│   │   ├── latency_logger.py    # perf_counter per stage → Redis
│   │   └── audio_stream.py      # PCM helpers, barge-in detector, buffer
│   └── workers/
│       ├── queue.py             # Celery app factory
│       └── campaign_worker.py   # Async campaign runner + Celery task
├── frontend/src/
│   ├── components/
│   │   ├── VoiceUI.tsx          # Real-time voice panel
│   │   └── AppointmentUI.tsx    # Appointments dashboard
│   ├── hooks/useVoiceStream.ts  # Mic capture + VAD + WS + TTS playback
│   ├── services/
│   │   ├── websocket.ts         # Typed WS client
│   │   └── api.ts               # Axios REST client
│   └── App.tsx                  # Root layout + campaign launcher
├── infra/
│   ├── docker-compose.yml
│   ├── redis.conf
│   └── nginx.conf
├── docs/
│   ├── architecture.svg
│   ├── latency_breakdown.md
│   └── memory_design.md
└── tests/
    ├── test_agent.py
    └── test_scheduler.py
```

---

## Component Breakdown

### Voice WebSocket Pipeline (`routes/voice.py`)

The WebSocket endpoint at `/api/voice/ws/{session_id}` handles the full bidirectional audio pipeline:

```
Client → [session_start] → resolve patient → greeting TTS
Client → [audio_chunk]  → accumulate PCM
Client → [utterance_end] → STT → LLM Agent → TTS stream → client
                            ↑ barge-in cancels TTS at any point
```

**Protocol** (JSON messages):

| Direction | Type | Payload |
|-----------|------|---------|
| C→S | `session_start` | `{phone, language}` |
| C→S | `audio_chunk` | `{data: base64_pcm}` |
| C→S | `utterance_end` | `{}` |
| C→S | `barge_in` | `{}` |
| S→C | `transcript` | `{text, final}` |
| S→C | `agent_text` | `{text}` |
| S→C | `agent_audio` | `{data: base64_mp3, done}` |
| S→C | `latency` | `{stt_ms, llm_ms, tts_ms, total_ms}` |

### LLM Agent (`services/llm_agent.py`)

Uses Claude claude-opus-4-5 with a **tool-calling while-loop** (max 5 iterations):

```python
while loop_count < MAX_LOOPS:
    response = await client.messages.create(model=..., tools=TOOLS, messages=...)
    if no tool_calls → return response text
    execute tools → append results → loop again
```

**Reasoning traces** are visible via `structlog` JSON logs:
```
{"event": "tool_call", "tool": "check_available_slots", "input": {...}}
{"event": "tool_result", "tool": "check_available_slots", "result": "..."}
{"event": "agent_response", "llm_ms": 183.2, "response_preview": "I found..."}
```

---

## Memory Design

See [`docs/memory_design.md`](docs/memory_design.md) for full details.

### Short-term (Session)
- **Key**: `session:{session_id}` · **TTL**: 1 hour
- Stores: last 20 conversation turns, detected language, pending action, patient_id
- Injected as the `messages` array in Claude API calls

### Long-term (User)
- **Key**: `user:{patient_id}` · **TTL**: 30 days
- Stores: preferred language, last doctor, 5 most recent appointments, agent notes
- Injected as a snippet in the **system prompt** (not conversation history)

```python
# System prompt receives:
"Preferred language: hi
Last consulted doctor ID: <uuid>
Most recent appointment: 2025-07-10T11:00 with Dr. Ramesh Iyer — status: completed"
```

---

## Latency Breakdown

See [`docs/latency_breakdown.md`](docs/latency_breakdown.md) for full analysis.

| Stage | Typical | p95 |
|-------|---------|-----|
| STT (Deepgram Nova-2) | 75–90 ms | 130 ms |
| LLM (Claude claude-opus-4-5, no tools) | 160–210 ms | 340 ms |
| TTS first chunk (ElevenLabs stream) | 110–160 ms | 240 ms |
| **Total** | **345–460 ms** | 710 ms |

**Key optimisations**: streaming STT/TTS, short `max_tokens=512`, client-side VAD (no round-trip for silence detection), Redis connection pooling.

Latency is measured with `time.perf_counter()` at each stage boundary, stored in Redis, and pushed to the browser as a `latency` WebSocket message after every turn.

---

## Tool-Calling & Agent Reasoning

Seven tools are registered with the Anthropic tools API:

| Tool | Purpose |
|------|---------|
| `check_available_slots` | Find free doctor slots (filters past times, conflict checks) |
| `book_appointment` | Create booking (validates future slot, checks double-booking) |
| `reschedule_appointment` | Move existing booking to new slot |
| `cancel_appointment` | Mark appointment cancelled |
| `get_patient_appointments` | Fetch patient's appointment history |
| `lookup_patient` | Identify caller by phone/name |
| `register_patient` | Create new patient profile |

**Tool execution is real** — every call hits PostgreSQL via `tool_executor.py`. No hardcoded responses.

---

## Multilingual Support

Detection pipeline (in order of priority):

1. **lingua** (`LanguageDetectorBuilder` with EN/HI/TA) — handles code-mixed text
2. **langdetect** fallback
3. **Unicode block heuristic** — Devanagari (U+0900–U+097F) → Hindi, Tamil (U+0B80–U+0BFF) → Tamil
4. Default: English

Language preference persists in `UserMemory` and is picked up automatically on the next call.

TTS voices:
- English → ElevenLabs `21m00Tcm4TlvDq8ikWAM`
- Hindi → ElevenLabs `pNInz6obpgDQGcFmaJgB`
- Tamil → ElevenLabs `onwK4e9ZLuTAKqWW03F9`

---

## Outbound Campaign Mode

1. `POST /api/campaigns/` with `campaign_type` + `patient_ids`
2. `CampaignService.create()` stores campaign in Redis
3. Celery task (`campaign_worker.py`) iterates patients:
   - Loads preferred language from `UserMemory`
   - Calls `CampaignService.initiate_call()` → Twilio outbound call
   - Twilio hits `/api/voice/outbound-twiml` → returns TwiML with our WS URL
   - Twilio connects the call → our WS agent takes over naturally
4. Stats (sent/failed/pending) tracked in Redis per campaign

Campaign types: `reminder`, `followup`, `reschedule`

---

## Conflict Resolution

`ConflictResolver.find_alternatives()`:
1. Fetches doctor's `available_slots` from DB
2. Filters to future slots within ±3 days of the requested time
3. For each candidate, calls `slot_is_taken()` (queries non-cancelled appointments)
4. Returns up to 3 free alternatives
5. Agent presents these naturally: *"That slot is taken — Dr. Iyer has openings at 11 AM or 2 PM tomorrow."*

---

## Barge-In Handling

**Server-side** (`audio_stream.py`, `BargeInDetector`):
- RMS energy computed per 20 ms PCM chunk
- If 3 consecutive chunks exceed threshold during TTS playback → barge-in event
- WebSocket handler cancels the `asyncio.Task` running TTS streaming
- New utterance processed immediately

**Client-side** (`useVoiceStream.ts`):
- `ScriptProcessorNode` computes RMS per chunk
- If RMS > `SILENCE_THRESHOLD` while `ttsSourceRef` is active → stops TTS AudioBufferSourceNode + sends `barge_in` WS message

---

## Horizontal Scalability

All session state lives in Redis (not in-process), so backend pods are **stateless**:

```
Users → Load Balancer → [Pod A | Pod B | Pod C] → Redis (shared state)
                                                 → PostgreSQL
                                                 → Celery workers
```

WebSocket connections need **sticky sessions** (Nginx `ip_hash`) only for the connection lifetime — not for data. Redis pub/sub can fan out real-time events if needed.

---

## Tradeoffs & Known Limitations

| Area | Decision | Tradeoff |
|------|----------|----------|
| **STT streaming** | Deepgram Nova-2 streaming | Requires WebSocket; REST fallback for short clips |
| **LLM** | Claude claude-opus-4-5, `max_tokens=512` | May truncate complex multi-step responses |
| **TTS** | ElevenLabs multilingual v2 | Indian language quality varies; Hindi better than Tamil |
| **Memory** | Redis only (no vector DB) | Semantic retrieval over long transcripts not supported |
| **Audio transport** | base64 PCM over JSON WS | ~33% overhead vs binary WS; simpler to debug |
| **Conflict resolution** | Window-based ±3 days | Doesn't optimise for patient travel time or doctor preference |
| **Language detection** | Heuristic + library stack | Code-mixed sentences (Hinglish) may mis-classify |
| **Twilio** | Optional — simulation mode without credentials | Full outbound requires paid Twilio account |

### Known Limitations

- ElevenLabs Tamil voice has limited vocabulary coverage for medical terms
- LLM latency spikes on multi-tool turns (each tool call ≈ +150 ms)
- No WebRTC DTMF support (browser-only, not phone keypad)
- Campaign worker uses `patient_id` as phone proxy in demo mode — production needs DB lookup

---

## API Reference

### WebSocket
`ws://localhost:8000/api/voice/ws/{session_id}`

### REST Endpoints

```
POST   /api/appointments/                    Create appointment
GET    /api/appointments/patient/{id}        List patient appointments
PATCH  /api/appointments/{id}               Reschedule
DELETE /api/appointments/{id}               Cancel

POST   /api/campaigns/                       Launch campaign
GET    /api/campaigns/{id}/status            Campaign stats

GET    /health                               Health check
GET    /docs                                 Swagger UI
```

---

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `ANTHROPIC_API_KEY` | ✓ | Claude API key |
| `DEEPGRAM_API_KEY` | ✓ | Deepgram STT |
| `ELEVENLABS_API_KEY` | ✓ | ElevenLabs TTS |
| `DATABASE_URL` | ✓ | PostgreSQL async URL |
| `REDIS_URL` | ✓ | Redis connection |
| `TWILIO_*` | Optional | Outbound calls |
| `SESSION_TTL` | — | Default 3600s |
| `USER_MEMORY_TTL` | — | Default 30 days |
