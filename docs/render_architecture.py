"""Render docs/architecture.png with Pillow (no Graphviz or Mermaid CLI needed).

    python docs/render_architecture.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent / "architecture.png"
S = 2  # supersampling factor for crisp text
W, H = 1600, 1000

FONT_DIR = Path("/usr/share/fonts/truetype/sand-box/google/Noto Sans")


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = [
        FONT_DIR / ("NotoSans-Bold.ttf" if bold else "NotoSans-Regular.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]
    for c in candidates:
        if c.exists():
            return ImageFont.truetype(str(c), size * S)
    return ImageFont.load_default()


C = {
    "bg": "#FFFFFF",
    "account_fill": "#F7F9FC",
    "account_line": "#232F3E",
    "harness_fill": "#EEF3FA",
    "harness_line": "#527FFF",
    "a_fill": "#FFF4E8",
    "a_line": "#E07912",
    "b_fill": "#F4EDFB",
    "b_line": "#8C4FFF",
    "priv_fill": "#F1F8F1",
    "priv_line": "#3F8624",
    "box": "#FFFFFF",
    "ink": "#16191F",
    "muted": "#4A5568",
    "s3": "#3F8624",
    "kms": "#DD344C",
    "arrow": "#232F3E",
}

img = Image.new("RGB", (W * S, H * S), C["bg"])
d = ImageDraw.Draw(img)


def xy(*vals):
    return tuple(v * S for v in vals)


def rrect(x0, y0, x1, y1, fill, outline, width=2, radius=14, dash=False):
    d.rounded_rectangle(xy(x0, y0, x1, y1), radius=radius * S, fill=fill, outline=outline, width=width * S)


def text(x, y, s, size=18, bold=False, fill=None, anchor="mm"):
    d.text(xy(x, y), s, font=font(size, bold), fill=fill or C["ink"], anchor=anchor)


def lines(cx, cy, rows, size=17, bold_first=True, fill=None, gap=1.35):
    step = size * gap
    top = cy - step * (len(rows) - 1) / 2
    for i, row in enumerate(rows):
        text(cx, top + i * step, row, size=size, bold=(bold_first and i == 0), fill=fill)


def arrow(points, color=None, width=3, dashed=False, head=12):
    color = color or C["arrow"]
    pts = [xy(*p) for p in points]
    if dashed:
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            length = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
            n = max(1, int(length / (14 * S)))
            for i in range(n):
                if i % 2 == 0:
                    a = i / n
                    b = min(1, (i + 1) / n)
                    d.line([(x0 + (x1 - x0) * a, y0 + (y1 - y0) * a), (x0 + (x1 - x0) * b, y0 + (y1 - y0) * b)],
                           fill=color, width=width * S)
    else:
        d.line(pts, fill=color, width=width * S, joint="curve")
    (x0, y0), (x1, y1) = pts[-2], pts[-1]
    import math
    ang = math.atan2(y1 - y0, x1 - x0)
    h = head * S
    left = (x1 - h * math.cos(ang - 0.45), y1 - h * math.sin(ang - 0.45))
    right = (x1 - h * math.cos(ang + 0.45), y1 - h * math.sin(ang + 0.45))
    d.polygon([(x1, y1), left, right], fill=color)


# Title
text(W / 2, 42, "Private Voice Agent Latency Autopsy on AWS", size=32, bold=True)
text(W / 2, 80, "The same 20 caller recordings through a cascaded pipeline and a speech-to-speech pipeline, timed millisecond by millisecond",
     size=17, fill=C["muted"])

# Benchmark harness (left column)
rrect(30, 120, 350, 960, C["harness_fill"], C["harness_line"], width=3)
text(190, 150, "Benchmark Harness", size=22, bold=True, fill="#2A4DBF")
text(190, 176, "Python on your machine or CloudShell", size=14, fill=C["muted"])

rrect(55, 205, 325, 345, C["box"], C["harness_line"])
lines(190, 275, ["20 caller utterances", "10 clinic + 10 banking calls", "Amazon Polly, generated once", "16 kHz mono PCM WAV"], size=16)

rrect(55, 420, 325, 560, C["box"], C["harness_line"])
lines(190, 490, ["Real-time streaming", "32 ms audio chunks", "+ 2.5 s trailing silence", "t0 = caller stops speaking"], size=16)

rrect(55, 640, 325, 800, C["box"], C["harness_line"])
lines(190, 720, ["Millisecond timers", "per-stage and end-to-end", "p50 / p95 summary", "CSV, JSON, Markdown table"], size=16)

rrect(55, 850, 325, 935, C["box"], C["harness_line"])
lines(190, 892, ["latency_breakdown.png", "stacked p50 / p95 chart"], size=16)

arrow([(190, 345), (190, 420)], color=C["harness_line"])
arrow([(190, 800), (190, 850)], color=C["harness_line"])

# AWS account boundary
rrect(420, 120, 1570, 960, C["account_fill"], C["account_line"], width=3, radius=18)
text(445, 150, "Your AWS account  |  US East (N. Virginia) us-east-1", size=21, bold=True, anchor="lm")

# Pipeline A
rrect(450, 185, 1540, 400, C["a_fill"], C["a_line"], width=3)
text(470, 212, "Pipeline A: Cascaded voice agent", size=20, bold=True, fill="#A8560A", anchor="lm")

a_boxes = [
    (480, 245, 770, 375, ["Amazon Transcribe", "Streaming", "speech to text", "partial + final transcripts"]),
    (850, 245, 1140, 375, ["Amazon Ergo", "on Amazon Bedrock", "us.amazon.ergo-1.0", "ConverseStream"]),
    (1220, 245, 1510, 375, ["Amazon Polly", "neural voice", "text to speech", "PCM 16 kHz stream"]),
]
for x0, y0, x1, y1, rows in a_boxes:
    rrect(x0, y0, x1, y1, C["box"], C["a_line"])
    lines((x0 + x1) / 2, (y0 + y1) / 2, rows, size=16)
text(810, 292, "text", size=13, fill=C["muted"])
arrow([(770, 310), (850, 310)], color=C["a_line"])
text(1180, 292, "text", size=13, fill=C["muted"])
arrow([(1140, 310), (1220, 310)], color=C["a_line"])

# Pipeline B
rrect(450, 425, 1540, 640, C["b_fill"], C["b_line"], width=3)
text(470, 452, "Pipeline B: Unified speech-to-speech voice agent", size=20, bold=True, fill="#6B2FD6", anchor="lm")
rrect(530, 480, 1320, 615, C["box"], C["b_line"])
lines(925, 547, ["Amazon Nova 2.5 Sonic on Amazon Bedrock", "amazon.nova-2-5-sonic",
                "InvokeModelWithBidirectionalStream (HTTP/2)",
                "speech in 16 kHz  ->  speech out 24 kHz, one model"], size=17)

# Storage row
rrect(450, 665, 990, 800, C["box"], C["s3"], width=3)
lines(720, 732, ["Amazon S3 results bucket", "caller audio, agent replies,", "transcripts, CSV / JSON results", "public access blocked, 7-day expiry"], size=16)

rrect(1020, 665, 1540, 800, C["box"], C["kms"], width=3)
lines(1280, 732, ["AWS KMS customer managed key", "SSE-KMS encryption for every object", "automatic key rotation enabled"], size=16)
arrow([(1020, 732), (992, 732)], color=C["kms"], dashed=True)
text(1006, 712, "", size=12)

# Optional PrivateLink
rrect(450, 820, 1540, 940, C["priv_fill"], C["priv_line"], width=3)
text(470, 845, "Optional: private VPC + AWS PrivateLink (EnablePrivateLink=true, off by default)", size=18, bold=True,
     fill="#2D6319", anchor="lm")
text(470, 880, "Interface endpoints: bedrock-runtime, transcribestreaming, polly   |   S3 gateway endpoint (no hourly charge)",
     size=16, anchor="lm")
text(470, 910, "No internet gateway. VPC Flow Logs are delivered to the S3 results bucket to verify the traffic path.",
     size=16, anchor="lm")

# Harness -> pipelines
arrow([(325, 470), (400, 470), (400, 310), (480, 310)], color=C["a_line"])
text(392, 290, "audio", size=13, fill=C["muted"], anchor="rm")
arrow([(325, 510), (380, 510), (380, 547), (530, 547)], color=C["b_line"])

# Pipeline outputs -> timers
arrow([(1510, 310), (1528, 310), (1528, 404)], color=C["a_line"])
arrow([(1320, 547), (1528, 547), (1528, 404)], color=C["b_line"])
d.ellipse(xy(1528 - 5, 404 - 5, 1528 + 5, 404 + 5), fill=C["arrow"])
d.line([xy(1528, 404), xy(1330, 404)], fill=C["arrow"], width=3 * S)
text(1318, 404, "timings + agent audio", size=13, fill=C["muted"], anchor="rm")
arrow([(1130, 404), (405, 404), (405, 700), (325, 700)], color=C["arrow"], dashed=True)

# timers -> S3 results bucket
arrow([(325, 740), (360, 740), (360, 772), (450, 772)], color=C["s3"])

img = img.resize((W, H), Image.LANCZOS)
img.save(OUT, optimize=True)
print(f"Saved {OUT}")
