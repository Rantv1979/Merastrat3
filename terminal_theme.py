"""Institutional light terminal theme for the Streamlit app. CSS only, no logic touches.

Ivory page (#f7f8fa), white panels with soft shadows, navy ink (#16233a),
Inter for UI text and JetBrains Mono for numerals/labels, one restrained
navy/cyan accent; green/red are reserved for up/down (and the LIVE dot).
The hero banner stays a navy gradient for contrast. Main tabs are raised
3D "keys": bevelled gradient, layered drop + inset-highlight shadows, a
hover lift, and a saturated per-tab colour when active (soft tint when
inactive). Pair with .streamlit/config.toml (base="light") so Streamlit's
own widgets/canvas grids start light too; this CSS then re-skins the app's
known card classes (.term, .oc-*, .metric-card, ...) as matched
background+text pairs on the light page.

Use: st.markdown(THEME_CSS, unsafe_allow_html=True) once after the base
<style> block; hero_html() for the top banner."""
import html

# One restrained accent per main tab, in V7 tab order (Command, Signal
# Board, Intraday Scanner, Options OI Desk, Unified Strategy, Paper Book &
# Journal, Backtest Lab). Deep enough for white text on the saturated active tab; inactive tabs
# use a soft tint of the same colour. Blue/cyan/teal family; no green/red
# (reserved for up/down).
TAB_COLORS = ["#0e7490", "#b45309", "#0369a1", "#0f766e", "#1d4ed8", "#4338ca", "#6d28d9"]


def _tab_rules():
    out = []
    for i, c in enumerate(TAB_COLORS, 1):
        out.append(
            f'body [role="tablist"] [role="tab"]:nth-child({i}){{--tc:{c} !important;}}'
        )
    return "\n".join(out)


THEME_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600;700&display=swap');

:root {
  --ui-font:'Inter',-apple-system,'Segoe UI',Roboto,sans-serif;
  --num-font:'JetBrains Mono',ui-monospace,Menlo,Consolas,monospace;
  --bg:#f7f8fa;            /* ivory page */
  --bg2:#eef1f6;           /* sidebar / recessed */
  --panel:#ffffff;         /* cards, metrics, expanders */
  --panel2:#f1f5f9;        /* hover / raised tint */
  --line:#dde3ec;          /* thin borders */
  --line2:#c3cedd;         /* stronger border / focus track */
  --ink:#16233a;           /* navy primary text */
  --ink2:#3d4f68;          /* secondary text */
  --mute:#5b6b80;          /* micro-labels, captions */
  --navy:#16233a;
  --accent:#0e7490;        /* the single cyan accent (readable on white) */
  --accent-bright:#06b6d4; /* gradient partner only */
  --accent-ink:#ffffff;    /* text on accent fill */
  --up:#15803d; --dn:#c62828; --warn:#b45309;
  --radius:10px;
  --shadow-sm:0 1px 2px rgba(22,35,58,.06), 0 4px 14px rgba(22,35,58,.05);
  --shadow-md:0 2px 4px rgba(22,35,58,.07), 0 10px 24px rgba(22,35,58,.09);
  --shadow-lg:0 4px 8px rgba(22,35,58,.08), 0 18px 40px rgba(22,35,58,.14);
}

/* ---------- fonts & base ---------- */
html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stSidebar"],
button, input, textarea, select,
[data-testid="stMarkdownContainer"], [data-testid="stWidgetLabel"] { font-family:var(--ui-font) !important; }
.term, .term *, [data-testid="stMetricValue"], [data-testid="stMetricDelta"],
[data-testid="stDataFrame"], table.oc-chain, .profit-positive, .profit-negative,
code, pre, kbd { font-family:var(--num-font) !important; font-variant-numeric:tabular-nums; }
body { -webkit-font-smoothing:antialiased; text-rendering:optimizeLegibility; }

.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"],
[data-testid="stAppViewBlockContainer"] { background:var(--bg) !important; color:var(--ink) !important; }
.block-container { padding-top:1.4rem !important; padding-bottom:2rem !important;
  padding-left:1.4rem !important; padding-right:1.4rem !important; }
[data-testid="stVerticalBlock"] { gap:.65rem !important; }
[data-testid="stHeader"] { background:rgba(247,248,250,.88) !important; backdrop-filter:blur(6px); }
[data-testid="stDecoration"] { display:none !important; }
[data-testid="stToolbar"], [data-testid="stToolbar"] button,
[data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapseButton"] { color:var(--mute) !important; }
::selection { background:rgba(14,116,144,.22); color:var(--ink); }
::-webkit-scrollbar { width:10px; height:10px; }
::-webkit-scrollbar-track { background:var(--bg2); }
::-webkit-scrollbar-thumb { background:#c3cedd; border-radius:5px; border:2px solid var(--bg2); }
::-webkit-scrollbar-thumb:hover { background:#9fb0c6; }

/* ---------- markdown / body text ----------
   Container carries the navy colour; descendants inherit, so text inside a
   card that sets its own background+colour keeps that card's colour. */
[data-testid="stMarkdownContainer"] { color:var(--ink) !important; font-size:14px; }
[data-testid="stMarkdownContainer"] p, [data-testid="stMarkdownContainer"] li,
[data-testid="stMarkdownContainer"] dd, [data-testid="stMarkdownContainer"] dt,
[data-testid="stMarkdownContainer"] blockquote { color:inherit !important; }
[data-testid="stMarkdownContainer"] p { margin-bottom:.45rem; line-height:1.55; }
h1, h2, h3, h4, h5, h6 { color:var(--ink) !important; font-family:var(--ui-font) !important; }
h1 { font-size:24px !important; font-weight:800 !important; letter-spacing:-.01em; }
h2 { font-size:17px !important; font-weight:700 !important; letter-spacing:.01em;
  border-left:3px solid var(--accent); padding-left:9px; margin-top:.9rem !important; }
h3 { font-size:14px !important; font-weight:700 !important; text-transform:uppercase; letter-spacing:.06em;
  border-left:3px solid var(--line2); padding-left:8px; margin-top:.8rem !important; }
h4, h5, h6 { font-size:13px !important; font-weight:600 !important; text-transform:uppercase; letter-spacing:.05em; }
a, [data-testid="stMarkdownContainer"] a { color:var(--accent) !important; text-decoration:none;
  text-underline-offset:2px; }
a:hover { text-decoration:underline; }
hr, [data-testid="stMarkdownContainer"] hr { border-color:var(--line) !important; margin:.7rem 0 !important; }
blockquote { border-left:3px solid var(--line2) !important; color:var(--ink2) !important; }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {
  color:var(--mute) !important; font-size:12px !important; font-family:var(--num-font) !important; }
small { color:var(--mute); }

/* inline code + code blocks */
[data-testid="stMarkdownContainer"] code { background:#eef2f7 !important; color:var(--accent) !important;
  border:1px solid var(--line); border-radius:4px; padding:1px 5px; font-size:12px; }
[data-testid="stCode"], [data-testid="stCode"] pre {
  background:#f8fafc !important; border:1px solid var(--line) !important; border-radius:var(--radius) !important; }
[data-testid="stCode"] pre, [data-testid="stCode"] code { color:var(--ink) !important; font-size:12px !important; }
[data-testid="stCode"] button { color:var(--mute) !important; }

/* markdown tables */
[data-testid="stMarkdownContainer"] table { border-collapse:collapse; font-family:var(--num-font);
  font-size:12px; background:var(--panel); box-shadow:var(--shadow-sm); }
[data-testid="stMarkdownContainer"] th { background:var(--bg2) !important; color:var(--ink2) !important;
  text-transform:uppercase; letter-spacing:.06em; font-size:11px; font-weight:600;
  border:1px solid var(--line) !important; padding:5px 9px !important; text-align:left; }
[data-testid="stMarkdownContainer"] td { color:var(--ink) !important; background:transparent !important;
  border:1px solid var(--line) !important; padding:4px 9px !important; }

/* ---------- hero banner (navy, for contrast on the light page) ---------- */
.hero { display:flex; align-items:center; justify-content:space-between; gap:14px; flex-wrap:wrap;
  background:linear-gradient(120deg,#0f1e36 0%,#1b3a63 55%,#0e7490 135%);
  color:#fff; border:1px solid #0f1e36; border-radius:12px;
  padding:14px 18px; margin:0 0 12px;
  box-shadow:var(--shadow-md), inset 0 1px 0 rgba(255,255,255,.18); }
.hero .ttl { font-family:var(--ui-font); font-size:20px; font-weight:800; letter-spacing:.01em; color:#ffffff; }
.hero .sub { font-family:var(--num-font); font-size:11px; letter-spacing:.04em;
  color:rgba(255,255,255,.78); margin-top:3px; }
.hero .chips { display:flex; gap:6px; flex-wrap:wrap; }
.hero .chip { background:rgba(255,255,255,.10); border:1px solid rgba(255,255,255,.28); color:#eaf2fb;
  border-radius:999px; padding:3px 11px; font-size:11px; font-weight:600; letter-spacing:.05em;
  font-family:var(--num-font); box-shadow:inset 0 1px 0 rgba(255,255,255,.18); }
.hero .chip.live { color:#bbf7d0; border-color:rgba(74,222,128,.55); }
.hero .chip.live::before { content:""; display:inline-block; width:7px; height:7px; border-radius:50%;
  background:#4ade80; margin-right:6px; vertical-align:1px;
  box-shadow:0 0 0 0 rgba(74,222,128,.65); animation:term-pulse 1.8s infinite; }
@keyframes term-pulse { 70% { box-shadow:0 0 0 7px rgba(74,222,128,0); } 100% { box-shadow:0 0 0 0 rgba(74,222,128,0); } }

/* ---------- tabs: raised 3D keys ----------
   One metaphor throughout: each tab is a physical key sitting proud of a
   recessed tray. Bevel = light-top/darker-bottom gradient + inset top
   highlight + inset bottom shade; depth = a hard bottom "side wall" shadow
   under a soft drop shadow. Hover lifts the key; the active key sits
   highest, fully saturated in its tab colour; pressing (:active) pushes
   it back down. */
body [role="tablist"] { gap:7px !important; flex-wrap:wrap !important; overflow:visible !important;
  background:linear-gradient(180deg,#e6ebf2,#eef1f6) !important;
  padding:11px 9px 13px !important; border-radius:14px !important;
  border:1px solid var(--line) !important;
  box-shadow:inset 0 2px 6px rgba(22,35,58,.10), inset 0 -1px 0 rgba(255,255,255,.9),
             var(--shadow-sm) !important; }
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"],
[role="tab"] .react-aria-SelectionIndicator { display:none !important; }
body [role="tab"] { --tc:var(--accent); cursor:pointer !important; position:relative;
  height:auto !important; padding:8px 14px !important; border-radius:10px !important;
  border:1px solid color-mix(in srgb, var(--tc) 38%, var(--line2)) !important;
  background:linear-gradient(180deg,
    color-mix(in srgb, var(--tc) 6%, #ffffff) 0%,
    color-mix(in srgb, var(--tc) 13%, #ffffff) 52%,
    color-mix(in srgb, var(--tc) 22%, #eef1f6) 100%) !important;
  box-shadow:0 3px 0 color-mix(in srgb, var(--tc) 34%, #b9c6d8),
             0 7px 13px rgba(22,35,58,.13),
             inset 0 1px 0 rgba(255,255,255,.95),
             inset 0 -2px 3px rgba(22,35,58,.08) !important;
  font-family:var(--ui-font) !important; font-weight:700 !important; font-size:11.5px !important;
  letter-spacing:.05em; text-transform:uppercase;
  color:color-mix(in srgb, var(--tc) 72%, var(--ink)) !important;
  transform:translateY(0);
  transition:transform .16s ease, box-shadow .16s ease, background .16s ease,
             color .16s ease, border-color .16s ease !important; }
body [role="tab"] p { color:inherit !important; font-family:var(--ui-font) !important;
  font-weight:700 !important; font-size:11.5px !important; letter-spacing:.05em; }
body [role="tab"]:hover { transform:translateY(-2px);
  color:color-mix(in srgb, var(--tc) 85%, var(--ink)) !important;
  border-color:color-mix(in srgb, var(--tc) 58%, var(--line2)) !important;
  background:linear-gradient(180deg,
    #ffffff 0%,
    color-mix(in srgb, var(--tc) 16%, #ffffff) 52%,
    color-mix(in srgb, var(--tc) 28%, #eef1f6) 100%) !important;
  box-shadow:0 5px 0 color-mix(in srgb, var(--tc) 42%, #b9c6d8),
             0 13px 22px rgba(22,35,58,.17),
             inset 0 1px 0 rgba(255,255,255,.95),
             inset 0 -2px 3px rgba(22,35,58,.08) !important; }
body [role="tab"]:active { transform:translateY(1px);
  box-shadow:0 1px 0 color-mix(in srgb, var(--tc) 42%, #b9c6d8),
             0 4px 8px rgba(22,35,58,.14),
             inset 0 1px 0 rgba(255,255,255,.7),
             inset 0 2px 5px rgba(22,35,58,.14) !important; }
body [role="tab"][aria-selected="true"] { transform:translateY(-3px);
  color:#ffffff !important; text-shadow:0 1px 2px rgba(0,0,0,.28);
  border-color:color-mix(in srgb, var(--tc) 78%, #000000) !important;
  background:linear-gradient(180deg,
    color-mix(in srgb, var(--tc) 68%, #ffffff) 0%,
    var(--tc) 48%,
    color-mix(in srgb, var(--tc) 86%, #000000) 100%) !important;
  box-shadow:0 5px 0 color-mix(in srgb, var(--tc) 62%, #000000),
             0 16px 28px color-mix(in srgb, var(--tc) 38%, transparent),
             0 8px 16px rgba(22,35,58,.20),
             inset 0 1px 0 rgba(255,255,255,.55),
             inset 0 -2px 4px rgba(0,0,0,.22) !important; }
body [role="tab"][aria-selected="true"]:hover { transform:translateY(-4px);
  box-shadow:0 6px 0 color-mix(in srgb, var(--tc) 62%, #000000),
             0 20px 34px color-mix(in srgb, var(--tc) 42%, transparent),
             0 10px 18px rgba(22,35,58,.20),
             inset 0 1px 0 rgba(255,255,255,.55),
             inset 0 -2px 4px rgba(0,0,0,.22) !important; }
body [role="tab"][aria-selected="true"]:active { transform:translateY(-1px);
  box-shadow:0 2px 0 color-mix(in srgb, var(--tc) 62%, #000000),
             0 8px 16px color-mix(in srgb, var(--tc) 34%, transparent),
             inset 0 1px 0 rgba(255,255,255,.4),
             inset 0 2px 6px rgba(0,0,0,.22) !important; }
body [role="tab"][aria-selected="true"] p { color:#ffffff !important; }
body [role="tab"]:focus-visible { outline:2px solid var(--accent) !important; outline-offset:2px; }
@@TABRULES@@

/* ---------- buttons (same raised-key treatment, quieter) ---------- */
.stButton > button, [data-testid="stBaseButton-primary"], [data-testid="stBaseButton-secondary"],
[data-testid="stBaseButton-tertiary"], [data-testid="stDownloadButton"] button,
[data-testid="stFormSubmitButton"] button, [data-testid="stLinkButton"] a {
  border-radius:9px !important; font-weight:600 !important; font-size:13px !important;
  padding:.42rem 1rem !important; min-height:2.15rem !important;
  transition:transform .14s ease, box-shadow .14s ease, background .14s ease,
             border-color .14s ease, color .14s ease !important; }
[data-testid="stBaseButton-primary"], [data-testid="stFormSubmitButton"] button[kind="primary"] {
  background:linear-gradient(180deg,#0891b2 0%,var(--accent) 52%,#155e75 100%) !important;
  color:var(--accent-ink) !important; border:1px solid #155e75 !important;
  box-shadow:0 3px 0 #0c4253, 0 8px 16px rgba(14,116,144,.28),
             inset 0 1px 0 rgba(255,255,255,.45) !important; }
[data-testid="stBaseButton-primary"] p, [data-testid="stBaseButton-primary"] span { color:var(--accent-ink) !important; }
[data-testid="stBaseButton-primary"]:hover { transform:translateY(-1px);
  background:linear-gradient(180deg,#06b6d4 0%,#0891b2 52%,var(--accent) 100%) !important;
  box-shadow:0 4px 0 #0c4253, 0 12px 20px rgba(14,116,144,.32),
             inset 0 1px 0 rgba(255,255,255,.45) !important; }
[data-testid="stBaseButton-primary"]:active { transform:translateY(1px);
  box-shadow:0 1px 0 #0c4253, 0 4px 9px rgba(14,116,144,.26),
             inset 0 2px 5px rgba(0,0,0,.20) !important; }
[data-testid="stBaseButton-secondary"], .stDownloadButton button, [data-testid="stLinkButton"] a {
  background:linear-gradient(180deg,#ffffff 0%,#eef2f7 100%) !important;
  color:var(--ink) !important; border:1px solid var(--line2) !important;
  box-shadow:0 2px 0 #c9d4e3, 0 5px 11px rgba(22,35,58,.10),
             inset 0 1px 0 rgba(255,255,255,.95) !important; }
[data-testid="stBaseButton-secondary"] p, .stDownloadButton button p,
[data-testid="stLinkButton"] a p { color:var(--ink) !important; }
[data-testid="stBaseButton-secondary"]:hover, .stDownloadButton button:hover,
[data-testid="stLinkButton"] a:hover { transform:translateY(-1px);
  border-color:var(--accent) !important; color:var(--accent) !important;
  box-shadow:0 3px 0 #b9c6d8, 0 9px 17px rgba(22,35,58,.13),
             inset 0 1px 0 rgba(255,255,255,.95) !important; }
[data-testid="stBaseButton-secondary"]:active, .stDownloadButton button:active {
  transform:translateY(1px);
  box-shadow:0 1px 0 #b9c6d8, 0 3px 7px rgba(22,35,58,.11),
             inset 0 2px 5px rgba(22,35,58,.10) !important; }
[data-testid="stBaseButton-tertiary"] { background:transparent !important; color:var(--accent) !important;
  border:1px solid transparent !important; box-shadow:none !important; }
[data-testid="stBaseButton-tertiary"] p { color:var(--accent) !important; }
button:disabled, [data-testid="stBaseButton-secondary"]:disabled,
[data-testid="stBaseButton-primary"]:disabled { opacity:.45 !important; filter:grayscale(.5);
  cursor:not-allowed !important; transform:none !important; }
/* destructive-looking actions (keys used by the app) */
div[class*="st-key-close_"] button, div[class*="st-key-pms_stop"] button, div[class*="st-key-ctx_clear"] button {
  background:linear-gradient(180deg,#fff5f5,#fde8e8) !important;
  border:1px solid rgba(198,40,40,.45) !important;
  box-shadow:0 2px 0 rgba(198,40,40,.35), 0 5px 11px rgba(198,40,40,.12),
             inset 0 1px 0 rgba(255,255,255,.95) !important; }
div[class*="st-key-close_"] button p, div[class*="st-key-pms_stop"] button p,
div[class*="st-key-ctx_clear"] button p { color:var(--dn) !important; }
div[class*="st-key-close_"] button:hover, div[class*="st-key-pms_stop"] button:hover,
div[class*="st-key-ctx_clear"] button:hover { background:linear-gradient(180deg,#fff0f0,#fbdcdc) !important;
  border-color:var(--dn) !important; }

/* ---------- widget labels & inputs ---------- */
[data-testid="stWidgetLabel"], [data-testid="stWidgetLabel"] p, [data-testid="stWidgetLabel"] label {
  color:var(--ink2) !important; font-size:11px !important; font-weight:600 !important;
  text-transform:uppercase; letter-spacing:.06em; }
[data-testid="stWidgetLabel"] p { margin-bottom:2px; }
[data-baseweb="input"], [data-baseweb="textarea"], [data-baseweb="select"] > div,
[data-testid="stTextInput"] input, [data-testid="stNumberInput"] input,
[data-testid="stTextArea"] textarea, [data-testid="stDateInput"] input,
[data-testid="stTimeInput"] input {
  background:var(--panel) !important; color:var(--ink) !important;
  border:1px solid var(--line2) !important; border-radius:9px !important;
  box-shadow:inset 0 2px 4px rgba(22,35,58,.05) !important; }
[data-baseweb="input"] input, [data-baseweb="select"] input, [data-baseweb="select"] span,
[data-baseweb="select"] div { color:var(--ink) !important; font-family:var(--num-font) !important; font-size:13px !important; }
input::placeholder, textarea::placeholder { color:#8a9bb3 !important; }
[data-baseweb="input"]:focus-within, [data-baseweb="textarea"]:focus-within,
[data-baseweb="select"] > div:focus-within { border-color:var(--accent) !important;
  box-shadow:0 0 0 3px rgba(14,116,144,.18) !important; }
[data-testid="stNumberInput"] button { background:var(--panel2) !important; color:var(--ink2) !important;
  border-color:var(--line2) !important; }
[data-testid="stNumberInput"] button:hover { color:var(--accent) !important; background:#e2e8f0 !important; }
[data-testid="stTextInput"] [data-testid="InputInstructions"],
[data-testid="stTextArea"] [data-testid="InputInstructions"] { color:var(--mute) !important; }
/* dropdown / popover menus (rendered in a portal at body level) */
[data-baseweb="popover"], [data-baseweb="menu"], [role="listbox"], [data-testid="stSelectboxVirtualDropdown"] {
  background:var(--panel) !important; border:1px solid var(--line) !important; border-radius:var(--radius) !important;
  box-shadow:var(--shadow-lg) !important; }
[role="option"], [data-baseweb="menu"] li { background:transparent !important; color:var(--ink) !important;
  font-family:var(--num-font) !important; font-size:13px !important; }
[role="option"]:hover, [data-baseweb="menu"] li:hover { background:var(--panel2) !important; }
[role="option"][aria-selected="true"] { background:rgba(14,116,144,.12) !important; color:var(--ink) !important; }
[data-baseweb="tag"] { background:rgba(14,116,144,.12) !important; color:var(--accent) !important;
  border:1px solid rgba(14,116,144,.35) !important; border-radius:6px !important; }
[data-baseweb="tag"] span, [data-baseweb="tag"] svg { color:var(--accent) !important; fill:var(--accent) !important; }
[data-baseweb="calendar"] { background:var(--panel) !important; color:var(--ink) !important; }
[data-baseweb="calendar"] button { color:var(--ink) !important; }

/* radio pills / checkbox / toggle */
[data-testid="stRadio"] [role="radiogroup"] { gap:5px !important; }
body [data-testid="stRadio"] label[data-baseweb="radio"], body [data-testid="stRadioOption"] {
  background:linear-gradient(180deg,#ffffff,#eef2f7) !important;
  border:1px solid var(--line2) !important; border-radius:999px !important;
  padding:4px 14px !important; margin:0 !important; cursor:pointer;
  box-shadow:0 2px 0 #c9d4e3, 0 4px 9px rgba(22,35,58,.08),
             inset 0 1px 0 rgba(255,255,255,.95) !important;
  transition:transform .14s ease, box-shadow .14s ease, background .14s ease, border-color .14s ease; }
body [data-testid="stRadio"] label[data-baseweb="radio"] p, body [data-testid="stRadioOption"] p {
  color:var(--ink2) !important; font-size:12.5px !important; }
body [data-testid="stRadio"] label[data-baseweb="radio"]:hover, body [data-testid="stRadioOption"]:hover {
  transform:translateY(-1px); border-color:var(--accent) !important;
  box-shadow:0 3px 0 #b9c6d8, 0 8px 15px rgba(22,35,58,.11),
             inset 0 1px 0 rgba(255,255,255,.95) !important; }
body [data-testid="stRadio"] label[data-baseweb="radio"]:has(input:checked),
body [data-testid="stRadioOption"][data-selected="true"] {
  background:linear-gradient(180deg,#0891b2,var(--accent)) !important;
  border-color:#155e75 !important; transform:translateY(1px);
  box-shadow:0 1px 0 #0c4253, 0 5px 12px rgba(14,116,144,.30),
             inset 0 1px 0 rgba(255,255,255,.45), inset 0 2px 5px rgba(0,0,0,.16) !important; }
body [data-testid="stRadio"] label[data-baseweb="radio"]:has(input:checked) p,
body [data-testid="stRadioOption"][data-selected="true"] p { color:#ffffff !important; font-weight:600; }
body [data-testid="stRadio"] label[data-baseweb="radio"] > div:first-child { display:none !important; }
[data-testid="stCheckbox"] label, [data-testid="stToggle"] label,
[data-testid="stCheckbox"] label p, [data-testid="stToggle"] label p { color:var(--ink) !important; font-size:13px !important; }
[data-baseweb="checkbox"] > span:first-of-type { background:var(--panel) !important;
  border:1px solid var(--line2) !important; border-radius:4px !important;
  box-shadow:inset 0 1px 3px rgba(22,35,58,.10) !important; }
[data-baseweb="checkbox"]:has(input:checked) > span:first-of-type {
  background:var(--accent) !important; border-color:var(--accent) !important; }
input[type="checkbox"], input[type="radio"] { accent-color:var(--accent); }
/* slider / progress / spinner */
[data-testid="stSlider"] [role="slider"] { background:var(--panel) !important;
  border:2px solid var(--accent) !important; box-shadow:0 2px 6px rgba(22,35,58,.22) !important; }
[data-testid="stSlider"] [data-testid="stTickBarMin"], [data-testid="stSlider"] [data-testid="stTickBarMax"],
[data-testid="stSliderThumbValue"] { color:var(--mute) !important; font-family:var(--num-font) !important; }
[data-testid="stProgress"] > div > div { background:var(--line) !important; border-radius:3px !important; }
[data-testid="stProgress"] > div > div > div { background:linear-gradient(90deg,var(--accent),var(--accent-bright)) !important;
  border-radius:3px !important; }
[data-testid="stSpinner"] svg { color:var(--accent) !important; }
[data-testid="stSpinner"] p { color:var(--ink2) !important; font-family:var(--num-font) !important; font-size:12px !important; }

/* ---------- metrics ---------- */
[data-testid="stMetric"] { background:linear-gradient(180deg,#ffffff,#fbfcfe) !important;
  border:1px solid var(--line) !important; border-top:3px solid var(--accent) !important;
  border-radius:var(--radius) !important; padding:8px 12px !important; box-shadow:var(--shadow-sm) !important; }
[data-testid="stMetricLabel"] p { text-transform:uppercase; letter-spacing:.08em; font-size:10px !important;
  font-weight:600; color:var(--mute) !important; font-family:var(--num-font) !important; }
[data-testid="stMetricValue"] { font-weight:700; font-size:20px !important; color:var(--ink) !important; }
[data-testid="stMetricDelta"] { font-size:12px !important; }
[data-testid="stMetricDelta"] svg { fill:currentColor; }

/* ---------- sidebar ---------- */
[data-testid="stSidebar"] { background:linear-gradient(180deg,#fbfcfe,#eef1f6) !important;
  color:var(--ink) !important; border-right:1px solid var(--line) !important;
  box-shadow:4px 0 18px rgba(22,35,58,.05) !important; }
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] { color:var(--ink) !important; }
[data-testid="stSidebar"] h1, [data-testid="stSidebar"] h2, [data-testid="stSidebar"] h3 {
  font-size:12px !important; text-transform:uppercase; letter-spacing:.08em; border-left:none; padding-left:0; }
[data-testid="stSidebar"] hr { border-color:var(--line) !important; }
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] p { color:var(--mute) !important; }
[data-testid="stSidebarUserContent"] { padding-top:1rem !important; }

/* ---------- expanders, forms, status, containers ---------- */
[data-testid="stExpander"] { background:var(--panel) !important; border:1px solid var(--line) !important;
  border-radius:var(--radius) !important; overflow:hidden; box-shadow:var(--shadow-sm) !important; }
[data-testid="stExpander"] summary { color:var(--ink) !important; font-weight:600; font-size:13px;
  padding:7px 12px !important;
  background:linear-gradient(180deg,#ffffff,#f4f7fb) !important; }
[data-testid="stExpander"] summary p { color:var(--ink) !important; }
[data-testid="stExpander"] summary:hover { background:linear-gradient(180deg,#ffffff,var(--panel2)) !important; }
[data-testid="stExpander"] summary svg { color:var(--mute) !important; fill:var(--mute) !important; }
[data-testid="stExpanderDetails"] { border-top:1px solid var(--line); padding:8px 12px !important; }
[data-testid="stForm"] { background:var(--panel) !important; border:1px solid var(--line) !important;
  border-radius:var(--radius) !important; padding:12px 14px !important; box-shadow:var(--shadow-sm) !important; }
[data-testid="stStatusWidget"], [data-testid="stStatus"] { background:var(--panel) !important;
  border:1px solid var(--line) !important; border-radius:var(--radius) !important;
  color:var(--ink) !important; box-shadow:var(--shadow-sm) !important; }
[data-testid="stVerticalBlockBorderWrapper"] > div { border-color:var(--line) !important;
  border-radius:var(--radius) !important; background:var(--panel); box-shadow:var(--shadow-sm); }
[data-testid="stPopover"] button { background:linear-gradient(180deg,#ffffff,#eef2f7) !important;
  color:var(--ink) !important; border:1px solid var(--line2) !important; border-radius:9px !important;
  box-shadow:0 2px 0 #c9d4e3, 0 5px 11px rgba(22,35,58,.10) !important; }
[data-testid="stDialog"] [role="dialog"], [data-baseweb="modal"] > div {
  background:var(--panel) !important; color:var(--ink) !important; border:1px solid var(--line) !important;
  border-radius:12px !important; box-shadow:var(--shadow-lg) !important; }
[data-testid="stToast"] { background:var(--panel) !important; color:var(--ink) !important;
  border:1px solid var(--line) !important; border-left:3px solid var(--accent) !important;
  border-radius:var(--radius) !important; box-shadow:var(--shadow-md) !important; }
[data-testid="stToast"] p { color:var(--ink) !important; }

/* ---------- alerts (soft tints, navy text; overrides app's light-amber base) ---------- */
[data-testid="stAlert"], [data-testid="stAlertContainer"] {
  background:var(--panel) !important; border:1px solid var(--line) !important;
  border-left:3px solid var(--accent) !important; border-radius:var(--radius) !important;
  padding:8px 12px !important; box-shadow:var(--shadow-sm) !important; }
[data-testid="stAlert"]:has([data-testid="stAlertContentSuccess"]),
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) {
  background:#f0fdf4 !important; border-left-color:var(--up) !important; }
[data-testid="stAlert"]:has([data-testid="stAlertContentWarning"]),
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) {
  background:#fffbeb !important; border-left-color:var(--warn) !important; }
[data-testid="stAlert"]:has([data-testid="stAlertContentError"]),
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) {
  background:#fef2f2 !important; border-left-color:var(--dn) !important; }
[data-testid="stAlert"]:has([data-testid="stAlertContentInfo"]),
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentInfo"]) {
  background:#f0f9fb !important; border-left-color:var(--accent) !important; }
[data-testid="stAlert"] p, [data-testid="stAlert"] div, [data-testid="stAlertContainer"] p {
  color:var(--ink) !important; font-size:13px; }
[data-testid="stAlert"] a { color:var(--accent) !important; }

/* ---------- file uploader ---------- */
[data-testid="stFileUploaderDropzone"] { background:var(--panel) !important;
  border:1px dashed var(--line2) !important; border-radius:var(--radius) !important; color:var(--ink2) !important; }
[data-testid="stFileUploaderDropzone"] span, [data-testid="stFileUploaderDropzone"] small,
[data-testid="stFileUploader"] label, [data-testid="stFileUploader"] small { color:var(--ink2) !important; }
[data-testid="stFileUploaderDropzone"] button { background:linear-gradient(180deg,#ffffff,#eef2f7) !important;
  color:var(--ink) !important; border:1px solid var(--line2) !important; border-radius:9px !important;
  box-shadow:0 2px 0 #c9d4e3, 0 5px 11px rgba(22,35,58,.10) !important; }
[data-testid="stFileUploaderFile"] { background:var(--panel) !important; color:var(--ink) !important;
  border:1px solid var(--line) !important; border-radius:var(--radius) !important; box-shadow:var(--shadow-sm) !important; }
[data-testid="stFileUploaderFile"] small, [data-testid="stFileUploaderFile"] span { color:var(--ink2) !important; }

/* ---------- dataframes / tables (canvas grid: theme vars + container) ---------- */
[data-testid="stDataFrame"], [data-testid="stDataEditor"], [data-testid="stTable"] {
  background:var(--panel) !important; border:1px solid var(--line) !important;
  border-radius:var(--radius) !important; box-shadow:var(--shadow-sm) !important; overflow:hidden;
  --gdg-bg-cell:#ffffff; --gdg-bg-cell-medium:#f7f9fc; --gdg-bg-header:#eef2f7;
  --gdg-bg-header-has-focus:#e2eaf3; --gdg-bg-header-hovered:#e2eaf3;
  --gdg-text-dark:#16233a; --gdg-text-medium:#3d4f68; --gdg-text-light:#5b6b80;
  --gdg-text-header:#475569; --gdg-text-group-header:#3d4f68;
  --gdg-border-color:#dde3ec; --gdg-horizontal-border-color:#e8edf4;
  --gdg-accent-color:#0e7490; --gdg-accent-light:rgba(14,116,144,.12);
  --gdg-selection-ring:#0e7490; --gdg-link-color:#0e7490;
  --gdg-bg-bubble:#eef2f7; --gdg-bg-bubble-selected:#dde7f2; --gdg-text-bubble:#16233a;
  --gdg-font-family:'JetBrains Mono',ui-monospace,monospace; }
[data-testid="stTable"] table { color:var(--ink) !important; font-size:12px; }
[data-testid="stTable"] th { background:var(--bg2) !important; color:var(--ink2) !important;
  text-transform:uppercase; letter-spacing:.05em; border-color:var(--line) !important; }
[data-testid="stTable"] td { color:var(--ink) !important; border-color:var(--line) !important; }
[data-testid="stDataFrame"] [data-testid="stElementToolbar"] button { color:var(--mute) !important; }
[data-testid="stPlotlyChart"], [data-testid="stVegaLiteChart"], [data-testid="stAltairChart"] {
  background:var(--panel); border:1px solid var(--line); border-radius:var(--radius);
  box-shadow:var(--shadow-sm); }

/* ---------- app card classes: white panels as matched bg+text pairs ---------- */
body .metric-card, body .auto-exec-active, body .auto-exec-inactive,
body .alert-success, body .alert-warning, body .alert-danger, body .midcap-signal,
body .dependencies-warning, body .trade-buy, body .trade-sell,
body .high-accuracy-card, body .high-quality-signal, body .medium-quality-signal,
body .low-quality-signal {
  background:linear-gradient(180deg,#ffffff,#fbfcfe) !important; color:var(--ink) !important;
  border:1px solid var(--line) !important; border-left:3px solid var(--accent) !important;
  border-radius:var(--radius) !important; padding:8px 12px !important; margin:5px 0 !important;
  box-shadow:var(--shadow-sm) !important; }
body .alert-success, body .auto-exec-active, body .trade-buy,
body .high-accuracy-card, body .high-quality-signal { border-left-color:var(--up) !important; }
body .alert-warning, body .dependencies-warning, body .medium-quality-signal { border-left-color:var(--warn) !important; }
body .alert-danger, body .trade-sell, body .low-quality-signal { border-left-color:var(--dn) !important; }
.profit-positive { color:var(--up) !important; font-weight:700; }
.profit-negative { color:var(--dn) !important; font-weight:700; }

/* .term dashboard panels/tables (variables drive most of it) */
body .term { --bg:#ffffff !important; --head:#eef3fa !important; --line:#dde3ec !important;
  --ink:#16233a !important; --mute:#5b6b80 !important; --up:#15803d !important;
  --dn:#c62828 !important; --warn:#b45309 !important; --accent:#0e7490 !important;
  color:var(--ink) !important; font-family:var(--num-font) !important; }
body .t-strip { background:linear-gradient(180deg,#f4f7fb,#eef3fa) !important;
  border-color:var(--line) !important; border-radius:var(--radius) !important;
  box-shadow:var(--shadow-sm) !important; }
body .t-tile, body .t-panel { background:var(--panel) !important; border-color:var(--line) !important;
  border-radius:var(--radius) !important; box-shadow:var(--shadow-sm) !important; }
body .t-tile { border-top:3px solid var(--accent) !important; padding:7px 11px !important; }
body .t-head { background:linear-gradient(180deg,#f4f7fb,#eef3fa) !important;
  border-bottom:1px solid var(--line) !important; color:var(--accent) !important; }
body .term td { border-bottom:1px solid #e8edf4 !important; color:var(--ink); }
body .term th { background:var(--panel) !important; color:var(--mute) !important; }
body .term tr:hover td { background:#f1f6fb !important; }
body .t-meter { background:#e3e9f2 !important; }
body .t-alert { background:var(--panel) !important; border-color:var(--line) !important;
  color:var(--ink); box-shadow:var(--shadow-sm) !important; }
body .t-alert.bad { border-left-color:var(--dn) !important; }

/* option-chain cards/banner/boxes/table (keep the app's pastel gradients) */
body .oc-banner { border-radius:12px !important; padding:12px 16px !important;
  border:1px solid var(--line) !important; color:var(--ink) !important; box-shadow:var(--shadow-sm) !important; }
body .oc-bull { background:linear-gradient(135deg,#dcf5e3,#bfe9cd) !important; color:#14532d !important;
  border-left:3px solid var(--up) !important; }
body .oc-bear { background:linear-gradient(135deg,#fde3e3,#f8caca) !important; color:#7f1d1d !important;
  border-left:3px solid var(--dn) !important; }
body .oc-flat { background:linear-gradient(135deg,#edf1f7,#dbe3ee) !important; color:#334155 !important;
  border-left:3px solid var(--line2) !important; }
body .oc-card { border-radius:12px !important; padding:8px 11px !important;
  color:var(--ink) !important; border:1px solid rgba(22,35,58,.08) !important;
  box-shadow:var(--shadow-sm), inset 0 1px 0 rgba(255,255,255,.65) !important; }
body .c-blue   { background:linear-gradient(135deg,#dbe8fb,#bcd4f7) !important; color:#17365f !important; }
body .c-purple { background:linear-gradient(135deg,#ece0fa,#d9c2f5) !important; color:#3f1d6b !important; }
body .c-green  { background:linear-gradient(135deg,#d6f2df,#b4e6c4) !important; color:#14532d !important; }
body .c-red    { background:linear-gradient(135deg,#fbdcdc,#f5b9b9) !important; color:#7f1d1d !important; }
body .c-amber  { background:linear-gradient(135deg,#fdebc8,#f9d78f) !important; color:#6b3f06 !important; }
body .c-teal   { background:linear-gradient(135deg,#d2f1ee,#a9e3dd) !important; color:#0f4a45 !important; }
body .oc-chain th { color:var(--mute) !important; }
body .oc-chain td { color:var(--ink) !important; padding:5px 8px !important; }
body .oc-chain td.ce { background:rgba(21,128,61,.10) !important; }
body .oc-chain td.pe { background:rgba(198,40,40,.09) !important; }
body .oc-chain td.itm.ce { background:rgba(21,128,61,.22) !important; }
body .oc-chain td.itm.pe { background:rgba(198,40,40,.19) !important; }
body .oc-chain td.k { background:#e3ebf6 !important; color:var(--ink) !important; }
body .oc-chain tr.atm td.k { background:linear-gradient(135deg,var(--accent),var(--accent-bright)) !important;
  color:#ffffff !important; box-shadow:var(--shadow-sm) !important; }
body .oc-chain .none { color:#94a3b8 !important; }
body .oc-pill { border-radius:999px !important; padding:1px 8px !important; }
body .oc-pill.ok { background:#d6f2df !important; color:#14532d !important; }
body .oc-pill.no { background:#fbdcdc !important; color:#7f1d1d !important; }
body .oc-pill.na { background:#e5eaf1 !important; color:#334155 !important; }
body .oc-box { border-radius:12px !important; padding:10px 14px !important;
  background:var(--panel) !important; color:var(--ink) !important;
  border:1px solid var(--line) !important; border-left:3px solid var(--line2) !important;
  box-shadow:var(--shadow-sm) !important; }
body .oc-box.up   { border-left-color:var(--up) !important;   background:linear-gradient(90deg,rgba(21,128,61,.13),#ffffff 55%) !important; }
body .oc-box.dn   { border-left-color:var(--dn) !important;   background:linear-gradient(90deg,rgba(198,40,40,.11),#ffffff 55%) !important; }
body .oc-box.teal { border-left-color:#0f766e !important;     background:linear-gradient(90deg,rgba(15,118,110,.13),#ffffff 55%) !important; }
body .oc-box.blue { border-left-color:var(--accent) !important; background:linear-gradient(90deg,rgba(14,116,144,.13),#ffffff 55%) !important; }
body .oc-box .t { color:var(--mute) !important; }
body .oc-box .h { color:var(--ink) !important; }
body .oc-box .m { color:var(--ink2) !important; }

/* ---------- guard: truly inline light backgrounds keep dark text ---------- */
[style*="background:#fff"], [style*="background: #fff"], [style*="background:#fef"],
[style*="background: #fef"], [style*="background:#f1f"], [style*="background:#eef"],
[style*="background:#e8e"], [style*="background:#d6f"], [style*="background:#fbd"],
[style*="background:#fde"], [style*="background:#ece"], [style*="background:#dbe"],
[style*="background:#d2f"] { color:#16233a !important; }

@media (prefers-reduced-motion: reduce) {
  body [role="tab"], .stButton > button, body [data-testid="stRadio"] label[data-baseweb="radio"] {
    transition:none !important; }
  .hero .chip.live::before { animation:none !important; }
}
</style>
""".replace("@@TABRULES@@", _tab_rules())


def hero_html(title="Rantv Intraday Terminal Pro", subtitle="NSE F&O · Pre-market pivot reversal · Option chain · Paper book", chips=()):
    """Top banner. chips = iterable of (text, is_live) pairs, e.g. [("MARKET OPEN", True), ("09:41:07 IST", False)]."""
    cs = "".join(f"<span class='chip{' live' if live else ''}'>{html.escape(str(t))}</span>" for t, live in chips)
    return (f"<div class='hero'><div><div class='ttl'>{html.escape(title)}</div><div class='sub'>{html.escape(subtitle)}</div></div>"
            f"<div class='chips'>{cs}</div></div>")
