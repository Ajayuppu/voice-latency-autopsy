"""Generate docs/architecture.drawio (draw.io, native AWS4 shapes) for the voice latency autopsy."""

from pathlib import Path
from xml.sax.saxutils import quoteattr

OUT = Path(__file__).resolve().parent.parent / "architecture.drawio"
PW, PH = 1420, 970
cells: list[str] = []


def vertex(id_, value, style, x, y, w, h, parent="1"):
    cells.append(
        f'<mxCell id={quoteattr(id_)} value={quoteattr(value)} style={quoteattr(style)} vertex="1" '
        f'parent={quoteattr(parent)}><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>'
    )


def edge(id_, src, tgt, style, points=(), label="", exit_=None, entry=None, srcpt=None, tgtpt=None, lx=None, ly=None):
    st = style
    if exit_:
        st += f"exitX={exit_[0]};exitY={exit_[1]};exitDx=0;exitDy=0;"
    if entry:
        st += f"entryX={entry[0]};entryY={entry[1]};entryDx=0;entryDy=0;"
    arr = ""
    if points:
        arr += '<Array as="points">' + "".join(f'<mxPoint x="{x}" y="{y}"/>' for x, y in points) + "</Array>"
    if srcpt:
        arr += f'<mxPoint x="{srcpt[0]}" y="{srcpt[1]}" as="sourcePoint"/>'
    if tgtpt:
        arr += f'<mxPoint x="{tgtpt[0]}" y="{tgtpt[1]}" as="targetPoint"/>'
    off = f' x="{lx}" y="{ly}"' if lx is not None else ""
    s = f" source={quoteattr(src)}" if src else ""
    t = f" target={quoteattr(tgt)}" if tgt else ""
    cells.append(
        f'<mxCell id={quoteattr(id_)} value={quoteattr(label)} style={quoteattr(st)} edge="1" parent="1"{s}{t}>'
        f'<mxGeometry{off} relative="1" as="geometry">{arr}</mxGeometry></mxCell>'
    )


RES = (
    "sketch=0;points=[[0,0,0],[0.25,0,0],[0.5,0,0],[0.75,0,0],[1,0,0],[0,1,0],[0.25,1,0],[0.5,1,0],[0.75,1,0],[1,1,0],"
    "[0,0.25,0],[0,0.5,0],[0,0.75,0],[1,0.25,0],[1,0.5,0],[1,0.75,0]];outlineConnect=0;fontColor=#232F3E;"
    "strokeColor=#ffffff;dashed=0;verticalLabelPosition=bottom;verticalAlign=top;align=center;html=1;fontSize=13;"
    "fontStyle=0;aspect=fixed;shape=mxgraph.aws4.resourceIcon;"
)
GEN = (
    "sketch=0;outlineConnect=0;fontColor=#232F3E;gradientColor=none;strokeColor=none;dashed=0;verticalLabelPosition=bottom;"
    "verticalAlign=top;align=center;html=1;fontSize=13;fontStyle=0;aspect=fixed;pointerEvents=1;shape=mxgraph.aws4."
)
GRP = (
    "outlineConnect=0;gradientColor=none;html=1;whiteSpace=wrap;fontSize=15;fontStyle=1;container=0;pointerEvents=0;"
    "collapsible=0;recursiveResize=0;shape=mxgraph.aws4.group;"
)
C_ML, C_STORAGE, C_SEC, C_NET, C_GENERAL = "#01A88D", "#7AA116", "#DD344C", "#8C4FFF", "#232F3E"
MONO = 'font face="Courier New"'


def res_icon(id_, res, color, label, cx, y, size=70):
    vertex(id_, label, RES + f"fillColor={color};resIcon=mxgraph.aws4.{res};", cx - size / 2, y, size, size)


def pill(id_, text, x, y, w, color, fill):
    vertex(
        id_, text,
        f"rounded=1;arcSize=50;whiteSpace=wrap;html=1;fillColor={fill};strokeColor={color};fontColor={color};"
        "fontSize=11;fontStyle=1;align=center;verticalAlign=middle;",
        x, y, w, 24,
    )


EDGE = (
    "edgeStyle=orthogonalEdgeStyle;rounded=0;orthogonalLoop=1;jettySize=auto;html=1;endArrow=block;endFill=1;"
    "strokeWidth=1.6;fontSize=11;fontColor=#232F3E;labelBackgroundColor=#FFFFFF;"
)
A_EDGE = EDGE + "strokeColor=#C77700;"
B_EDGE = EDGE + "strokeColor=#7B3FE4;"
RET_EDGE = EDGE + "strokeColor=#6B7785;dashed=1;dashPattern=6 4;fontColor=#4A5568;"
STORE_EDGE = EDGE + "strokeColor=#5B8A0F;"
OPT_EDGE = EDGE + "strokeColor=#8C4FFF;dashed=1;dashPattern=6 4;"

# ---------------- title ----------------
vertex("title", "Private Voice Agent Latency Autopsy on AWS",
       "text;html=1;align=left;verticalAlign=middle;fontSize=28;fontStyle=1;fontColor=#232F3E;", 40, 18, 900, 40)
vertex("subtitle",
       "The same 20 caller recordings through a cascaded pipeline and a speech-to-speech pipeline, timed millisecond by millisecond",
       "text;html=1;align=left;verticalAlign=middle;fontSize=14;fontColor=#5A6C86;", 40, 60, 1000, 24)

# legend
vertex("legend", "", "rounded=0;whiteSpace=wrap;html=1;fillColor=#FFFFFF;strokeColor=#B7B7B7;", 1060, 14, 300, 80)
vertex("legend_t", "<b>Legend</b>", "text;html=1;align=left;verticalAlign=middle;fontSize=12;fontColor=#232F3E;", 1072, 16, 100, 18)
edge("leg1", None, None, "endArrow=block;endFill=1;html=1;strokeColor=#C77700;strokeWidth=1.6;", srcpt=(1072, 46), tgtpt=(1122, 46))
edge("leg2", None, None, "endArrow=block;endFill=1;html=1;strokeColor=#7B3FE4;strokeWidth=1.6;", srcpt=(1072, 64), tgtpt=(1122, 64))
edge("leg3", None, None, "endArrow=block;endFill=1;html=1;strokeColor=#6B7785;strokeWidth=1.6;dashed=1;dashPattern=6 4;", srcpt=(1072, 82), tgtpt=(1122, 82))
vertex("leg1t", "Pipeline A audio and text flow", "text;html=1;align=left;verticalAlign=middle;fontSize=12;fontColor=#232F3E;", 1130, 36, 220, 20)
vertex("leg2t", "Pipeline B audio flow", "text;html=1;align=left;verticalAlign=middle;fontSize=12;fontColor=#232F3E;", 1130, 54, 220, 20)
vertex("leg3t", "Timings and agent audio returned", "text;html=1;align=left;verticalAlign=middle;fontSize=12;fontColor=#232F3E;", 1130, 72, 220, 20)

# ---------------- left: local benchmark harness ----------------
vertex("harness", "", "rounded=1;arcSize=4;whiteSpace=wrap;html=1;fillColor=#F4F7FC;strokeColor=#527FFF;strokeWidth=2;", 40, 115, 290, 820)
vertex("harness_t", "<b>Local Benchmark Harness</b>", "text;html=1;align=center;verticalAlign=middle;fontSize=17;fontColor=#2A4DBF;", 50, 126, 270, 26)
vertex("harness_s", "Runs on your laptop or in AWS CloudShell", "text;html=1;align=center;verticalAlign=middle;fontSize=12;fontColor=#5A6C86;", 50, 152, 270, 20)

vertex("client", "<b>Benchmark client</b><br>Python 3.12+<br>asyncio + boto3", GEN + f"client;fillColor={C_GENERAL};", 153, 195, 64, 64)
vertex("wavs", "<b>20 test calls</b><br>WAV, 16 kHz mono PCM<br>10 clinic + 10 banking<br>generated once with Amazon Polly",
       "shape=document;whiteSpace=wrap;html=1;boundedLbl=1;fillColor=#FFFFFF;strokeColor=#527FFF;fontColor=#232F3E;fontSize=12;size=0.18;",
       70, 345, 230, 110)
vertex("telemetry", "<b>Latency &amp; cost telemetry</b><br>per-stage millisecond timers<br>t0 = caller stops speaking<br>p50 / p95 + cost per call<br>CSV, JSON, Markdown, chart",
       "rounded=1;arcSize=8;whiteSpace=wrap;html=1;fillColor=#FFFFFF;strokeColor=#527FFF;fontColor=#232F3E;fontSize=12;",
       70, 560, 230, 120)
vertex("stream_note", "Audio streamed in real time<br>32 ms chunks + 2.5 s trailing silence",
       "rounded=1;arcSize=10;whiteSpace=wrap;html=1;fillColor=#FFFFFF;strokeColor=#9DB2D8;dashed=1;fontColor=#4A5568;fontSize=11;",
       70, 475, 230, 56)

edge("h1", "client", "wavs", EDGE + "strokeColor=#527FFF;endArrow=block;", exit_=(0.5, 1), entry=(0.5, 0))

# ---------------- AWS Cloud ----------------
vertex("cloud", "AWS Cloud", GRP + "grIcon=mxgraph.aws4.group_aws_cloud_alt;strokeColor=#232F3E;fillColor=none;verticalAlign=top;align=left;spacingLeft=32;fontColor=#232F3E;dashed=0;",
       370, 115, 990, 820)
vertex("region", "Region: us-east-1", "text;html=1;align=right;verticalAlign=middle;fontSize=13;fontStyle=1;fontColor=#147EBA;", 1150, 122, 190, 24)

# Pipeline A
vertex("pa", "", "rounded=1;arcSize=4;whiteSpace=wrap;html=1;fillColor=#FFF8EF;strokeColor=#ED7100;strokeWidth=2;", 400, 160, 930, 240)
vertex("pa_t", "<b>Pipeline A: Cascaded Voice</b>  &#183;  speech to text &#8594; language model &#8594; text to speech",
       "text;html=1;align=left;verticalAlign=middle;fontSize=15;fontColor=#B35C00;", 416, 168, 700, 24)

res_icon("transcribe", "transcribe", C_ML,
         f"<b>Amazon Transcribe</b><br>Streaming<br><font style=\"font-size:11px\">partial + final transcripts</font>", 540, 205)
res_icon("ergo", "bedrock", C_ML,
         f"<b>Amazon Bedrock</b><br>Amazon Ergo 1.0<br><font {MONO} style=\"font-size:11px\">us.amazon.ergo-1.0</font>"
         "<br><font style=\"font-size:11px\">ConverseStream</font>", 865, 205)
res_icon("polly", "polly", C_ML,
         f"<b>Amazon Polly</b><br>Neural voice<br><font style=\"font-size:11px\">text to speech, PCM 16 kHz</font>", 1190, 205)

edge("a1", "transcribe", "ergo", A_EDGE, label="final transcript", exit_=(1, 0.5), entry=(0, 0.5))
edge("a2", "ergo", "polly", A_EDGE, label="first sentence<br>(streamed text)", exit_=(1, 0.5), entry=(0, 0.5))

pill("m_stt", "STT TTFB", 495, 358, 90, "#B35C00", "#FFFFFF")
pill("m_llm", "LLM TTFT", 820, 358, 90, "#B35C00", "#FFFFFF")
pill("m_tts", "TTS TTFB", 1145, 358, 90, "#B35C00", "#FFFFFF")

# Pipeline B
vertex("pb", "", "rounded=1;arcSize=4;whiteSpace=wrap;html=1;fillColor=#F7F2FE;strokeColor=#8C4FFF;strokeWidth=2;", 400, 420, 930, 215)
vertex("pb_t", "<b>Pipeline B: Unified Speech-to-Speech</b>  &#183;  one model listens and speaks",
       "text;html=1;align=left;verticalAlign=middle;fontSize=15;fontColor=#6B2FD6;", 416, 428, 700, 24)
res_icon("sonic", "bedrock", C_ML, "", 560, 470)
vertex("sonic_lbl",
       f"<b>Amazon Bedrock &#8211; Amazon Nova 2.5 Sonic</b><br><font {MONO}>amazon.nova-2-5-sonic</font><br>"
       "InvokeModelWithBidirectionalStream<br>HTTP/2 bidirectional stream &#183; speech in 16 kHz &#8594; speech out 24 kHz",
       "text;html=1;align=left;verticalAlign=middle;fontSize=13;fontColor=#232F3E;", 650, 466, 420, 80)
pill("m_sonic", "Single hop: end of caller speech &#8594; first agent audio", 650, 560, 380, "#6B2FD6", "#FFFFFF")

# Shared storage & security
vertex("store", "", "rounded=1;arcSize=4;whiteSpace=wrap;html=1;fillColor=#F6FAF1;strokeColor=#7AA116;strokeWidth=2;", 400, 675, 930, 240)
vertex("store_t", "<b>Shared Private Storage &amp; Security</b>",
       "text;html=1;align=left;verticalAlign=middle;fontSize=15;fontColor=#4E7510;", 416, 683, 600, 24)
res_icon("s3", "s3", C_STORAGE,
         "<b>Amazon S3 bucket</b><br><font style=\"font-size:11px\">private, KMS-encrypted<br>audio, transcripts,<br>CSV / JSON results<br>7-day auto-expiry</font>", 520, 720, 64)
res_icon("kms", "key_management_service", C_SEC,
         "<b>AWS KMS</b><br><font style=\"font-size:11px\">customer managed key<br>automatic rotation</font>", 760, 720, 64)
res_icon("iam", "identity_and_access_management", C_SEC,
         "<b>AWS IAM</b><br><font style=\"font-size:11px\">least-privilege<br>benchmark policy</font>", 960, 720, 64)
edge("k1", "kms", "s3", EDGE + "strokeColor=#DD344C;dashed=1;dashPattern=6 4;fontSize=11;", label="SSE-KMS", exit_=(0, 0.5), entry=(1, 0.5))

# Optional PrivateLink VPC
vertex("vpc", "", GRP + "grIcon=mxgraph.aws4.group_vpc;strokeColor=#8C4FFF;fillColor=none;dashed=1;dashPattern=6 4;verticalAlign=top;align=left;spacingLeft=30;fontColor=#8C4FFF;",
       1060, 715, 250, 185)
vertex("vpc_t", "<b>Optional private VPC</b><br><font style=\"font-size:11px\">EnablePrivateLink=true</font>",
       "text;html=1;align=left;verticalAlign=top;fontSize=12;fontColor=#6B2FD6;", 1098, 720, 205, 36)
vertex("vpce", "", RES + f"fillColor={C_NET};resIcon=mxgraph.aws4.vpc_privatelink;", 1085, 765, 44, 44)
vertex("vpce_t", "<b>AWS PrivateLink</b><br>VPC endpoints:<br>bedrock-runtime,<br>transcribestreaming, polly",
       "text;html=1;align=left;verticalAlign=top;fontSize=11;fontColor=#232F3E;", 1138, 760, 168, 62)
vertex("flowlogs", "<b>VPC Flow Logs</b> &#8594; S3 bucket",
       "text;html=1;align=left;verticalAlign=middle;fontSize=11;fontColor=#232F3E;", 1085, 858, 215, 20)

# ---------------- flows ----------------
# Harness -> Pipeline A (audio into Transcribe, enters from the left side of the icon)
edge("f_a", "wavs", "transcribe", A_EDGE, label="audio", points=[(360, 400), (360, 240)],
     exit_=(1, 0.5), entry=(0, 0.5))
# Harness -> Pipeline B
edge("f_b", "wavs", "sonic", B_EDGE, label="", points=[(345, 400), (345, 505)],
     exit_=(1, 0.5), entry=(0, 0.5))

# Returns: agent audio + timings from both pipelines back to the telemetry box
edge("r_a", "polly", None, RET_EDGE + "endArrow=none;", points=[(1345, 240), (1345, 655)], exit_=(1, 0.5),
     tgtpt=(1345, 655))
edge("r_b", "pb", None, RET_EDGE + "endArrow=none;", points=[(1345, 527)], exit_=(1, 0.5), tgtpt=(1345, 527))
vertex("junction", "", "ellipse;fillColor=#6B7785;strokeColor=none;", 1341, 651, 8, 8)
edge("r_back", None, "telemetry", RET_EDGE, points=[(1345, 655), (345, 655), (345, 620)],
     srcpt=(1345, 655), entry=(1, 0.5))
vertex("r_lbl", "timings + agent audio", "text;html=1;align=center;verticalAlign=middle;fontSize=11;fontColor=#4A5568;", 985, 636, 150, 18)

xml = (
    '<mxfile host="app.diagrams.net" agent="Grok Bot" version="32.8.8" type="device">'
    '<diagram id="voice-latency-autopsy" name="Private Voice Agent Latency Autopsy">'
    f'<mxGraphModel dx="{PW}" dy="{PH}" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" '
    f'page="1" pageScale="1" pageWidth="{PW}" pageHeight="{PH}" math="0" shadow="0" background="#FFFFFF">'
    '<root><mxCell id="0"/><mxCell id="1" parent="0"/>'
    + "".join(cells)
    + "</root></mxGraphModel></diagram></mxfile>\n"
)
OUT.write_text(xml, encoding="utf-8")
print(f"wrote {OUT} ({len(cells)} cells)")
