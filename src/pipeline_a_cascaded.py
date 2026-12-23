"""Pipeline A (cascaded): Amazon Transcribe Streaming -> Amazon Ergo (ConverseStream) -> Amazon Polly.

Timeline for one call (all times from time.perf_counter):

    first audio sent        caller stops speaking (t0)          final transcript
    |-----------------------|-----------------------------------|
                            |  stt_final_ms                     |
                            |        Ergo request -> first token (llm_ttft_ms) -> full text
                            |        Polly request (first sentence) -> first audio byte (tts_ttfb_ms)
                            |                                   first agent audio = e2e_first_audio_ms

The caller audio is streamed in real time (32 ms chunks), followed by trailing silence,
exactly as Pipeline B receives it. As soon as Transcribe returns the final transcript for
the utterance, it goes to Amazon Ergo. Polly starts on the first complete sentence of
Ergo's streamed answer (sentence-level pipelining), which is how production cascaded
voice agents hide TTS latency.
"""

from __future__ import annotations

import asyncio
import re
import time
from typing import Optional

import boto3
from amazon_transcribe.client import TranscribeStreamingClient
from amazon_transcribe.handlers import TranscriptResultStreamHandler
from amazon_transcribe.model import TranscriptEvent

from src import audio_utils
from src.config import PRICES, SETTINGS, SYSTEM_PROMPT
from src.metrics import PIPELINE_A, CallMetrics

_SENTENCE_END = re.compile(r"[.!?](\s|$)")


class _TranscriptCollector(TranscriptResultStreamHandler):
    def __init__(self, output_stream, final_ready: asyncio.Event) -> None:
        super().__init__(output_stream)
        self.final_ready = final_ready
        self.first_partial_at: Optional[float] = None
        self.final_at: Optional[float] = None
        self.segments: list[str] = []

    async def handle_transcript_event(self, transcript_event: TranscriptEvent) -> None:
        now = time.perf_counter()
        for result in transcript_event.transcript.results:
            text = result.alternatives[0].transcript if result.alternatives else ""
            if not text.strip():
                continue
            if self.first_partial_at is None:
                self.first_partial_at = now
            if not result.is_partial:
                self.segments.append(text.strip())
                self.final_at = now
                self.final_ready.set()


async def _stream_audio_realtime(stream, pcm: bytes, speech_end_ms: float, marks: dict) -> None:
    """Send audio in real time, record when streaming starts and when speech ends."""
    size = audio_utils.chunk_bytes(SETTINGS.input_sample_rate, SETTINGS.chunk_ms)
    payload = pcm + audio_utils.silence(SETTINGS.trailing_silence_ms, SETTINGS.input_sample_rate)
    speech_end_byte = int(speech_end_ms / 1000 * SETTINGS.input_sample_rate) * 2
    start = time.perf_counter()
    marks["stream_start"] = start
    for index, offset in enumerate(range(0, len(payload), size)):
        target = start + index * SETTINGS.chunk_ms / 1000
        delay = target - time.perf_counter()
        if delay > 0:
            await asyncio.sleep(delay)
        chunk = payload[offset : offset + size]
        await stream.input_stream.send_audio_event(audio_chunk=chunk)
        if "speech_end" not in marks and offset + len(chunk) >= speech_end_byte:
            marks["speech_end"] = time.perf_counter()
    await stream.input_stream.end_stream()
    marks.setdefault("speech_end", time.perf_counter())


def _ergo_stream(bedrock, transcript: str, on_sentence) -> dict:
    """Call Amazon Ergo with ConverseStream. Runs in a worker thread (boto3 is synchronous)."""
    t_request = time.perf_counter()
    response = bedrock.converse_stream(
        modelId=SETTINGS.ergo_model_id,  # us.amazon.ergo-1.0
        system=[{"text": SYSTEM_PROMPT}],
        messages=[{"role": "user", "content": [{"text": transcript}]}],
        # Amazon Ergo rejects the temperature field, so only maxTokens is sent.
        inferenceConfig={"maxTokens": SETTINGS.max_tokens},
    )
    t_first: Optional[float] = None
    text = ""
    sentence_sent = False
    usage: dict = {}
    stop_reason = ""
    for event in response["stream"]:
        if "contentBlockDelta" in event:
            delta = event["contentBlockDelta"].get("delta", {})
            piece = delta.get("text")
            if piece:
                if t_first is None:
                    t_first = time.perf_counter()
                text += piece
                boundary = _SENTENCE_END.search(text)
                if not sentence_sent and boundary:
                    sentence_sent = True
                    # Send only up to the end of the first sentence. A streamed chunk can
                    # carry the start of the next sentence too.
                    on_sentence(text[: boundary.end()].strip())
        elif "messageStop" in event:
            stop_reason = event["messageStop"].get("stopReason", "")
        elif "metadata" in event:
            usage = event["metadata"].get("usage", {})
    t_done = time.perf_counter()
    if not sentence_sent and text.strip():
        on_sentence(text.strip())
    return {
        "t_request": t_request,
        "t_first": t_first,
        "t_done": t_done,
        "text": text.strip(),
        "usage": usage,
        "stop_reason": stop_reason,
    }


def _polly_stream(polly, text: str, marks: dict) -> bytes:
    """Synthesize with Amazon Polly and timestamp the first and last audio bytes."""
    # Keep the first Polly request time; the remainder request must not overwrite it.
    marks.setdefault("tts_request", time.perf_counter())
    response = polly.synthesize_speech(
        Engine=SETTINGS.polly_engine,
        VoiceId=SETTINGS.polly_agent_voice,
        OutputFormat="pcm",
        SampleRate=str(SETTINGS.input_sample_rate),
        Text=text,
        TextType="text",
    )
    audio = bytearray()
    stream = response["AudioStream"]
    while True:
        chunk = stream.read(1024)
        if not chunk:
            break
        if "tts_first_byte" not in marks:
            marks["tts_first_byte"] = time.perf_counter()
        audio.extend(chunk)
    marks["tts_last_byte"] = time.perf_counter()
    return bytes(audio)


def _ms(later: Optional[float], earlier: Optional[float]) -> Optional[float]:
    if later is None or earlier is None:
        return None
    return round((later - earlier) * 1000, 1)


async def run_call(call: dict, wav_path, session: Optional[boto3.Session] = None) -> tuple[CallMetrics, bytes]:
    session = session or boto3.Session(region_name=SETTINGS.region)
    bedrock = session.client("bedrock-runtime")
    polly = session.client("polly")
    pcm, sample_rate = audio_utils.read_wav(wav_path)
    _, speech_end_ms = audio_utils.speech_bounds_ms(pcm, sample_rate)
    metrics = CallMetrics(
        call_id=call["id"],
        pipeline=PIPELINE_A,
        domain=call.get("domain", ""),
        complexity=call.get("complexity", ""),
        input_audio_ms=round(audio_utils.duration_ms(pcm, sample_rate), 1),
    )
    marks: dict = {}
    polly_audio = bytearray()
    polly_chars = 0
    loop = asyncio.get_running_loop()
    polly_tasks: list = []
    spoken: list[str] = []
    polly_texts: list[str] = []

    async def speak(text: str) -> None:
        nonlocal polly_chars
        polly_chars += len(text)
        audio = await asyncio.to_thread(_polly_stream, polly, text, marks)
        polly_audio.extend(audio)

    def on_sentence(sentence: str) -> None:
        # Called from the Ergo worker thread when the first sentence is complete.
        spoken.append(sentence)
        polly_texts.append(sentence)
        polly_tasks.append(asyncio.run_coroutine_threadsafe(speak(sentence), loop))

    try:
        client = TranscribeStreamingClient(region=SETTINGS.region)
        stream = await client.start_stream_transcription(
            language_code="en-US",
            media_sample_rate_hz=SETTINGS.input_sample_rate,
            media_encoding="pcm",
        )
        final_ready = asyncio.Event()
        collector = _TranscriptCollector(stream.output_stream, final_ready)
        sender = asyncio.create_task(_stream_audio_realtime(stream, pcm, speech_end_ms, marks))
        handler = asyncio.create_task(collector.handle_events())

        # Wait for the final transcript, but never longer than the audio plus a grace period.
        timeout = audio_utils.duration_ms(pcm, sample_rate) / 1000 + SETTINGS.trailing_silence_ms / 1000 + 10
        try:
            await asyncio.wait_for(final_ready.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            pass
        # Do not wait for the sender here: it keeps streaming the trailing silence in real
        # time, and the output handler only finishes once the stream closes. Waiting for
        # either delayed the Ergo request by up to trailing_silence_ms.

        transcript = " ".join(collector.segments).strip()
        metrics.transcript = transcript
        if not transcript:
            metrics.error = "Transcribe returned no final transcript"
            return metrics, b""

        ergo = await asyncio.to_thread(_ergo_stream, bedrock, transcript, on_sentence)
        # Speak any remaining text after the first sentence as a second Polly request.
        # If Ergo finished before a sentence boundary arrived, the callback already spoke
        # the full text. Otherwise speak whatever follows the first sentence.
        remainder = ""
        if spoken and ergo["text"].startswith(spoken[0]):
            remainder = ergo["text"][len(spoken[0]) :].strip()
        if remainder:
            polly_texts.append(remainder)
            polly_tasks.append(asyncio.ensure_future(speak(remainder)))
        await sender
        try:
            await asyncio.wait_for(handler, timeout=10)
        except asyncio.TimeoutError:
            handler.cancel()
        for task in polly_tasks:
            if isinstance(task, asyncio.Future):
                await task
            else:  # concurrent.futures.Future returned by run_coroutine_threadsafe
                await asyncio.wrap_future(task)
        metrics.response_text = ergo["text"]

        t0 = marks.get("speech_end")
        metrics.stt_ttfb_ms = _ms(collector.first_partial_at, marks.get("stream_start"))
        metrics.stt_final_ms = _ms(collector.final_at, t0)
        metrics.llm_ttft_ms = _ms(ergo["t_first"], ergo["t_request"])
        metrics.llm_total_ms = _ms(ergo["t_done"], ergo["t_request"])
        metrics.tts_ttfb_ms = _ms(marks.get("tts_first_byte"), marks.get("tts_request"))
        metrics.tts_total_ms = _ms(marks.get("tts_last_byte"), marks.get("tts_request"))
        metrics.e2e_first_audio_ms = _ms(marks.get("tts_first_byte"), t0)
        metrics.e2e_total_ms = _ms(marks.get("tts_last_byte"), t0)

        usage = ergo["usage"]
        metrics.input_tokens = usage.get("inputTokens")
        metrics.output_tokens = usage.get("outputTokens")
        streamed_seconds = (metrics.input_audio_ms or 0) / 1000 + SETTINGS.trailing_silence_ms / 1000
        polly_rate = (
            PRICES["polly_generative_per_char"]
            if SETTINGS.polly_engine == "generative"
            else PRICES["polly_neural_per_char"]
        )
        metrics.estimated_cost_usd = round(
            streamed_seconds * PRICES["transcribe_streaming_per_second"]
            + (metrics.input_tokens or 0) * PRICES["ergo_input_per_token"]
            + (metrics.output_tokens or 0) * PRICES["ergo_output_per_token"]
            + polly_chars * polly_rate,
            6,
        )
        metrics.extra = {
            "polly_engine": SETTINGS.polly_engine,
            "polly_characters": polly_chars,
            "polly_requests": polly_texts,
            "streamed_audio_seconds": round(streamed_seconds, 2),
            "ergo_stop_reason": ergo["stop_reason"],
            "ergo_max_tokens": SETTINGS.max_tokens,
        }
        if not ergo["text"]:
            metrics.error = f"Amazon Ergo returned no answer text (stopReason={ergo['stop_reason']})"
        elif "tts_first_byte" not in marks:
            metrics.error = "Amazon Polly returned no audio"
    except Exception as exc:  # keep the benchmark going and record the failure
        metrics.error = f"{type(exc).__name__}: {exc}"
    return metrics, bytes(polly_audio)
