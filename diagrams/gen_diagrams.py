"""Dark-theme draw.io diagrams (AWS icon set) for the battery fleet trading platform.

Run:    python -I diagrams/gen_diagrams.py        -> diagrams/architecture.drawio (3 pages)
Export: python -I diagrams/export_png.py          -> diagrams/png/*.png (2x, dark)

Layout rules: 16:9 canvas, left-to-right flow, lanes instead of spaghetti,
numbered arrows that never cross, short labels, the energy path in electric yellow.
"""
import html
import json
import itertools
import pathlib

OUT = pathlib.Path(__file__).resolve().parent / "architecture.drawio"
_ids = itertools.count(2)

# ---- theme ---------------------------------------------------------------
BG = "#0B0F19"
PANEL = "#111827"
CARD = "#161E2E"
TXT = "#E6EDF3"
SUB = "#8B949E"
LINE = "#30363D"
HERO = "#FACC15"     # electric yellow: the hero colour (energy)
AWS = "#FF9900"
BLUE = "#3B82F6"
PURPLE = "#A78BFA"
TEAL = "#2DD4BF"
PINK = "#F472B6"
RED = "#F87171"
FONT = "fontFamily=Helvetica;"


def esc(s):
    return html.escape(s, quote=True)


class Page:
    def __init__(self, name, w=1920, h=1080):
        self.name, self.w, self.h, self.cells = name, w, h, []

    def _v(self, style, value, x, y, w, h):
        cid = f"c{next(_ids)}"
        self.cells.append(f'<mxCell id="{cid}" value="{esc(value)}" style="{style}" vertex="1" parent="1">'
                          f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
        return cid

    # ---- building blocks ------------------------------------------------
    def zone(self, label, x, y, w, h, color, dashed=False, fill="none", icon=None, size=15):
        style = (f"{FONT}rounded=1;arcSize=2;whiteSpace=wrap;html=1;fillColor={fill};strokeColor={color};strokeWidth=1.5;"
                 f"verticalAlign=top;align=left;spacingLeft={40 if icon else 14};spacingTop=8;fontSize={size};fontStyle=1;"
                 f"fontColor={SUB if color == LINE else color};{'dashed=1;dashPattern=6 4;' if dashed else ''}container=0;")
        z = self._v(style, label, x, y, w, h)
        if icon:
            self.aws_icon(icon, "", x + 10, y + 8, color, 22)
        return z

    def aws_icon(self, res, label, x, y, color, size=52):
        style = (f"{FONT}sketch=0;outlineConnect=0;fontColor={TXT};gradientColor=none;fillColor={color};strokeColor=none;"
                 "dashed=0;verticalLabelPosition=bottom;verticalAlign=top;align=center;html=1;fontSize=12;"
                 f"aspect=fixed;shape=mxgraph.aws4.resourceIcon;resIcon=mxgraph.aws4.{res};whiteSpace=wrap;")
        return self._v(style, label, x, y, size, size)

    def card(self, title, sub, x, y, w=200, h=64, accent=BLUE, fill=CARD, tsize=15, glow=False):
        val = (f"<div style='line-height:1.25'><b style='font-size:{tsize}px;color:{TXT}'>{esc(title)}</b>"
               f"{'<br><span style=&quot;font-size:11.5px;color:' + SUB + '&quot;>' + esc(sub) + '</span>' if sub else ''}</div>")
        style = (f"{FONT}rounded=1;arcSize=12;whiteSpace=wrap;html=1;fillColor={fill};strokeColor={accent};strokeWidth=2;"
                 f"fontColor={TXT};align=center;verticalAlign=middle;spacing=6;"
                 f"{'shadow=1;' if glow else ''}")
        return self._v(style, val, x, y, w, h)

    def pill(self, t, x, y, w, color):
        style = (f"{FONT}rounded=1;arcSize=50;html=1;fillColor={color};strokeColor=none;fontColor={BG};fontStyle=1;"
                 "fontSize=11;align=center;verticalAlign=middle;")
        return self._v(style, t, x, y, w, 22)

    def num(self, n, x, y, color=AWS):
        style = (f"{FONT}ellipse;html=1;aspect=fixed;fillColor={color};strokeColor={BG};strokeWidth=3;fontColor={BG};"
                 "fontStyle=1;fontSize=13;align=center;verticalAlign=middle;")
        return self._v(style, str(n), x, y, 28, 28)

    def text(self, t, x, y, w, h, size=13, color=TXT, bold=False, align="left"):
        style = (f"{FONT}text;html=1;whiteSpace=wrap;strokeColor=none;fillColor=none;align={align};verticalAlign=top;"
                 f"fontSize={size};fontColor={color};fontStyle={1 if bold else 0};")
        return self._v(style, t, x, y, w, h)

    def arrow(self, a, b, color=SUB, label="", dashed=False, width=2.5, exit=None, entry=None, pts=None):
        style = (f"{FONT}edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;endArrow=blockThin;endFill=1;endSize=7;"
                 f"strokeColor={color};strokeWidth={width};fontSize=12;fontStyle=1;fontColor={color};"
                 f"labelBackgroundColor={BG};{'dashed=1;dashPattern=6 4;' if dashed else ''}")
        if exit:
            style += f"exitX={exit[0]};exitY={exit[1]};exitDx=0;exitDy=0;exitPerimeter=0;"
        if entry:
            style += f"entryX={entry[0]};entryY={entry[1]};entryDx=0;entryDy=0;entryPerimeter=0;"
        geo = '<mxGeometry relative="1" as="geometry">'
        if pts:
            geo += '<Array as="points">' + "".join(f'<mxPoint x="{px}" y="{py}"/>' for px, py in pts) + "</Array>"
        geo += "</mxGeometry>"
        cid = f"c{next(_ids)}"
        self.cells.append(f'<mxCell id="{cid}" value="{esc(label)}" style="{style}" edge="1" parent="1" '
                          f'source="{a}" target="{b}">{geo}</mxCell>')
        return cid

    def header(self, kicker, title, sub):
        self.pill(kicker, 48, 34, 16 + 7.4 * len(kicker), HERO)
        self.text(title, 44, 62, self.w - 90, 50, size=34, bold=True)
        self.text(sub, 46, 112, self.w - 90, 26, size=16, color=SUB)

    def xml(self):
        return (f'<diagram name="{esc(self.name)}" id="p{next(_ids)}">'
                f'<mxGraphModel dx="1600" dy="900" grid="0" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" '
                f'page="1" pageScale="1" pageWidth="{self.w}" pageHeight="{self.h}" background="{BG}" math="0" shadow="0">'
                f'<root><mxCell id="0"/><mxCell id="1" parent="0"/>{"".join(self.cells)}</root></mxGraphModel></diagram>')


GREEN = "#34D399"
RES = pathlib.Path(__file__).resolve().parent.parent / "results" / "summary.json"


# =========================================================================
# 1. Architecture
# =========================================================================
def architecture():
    p = Page("vpp-architecture")
    p.header("ENERGY TRADING · AI · AWS", "AI Battery Fleet Trading Platform on AWS",
             "Probabilistic GB power-price forecasts · fleet MILP co-optimising revenue vs. battery wear · "
             "pre-trade risk gate · grounded Nova copilot · fully serverless")

    p.text("OUTSIDE AWS", 48, 176, 240, 20, size=12, color=SUB, bold=True)
    mkt = p.card("Elexon BMRS", "GB half-hourly market index", 48, 257, 240, 66, accent=HERO)
    sites = p.card("Battery sites × 12", "290 MW / 500 MWh · MQTT", 48, 470, 240, 66, accent=GREEN)
    desk = p.card("Trading desk", "asks “why did we discharge?”", 48, 840, 240, 66, accent=PINK)
    gh = p.card("GitHub Actions", "keyless via OIDC", 48, 960, 240, 66, accent=TXT)

    p.zone("AWS Cloud  ·  ap-south-1", 330, 166, 1542, 880, "#C9D1D9", size=15)

    # lane A: trading loop
    p.zone("TRADING LOOP  ·  every settlement period", 356, 210, 1490, 250, LINE, fill=PANEL, size=12)
    sched = p.card("EventBridge Scheduler", "cron :02 / :32", 380, 310, 190, 66, accent=PINK)
    p.zone("AWS Step Functions  ·  JSONata state machine", 600, 244, 1230, 200, PINK, size=12)
    ing = p.card("Ingest", "Lambda · pull + persist", 630, 310, 200, 66, accent=AWS)
    plan = p.card("Plan", "P10/P50/P90 forecast · fleet MILP", 870, 302, 240, 82, accent=HERO, glow=True)
    risk = p.card("Pre-trade risk gate", "7 deterministic checks", 1150, 310, 210, 66, accent=RED)
    disp = p.card("Dispatch", "setpoints → digital twins", 1400, 268, 200, 62, accent=GREEN)
    halt = p.card("Halt (fail-safe)", "hold fleet at 0 MW", 1400, 360, 200, 62, accent=RED)

    # lane B: data, state, audit
    p.zone("DATA  ·  STATE  ·  AUDIT", 356, 480, 1490, 230, LINE, fill=PANEL, size=12)
    kms = p.card("AWS KMS", "one CMK · rotation · encrypts all", 380, 562, 220, 66, accent=RED)
    s3 = p.card("Amazon S3", "market Parquet · hash-chained ledger", 860, 562, 260, 66, accent=GREEN)
    ddb = p.card("DynamoDB", "fleet SoC · plan · ledger head", 1150, 562, 210, 66, accent=BLUE)
    iot = p.card("AWS IoT Core", "MQTT telemetry · topic rule", 1630, 562, 200, 66, accent=TEAL)

    # lane C: intelligence + observability
    p.zone("COPILOT  ·  OBSERVABILITY  ·  SUPPLY CHAIN", 356, 750, 1490, 270, LINE, fill=PANEL, size=12)
    cop = p.card("Copilot Lambda", "grounded on the audited plan", 630, 840, 210, 66, accent=PURPLE)
    nova = p.card("Amazon Bedrock", "Nova Lite · Converse API", 880, 840, 230, 66, accent=TEAL)
    gr = p.card("Bedrock Guardrails", "no advice · no risk override", 1150, 840, 210, 66, accent=RED)
    cw = p.card("CloudWatch + X-Ray", "P&L · SoC · data-age alarms", 1400, 840, 230, 66, accent=PINK)
    ecr = p.card("Amazon ECR", "arm64 image · immutable SHA", 380, 960, 220, 66, accent=AWS)

    # flows (numbered)
    p.arrow(mkt, ing, HERO, exit=(1, 0.5), entry=(0.5, 0), pts=[(730, 290)])
    p.num(1, 450, 276, HERO)
    p.arrow(sched, ing, PINK, exit=(1, 0.5), entry=(0, 0.5))
    p.arrow(ing, plan, HERO, exit=(1, 0.5), entry=(0, 0.5))
    p.num(2, 836, 312, HERO)
    p.arrow(plan, risk, HERO, exit=(1, 0.5), entry=(0, 0.5))
    p.num(3, 1116, 312, HERO)
    p.arrow(risk, disp, GREEN, "pass", exit=(1, 0.3), entry=(0, 0.5))
    p.arrow(risk, halt, RED, "block", exit=(1, 0.7), entry=(0, 0.5))
    p.arrow(plan, s3, GREEN, "audit", exit=(0.5, 1), entry=(0.5, 0))
    p.arrow(risk, ddb, BLUE, "state", exit=(0.5, 1), entry=(0.5, 0))
    p.arrow(disp, iot, TEAL, exit=(1, 0.5), entry=(0.5, 0), pts=[(1730, 299)])
    p.num(4, 1716, 455, TEAL)
    p.arrow(iot, sites, TEAL, "telemetry / setpoints", dashed=True, exit=(0.5, 1), entry=(0.5, 1),
            pts=[(1730, 732), (168, 732)])
    p.arrow(desk, cop, PURPLE, exit=(1, 0.5), entry=(0, 0.5))
    p.num(5, 450, 859, PURPLE)
    p.arrow(cop, nova, PURPLE, exit=(1, 0.5), entry=(0, 0.5))
    p.arrow(nova, gr, RED, exit=(1, 0.5), entry=(0, 0.5))
    p.arrow(gh, ecr, TXT, "push", exit=(1, 0.5), entry=(0, 0.5))
    return p


# =========================================================================
# 2. Decision loop
# =========================================================================
def decision_loop():
    p = Page("vpp-decision-loop")
    p.header("EVERY 30 MINUTES", "Forecast → optimise → risk-gate → dispatch",
             "One Step Functions execution per GB settlement period. A plan only reaches the batteries "
             "if every risk check passes; otherwise the fleet holds at 0 MW.")
    cols = [
        ("1 · MARKET DATA", AWS, [("Elexon BMRS MID", "half-hourly £/MWh, no key"), ("15-day window", "weekly-chunked pulls + retry"),
                                  ("Freshness stamp", "data age → risk + alarm"), ("S3 Parquet", "partitioned by date")]),
        ("2 · FORECAST", HERO, [("Quantile boosting", "P10 / P50 / P90"), ("Leak-free features", "lags 1/2/7 d · prev-day stats"),
                                ("Calendar", "settlement period · weekday · month"), ("Walk-forward", "pinball loss · coverage")]),
        ("3 · OPTIMISE", GREEN, [("Fleet MILP · HiGHS", "12 assets × 48 periods"), ("Physics", "SoC · η · no charge+discharge"),
                                 ("Wear cost", "Wöhler cycle-life → £/MWh"), ("Rolling horizon", "re-plan every period")]),
        ("4 · RISK GATE", RED, [("Fresh data", "kill switch if stale"), ("Price bands", "−£500 … £4,000"),
                                ("Grid + SoC", "connection cap · envelope"), ("Cycle budget", "≤ 2 cycles/day")]),
        ("5 · DISPATCH + AUDIT", TEAL, [("Setpoints", "MQTT → digital twins"), ("Ledger", "SHA-256 hash chain in S3"),
                                        ("Metrics", "EV · net MW · SoC"), ("Copilot", "explains the decision")]),
    ]
    x0, w, gap = 48, 340, 28
    heads = []
    for i, (title, color, items) in enumerate(cols):
        x = x0 + i * (w + gap)
        p.zone(title, x, 176, w, 600, color, fill=PANEL, size=14)
        heads.append(p.card(items[0][0], items[0][1], x + 20, 224, w - 40, 74, accent=color, glow=True, tsize=16))
        for j, (t, s) in enumerate(items[1:]):
            p.card(t, s, x + 20, 340 + j * 140, w - 40, 96, accent=LINE, tsize=15)
    for a, b in zip(heads, heads[1:]):
        p.arrow(a, b, SUB, exit=(1, 0.5), entry=(0, 0.5))

    # results banner
    p.zone("BACKTEST ON REAL GB PRICES  ·  290 MW / 500 MWh FLEET", 48, 812, 1824, 230, HERO, fill=PANEL, size=14)
    kpis = [("—", "£/MW/yr · forecast strategy"), ("—", "capture vs. perfect foresight"),
            ("—", "uplift vs. persistence"), ("—", "cycles / day"), ("—", "P10–P90 coverage")]
    if RES.exists():
        s = json.loads(RES.read_text())
        st = s["strategies"]
        up = st["forecast"]["pnl_gbp"] / max(st["persistence"]["pnl_gbp"], 1) - 1
        kpis = [(f"£{st['forecast']['gbp_per_mw_year']:,}", "£/MW/yr · forecast strategy"),
                (f"{st['forecast']['capture_rate'] * 100:.0f}%", "capture vs. perfect foresight"),
                (f"{up * 100:+.0f}%", "P&L vs. persistence baseline"),
                (f"{st['forecast']['cycles_per_day']}", "cycles / day (wear-aware)"),
                (f"{s['forecast']['p10_p90_coverage'] * 100:.0f}%", "P10–P90 coverage, conformal (target 80%)")]
    kw = 1824 / len(kpis)
    for i, (v, lbl) in enumerate(kpis):
        p.text(v, 48 + i * kw, 860, kw, 70, size=48, bold=True, color=HERO, align="center")
        p.text(lbl, 48 + i * kw, 950, kw, 30, size=15, color=SUB, align="center")
    return p


# =========================================================================
# 3. Delivery
# =========================================================================
def delivery():
    p = Page("vpp-delivery")
    p.header("PLATFORM ENGINEERING", "Shipping a trading platform: keyless CI, gated releases, zero leftovers",
             "Every change passes quality, IaC-security, image and secret gates. CI assumes an AWS role via OIDC, "
             "so no access keys exist anywhere.")
    dev = p.card("Pull request", "engine · infra · CI", 48, 420, 200, 70, accent=TXT)
    p.zone("GITHUB ACTIONS  ·  GATES", 300, 176, 560, 720, LINE, fill=PANEL, size=13)
    gates = [("ruff + pytest", "physics · no look-ahead · risk", GREEN), ("terraform fmt · validate · tflint", "both stacks", PURPLE),
             ("Checkov + Trivy config", "IaC misconfig → SARIF", RED), ("arm64 image + Trivy", "fail on CRITICAL", AWS),
             ("gitleaks", "full git history", PINK)]
    g = [p.card(t, s, 330, 220 + i * 130, 500, 86, accent=c, tsize=16) for i, (t, s, c) in enumerate(gates)]
    p.zone("AWS  ·  ap-south-1", 920, 176, 950, 720, "#C9D1D9", size=13)
    oidc = p.card("IAM OIDC role", "repo:main only · ECR push only", 960, 220, 260, 80, accent=RED, tsize=16)
    ecr = p.card("Amazon ECR", "immutable tag = commit SHA · scan", 960, 400, 260, 80, accent=AWS, tsize=16)
    tf = p.card("Terraform", "bootstrap · platform · S3 lockfile", 1300, 220, 260, 80, accent=PURPLE, tsize=16)
    plat = p.card("Serverless platform", "Lambda · SFN · DDB · S3 · IoT · Bedrock", 1300, 400, 520, 80, accent=HERO,
                  tsize=16, glow=True)
    guard = p.card("Guard rails", "allowed_account_ids · KMS everywhere · TLS-only · least privilege", 960, 600, 860, 80,
                   accent=GREEN, tsize=16)
    td = p.card("terraform destroy  →  verify-teardown.sh", "13 resource classes checked · nothing left billing", 960, 760,
                860, 80, accent=TEAL, tsize=16)
    p.arrow(dev, g[0], TXT, "PR", exit=(1, 0.5), entry=(0, 0.5), pts=[(276, 455), (276, 263)])
    for a, b in zip(g, g[1:]):
        p.arrow(a, b, SUB, width=2, exit=(0.5, 1), entry=(0.5, 0))
    p.arrow(g[3], oidc, AWS, "merge → OIDC", exit=(1, 0.5), entry=(0, 0.5), pts=[(900, 653), (900, 260)])
    p.arrow(oidc, ecr, AWS, exit=(0.5, 1), entry=(0.5, 0))
    p.arrow(ecr, plat, AWS, "image_uri", exit=(1, 0.5), entry=(0, 0.5))
    p.arrow(tf, plat, PURPLE, "apply", exit=(0.5, 1), entry=(0.3, 0))
    return p


pages = [architecture(), decision_loop(), delivery()]
OUT.write_text('<mxfile host="Electron" agent="gen_diagrams.py">' + "".join(pg.xml() for pg in pages) + "</mxfile>",
               encoding="utf-8")
print(f"wrote {OUT} ({len(pages)} pages)")
