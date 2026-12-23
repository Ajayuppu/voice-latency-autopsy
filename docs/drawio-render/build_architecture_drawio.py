"""Generate docs/architecture.drawio: a simple, clean AWS4 architecture diagram.

    python docs/drawio-render/build_architecture_drawio.py
"""

from pathlib import Path
from xml.sax.saxutils import quoteattr

OUT = Path(__file__).resolve().parent.parent / "architecture.drawio"
PW, PH = 1600, 900  # 16:9
cells: list[str] = []

INK, SLATE, MUTED = "#0F172A", "#475569", "#64748B"


def vertex(id_, value, style, x, y, w, h):
    cells.append(
        f'<mxCell id={quoteattr(id_)} value={quoteattr(value)} style={quoteattr(style)} vertex="1" parent="1">'
        f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>'
    )


def edge(id_, src, tgt, style, points=(), exit_=None, entry=None):
    st = style
    if exit_:
        st += f"exitX={exit_[0]};exitY={exit_[1]};exitDx=0;exitDy=0;"
    if entry:
        st += f"entryX={entry[0]};entryY={entry[1]};entryDx=0;entryDy=0;"
    arr = ""
    if points:
        arr = '<Array as="points">' + "".join(f'<mxPoint x="{x}" y="{y}"/>' for x, y in points) + "</Array>"
    cells.append(
        f'<mxCell id={quoteattr(id_)} value="" style={quoteattr(st)} edge="1" parent="1" '
        f'source={quoteattr(src)} target={quoteattr(tgt)}><mxGeometry relative="1" as="geometry">{arr}</mxGeometry></mxCell>'
    )


def label(id_, text, x, y, w, h, size=13, color=SLATE, bold=False, align="center"):
    vertex(id_, text,
           f"text;html=1;align={align};verticalAlign=middle;fontSize={size};fontStyle={1 if bold else 0};fontColor={color};",
           x, y, w, h)


RES = (
    "sketch=0;outlineConnect=0;fontColor=#0F172A;strokeColor=#ffffff;dashed=0;verticalLabelPosition=bottom;"
    "verticalAlign=top;align=center;html=1;fontSize=14;fontStyle=0;aspect=fixed;shape=mxgraph.aws4.resourceIcon;"
)
C_ML, C_STORAGE, C_SEC, C_NET, C_GENERAL = "#01A88D", "#7AA116", "#DD344C", "#8C4FFF", "#232F3E"


def res_icon(id_, res, color, cx, y, size=64):
    vertex(id_, "", RES + f"fillColor={color};resIcon=mxgraph.aws4.{res};", cx - size / 2, y, size, size)


def badge(id_, text, cx, y, w, color, fill):
    vertex(id_, text,
           f"rounded=1;arcSize=50;whiteSpace=wrap;html=1;fillColor={fill};strokeColor=none;fontColor={color};"
           "fontSize=12;fontStyle=1;align=center;verticalAlign=middle;shadow=0;",
           cx - w / 2, y, w, 26)


CARD = "rounded=1;arcSize=6;whiteSpace=wrap;html=1;shadow=1;strokeWidth=1.5;"

# ---------------- title ----------------
label("title", "Private AWS Voice Agent Architecture", 60, 34, 900, 46, size=32, color=INK, bold=True, align="left")
label("subtitle", "Cascaded 3-Hop Pipeline vs. Unified Speech-to-Speech (us-east-1)", 60, 82, 900, 28, size=17,
      color=SLATE, align="left")

# ---------------- left: benchmark client card ----------------
vertex("client_card", "", CARD + "fillColor=#F8FAFC;strokeColor=#CBD5E1;", 60, 150, 300, 690)
vertex("client_icon", "",
       "sketch=0;outlineConnect=0;gradientColor=none;fillColor=#232F3E;strokeColor=none;html=1;aspect=fixed;"
       "shape=mxgraph.aws4.client;", 170, 300, 80, 80)
label("client_name", "Benchmark Client", 80, 400, 260, 34, size=22, color=INK, bold=True)
vertex("client_div", "", "line;strokeColor=#E2E8F0;strokeWidth=1.5;", 120, 450, 180, 10)
label("client_calls", "20 Test Calls (WAV)", 80, 476, 260, 30, size=17, color=SLATE)
label("client_metrics", "Latency &amp; Cost Metrics", 80, 512, 260, 30, size=17, color=SLATE)

# ---------------- AWS Cloud ----------------
vertex("cloud", "", "rounded=1;arcSize=3;whiteSpace=wrap;html=1;fillColor=#FFFFFF;strokeColor=#CBD5E1;strokeWidth=1.5;",
       440, 150, 1100, 690)
vertex("cloud_icon", "",
       "sketch=0;outlineConnect=0;gradientColor=none;fillColor=#232F3E;strokeColor=none;html=1;"
       "shape=mxgraph.aws4.group_aws_cloud_alt;", 462, 168, 40, 26)
label("cloud_name", "AWS Cloud", 510, 166, 160, 30, size=18, color=INK, bold=True, align="left")
label("cloud_region", "us-east-1", 1320, 166, 190, 30, size=15, color=MUTED, align="right")

# Row 1: Pipeline A
vertex("pa", "", CARD + "fillColor=#FFFBF5;strokeColor=#F59E0B;", 475, 215, 1030, 225)
label("pa_t", "Pipeline A: Cascaded (3 Hops)", 500, 226, 500, 30, size=18, color="#B45309", bold=True, align="left")
A_ICON_Y = 268
PA = [(680, "transcribe", "Amazon Transcribe", "Speech &#8594; Text", "STT"),
      (990, "bedrock", "Amazon Bedrock", "Amazon Ergo 1.0", "LLM"),
      (1300, "polly", "Amazon Polly", "Text &#8594; Speech", "TTS")]
for i, (cx, res, name, sub, b) in enumerate(PA):
    res_icon(f"a{i}", res, C_ML, cx, A_ICON_Y)
    label(f"a{i}_n", name, cx - 130, A_ICON_Y + 70, 260, 24, size=15, color=INK, bold=True)
    label(f"a{i}_s", sub, cx - 130, A_ICON_Y + 93, 260, 22, size=13, color=SLATE)
    badge(f"a{i}_b", b, cx, A_ICON_Y + 120, 64, "#B45309", "#FEF3C7")

FLOW = "edgeStyle=orthogonalEdgeStyle;rounded=0;html=1;endArrow=block;endFill=1;strokeWidth=2;"
edge("a_e1", "a0", "a1", FLOW + "strokeColor=#D97706;", exit_=(1, 0.5), entry=(0, 0.5))
edge("a_e2", "a1", "a2", FLOW + "strokeColor=#D97706;", exit_=(1, 0.5), entry=(0, 0.5))

# Row 2: Pipeline B
vertex("pb", "", CARD + "fillColor=#F5F3FF;strokeColor=#7C3AED;", 475, 460, 1030, 165)
label("pb_t", "Pipeline B: Unified Speech-to-Speech (1 Hop)", 500, 471, 600, 30, size=18, color="#6D28D9", bold=True,
      align="left")
res_icon("b0", "bedrock", C_ML, 960, 506)
label("b0_n", "Amazon Nova 2.5 Sonic", 1042, 510, 300, 26, size=15, color=INK, bold=True, align="left")
label("b0_s", "Direct Audio In &#8596; Audio Out", 1042, 536, 300, 24, size=13, color=SLATE, align="left")
badge("b0_b", "1-Hop Speech-to-Speech", 960, 580, 190, "#6D28D9", "#EDE9FE")

# Row 3: Private Storage & Security
vertex("store", "", CARD + "fillColor=#F8FAFC;strokeColor=#CBD5E1;", 475, 645, 1030, 170)
label("store_t", "Private Storage &amp; Security", 500, 656, 500, 30, size=18, color=SLATE, bold=True, align="left")
S_ICON_Y = 694
for i, (cx, res, color, name, sub) in enumerate([
    (640, "s3", C_STORAGE, "Amazon S3", "Encrypted Results"),
    (880, "key_management_service", C_SEC, "AWS KMS", "CMK Encryption"),
    (1120, "identity_and_access_management", C_SEC, "AWS IAM", "Least Privilege"),
    (1360, "vpc_privatelink", C_NET, "AWS PrivateLink", "Optional Private VPC"),
]):
    res_icon(f"s{i}", res, color, cx, S_ICON_Y)
    label(f"s{i}_n", name, cx - 110, S_ICON_Y + 70, 220, 24, size=15, color=INK, bold=True)
    label(f"s{i}_s", sub, cx - 110, S_ICON_Y + 93, 220, 22, size=13, color=SLATE)

# ---------------- client <-> pipelines ----------------
BI = ("edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;startArrow=block;startFill=1;endArrow=block;endFill=1;"
      "strokeWidth=2.2;")
edge("c_a", "client_card", "pa", BI + "strokeColor=#D97706;", exit_=(1, 177.5 / 690), entry=(0, 0.5))
edge("c_b", "client_card", "pb", BI + "strokeColor=#6D28D9;", exit_=(1, 392.5 / 690), entry=(0, 0.5))
label("c_a_l", "Audio &#8644; Results", 354, 292, 92, 22, size=12, color="#B45309", bold=True)
label("c_b_l", "Audio &#8644; Results", 354, 506, 92, 22, size=12, color="#6D28D9", bold=True)

xml = (
    '<mxfile host="app.diagrams.net" agent="Grok Bot" version="32.8.8" type="device">'
    '<diagram id="voice-latency-autopsy" name="Private AWS Voice Agent Architecture">'
    f'<mxGraphModel dx="{PW}" dy="{PH}" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" '
    f'page="1" pageScale="1" pageWidth="{PW}" pageHeight="{PH}" math="0" shadow="0" background="#FFFFFF">'
    '<root><mxCell id="0"/><mxCell id="1" parent="0"/>'
    + "".join(cells)
    + "</root></mxGraphModel></diagram></mxfile>\n"
)
OUT.write_text(xml, encoding="utf-8")
print(f"wrote {OUT} ({len(cells)} cells)")
