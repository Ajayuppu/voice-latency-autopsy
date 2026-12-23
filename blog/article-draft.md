# Why Your Voice AI Feels Robotic: A Millisecond-by-Millisecond Autopsy of Private Voice Agents on AWS

![Slide from AWS re:Invent 2026 session AIM118-S titled "Deploying Frontier Voice Agents Privately on AWS", with the subtitle "Audio, transcripts and call data stay inside your AWS account.", presented by Nicolas Bernier of ElevenLabs](images/reinvent-elevenlabs-slide.jpg)
*Figure: Nicolas Bernier's re:Invent 2026 session AIM118-S, "Deploying Frontier Voice Agents Privately on AWS" (ElevenLabs). Photo by the author.*

*Run the same 20 customer calls through a cascaded voice pipeline and Amazon Nova 2.5 Sonic in your own AWS account, and see exactly where every millisecond goes.*

Have you ever called an AI voice agent, finished your question, and then sat through an awkward pause before it answered, long enough to wonder whether the call dropped? Or heard it jump in while you were still talking?

That pause is the difference between a voice agent that feels like a conversation and one that feels robotic. At re:Invent 2026, the ElevenLabs session "Deploying Frontier Voice Agents Privately on AWS" (AIM118-S) showed how health systems, banks and insurers run voice agents privately so that audio, transcripts and call data stay inside their own AWS account. Privacy is only half of the story, though. A private voice agent also has to answer fast.

In this blog post, I'll guide you through building a latency benchmark for private voice agents on AWS using Amazon Transcribe Streaming, Amazon Ergo on Amazon Bedrock, Amazon Polly, Amazon Nova 2.5 Sonic, AWS Key Management Service (AWS KMS), Amazon S3 and optional AWS PrivateLink endpoints. You'll send the same 20 realistic clinic and bank calls through two designs, a classic cascaded pipeline and a unified speech-to-speech model, and time every stage in milliseconds. There are no servers to manage and no always-on endpoints, and the whole benchmark is pay-per-use.

By the end of this guide, you'll have:

1. A CloudFormation stack that creates a KMS customer managed key, a private KMS-encrypted S3 bucket and a least-privilege IAM policy, with an optional private VPC and PrivateLink endpoints.
2. 20 realistic caller recordings (10 healthcare clinic calls and 10 banking card-support calls) generated once with Amazon Polly, so both pipelines hear exactly the same audio.
3. Pipeline A, a cascaded voice agent: Amazon Transcribe Streaming, then Amazon Ergo, then Amazon Polly.
4. Pipeline B, a speech-to-speech voice agent: Amazon Nova 2.5 Sonic over a bidirectional stream.
5. Per-call, per-stage millisecond timings: speech-to-text, time to first token, text-to-speech, and end-to-end time from the end of the caller's speech to the first agent audio.
6. A p50/p95 comparison table and a stacked latency chart plotted against the 500 ms human turn-taking reference.
7. An estimated cost per call for each pipeline, calculated from the usage each service reports.
8. A cleanup script that removes every resource in the right order.

**A note on the numbers:** this article was written before the live benchmark run. Every latency and cost figure that comes from the 20-call benchmark is marked `[PENDING LIVE RUN]` and will be replaced with the real results from my `us-east-1` run, along with my own console screenshots. The AWS list prices in the cost estimate come from the AWS Price List.

![Architecture diagram: a benchmark harness streams 20 caller WAV files in real time to Pipeline A (Amazon Transcribe Streaming, Amazon Ergo, Amazon Polly) and Pipeline B (Amazon Nova 2.5 Sonic) inside one AWS account, stores encrypted results in an Amazon S3 bucket protected by AWS KMS, and optionally uses a private VPC with AWS PrivateLink endpoints](../docs/architecture.png)
*Architecture diagram: the benchmark harness streams the same 20 caller recordings to both pipelines in your AWS account and records millisecond timings; results are stored in a KMS-encrypted S3 bucket, with optional PrivateLink endpoints.*

### Understanding the Building Blocks

#### What is a private voice agent?

- A voice agent answers callers with speech: it listens, understands, decides what to say, and speaks back.
- "Private" means the audio, transcripts and call data are processed and stored inside your own AWS account, encrypted with your own keys, and ideally travel over private network paths instead of the public internet.
- AWS PrivateLink lets resources in your VPC call AWS services such as Amazon Bedrock through interface VPC endpoints with private IP addresses, without an internet gateway (AWS PrivateLink docs).

#### What is the 500 ms turn-latency budget?

- In human conversation, the gap between one person finishing and the other starting is short, often around a few hundred milliseconds.
- Voice AI teams commonly use about 500 ms from the end of the caller's speech to the start of the agent's reply as a reference point. Longer gaps start to feel like hesitation, and callers may repeat themselves or talk over the agent.
- That's why this benchmark measures from the moment the caller stops speaking, not from when the audio file starts.

#### What are cascaded and speech-to-speech pipelines?

- A **cascaded** pipeline chains three models: speech-to-text, a large language model (LLM), and text-to-speech. Each stage adds its own latency, but you can inspect and swap every stage.
- A **speech-to-speech** model takes audio in and produces audio out in one model. There are fewer hand-offs, and the model can keep tone and pacing from the conversation.

#### What is Amazon Transcribe Streaming?

- Amazon Transcribe Streaming converts audio to text in real time over a bidirectional HTTP/2 stream.
- It returns partial transcripts while the caller is still speaking and final transcripts when it decides a segment has ended (Amazon Transcribe docs).
- In Python, you use the `amazon-transcribe` package and `TranscribeStreamingClient.start_stream_transcription()`.

#### What is Amazon Ergo?

- Amazon Ergo is a fast, cost-effective frontier model from Amazon for software engineering and agentic workflows, announced at re:Invent 2026 and available on Amazon Bedrock.
- It supports the Converse API, including `ConverseStream`, which streams the answer token by token.
- Amazon Ergo is available through cross-Region inference only. From `us-east-1` you call the US Geo profile `us.amazon.ergo-1.0` (Amazon Bedrock model card).
- **Important:** Amazon Ergo rejects the `temperature` field. Send only `maxTokens` in `inferenceConfig`.

#### What is Amazon Polly?

- Amazon Polly turns text into lifelike speech. `SynthesizeSpeech` returns the audio as a stream, so you can measure when the first audio byte arrives.
- `OutputFormat='pcm'` returns signed 16-bit mono audio, and PCM supports the sample rates `8000` and `16000` (Amazon Polly API reference).
- Polly offers standard, neural, long-form and generative engines. This benchmark uses neural by default.

#### What is Amazon Nova 2.5 Sonic?

- Amazon Nova 2.5 Sonic is Amazon's latest speech-to-speech foundation model for real-time voice conversations, launched on October 5, 2026. Its model ID is `amazon.nova-2-5-sonic`, and it is available in-Region in `us-east-1` (Amazon Bedrock model card).
- It uses `InvokeModelWithBidirectionalStream`: your application streams audio events in, and the model streams back transcripts, text and audio events.
- boto3 does not expose this operation because it requires HTTP/2, so the code uses the AWS SDK for Python for Bedrock Runtime (`aws-sdk-bedrock-runtime`) with the AWS Common Runtime (CRT) HTTP transport.
- Turn detection is configurable with `endpointingSensitivity` (`HIGH`, `MEDIUM` or `LOW`). `HIGH` responds fastest after the caller stops speaking (Amazon Nova docs).

### How the Benchmark Design Works (and What It Deliberately Doesn't Do)

- **Same audio for both pipelines.** Amazon Polly generates the 20 caller WAV files once. Both pipelines stream the same bytes.
- **Real-time streaming.** Audio is sent in 32 ms chunks paced to the clock, followed by 2.5 seconds of silence, the way a live caller sounds.
- **One timing origin.** `t0` is the moment the caller stops speaking, found from the audio energy in the WAV file. End-to-end latency is the time from `t0` to the first byte of agent audio.
- **Sentence-level pipelining in Pipeline A.** Amazon Polly starts speaking as soon as the first sentence of Amazon Ergo's streamed answer is complete, instead of waiting for the full answer.
- **Encrypted storage.** Caller audio, agent replies and results are uploaded to an S3 bucket encrypted with a customer managed KMS key.

What it deliberately doesn't do:

- No telephony. There's no Amazon Connect or phone network in the path, so the numbers isolate the AI pipeline itself.
- No tool calls or knowledge base lookups. Both agents answer from the same short system prompt.
- No barge-in or multi-turn conversations. Each call is a single caller turn.
- No scoring of answer quality. The transcripts and replies are saved so you can review them, but this benchmark is about latency.

Three facts from the documentation shaped this design:

1. Nova Sonic decides on its own when the caller has finished, based on the silence after speech and its endpointing sensitivity. Streaming trailing silence makes the comparison realistic for both pipelines.
2. Amazon Ergo is only available through cross-Region inference, so Pipeline A can be processed in another US Region even when you call from `us-east-1`.
3. Bidirectional streaming needs HTTP/2, which is why Pipeline B uses the CRT-based SDK instead of boto3.

### Prerequisites

1. An AWS account. I used an IAM user with administrator access in a sandbox account. For production, scope these permissions down; the stack creates a least-privilege policy you can attach instead.
2. AWS CLI v2, configured for US East (N. Virginia) `us-east-1`.
3. Python 3.12 or newer and Git.
4. Access to Amazon Nova 2.5 Sonic and Amazon Ergo in Amazon Bedrock in `us-east-1`.
5. The companion code: `https://github.com/Ajayuppu/voice-latency-autopsy`.

### Overview of Steps

1. Clone the repository and review the 20 caller prompts.
2. Deploy the KMS key, encrypted S3 bucket and IAM policy with CloudFormation.
3. Generate the 20 caller WAV files with Amazon Polly.
4. Run Pipeline A: Amazon Transcribe Streaming, Amazon Ergo and Amazon Polly.
5. Run Pipeline B: Amazon Nova 2.5 Sonic.
6. Compare the results with the latency table and chart.
7. (Optional) Turn on the private VPC and PrivateLink endpoints.
8. Clean up.

Now, let's get started!

### Step 1: Clone the Repository and Review the Caller Prompts

#### 1a. Clone the code

```bash
git clone https://github.com/Ajayuppu/voice-latency-autopsy.git
cd voice-latency-autopsy
```

#### 1b. Check your tools and identity

```bash
aws --version
python3 --version
aws sts get-caller-identity
aws configure get region
```

Expected result: AWS CLI v2, Python 3.12 or newer, your IAM identity, and `us-east-1`.

[SCREENSHOT: Terminal showing aws --version, python3 --version, aws sts get-caller-identity (account ID redacted) and the region us-east-1]
*Figure: Checking the AWS CLI, Python version, identity and Region before deploying.*

#### 1c. Review the 20 caller prompts

The file `data/prompts_20_calls.json` holds 20 prompts: 10 healthcare clinic scheduling and prescription calls, and 10 banking card-freeze and dispute calls, ranging from short questions to complex multi-part turns.

```bash
python3 -c "import json; [print(c['id'], c['domain'], c['complexity'], '-', c['text']) for c in json.load(open('data/prompts_20_calls.json'))['calls']]"
```

```json
{
  "id": "call-11",
  "domain": "banking",
  "complexity": "short",
  "text": "I lost my debit card. Can you freeze it right now?"
}
```

[SCREENSHOT: Terminal listing the 20 prompts with their call ID, domain and complexity]
*Figure: The 20 caller prompts used for both pipelines.*

### Step 2: Deploy the KMS Key, Encrypted S3 Bucket and IAM Policy

#### 2a. Review the CloudFormation template

Open `infra/private-voice-benchmark.yaml`. The key parts are:

- `BenchmarkKey`: a customer managed KMS key with `EnableKeyRotation: true`.
- `ResultsBucket`: encrypted with that key (`aws:kms`), all public access blocked, TLS required, and objects expire after 7 days.
- `BenchmarkPolicy`: a managed policy that allows only the Bedrock, Transcribe, Polly, S3 and KMS actions the benchmark needs.
- `EnablePrivateLink`: defaults to `false`, so no interface endpoints are created unless you opt in.

```yaml
  ResultsBucket:
    Type: AWS::S3::Bucket
    Properties:
      BucketEncryption:
        ServerSideEncryptionConfiguration:
          - BucketKeyEnabled: true
            ServerSideEncryptionByDefault:
              SSEAlgorithm: aws:kms
              KMSMasterKeyID: !GetAtt BenchmarkKey.Arn
      PublicAccessBlockConfiguration:
        BlockPublicAcls: true
        BlockPublicPolicy: true
        IgnorePublicAcls: true
        RestrictPublicBuckets: true
      LifecycleConfiguration:
        Rules:
          - Id: ExpireBenchmarkArtifacts
            Status: Enabled
            ExpirationInDays: !Ref ExpirationDays
```

#### 2b. Run the deploy script

```bash
bash scripts/deploy.sh
```

The script checks your tools and credentials, validates the template, deploys the stack `voice-latency-autopsy`, writes the stack outputs to `.env`, creates a Python virtual environment and installs the dependencies.

Expected result: `Successfully created/updated stack - voice-latency-autopsy`, followed by a table of outputs: `ResultsBucketName`, `KmsKeyArn`, `BenchmarkPolicyArn` and `PrivateLinkEnabled = false`.

[SCREENSHOT: Terminal output of scripts/deploy.sh showing the stack deployment finishing and the stack outputs table]
*Figure: Deploying the benchmark infrastructure with one command.*

#### 2c. Check the stack in the CloudFormation console

1. Open the **CloudFormation** console in `us-east-1`.
2. Choose **Stacks**, then `voice-latency-autopsy`.
3. Open the **Resources** tab.

[SCREENSHOT: CloudFormation console, stack voice-latency-autopsy, Resources tab listing the KMS key, alias, S3 bucket, bucket policy and IAM managed policy with CREATE_COMPLETE status]
*Figure: The stack resources after deployment.*

#### 2d. Check the S3 bucket encryption

1. Open the **Amazon S3** console and choose the bucket `voice-latency-autopsy-<account-id>-us-east-1`.
2. Open the **Properties** tab and find **Default encryption**.

Expected result: SSE-KMS with the customer managed key `alias/voice-latency-autopsy-audio`, and **Block all public access** set to On.

[SCREENSHOT: Amazon S3 console, bucket Properties tab showing default encryption SSE-KMS with the customer managed key and Block all public access On]
*Figure: The results bucket is encrypted with the customer managed KMS key.*

#### 2e. Check the KMS key rotation

1. Open the **AWS KMS** console and choose **Customer managed keys**.
2. Choose the key with alias `voice-latency-autopsy-audio`, then the **Key rotation** tab.

[SCREENSHOT: AWS KMS console, customer managed key key rotation tab showing automatic key rotation enabled]
*Figure: Automatic rotation is enabled on the benchmark KMS key.*

### Step 3: Generate the 20 Caller WAV Files with Amazon Polly

#### 3a. Generate the audio

```bash
source .venv/bin/activate
python -m src.generate_audio
```

The script calls `SynthesizeSpeech` with `OutputFormat="pcm"` and `SampleRate="16000"`, and wraps the PCM bytes in a WAV header.

```python
response = polly.synthesize_speech(
    Engine=SETTINGS.polly_engine,
    VoiceId=SETTINGS.polly_caller_voice,
    OutputFormat="pcm",
    SampleRate=str(SETTINGS.input_sample_rate),
    Text=text,
    TextType="text",
)
```

Expected result: one line per call with its duration and the detected end of speech, for example `call-11: [PENDING LIVE RUN] ms, speech ends at [PENDING LIVE RUN] ms`, and the files `audio/call-01.wav` to `audio/call-20.wav`.

[SCREENSHOT: Terminal output of python -m src.generate_audio listing the 20 generated WAV files with durations]
*Figure: Generating the 20 caller recordings once with Amazon Polly.*

#### 3b. Listen to a few recordings

Play `audio/call-01.wav` and `audio/call-17.wav` locally to confirm they sound like clear caller questions.

#### 3c. Check the uploaded audio in S3

1. In the **Amazon S3** console, open the results bucket.
2. Open the folder `voice-latency-autopsy/caller-audio/`.

Expected result: 20 WAV files, each showing **Server-side encryption: AWS KMS**.

[SCREENSHOT: Amazon S3 console, voice-latency-autopsy/caller-audio/ prefix listing 20 WAV files]
*Figure: The caller recordings stored in the KMS-encrypted bucket.*

[SCREENSHOT: Amazon S3 console, object properties of caller-audio/call-01.wav showing Server-side encryption AWS KMS and the key ARN]
*Figure: Each caller recording is encrypted with the customer managed key.*

### Step 4: Run Pipeline A: Amazon Transcribe Streaming, Amazon Ergo and Amazon Polly

#### 4a. Understand the Pipeline A flow

1. The harness streams the caller WAV to Amazon Transcribe Streaming in real time.
2. When Transcribe returns the final transcript, the text goes to Amazon Ergo with `ConverseStream`.
3. As soon as Ergo finishes its first sentence, that sentence goes to Amazon Polly, which streams back audio.
4. The timers record each stage.

```python
response = bedrock.converse_stream(
    modelId=SETTINGS.ergo_model_id,  # us.amazon.ergo-1.0
    system=[{"text": SYSTEM_PROMPT}],
    messages=[{"role": "user", "content": [{"text": transcript}]}],
    # Amazon Ergo rejects the temperature field, so only maxTokens is sent.
    inferenceConfig={"maxTokens": SETTINGS.max_tokens},
)
```

```python
response = polly.synthesize_speech(
    Engine=SETTINGS.polly_engine,
    VoiceId=SETTINGS.polly_agent_voice,
    OutputFormat="pcm",
    SampleRate=str(SETTINGS.input_sample_rate),
    Text=text,
    TextType="text",
)
```

#### 4b. Smoke test with two calls

```bash
python -m src.benchmark --pipeline a --limit 2 --no-upload
```

Expected result: two lines such as `call-01 [A_cascaded] first audio [PENDING LIVE RUN] ms`, and the transcript and reply saved in `results/benchmark_results.json`.

[SCREENSHOT: Terminal output of the Pipeline A smoke test with two calls, showing first-audio and total latency for each call]
*Figure: Smoke testing Pipeline A on two calls before the full run.*

#### 4c. Check the Transcribe transcripts

```bash
python3 -c "import json; [print(r['call_id'], '|', r['transcript'], '=>', r['response_text']) for r in json.load(open('results/benchmark_results.json')) if r['pipeline']=='A_cascaded']"
```

Expected result: the Transcribe transcript closely matches the prompt text, and Amazon Ergo's reply is one to three short spoken sentences.

[SCREENSHOT: Terminal showing the Transcribe transcripts and Amazon Ergo replies for the Pipeline A smoke test]
*Figure: Checking that Pipeline A transcribed and answered the calls correctly.*

### Step 5: Run Pipeline B: Amazon Nova 2.5 Sonic

#### 5a. Understand the bidirectional event stream

The client sends events in this order:

1. `sessionStart`, including `turnDetectionConfiguration.endpointingSensitivity`.
2. `promptStart`, with the audio output format (24 kHz PCM).
3. The system prompt as a `TEXT` content block with role `SYSTEM`.
4. An `AUDIO` content block with role `USER`, followed by `audioInput` chunks streamed in real time.
5. `contentEnd`, `promptEnd` and `sessionEnd`.

The model responds with `completionStart`, the caller's transcript (role `USER`), the assistant text, `audioOutput` chunks, `usageEvent` token counts and `completionEnd`.

```python
config = await AsyncBedrockRuntimeConfig.resolve(
    region=SETTINGS.region,
    transport=AWSCRTHTTPClient(),  # HTTP/2 is required for bidirectional streaming
)
client = AsyncBedrockRuntimeClient(config=config)
stream = await client.invoke_model_with_bidirectional_stream(
    InvokeModelWithBidirectionalStreamOperationInput(model_id="amazon.nova-2-5-sonic")
)
```

#### 5b. Smoke test with two calls

```bash
python -m src.benchmark --pipeline b --limit 2 --no-upload
```

Expected result: two lines such as `call-01 [B_nova_sonic] first audio [PENDING LIVE RUN] ms`, and reply audio saved to `results/audio/B_nova_sonic_call-01_reply.wav`.

[SCREENSHOT: Terminal output of the Pipeline B smoke test with two calls using Amazon Nova 2.5 Sonic]
*Figure: Smoke testing Pipeline B on two calls.*

#### 5c. Listen to the replies

Play the reply WAV files from both pipelines for the same call and compare how natural they sound.

### Step 6: Run the Full 20-Call Benchmark and Compare

#### 6a. Run both pipelines on all 20 calls

```bash
bash scripts/run_benchmark.sh
```

The script generates any missing caller audio, runs Pipeline A and then Pipeline B across all 20 calls, writes the results, uploads them to the encrypted bucket, and draws the chart.

Expected result: a Markdown comparison table printed in the terminal, and the files `results/benchmark_results.csv`, `results/benchmark_results.json`, `results/benchmark_summary.json`, `results/benchmark_table.md` and `results/latency_breakdown.png`.

[SCREENSHOT: Terminal output of scripts/run_benchmark.sh showing per-call lines for both pipelines and the comparison table]
*Figure: Running the full 20-call benchmark.*

#### 6b. Check the results in S3

1. In the **Amazon S3** console, open `voice-latency-autopsy/results/`.
2. Check that the CSV, JSON and Markdown files are there and encrypted with AWS KMS.

[SCREENSHOT: Amazon S3 console, voice-latency-autopsy/results/ prefix listing benchmark_results.csv, benchmark_results.json, benchmark_summary.json and benchmark_table.md]
*Figure: Benchmark results uploaded to the encrypted results bucket.*

#### 6c. Open the latency chart

Open `results/latency_breakdown.png`. Pipeline A is split into speech-to-text, LLM and text-to-speech time, Pipeline B is shown as one speech-to-speech bar, and a dashed line marks the 500 ms reference.

[SCREENSHOT: results/latency_breakdown.png showing stacked p50 and p95 bars for Pipeline A and Pipeline B against the 500 ms reference line]
*Figure: Latency breakdown for both pipelines at p50 and p95.*

### Step 7 (Optional): Turn On the Private VPC and PrivateLink Endpoints

Interface VPC endpoints cost about USD 0.01 per hour each, which is why they are off by default. If you want to test the private network path:

#### 7a. Redeploy with PrivateLink enabled

```bash
ENABLE_PRIVATE_LINK=true bash scripts/deploy.sh
```

This adds a VPC `10.42.0.0/16` with one private subnet and no internet gateway, interface endpoints for `com.amazonaws.us-east-1.bedrock-runtime`, `com.amazonaws.us-east-1.transcribestreaming` and `com.amazonaws.us-east-1.polly`, an S3 gateway endpoint, and VPC Flow Logs delivered to the results bucket.

#### 7b. Check the endpoints

1. Open the **VPC** console and choose **Endpoints**.
2. Confirm the three interface endpoints and the S3 gateway endpoint show **Available**.

[SCREENSHOT: VPC console, Endpoints page listing the bedrock-runtime, transcribestreaming and polly interface endpoints and the S3 gateway endpoint with status Available]
*Figure: PrivateLink endpoints for the voice services.*

#### 7c. Check the flow logs

Flow logs arrive in S3 after a few minutes. To see them from inside the VPC, run the benchmark from an Amazon EC2 instance or another compute resource in the private subnet, then open `flow-logs/AWSLogs/` in the results bucket.

**Note:** running the benchmark from your laptop still uses the public service endpoints, even when the VPC endpoints exist. Private routing only applies to clients inside the VPC.

[SCREENSHOT: Amazon S3 console, flow-logs/AWSLogs/<account-id>/vpcflowlogs/ prefix showing delivered VPC Flow Logs objects]
*Figure: VPC Flow Logs delivered to the results bucket.*

### Benchmark Results: Pipeline A vs. Pipeline B

#### Per-stage latency

| Stage | Pipeline A p50 (ms) | Pipeline A p95 (ms) | Pipeline B p50 (ms) | Pipeline B p95 (ms) |
|---|---:|---:|---:|---:|
| STT first partial (from first audio sent) | [PENDING LIVE RUN] | [PENDING LIVE RUN] | n/a | n/a |
| STT final transcript (from end of speech) | [PENDING LIVE RUN] | [PENDING LIVE RUN] | n/a | n/a |
| LLM time to first token (Amazon Ergo) | [PENDING LIVE RUN] | [PENDING LIVE RUN] | n/a | n/a |
| LLM total (Amazon Ergo) | [PENDING LIVE RUN] | [PENDING LIVE RUN] | n/a | n/a |
| TTS time to first audio byte (Amazon Polly) | [PENDING LIVE RUN] | [PENDING LIVE RUN] | n/a | n/a |
| Nova Sonic caller transcript (from end of speech) | n/a | n/a | [PENDING LIVE RUN] | [PENDING LIVE RUN] |
| Nova Sonic first assistant text (from end of speech) | n/a | n/a | [PENDING LIVE RUN] | [PENDING LIVE RUN] |
| **End-to-end: end of speech to first agent audio** | [PENDING LIVE RUN] | [PENDING LIVE RUN] | [PENDING LIVE RUN] | [PENDING LIVE RUN] |
| End-to-end: end of speech to last agent audio | [PENDING LIVE RUN] | [PENDING LIVE RUN] | [PENDING LIVE RUN] | [PENDING LIVE RUN] |

#### Cost per call

| Metric | Pipeline A | Pipeline B |
|---|---:|---:|
| Estimated cost per call, mean (USD) | [PENDING LIVE RUN] | [PENDING LIVE RUN] |
| Input tokens per call, mean | [PENDING LIVE RUN] | [PENDING LIVE RUN] |
| Output tokens per call, mean | [PENDING LIVE RUN] | [PENDING LIVE RUN] |
| Failed calls out of 20 | [PENDING LIVE RUN] | [PENDING LIVE RUN] |

#### Results by call type

| Call type | Calls | Pipeline A end-to-end first audio p50 (ms) | Pipeline B end-to-end first audio p50 (ms) |
|---|---:|---:|---:|
| Healthcare clinic | 10 | [PENDING LIVE RUN] | [PENDING LIVE RUN] |
| Banking card support | 10 | [PENDING LIVE RUN] | [PENDING LIVE RUN] |
| Short turns | [PENDING LIVE RUN] | [PENDING LIVE RUN] | [PENDING LIVE RUN] |
| Medium turns | [PENDING LIVE RUN] | [PENDING LIVE RUN] | [PENDING LIVE RUN] |
| Complex turns | [PENDING LIVE RUN] | [PENDING LIVE RUN] | [PENDING LIVE RUN] |

#### What the autopsy showed

[PENDING LIVE RUN: two or three short paragraphs explaining which stage dominated Pipeline A, how Pipeline B compared, whether either pipeline stayed under the 500 ms reference, and anything surprising, based only on the real results.]

### Cost Estimate

The benchmark is pay-per-use. These are the `us-east-1` on-demand list prices used by the code:

- **Amazon Polly** for the 20 caller recordings and Pipeline A replies: USD 16 per million characters for neural voices (USD 30 for generative). Estimated: [PENDING LIVE RUN], well under USD 0.05.
- **Amazon Transcribe Streaming**: USD 0.0001667 per second of audio. Estimated for 20 calls: [PENDING LIVE RUN], under USD 0.05.
- **Amazon Ergo** (`us.amazon.ergo-1.0`, US Geo): USD 1.10 per million input tokens and USD 3.30 per million output tokens. Estimated: [PENDING LIVE RUN], under USD 0.02.
- **Amazon Nova 2.5 Sonic**: USD 3.00 per million speech input tokens, USD 12.00 per million speech output tokens, USD 0.33 per million text input tokens and USD 2.75 per million text output tokens. Estimated: [PENDING LIVE RUN], under USD 0.30.
- **Amazon S3 and AWS KMS**: a few cents at most for a small number of objects and requests; the KMS key has no monthly charge until it is used beyond the free request allowance, and it is deleted at cleanup.
- **AWS PrivateLink (optional)**: about USD 0.01 per hour per interface endpoint per Availability Zone, plus data processing. Three endpoints for one hour are about USD 0.03.

**Total for the default run (without PrivateLink): estimated under USD 0.50.** The actual total from the live run: [PENDING LIVE RUN].

### Cleanup (in this order)

1. Run the teardown script:

```bash
bash scripts/teardown.sh
```

2. The script empties the results bucket (including any object versions), deletes the CloudFormation stack, waits for deletion, and checks that the stack, bucket and any VPC endpoints are gone.
3. If you attached the benchmark policy to an IAM user, detach it if you no longer need it.
4. Delete the local virtual environment and generated audio if you want:

```bash
rm -rf .venv audio results/audio
```

[SCREENSHOT: Terminal output of scripts/teardown.sh ending with "Teardown complete"]
*Figure: Cleaning up all benchmark resources.*

[SCREENSHOT: CloudFormation console, Stacks list showing voice-latency-autopsy no longer present (or status DELETE_COMPLETE with deleted stacks visible)]
*Figure: The stack has been deleted.*

**Note:** the KMS key is scheduled for deletion with a 7-day waiting period. You are not charged for a key while it is pending deletion.

### Troubleshooting

- **Symptom:** `ValidationException` from Amazon Bedrock mentioning `temperature`. **Likely cause:** the `ConverseStream` request sent `temperature` in `inferenceConfig`. **Fix:** send only `inferenceConfig={"maxTokens": ...}` to Amazon Ergo.
- **Symptom:** `ValidationException` saying the model ID is invalid for Amazon Ergo. **Likely cause:** calling `amazon.ergo-1.0` directly. **Fix:** use the inference profile `us.amazon.ergo-1.0`, because in-Region inference isn't supported for Ergo.
- **Symptom:** `AttributeError: 'BedrockRuntime' object has no attribute 'invoke_model_with_bidirectional_stream'`. **Likely cause:** calling Nova Sonic through boto3, which hides this HTTP/2 operation. **Fix:** use `aws-sdk-bedrock-runtime` with `AWSCRTHTTPClient`, as `src/pipeline_b_nova_sonic.py` does.
- **Symptom:** `pip` reports a dependency conflict between `amazon-transcribe` and `awscrt`. **Likely cause:** `amazon-transcribe` 0.6.4 declares `awscrt~=0.26.1`. **Fix:** install it with `pip install --no-deps amazon-transcribe==0.6.4`, which `scripts/deploy.sh` already does.
- **Symptom:** `AccessDeniedException` from Amazon Bedrock. **Likely cause:** the identity lacks permission for the model or inference profile. **Fix:** attach the stack's `BenchmarkPolicyArn`, and check model access for Nova 2.5 Sonic and Amazon Ergo in the Amazon Bedrock console.
- **Symptom:** the Nova Sonic session connects but never returns audio. **Likely cause:** credentials that the SDK cannot resolve, or trailing silence that is too short for turn detection. **Fix:** check `aws sts get-caller-identity`, and keep `trailing_silence_ms` at 2500 or higher.
- **Symptom:** CloudFormation stack deletion fails with the bucket not empty. **Likely cause:** objects or flow logs were written after the bucket was emptied. **Fix:** run `aws s3 rm s3://<bucket> --recursive`, then delete the stack again, or rerun `scripts/teardown.sh`.
- **Symptom:** `python3 -m venv` or the SDK install fails. **Likely cause:** Python older than 3.12. **Fix:** install Python 3.12 or newer.

### Best Practices

- Measure latency from the end of the caller's speech, not from the start of the request, because that is the silence the caller actually hears.
- Use the same audio for every pipeline, streamed in real time, so network pacing doesn't favor one design.
- Report p50 and p95, not just averages. Callers remember the slow calls.
- Stream the LLM output and start text-to-speech on the first sentence in cascaded pipelines.
- Keep system prompts short and ask for short spoken answers. Long answers delay the full reply and cost more.
- Encrypt audio and transcripts with a customer managed KMS key, block public access, and expire test data automatically.
- Keep optional hourly resources like interface VPC endpoints behind a parameter that defaults to off.
- Check data residency: cross-Region inference profiles can process requests in other Regions within the geography.

### Conclusion

In this guide, I built a latency benchmark for private voice agents on AWS. A CloudFormation stack created a KMS key, an encrypted S3 bucket and a least-privilege policy, Amazon Polly generated 20 realistic caller recordings, and the same audio went through a cascaded pipeline (Amazon Transcribe Streaming, Amazon Ergo and Amazon Polly) and a speech-to-speech pipeline (Amazon Nova 2.5 Sonic). The harness timed every stage from the moment the caller stopped speaking to the first byte of agent audio.

[PENDING LIVE RUN: one or two sentences summarizing the real result, for example which pipeline answered faster at p50 and p95 and what it cost per call.]

The main lesson is that "feels robotic" is measurable. When you split the wait into stages, you can see exactly where the milliseconds go and decide whether to tune a stage or change the architecture.

### What's Next?

- Run the same benchmark with Nova Sonic endpointing set to `MEDIUM` and `LOW`, and with Polly generative voices.
- Add tool calls, such as looking up an appointment, and measure how much latency a tool adds.
- Add Amazon Connect or a phone codec (8 kHz) to see how telephony changes the latency budget.
- Run the benchmark from inside the private VPC and use the VPC Flow Logs to confirm the traffic path.

The full code is on GitHub: `https://github.com/Ajayuppu/voice-latency-autopsy`.

### About the Author

**Ajay Uppu** is an AWS Community Builder and AI/ML & Cloud Engineer focused on turning advances in artificial intelligence into practical, scalable applications. With four years of experience across cloud and AI engineering, he combines cloud infrastructure expertise with hands-on work in generative AI and natural language processing.

His experience includes building retrieval-augmented generation (RAG) applications, fine-tuning language models, and developing cloud-based AI solutions using AWS, Python, PyTorch, and Hugging Face. Through his writing, Ajay shares technical insights and lessons from building with these technologies, helping readers connect concepts with real-world implementation.

For more updates and questions, you can connect with me through my social media channels [LinkedIn](https://www.linkedin.com/in/ajayuppu/), [X (Twitter)](https://twitter.com/AjayUppu1) to exchange ideas, ask questions, or explore collaborations.
