"""Pipeline B (unified speech-to-speech): Amazon Nova 2.5 Sonic on Amazon Bedrock.

Nova Sonic uses InvokeModelWithBidirectionalStream, an HTTP/2 bidirectional event stream.
boto3 deliberately hides this operation ("requires h2 which is currently unsupported in
Python"), so this module uses the AWS SDK for Python for Bedrock Runtime
(aws-sdk-bedrock-runtime) with the AWS CRT HTTP transport, which supports HTTP/2.

Event sequence sent: sessionStart -> promptStart -> system prompt (TEXT) -> audio
contentStart (USER) -> audioInput chunks (real time) -> audio contentEnd -> promptEnd
-> sessionEnd.

Event sequence received: completionStart -> ASR transcript (role USER) -> assistant text
(SPECULATIVE) -> audioOutput chunks -> assistant text (FINAL) -> usageEvent -> completionEnd.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
import uuid
from typing import Optional

from aws_sdk_bedrock_runtime.aio.client import AsyncBedrockRuntimeClient, AsyncBedrockRuntimeConfig
from aws_sdk_bedrock_runtime.models import (
    BidirectionalInputPayloadPart,
    InvokeModelWithBidirectionalStreamInputChunk,
    InvokeModelWithBidirectionalStreamOperationInput,
)
from smithy_http.aio.crt import AWSCRTHTTPClient

from src import audio_utils
from src.config import PRICES, SETTINGS, SYSTEM_PROMPT, frozen_credentials, refresh_sdk_credentials
from src.metrics import PIPELINE_B, CallMetrics

_client: Optional[AsyncBedrockRuntimeClient] = None
_client_key: Optional[tuple] = None


async def get_client() -> AsyncBedrockRuntimeClient:
    global _client, _client_key
    refresh_sdk_credentials()
    frozen = frozen_credentials()
    if _client is None or (frozen is not None and (frozen.access_key, frozen.token) != _client_key):
        _client_key = (frozen.access_key, frozen.token) if frozen is not None else None
        kwargs = {}
        if frozen is not None:
            # Pass boto3-resolved credentials explicitly: the SDK default chain cannot
            # read `aws login` sessions.
            kwargs = {
                "aws_access_key_id": frozen.access_key,
                "aws_secret_access_key": frozen.secret_key,
            }
            if frozen.token:
                kwargs["aws_session_token"] = frozen.token
        config = await AsyncBedrockRuntimeConfig.resolve(
            region=SETTINGS.region,
            transport=AWSCRTHTTPClient(),  # HTTP/2 is required for bidirectional streaming
            **kwargs,
        )
        _client = AsyncBedrockRuntimeClient(config=config)
    return _client


def _ms(later: Optional[float], earlier: Optional[float]) -> Optional[float]:
    if later is None or earlier is None:
        return None
    return round((later - earlier) * 1000, 1)


class NovaSonicTurn:
    def __init__(self, client: AsyncBedrockRuntimeClient) -> None:
        self.client = client
        self.prompt_name = str(uuid.uuid4())
        self.system_content_name = str(uuid.uuid4())
        self.audio_content_name = str(uuid.uuid4())
        self.stream = None  # type: ignore[assignment]  # set in start()
        self.marks: dict = {}
        self.audio_out = bytearray()
        self.user_text: list[str] = []
        self.assistant_segments: list = []  # [contentId, text, time, interrupted]
        self.interruptions = 0
        self.usage_total: dict = {}
        self.roles: dict[str, str] = {}
        self.stages: dict[str, str] = {}
        self.done = asyncio.Event()
        self.error: str = ""

    async def send(self, event: dict) -> None:
        assert self.stream is not None
        chunk = InvokeModelWithBidirectionalStreamInputChunk(
            value=BidirectionalInputPayloadPart(bytes_=json.dumps(event).encode("utf-8"))
        )
        await self.stream.input_stream.send(chunk)

    async def start(self) -> None:
        self.stream = await self.client.invoke_model_with_bidirectional_stream(
            InvokeModelWithBidirectionalStreamOperationInput(model_id=SETTINGS.nova_sonic_model_id)
        )
        await self.send(
            {
                "event": {
                    "sessionStart": {
                        "inferenceConfiguration": {"maxTokens": SETTINGS.max_tokens, "topP": 0.9, "temperature": 0.7},
                        "turnDetectionConfiguration": {"endpointingSensitivity": SETTINGS.nova_endpointing},
                    }
                }
            }
        )
        await self.send(
            {
                "event": {
                    "promptStart": {
                        "promptName": self.prompt_name,
                        "textOutputConfiguration": {"mediaType": "text/plain"},
                        "audioOutputConfiguration": {
                            "mediaType": "audio/lpcm",
                            "sampleRateHertz": SETTINGS.nova_output_sample_rate,
                            "sampleSizeBits": 16,
                            "channelCount": 1,
                            "voiceId": SETTINGS.nova_voice_id,
                            "encoding": "base64",
                            "audioType": "SPEECH",
                        },
                    }
                }
            }
        )
        await self.send(
            {
                "event": {
                    "contentStart": {
                        "promptName": self.prompt_name,
                        "contentName": self.system_content_name,
                        "type": "TEXT",
                        "interactive": False,
                        "role": "SYSTEM",
                        "textInputConfiguration": {"mediaType": "text/plain"},
                    }
                }
            }
        )
        await self.send(
            {
                "event": {
                    "textInput": {
                        "promptName": self.prompt_name,
                        "contentName": self.system_content_name,
                        "content": SYSTEM_PROMPT,
                    }
                }
            }
        )
        await self.send(
            {"event": {"contentEnd": {"promptName": self.prompt_name, "contentName": self.system_content_name}}}
        )
        await self.send(
            {
                "event": {
                    "contentStart": {
                        "promptName": self.prompt_name,
                        "contentName": self.audio_content_name,
                        "type": "AUDIO",
                        "interactive": True,
                        "role": "USER",
                        "audioInputConfiguration": {
                            "mediaType": "audio/lpcm",
                            "sampleRateHertz": SETTINGS.input_sample_rate,
                            "sampleSizeBits": 16,
                            "channelCount": 1,
                            "audioType": "SPEECH",
                            "encoding": "base64",
                        },
                    }
                }
            }
        )

    async def send_audio(self, pcm: bytes, speech_end_ms: float) -> None:
        size = audio_utils.chunk_bytes(SETTINGS.input_sample_rate, SETTINGS.chunk_ms)
        payload = pcm + audio_utils.silence(SETTINGS.trailing_silence_ms, SETTINGS.input_sample_rate)
        speech_end_byte = int(speech_end_ms / 1000 * SETTINGS.input_sample_rate) * 2
        start = time.perf_counter()
        self.marks["stream_start"] = start
        for index, offset in enumerate(range(0, len(payload), size)):
            delay = start + index * SETTINGS.chunk_ms / 1000 - time.perf_counter()
            if delay > 0:
                await asyncio.sleep(delay)
            chunk = payload[offset : offset + size]
            await self.send(
                {
                    "event": {
                        "audioInput": {
                            "promptName": self.prompt_name,
                            "contentName": self.audio_content_name,
                            "content": base64.b64encode(chunk).decode("ascii"),
                        }
                    }
                }
            )
            if "speech_end" not in self.marks and offset + len(chunk) >= speech_end_byte:
                self.marks["speech_end"] = time.perf_counter()
        self.marks.setdefault("speech_end", time.perf_counter())
        await self.send(
            {"event": {"contentEnd": {"promptName": self.prompt_name, "contentName": self.audio_content_name}}}
        )

    async def end(self) -> None:
        await self.send({"event": {"promptEnd": {"promptName": self.prompt_name}}})
        await self.send({"event": {"sessionEnd": {}}})
        assert self.stream is not None
        await self.stream.input_stream.close()

    async def receive(self) -> None:
        try:
            assert self.stream is not None
            _, output_stream = await self.stream.await_output()
            while True:
                result = await output_stream.receive()
                if result is None:
                    break
                raw = getattr(result, "value", None)
                data = getattr(raw, "bytes_", None) if raw is not None else None
                if not data:
                    # Modeled stream errors arrive as exception variants.
                    if raw is not None and type(raw).__name__ != "BidirectionalOutputPayloadPart":
                        self.error = f"Nova Sonic stream error: {type(raw).__name__}"
                        break
                    continue
                self._handle(json.loads(data.decode("utf-8")).get("event", {}))
                if self.done.is_set():
                    break
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
        finally:
            self.done.set()

    def _handle(self, event: dict) -> None:
        now = time.perf_counter()
        if "contentStart" in event:
            cs = event["contentStart"]
            cid = cs.get("contentId", "")
            self.roles[cid] = cs.get("role", "")
            extra = cs.get("additionalModelFields")
            if extra:
                try:
                    self.stages[cid] = json.loads(extra).get("generationStage", "")
                except json.JSONDecodeError:
                    pass
        elif "textOutput" in event:
            to = event["textOutput"]
            cid = to.get("contentId", "")
            role = to.get("role") or self.roles.get(cid, "")
            if role == "USER":
                # Nova 2.5 Sonic can emit the caller transcript in several segments, some
                # while the caller is still talking, so keep the time of the last segment.
                self.user_text.append(to.get("content", ""))
                self.marks["asr_final"] = now
            elif role == "ASSISTANT" and self.stages.get(cid, "SPECULATIVE") == "SPECULATIVE":
                self.assistant_segments.append([cid, to.get("content", ""), now, False])
        elif "audioOutput" in event:
            audio = base64.b64decode(event["audioOutput"]["content"])
            if audio:
                self.marks.setdefault("first_audio", now)
                self.marks["last_audio"] = now
                self.audio_out.extend(audio)
        elif "usageEvent" in event:
            self.usage_total = event["usageEvent"].get("details", {}).get("total", {}) or self.usage_total
            usage = event["usageEvent"]
            self.usage_total.setdefault("totalInputTokens", usage.get("totalInputTokens"))
            self.usage_total.setdefault("totalOutputTokens", usage.get("totalOutputTokens"))
        elif "contentEnd" in event:
            ce = event["contentEnd"]
            if ce.get("stopReason") == "INTERRUPTED":
                # The caller kept talking (a pause inside the utterance), so Nova Sonic
                # cancelled the reply it had started. Drop that reply's text.
                for seg in self.assistant_segments:
                    if seg[0] == ce.get("contentId", ""):
                        seg[3] = True
                self.interruptions += 1
            if ce.get("type") == "AUDIO" and ce.get("stopReason") == "END_TURN" and "first_audio" in self.marks:
                # Nova 2.5 Sonic keeps the session open for the next turn, so it does not
                # send completionEnd until the session is closed. The assistant audio
                # contentEnd with stopReason END_TURN marks the end of the reply.
                self.marks["turn_end"] = now
                self.done.set()
        elif "completionEnd" in event:
            self.marks["completion_end"] = now
            self.done.set()


def _usage_cost(total: dict) -> tuple[Optional[int], Optional[int], Optional[float]]:
    if not total:
        return None, None, None
    inp = total.get("input", {}) or {}
    out = total.get("output", {}) or {}
    speech_in = inp.get("speechTokens", 0) or 0
    text_in = inp.get("textTokens", 0) or 0
    speech_out = out.get("speechTokens", 0) or 0
    text_out = out.get("textTokens", 0) or 0
    cost = (
        speech_in * PRICES["nova_speech_input_per_token"]
        + text_in * PRICES["nova_text_input_per_token"]
        + speech_out * PRICES["nova_speech_output_per_token"]
        + text_out * PRICES["nova_text_output_per_token"]
    )
    input_tokens = total.get("totalInputTokens") or (speech_in + text_in)
    output_tokens = total.get("totalOutputTokens") or (speech_out + text_out)
    return input_tokens, output_tokens, round(cost, 6)


async def run_call(call: dict, wav_path) -> tuple[CallMetrics, bytes, int]:
    pcm, sample_rate = audio_utils.read_wav(wav_path)
    _, speech_end_ms = audio_utils.speech_bounds_ms(pcm, sample_rate)
    metrics = CallMetrics(
        call_id=call["id"],
        pipeline=PIPELINE_B,
        domain=call.get("domain", ""),
        complexity=call.get("complexity", ""),
        input_audio_ms=round(audio_utils.duration_ms(pcm, sample_rate), 1),
    )
    turn: Optional[NovaSonicTurn] = None
    try:
        client = await get_client()
        turn = NovaSonicTurn(client)
        await turn.start()
        receiver = asyncio.create_task(turn.receive())
        await turn.send_audio(pcm, speech_end_ms)
        try:
            await asyncio.wait_for(turn.done.wait(), timeout=30)
        except asyncio.TimeoutError:
            turn.error = turn.error or "Timed out waiting for Nova Sonic to finish the turn"
        try:
            await turn.end()
        finally:
            # Give the receiver a moment to drain and exit on its own, so the HTTP/2
            # stream is not cancelled mid-read (which prints CRT cleanup errors).
            try:
                await asyncio.wait_for(asyncio.shield(receiver), timeout=5)
            except Exception:
                receiver.cancel()
            await asyncio.gather(receiver, return_exceptions=True)

        if turn.error:
            metrics.error = turn.error
        elif "first_audio" not in turn.marks:
            metrics.error = "Nova Sonic returned no audio"

        t0 = turn.marks.get("speech_end")
        metrics.transcript = " ".join(t.strip() for t in turn.user_text).strip()
        kept = [seg for seg in turn.assistant_segments if not seg[3]]
        metrics.response_text = " ".join(seg[1].strip() for seg in kept).strip()
        metrics.sonic_asr_final_ms = _ms(turn.marks.get("asr_final"), t0)
        metrics.sonic_first_text_ms = _ms(kept[0][2] if kept else None, t0)
        metrics.e2e_first_audio_ms = _ms(turn.marks.get("first_audio"), t0)
        metrics.e2e_total_ms = _ms(turn.marks.get("last_audio"), t0)
        metrics.input_tokens, metrics.output_tokens, metrics.estimated_cost_usd = _usage_cost(turn.usage_total)
        metrics.extra = {
            "model_id": SETTINGS.nova_sonic_model_id,
            "endpointing": SETTINGS.nova_endpointing,
            "usage_total": turn.usage_total,
            "interrupted_replies": turn.interruptions,
            "user_transcript_segments": len(turn.user_text),
        }
    except Exception as exc:
        metrics.error = f"{type(exc).__name__}: {exc}"
    audio = bytes(turn.audio_out) if turn else b""
    return metrics, audio, SETTINGS.nova_output_sample_rate
