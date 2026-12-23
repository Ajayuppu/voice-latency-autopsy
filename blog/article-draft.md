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

**A note on the numbers:** every latency and cost figure in this article comes from my own live 20-call benchmark run in `us-east-1` on December 23, 2026, with 20 successful calls on each pipeline. The AWS list prices in the cost estimate come from the AWS Price List.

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

![Terminal output showing aws --version, python3 --version, aws sts get-caller-identity with the account ID blurred, and AWS_REGION set to us-east-1](images/t01-aws-cli-identity.png)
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

![Terminal output listing all 20 caller prompts across healthcare and banking domains with complexity labels](images/t02-prompts-list.png)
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

![Terminal output of scripts/deploy.sh finishing the CloudFormation deployment and printing the stack outputs table with account ID and KMS key ID blurred](images/t03-deploy-outputs.png)
*Figure: Deploying the benchmark infrastructure with one command.*

#### 2c. Check the stack in the CloudFormation console

1. Open the **CloudFormation** console in `us-east-1`.
2. Choose **Stacks**, then `voice-latency-autopsy`.
3. Open the **Resources** tab.

![CloudFormation console Resources tab for stack voice-latency-autopsy listing the KMS key, alias, IAM managed policy, S3 bucket and bucket policy, all with CREATE_COMPLETE status](images/01-cfn-resources.png)
*Figure: The stack resources after deployment.*

#### 2d. Check the S3 bucket encryption

1. Open the **Amazon S3** console and choose the bucket `voice-latency-autopsy-<account-id>-us-east-1`.
2. Open the **Properties** tab and find **Default encryption**.

Expected result: SSE-KMS with the customer managed key `alias/voice-latency-autopsy-audio`, and **Block all public access** set to On.

![Amazon S3 console bucket Properties tab showing default encryption with SSE-KMS and the customer managed key ARN](images/02-s3-bucket-properties.png)
*Figure: The results bucket is encrypted with the customer managed KMS key.*

#### 2e. Check the KMS key rotation

1. Open the **AWS KMS** console and choose **Customer managed keys**.
2. Choose the key with alias `voice-latency-autopsy-audio`, then the **Key rotation** tab.

![AWS KMS console Key material and rotations tab for the customer managed key showing automatic key rotation Enabled with a 365-day rotation period](images/03-kms-key-rotation.png)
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

Expected result: one line per call with its duration and the detected end of speech, for example `call-11: 3055.0 ms, speech ends at 2950 ms`, and the files `audio/call-01.wav` to `audio/call-20.wav`.

![Terminal output of python -m src.generate_audio listing all 20 generated caller WAV files with durations and speech-end timestamps](images/t04-generate-audio.png)
*Figure: Generating the 20 caller recordings once with Amazon Polly.*

#### 3b. Listen to a few recordings

Play `audio/call-01.wav` and `audio/call-17.wav` locally to confirm they sound like clear caller questions.

#### 3c. Check the uploaded audio in S3

1. In the **Amazon S3** console, open the results bucket.
2. Open the folder `voice-latency-autopsy/caller-audio/`.

Expected result: 20 WAV files, each showing **Server-side encryption: AWS KMS**.

![Amazon S3 console showing the voice-latency-autopsy/caller-audio/ prefix with 20 caller WAV files, call-01.wav to call-20.wav](images/04-s3-caller-audio.png)
*Figure: The caller recordings stored in the KMS-encrypted bucket.*

![Amazon S3 console object properties of caller-audio/call-01.wav showing server-side encryption with AWS KMS and the customer managed key ARN](images/05-s3-object-kms.png)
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

#### 4b. Gotcha: `aws login` credentials and the AWS CRT clients

I signed in to the AWS CLI with `aws login`, and `aws sts get-caller-identity` worked fine. My first Pipeline A run still failed, because `amazon-transcribe` signs requests with the AWS Common Runtime (CRT) credential chain, and that chain cannot read an `aws login` session. Pipeline B hit the same wall, because `aws-sdk-bedrock-runtime` also uses the CRT.

The fix is in `src/config.py`. Before any call, `ensure_sdk_credentials()` asks boto3, which can read the `aws login` session, for the credentials it resolved, and copies them into `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `AWS_SESSION_TOKEN` for the CRT clients. Pipeline B also passes the same credentials explicitly when it builds the SDK client. Because `aws login` sessions are short-lived, `refresh_sdk_credentials()` renews them before every call, so a long 20-call run doesn't expire halfway through. Nothing is printed or written to disk.

```python
creds = boto3.Session().get_credentials()  # boto3 can read an aws login session
frozen = creds.get_frozen_credentials()    # refreshes the session if it is about to expire
os.environ["AWS_ACCESS_KEY_ID"] = frozen.access_key
os.environ["AWS_SECRET_ACCESS_KEY"] = frozen.secret_key
if frozen.token:
    os.environ["AWS_SESSION_TOKEN"] = frozen.token
```

#### 4c. Gotcha: Amazon Ergo spends tokens on reasoning

My first Ergo calls came back with little or no answer text. Amazon Ergo is a reasoning model, and it spends output tokens on reasoning before it writes the spoken reply. With `maxTokens` set to 200, that budget could be used up before the reply was finished. I raised `maxTokens` to 1024 first, and the benchmark now defaults to 4096 (`MAX_TOKENS`), which leaves plenty of room. In the 20-call run, every Ergo reply ended with `stopReason=end_turn`, and the largest output was 1,511 tokens, well above the 200 I started with.

This also shows up in the cost. Ergo reported 580 output tokens per call on average, while its spoken replies averaged about 200 characters, far more than the spoken reply itself needs, which fits a model that reasons before it answers.

#### 4d. Smoke test with two calls

```bash
python -m src.benchmark --pipeline a --limit 2 --no-upload
```

Expected result: two lines such as `call-01 [A_cascaded] first audio 2439.2 ms, total 2552.2 ms, est. cost USD 0.003748`, and the transcript and reply saved in `results/benchmark_results.json`.

![Terminal output of the Pipeline A two-call smoke test showing first-audio latency, total latency, and estimated cost for call-01 and call-02](images/t05-pipeline-a-smoke.png)
*Figure: Smoke testing Pipeline A on two calls before the full run.*

#### 4e. Check the Transcribe transcripts

```bash
python3 -c "import json; [print(r['call_id'], '|', r['transcript'], '=>', r['response_text']) for r in json.load(open('results/benchmark_results.json')) if r['pipeline']=='A_cascaded']"
```

Expected result: the Transcribe transcript closely matches the prompt text, and Amazon Ergo's reply is one to three short spoken sentences.

![Terminal output showing Amazon Transcribe Streaming transcripts paired with Amazon Ergo spoken replies for the first four calls](images/t06-pipeline-a-transcripts.png)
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

#### 5b. Gotcha: knowing when Nova 2.5 Sonic has finished its turn

My first Pipeline B runs hung after the reply. I was waiting for `completionEnd`, but Nova 2.5 Sonic keeps the session open for the next caller turn, so it doesn't send `completionEnd` until the client closes the session. What it does send at the end of the reply is a `contentEnd` event for the assistant's `AUDIO` content with `stopReason` set to `END_TURN`. Once I treated that event as the end of the turn, every call finished cleanly.

```python
elif "contentEnd" in event:
    ce = event["contentEnd"]
    if ce.get("type") == "AUDIO" and ce.get("stopReason") == "END_TURN" and "first_audio" in self.marks:
        # Nova 2.5 Sonic keeps the session open, so completionEnd only arrives
        # after the session is closed. This event marks the end of the reply.
        self.marks["turn_end"] = now
        self.done.set()
```

Nova 2.5 Sonic can also start a reply during a pause in the middle of a longer caller turn, then cancel it with a `contentEnd` whose `stopReason` is `INTERRUPTED` when the caller keeps talking. The code drops the text of those cancelled replies. This happened once in the 20-call run, on `call-19`.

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

#### 5c. Smoke test with two calls

```bash
python -m src.benchmark --pipeline b --limit 2 --no-upload
```

Expected result: two lines such as `call-01 [B_nova_sonic] first audio 1062.2 ms, total 1601.4 ms, est. cost USD 0.00207`, and reply audio saved to `results/audio/B_nova_sonic_call-01_reply.wav`.

![Terminal output of the Pipeline B two-call smoke test with Amazon Nova 2.5 Sonic showing first-audio latency, total latency, and estimated cost](images/t07-pipeline-b-smoke.png)
*Figure: Smoke testing Pipeline B on two calls.*

#### 5d. Listen to the replies

Play the reply WAV files from both pipelines for the same call and compare how natural they sound.

### Step 6: Run the Full 20-Call Benchmark and Compare

#### 6a. Run both pipelines on all 20 calls

```bash
bash scripts/run_benchmark.sh
```

The script generates any missing caller audio, runs Pipeline A and then Pipeline B across all 20 calls, writes the results, uploads them to the encrypted bucket, and draws the chart.

Expected result: a Markdown comparison table printed in the terminal, and the files `results/benchmark_results.csv`, `results/benchmark_results.json`, `results/benchmark_summary.json`, `results/benchmark_table.md` and `results/latency_breakdown.png`.

![Terminal output of scripts/run_benchmark.sh showing per-call timings for Pipeline A and Pipeline B, the p50/p95 comparison table, and the encrypted S3 upload](images/t08-full-benchmark.png)
*Figure: Running the full 20-call benchmark.*

#### 6b. Check the results in S3

1. In the **Amazon S3** console, open `voice-latency-autopsy/results/`.
2. Check that the CSV, JSON and Markdown files are there and encrypted with AWS KMS.

![Amazon S3 console showing the voice-latency-autopsy/results/ prefix with benchmark_results.csv, benchmark_results.json, benchmark_summary.json and benchmark_table.md](images/06-s3-results.png)
*Figure: Benchmark results uploaded to the encrypted results bucket.*

#### 6c. Open the latency chart

Open `results/latency_breakdown.png`. The left panel compares the measured end-to-end turn latency of both pipelines at p50 and p95, and a dashed line marks the 500 ms reference. The right panel shows each Pipeline A stage with its own p50 and p95.

![Latency chart with two panels: on the left, end-to-end turn latency from the end of caller speech to first agent audio, with Pipeline A at 2,625 ms p50 and 3,856 ms p95 and Pipeline B at 975 ms p50 and 1,117 ms p95, against the dashed 500 ms reference line; on the right, Pipeline A stage latencies at p50 and p95](../docs/latency_breakdown.png)
*Figure: End-to-end turn latency for both pipelines and the Pipeline A stage breakdown, at p50 and p95.*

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

In my live benchmark run, I kept `EnablePrivateLink=false` to avoid hourly interface endpoint charges, so this optional console view is omitted here.

#### 7c. Check the flow logs

Flow logs arrive in S3 after a few minutes. To see them from inside the VPC, run the benchmark from an Amazon EC2 instance or another compute resource in the private subnet, then open `flow-logs/AWSLogs/` in the results bucket.

**Note:** running the benchmark from your laptop still uses the public service endpoints, even when the VPC endpoints exist. Private routing only applies to clients inside the VPC.

Because `EnablePrivateLink` stayed `false` during the pay-per-use run, no VPC Flow Logs objects were generated in this benchmark run.

### Benchmark Results: Pipeline A vs. Pipeline B

#### Per-stage latency

| Stage | Pipeline A p50 (ms) | Pipeline A p95 (ms) | Pipeline B p50 (ms) | Pipeline B p95 (ms) |
|---|---:|---:|---:|---:|
| STT first partial (from first audio sent) | 654 | 738 | n/a | n/a |
| STT final transcript (from end of speech) | 672 | 765 | n/a | n/a |
| LLM time to first token (Amazon Ergo) | 1,958 | 3,197 | n/a | n/a |
| LLM total (Amazon Ergo) | 1,996 | 3,262 | n/a | n/a |
| TTS time to first audio byte (Amazon Polly) | 110 | 185 | n/a | n/a |
| Nova Sonic caller transcript (from end of speech) | n/a | n/a | 602 | 744 |
| Nova Sonic first assistant text (from end of speech) | n/a | n/a | 865 | 1,007 |
| **End-to-end: end of speech to first agent audio** | **2,625** | **3,856** | **975** | **1,117** |
| End-to-end: end of speech to last agent audio | 2,702 | 3,985 | 1,766 | 2,164 |

#### Cost per call

| Metric | Pipeline A | Pipeline B |
|---|---:|---:|
| Estimated cost per call, mean (USD) | 0.00647 | 0.00287 |
| Input tokens per call, mean | 117 | 1,179 |
| Output tokens per call, mean | 580 | 191 |
| Failed calls out of 20 | 0 | 0 |

#### Results by call type

| Call type | Calls | Pipeline A end-to-end first audio p50 (ms) | Pipeline B end-to-end first audio p50 (ms) |
|---|---:|---:|---:|
| Healthcare clinic | 10 | 2,692 | 992 |
| Banking card support | 10 | 2,265 | 959 |
| Short turns | 6 | 2,519 | 1,031 |
| Medium turns | 8 | 2,819 | 986 |
| Complex turns | 6 | -306 | 880 |

#### What the autopsy showed

Amazon Ergo dominated Pipeline A. The final Transcribe transcript arrived about 672 ms after the caller stopped speaking at p50, and Polly produced its first audio byte about 110 ms after it was asked. In between, Ergo took 1,958 ms at p50 and 3,197 ms at p95 just to produce its first token, and its full response took 1,996 ms at p50. Starting Polly on Ergo's first sentence helped, but it couldn't hide a model that spends most of its time reasoning before it says anything. Pipeline A ended up at 2,625 ms p50 and 3,856 ms p95 from the end of the caller's speech to the first agent audio.

Pipeline B, Amazon Nova 2.5 Sonic, answered in 975 ms at p50 and 1,117 ms at p95. That is about 2.7 times faster than Pipeline A at p50 and about 3.5 times faster at p95, and it was also steadier: its slowest call took 1,138 ms. It was cheaper too, at USD 0.00287 per call on average compared with USD 0.00647 for Pipeline A. Neither pipeline got under the 500 ms reference, though. Even Nova 2.5 Sonic left roughly a second of silence after the caller stopped talking, so there is still room to tune endpointing and prompts.

The surprise was in the complex turns. Four of the six complex calls (`call-09`, `call-15`, `call-17` and `call-19`) have a pause of about 600 ms between sentences, and on those calls Amazon Transcribe Streaming treated the pause as the end of the turn. Pipeline A answered the first sentence while the caller was still asking the second one, which is why its end-to-end latency is negative on those four calls and why the complex-turn p50 for Pipeline A is -306 ms. On two more calls with a pause (`call-11` and `call-13`), Transcribe also returned only the first sentence, but the reply started after the caller had finished. Nova 2.5 Sonic waited for the whole turn on all 20 calls and transcribed every sentence. For a cascaded pipeline, this is a turn-taking problem as much as a latency problem, and it is the kind of thing a caller experiences as the agent talking over them.

### Cost Estimate

The benchmark is pay-per-use. These are the `us-east-1` on-demand list prices used by the code:

- **Amazon Polly** for the 20 caller recordings and Pipeline A replies: USD 16 per million characters for neural voices (USD 30 for generative). In my run: USD 0.095 (USD 0.030 for the 20 caller recordings, 1,905 characters, plus USD 0.065 for the Pipeline A replies, 4,050 characters).
- **Amazon Transcribe Streaming**: USD 0.0001667 per second of audio. In my run: USD 0.024 for 20 calls (142 seconds of streamed audio, including the trailing silence).
- **Amazon Ergo** (`us.amazon.ergo-1.0`, US Geo): USD 1.10 per million input tokens and USD 3.30 per million output tokens. In my run: USD 0.041 for 20 calls (2,339 input and 11,609 output tokens).
- **Amazon Nova 2.5 Sonic**: USD 3.00 per million speech input tokens, USD 12.00 per million speech output tokens, USD 0.33 per million text input tokens and USD 2.75 per million text output tokens. In my run: USD 0.057 for 20 calls (5,603 speech input, 17,972 text input, 2,602 speech output and 1,218 text output tokens).
- **Amazon S3 and AWS KMS**: a few cents at most for a small number of objects and requests; the KMS key has no monthly charge until it is used beyond the free request allowance, and it is deleted at cleanup.
- **AWS PrivateLink (optional)**: about USD 0.01 per hour per interface endpoint per Availability Zone, plus data processing. Three endpoints for one hour are about USD 0.03.

**Total for the default run (without PrivateLink): estimated under USD 0.50.** The actual total from my live run, based on reported usage and list prices: about **USD 0.22**.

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

![Terminal output of scripts/teardown.sh ending with Teardown complete, followed by describe-stacks reporting the stack does not exist and head-bucket returning 404 Not Found](images/t09-teardown.png)
*Figure: Cleaning up all benchmark resources and confirming the stack and bucket are gone.*

**Note:** the KMS key is scheduled for deletion with a 7-day waiting period. You are not charged for a key while it is pending deletion.

### Troubleshooting

- **Symptom:** `ValidationException` from Amazon Bedrock mentioning `temperature`. **Likely cause:** the `ConverseStream` request sent `temperature` in `inferenceConfig`. **Fix:** send only `inferenceConfig={"maxTokens": ...}` to Amazon Ergo.
- **Symptom:** `ValidationException` saying the model ID is invalid for Amazon Ergo. **Likely cause:** calling `amazon.ergo-1.0` directly. **Fix:** use the inference profile `us.amazon.ergo-1.0`, because in-Region inference isn't supported for Ergo.
- **Symptom:** `AttributeError: 'BedrockRuntime' object has no attribute 'invoke_model_with_bidirectional_stream'`. **Likely cause:** calling Nova Sonic through boto3, which hides this HTTP/2 operation. **Fix:** use `aws-sdk-bedrock-runtime` with `AWSCRTHTTPClient`, as `src/pipeline_b_nova_sonic.py` does.
- **Symptom:** `pip` reports a dependency conflict between `amazon-transcribe` and `awscrt`. **Likely cause:** `amazon-transcribe` 0.6.4 declares `awscrt~=0.26.1`. **Fix:** install it with `pip install --no-deps amazon-transcribe==0.6.4`, which `scripts/deploy.sh` already does.
- **Symptom:** `aws sts get-caller-identity` works, but Amazon Transcribe Streaming or Nova 2.5 Sonic fails to find credentials. **Likely cause:** you signed in with `aws login`, and the AWS CRT credential chain used by `amazon-transcribe` and `aws-sdk-bedrock-runtime` cannot read that session. **Fix:** the benchmark bridges the boto3-resolved credentials into environment variables in `src/config.py`; make sure you run it through `python -m src.benchmark`.
- **Symptom:** Amazon Ergo returns empty or cut-off replies. **Likely cause:** `maxTokens` is too low, because Ergo spends output tokens on reasoning before the answer. **Fix:** raise `MAX_TOKENS` to 1024 or more; the default is 4096.
- **Symptom:** the Nova 2.5 Sonic call never finishes even though the reply audio arrived. **Likely cause:** waiting for `completionEnd`, which Nova 2.5 Sonic only sends after the session is closed. **Fix:** treat the assistant `AUDIO` `contentEnd` with `stopReason` `END_TURN` as the end of the turn.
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

Across the 20 calls, Amazon Nova 2.5 Sonic answered faster than the cascaded pipeline at both percentiles, with 975 ms p50 and 1,117 ms p95 against 2,625 ms p50 and 3,856 ms p95, and it cost less per call, USD 0.00287 against USD 0.00647. The cascaded pipeline also answered four complex calls before the caller had finished speaking, which no latency number alone would have shown.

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
