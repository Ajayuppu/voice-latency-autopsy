"""Central configuration, loaded from environment variables (see .env written by scripts/deploy.sh)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (no extra dependency). Existing environment variables win."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(PROJECT_ROOT / ".env")


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    # Region and models
    region: str = _env("AWS_REGION", "us-east-1")
    # Amazon Ergo 1.0 is only available through cross-Region inference profiles.
    ergo_model_id: str = _env("ERGO_MODEL_ID", "us.amazon.ergo-1.0")
    # Amazon Nova 2.5 Sonic (launched Oct 5, 2026), in-Region in us-east-1.
    nova_sonic_model_id: str = _env("NOVA_SONIC_MODEL_ID", "amazon.nova-2-5-sonic")
    nova_endpointing: str = _env("NOVA_ENDPOINTING", "HIGH")  # HIGH | MEDIUM | LOW
    nova_voice_id: str = _env("NOVA_VOICE_ID", "tiffany")
    # Amazon Polly
    polly_engine: str = _env("POLLY_ENGINE", "neural")  # neural | generative
    polly_agent_voice: str = _env("POLLY_AGENT_VOICE", "Joanna")
    polly_caller_voice: str = _env("POLLY_CALLER_VOICE", "Matthew")
    # Audio
    input_sample_rate: int = 16000  # caller audio sent to Transcribe and Nova Sonic
    nova_output_sample_rate: int = 24000  # Nova Sonic speech output
    chunk_ms: int = 32  # streaming chunk size, paced in real time
    trailing_silence_ms: int = 2500  # silence streamed after the caller stops speaking
    # LLM
    max_tokens: int = int(_env("MAX_TOKENS", "200"))
    # Storage (from CloudFormation stack outputs)
    bucket: str = _env("RESULTS_BUCKET", "")
    kms_key_arn: str = _env("KMS_KEY_ARN", "")
    s3_prefix: str = _env("S3_PREFIX", "voice-latency-autopsy")
    # Paths
    prompts_path: Path = PROJECT_ROOT / "data" / "prompts_20_calls.json"
    audio_dir: Path = PROJECT_ROOT / "audio"
    results_dir: Path = PROJECT_ROOT / "results"


SETTINGS = Settings()

SYSTEM_PROMPT = (
    "You are a calm, friendly customer support voice agent for a clinic and a bank. "
    "Answer the caller's question in one to three short sentences, in plain spoken English. "
    "Do not use lists, markdown, or emojis. If you would need account details to help, "
    "ask one short clarifying question. Never invent account balances, dates, or policies."
)

# us-east-1 on-demand list prices (AWS Price List API, checked Dec 2026). Update if prices change.
PRICES = {
    "transcribe_streaming_per_second": 0.0001667,
    "ergo_input_per_token": 1.10 / 1_000_000,  # US Geo cross-Region inference
    "ergo_output_per_token": 3.30 / 1_000_000,
    "polly_neural_per_char": 16.0 / 1_000_000,
    "polly_generative_per_char": 30.0 / 1_000_000,
    "nova_speech_input_per_token": 3.00 / 1_000_000,
    "nova_speech_output_per_token": 12.00 / 1_000_000,
    "nova_text_input_per_token": 0.33 / 1_000_000,
    "nova_text_output_per_token": 2.75 / 1_000_000,
}
