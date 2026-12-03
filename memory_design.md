# Memory Design

## Two-Level Architecture

```
┌──────────────────────────────────────────────────────────────┐
│                    REDIS (TTL-backed)                        │
│                                                              │
│  session:{id}          user:{patient_id}                     │
│  ┌──────────────┐      ┌─────────────────────────────────┐   │
│  │ Short-term   │      │ Long-term (cross-session)       │   │
│  │ TTL: 1 hour  │      │ TTL: 30 days                    │   │
│  │              │      │                                 │   │
│  │ turns[]      │      │ preferred_language              │   │
│  │ language     │      │ last_doctor_id                  │   │
│  │ patient_id   │      │ past_appointments[5]            │   │
│  │ pending_act  │      │ agent_notes                     │   │
│  └──────────────┘      └─────────────────────────────────┘   │
└──────────────────────────────────────────────────────────────┘
```

## Session Memory (Short-term)

**Key**: `session:{session_id}`  
**TTL**: 3600 seconds (1 hour, refreshed on every write)  
**Purpose**: Maintain coherent context within a single call

### Stored Fields

| Field | Type | Description |
|-------|------|-------------|
| `session_id` | str | Unique per WebSocket connection |
| `patient_id` | str? | Resolved once patient is identified |
| `language` | enum | Detected/confirmed language for this call |
| `turns` | list[Turn] | Last 20 conversation turns (role + content) |
| `pending_action` | dict? | Partially-confirmed booking awaiting confirmation |
| `call_direction` | enum | `inbound` or `outbound` |
| `started_at` | datetime | Call start time |

### How Turns Are Injected Into Claude

```python
# From session_memory.py
async def get_turns_for_prompt(self) -> list[dict[str, str]]:
    ctx = await self.load()
    return [{"role": t.role, "content": t.content} for t in ctx.turns]
```

These are passed directly as the `messages` array in the Anthropic API call — no summarisation needed for short sessions (≤20 turns = ~3,000 tokens max).

---

## User Memory (Long-term)

**Key**: `user:{patient_id}`  
**TTL**: 2,592,000 seconds (30 days, refreshed on every update)  
**Purpose**: Cross-session personalisation and history

### What's Stored

```json
{
  "patient_id": "uuid",
  "preferred_language": "hi",
  "last_doctor_id": "uuid",
  "past_appointments": [
    {
      "appointment_id": "uuid",
      "doctor_name": "Dr. Ramesh Iyer",
      "slot": "2025-07-10T11:00:00+05:30",
      "status": "completed"
    }
  ],
  "notes": "Prefers morning slots. Has hypertension.",
  "updated_at": "2025-07-10T12:00:00Z"
}
```

### How It's Injected

```python
# From user_memory.py
async def to_prompt_snippet(self) -> str:
    # Returns: "Preferred language: hi\nLast consulted doctor ID: ...\nMost recent appointment: ..."
```

This snippet is embedded in the **system prompt** — not the conversation history — so it doesn't consume turn-level tokens or interfere with the dialogue flow.

---

## Why Redis (not a Vector DB)?

For this use case, **exact retrieval beats semantic search**:
- Patient history is structured (appointments, language, doctor preference)
- We need O(1) lookup by patient_id, not fuzzy similarity
- TTL management is trivial with Redis EXPIRE
- Redis Pub/Sub can be used for real-time campaign status updates

A vector store (Pinecone, Chroma) would be appropriate if we wanted to retrieve *unstructured* notes or transcripts semantically — a natural next step.

---

## Horizontal Scaling Considerations

Since all state lives in Redis (not in-process), the FastAPI/WebSocket workers are **stateless**:

```
Browser → Nginx (sticky WebSocket) → Any backend pod → Redis ← All pods share state
```

Session affinity is needed only for the WebSocket connection itself (handled by Nginx `ip_hash`). All other reads/writes go through Redis.
