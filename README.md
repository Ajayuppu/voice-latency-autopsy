# Why Your Voice AI Feels Robotic: Private Voice Agent Latency Autopsy on AWS

A reproducible, millisecond-by-millisecond latency benchmark that sends the same 20 realistic customer support calls through two private voice agent designs in your own AWS account:

| Pipeline | Design | AWS services |
|---|---|---|
| **A: Cascaded** | Speech to text, then a language model, then text to speech | Amazon Transcribe Streaming -> Amazon Ergo (`us.amazon.ergo-1.0`, `ConverseStream`) -> Amazon Polly |
| **B: Speech-to-speech** | One model listens and speaks | Amazon Nova 2.5 Sonic (`amazon.nova-2-5-sonic`, `InvokeModelWithBidirectionalStream`) |

The benchmark measures each stage in milliseconds, from the moment the caller stops speaking to the first byte of agent audio, and estimates the cost per call from the token and character usage each service reports.

> **Status:** the full 20-call benchmark ran live in `us-east-1` on December 23, 2026, with 20 successful calls on each pipeline and 0 failures. The results are in [`results/`](results/), and the article draft uses these numbers.

![Architecture diagram](docs/architecture.png)

## Results (20 calls per pipeline, `us-east-1`)

| Metric | Pipeline A: cascaded | Pipeline B: Nova 2.5 Sonic |
|---|---:|---:|
| End-to-end first audio, p50 (ms) | 2,625 | 975 |
| End-to-end first audio, p95 (ms) | 3,856 | 1,117 |
| End-to-end last audio, p50 (ms) | 2,702 | 1,766 |
| End-to-end last audio, p95 (ms) | 3,985 | 2,164 |
| Estimated cost per call, mean (USD) | 0.00647 | 0.00287 |
| Failed calls | 0 of 20 | 0 of 20 |

End-to-end latency is measured from the end of the caller's speech to the first agent audio byte. Neither pipeline stayed under the 500 ms human turn-taking reference. On 4 complex calls (`call-09`, `call-15`, `call-17`, `call-19`), Amazon Transcribe Streaming finalized at a pause of about 600 ms between sentences, so Pipeline A started answering before the caller finished and its end-to-end latency is negative for those calls; they are included in the percentiles above. The full per-stage table is in [`results/benchmark_table.md`](results/benchmark_table.md).

![Latency chart: end-to-end turn latency for both pipelines at p50 and p95, and Pipeline A stage latencies](docs/latency_breakdown.png)

### Live-run notes

- **`aws login` credentials:** `amazon-transcribe` and `aws-sdk-bedrock-runtime` use the AWS CRT credential chain, which cannot read an `aws login` session. `src/config.py` copies the boto3-resolved credentials into environment variables and refreshes them before every call.
- **Amazon Ergo reasoning tokens:** Ergo spends output tokens on reasoning before the spoken reply, so `maxTokens=200` was too low. It was raised to 1024, and the default is now 4096 (`MAX_TOKENS`).
- **Nova 2.5 Sonic turn completion:** Nova 2.5 Sonic keeps the session open for the next turn, so it does not send `completionEnd` until the session closes. The end of the reply is the assistant `contentEnd` with `type=AUDIO` and `stopReason=END_TURN`.

## How latency is measured

- Amazon Polly turns the 20 prompts in [`data/prompts_20_calls.json`](data/prompts_20_calls.json) into 16 kHz mono WAV files **once**, so both pipelines receive identical audio bytes.
- The harness streams each WAV in real time in 32 ms chunks, followed by 2.5 seconds of silence, like a live caller.
- `t0` is the moment the caller stops speaking, detected from the audio energy of the WAV. End-to-end latency is measured from `t0` to the first agent audio byte.
- Pipeline A starts Amazon Polly on the first complete sentence of Amazon Ergo's streamed answer (sentence-level pipelining).
- Pipeline B uses Nova Sonic turn detection with `endpointingSensitivity=HIGH` (override with `NOVA_ENDPOINTING`).

## Repository layout

```
.
├── blog/
│   ├── article-draft.md          # Medium / AWS Builder Center article draft
│   ├── metadata.json             # title, subtitle, tags
│   └── images/reinvent-elevenlabs-slide.jpg
├── data/prompts_20_calls.json    # 20 caller prompts (10 healthcare, 10 banking)
├── docs/
│   ├── architecture.mmd          # Mermaid source
│   ├── architecture.png          # rendered diagram
│   ├── architecture.drawio       # draw.io source of the diagram
│   └── latency_breakdown.png     # latency chart from the live run
│   └── render_architecture.py    # re-renders the PNG with Pillow
├── infra/private-voice-benchmark.yaml   # CloudFormation template
├── results/                      # CSV, JSON, Markdown table and chart (after the run)
├── scripts/
│   ├── deploy.sh                 # stack + Python venv
│   ├── run_benchmark.sh          # generate audio, run both pipelines, plot
│   └── teardown.sh               # empty bucket, delete stack, verify
├── src/
│   ├── config.py                 # region, model IDs, audio settings, prices
│   ├── audio_utils.py            # WAV helpers and speech-end detection
│   ├── generate_audio.py         # 20 caller WAV files via Amazon Polly
│   ├── metrics.py                # telemetry dataclass, p50/p95, writers
│   ├── pipeline_a_cascaded.py    # Transcribe -> Ergo -> Polly
│   ├── pipeline_b_nova_sonic.py  # Nova 2.5 Sonic bidirectional stream
│   ├── benchmark.py              # orchestrator
│   └── plot_results.py           # stacked latency chart
├── requirements.txt
└── .gitignore
```

## Prerequisites

- An AWS account with permission to create CloudFormation, KMS, S3 and IAM resources (an IAM user or role with administrator access in a sandbox account is simplest).
- AWS CLI v2, configured for `us-east-1`.
- Python 3.12 or newer (required by `aws-sdk-bedrock-runtime`).
- Access to **Amazon Nova 2.5 Sonic** and **Amazon Ergo** in Amazon Bedrock in `us-east-1`.

## Quick start

```bash
git clone https://github.com/Ajayuppu/voice-latency-autopsy.git
cd voice-latency-autopsy

# 1. Deploy the KMS key, encrypted S3 bucket and least-privilege policy, and create the venv
bash scripts/deploy.sh

# 2. Generate the 20 caller WAV files, run both pipelines, and plot the results
bash scripts/run_benchmark.sh

# 3. Delete everything when you are done
bash scripts/teardown.sh
```

Optional private networking (adds interface VPC endpoints at about USD 0.01 per hour each):

```bash
ENABLE_PRIVATE_LINK=true bash scripts/deploy.sh
```

Useful overrides:

```bash
LIMIT=2 bash scripts/run_benchmark.sh          # smoke test with 2 calls
PIPELINE=b bash scripts/run_benchmark.sh       # only Nova 2.5 Sonic
NOVA_ENDPOINTING=MEDIUM bash scripts/run_benchmark.sh
POLLY_ENGINE=generative bash scripts/run_benchmark.sh
```

## Outputs

| File | Contents |
|---|---|
| `results/benchmark_results.csv` / `.json` | One row per call per pipeline with every stage timing |
| `results/benchmark_summary.json` | p50, p95 and mean per stage, plus any failed calls |
| `results/benchmark_table.md` | Markdown comparison table |
| `results/latency_breakdown.png` | Stacked p50/p95 chart against the 500 ms reference line |
| `results/audio/` | Agent reply audio for each call |

The same files are uploaded to the KMS-encrypted results bucket under `voice-latency-autopsy/`.

## Infrastructure

`infra/private-voice-benchmark.yaml` creates:

- A KMS customer managed key with rotation enabled.
- A private S3 bucket encrypted with that key, public access blocked, TLS required, 7-day expiration.
- A least-privilege IAM managed policy for running the benchmark.
- Only if `EnablePrivateLink=true`: a private VPC and subnet (no internet gateway), interface endpoints for `bedrock-runtime`, `transcribestreaming` and `polly`, an S3 gateway endpoint, and VPC Flow Logs delivered to the bucket.

## Cost estimate

The full 20-call run through both pipelines is pay-per-use and estimated at **well under USD 0.50**. There are no always-on servers or endpoints unless you opt in to PrivateLink. See the article's Cost Estimate section for the per-service breakdown.

## Dependency note

boto3 does not expose `InvokeModelWithBidirectionalStream` (botocore removes it because the operation requires HTTP/2), so Pipeline B uses `aws-sdk-bedrock-runtime` with the AWS CRT HTTP transport. `amazon-transcribe` 0.6.4 declares `awscrt~=0.26.1`, which conflicts with the CRT version that transport needs, so `scripts/deploy.sh` installs `amazon-transcribe` with `--no-deps`. It imports and streams correctly on `awscrt` 0.38.x, and the live 20-call run streamed through Amazon Transcribe without issues.

## Privacy note

Amazon Ergo is available only through cross-Region inference profiles (`us.amazon.ergo-1.0`). With the US Geo profile, requests stay within US Regions but can be processed outside `us-east-1`. Amazon Nova 2.5 Sonic supports in-Region inference in `us-east-1`.

## License

MIT (add a LICENSE file before publishing if you want one).
