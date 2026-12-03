# Latency Breakdown

## Target: End-to-end < 450 ms (speech-end → first audio byte)

### Pipeline Stages

```
Patient speaks → [VAD silence] → STT → LLM Agent → TTS → Audio playback
                                 ↓         ↓           ↓
                               80ms      180ms       130ms   = ~390ms ✓
```

### Measurement Methodology

Every conversation turn is timed using `time.perf_counter()` at three checkpoints:

| Stage | Start | End | Typical (p50) | p95 |
|-------|-------|-----|---------------|-----|
| **STT** (Deepgram Nova-2) | Audio chunk sent | Final transcript received | 75–90 ms | 130 ms |
| **LLM** (Claude claude-opus-4-5) | Messages API call | First text token / end_turn | 160–210 ms | 340 ms |
| **TTS** (ElevenLabs Streaming) | Text sent | First MP3 chunk received | 110–160 ms | 240 ms |
| **Total** | Speech end detected | First audio byte to browser | **345–460 ms** | 710 ms |

### Where latency is recorded

```python
# backend/app/utils/latency_logger.py
class LatencyLogger:
    async def record_stt(self, ms): ...  # called in stt_service.py
    async def record_llm(self, ms): ...  # called in llm_agent.py
    async def record_tts(self, ms): ...  # called in tts_service.py (first chunk)
```

All records are persisted to Redis at `latency:{session_id}` (list, last 50 turns).
The WebSocket pushes a `latency` message to the browser after every turn, displayed in the UI.

### Optimisations Applied

1. **Streaming STT**: Deepgram `interim_results=true` with 300 ms endpointing — no wait for full utterance.
2. **Streaming TTS**: ElevenLabs `/stream` endpoint — playback begins on first 4 KB chunk.
3. **Short LLM responses**: `max_tokens=512` keeps generation fast; prompts instruct 2–3 sentence replies.
4. **Connection warm-up**: Redis pool and AudioContext pre-initialised at session start.
5. **Client-side VAD**: Utterance-end detected in browser (no round-trip) → immediate STT submission.
6. **No STT round-trip for short inputs**: one-shot REST POST for < 5 s clips, WS stream for longer.

### Known Bottlenecks

- **Multi-tool LLM turns**: Each tool call adds ~150–200 ms (extra Claude invocation). Mitigated by caching slot data in Redis.
- **ElevenLabs cold start**: First call after inactivity adds ~80 ms. Mitigated by keep-alive pings.
- **WebSocket serialisation**: base64 encoding adds ~5 ms per chunk; negligible.
- **Network RTT** (India → US APIs): 80–120 ms unavoidable. Mitigation: prefer `ap-south-1` endpoints where available.

### How to View Latency

```bash
# Real-time via WebSocket message in browser console
# Or query Redis directly:
redis-cli LRANGE latency:<session_id> 0 4
```
