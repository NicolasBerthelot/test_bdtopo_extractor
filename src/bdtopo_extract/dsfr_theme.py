"""Habillage visuel DSFR (Système de Design de l'État) par-dessus les widgets Streamlit,
calé sur la maquette du prototype IGN « BD France » (page Carte-Acces).

Ceci est un HABILLAGE, pas une conformité DSFR/RGAA complète : Streamlit génère
ses propres composants (pas les classes `.fr-*` officielles). Volontairement, le
bloc-marque officiel (logo Marianne + « RÉPUBLIQUE FRANÇAISE ») n'est pas utilisé :
il est réservé aux services officiels de l'État, ce qui n'est pas le cas de cet
outil (données IGN ouvertes, projet indépendant).

Les sélecteurs `.st-key-<clé>` ciblent les conteneurs créés avec `key=` dans app.py.
"""
from bdtopo_extract import themes

DSFR_CDN_BASE = "https://unpkg.com/@gouvfr/dsfr@1.14.0/dist"

BLUE = "#000091"
BLUE_HOVER = "#1212ff"
BLUE_LIGHT = "#e3e3fd"
TEXT = "#161616"
TEXT_MID = "#3a3a3a"
TEXT_MUTE = "#666"
BORDER = "#ddd"
GREY_BG = "#f6f6f6"


def _theme_icon_css() -> str:
    rules = []
    for tid, _, _ in themes.THEMES + [(themes.FALLBACK[0], "", [])]:
        uri = themes.icon_data_uri(tid)
        rules.append(
            f'.st-key-theme_{tid} summary::before, [class*="st-key-chip_{tid}__"] button::before '
            f'{{ background-image: url("{uri}"); }}'
        )
    return "\n".join(rules)


CSS = f"""
<style>
@font-face {{ font-family: "Marianne"; src: url("{DSFR_CDN_BASE}/fonts/Marianne-Regular.woff2") format("woff2"); font-weight: 400; font-display: swap; }}
@font-face {{ font-family: "Marianne"; src: url("{DSFR_CDN_BASE}/fonts/Marianne-Medium.woff2") format("woff2"); font-weight: 500; font-display: swap; }}
@font-face {{ font-family: "Marianne"; src: url("{DSFR_CDN_BASE}/fonts/Marianne-Bold.woff2") format("woff2"); font-weight: 700; font-display: swap; }}

html, body, .stApp, .stApp p, .stApp label, .stApp input, .stApp button, .stApp li, .stApp summary {{
    font-family: "Marianne", arial, sans-serif !important;
}}
.stApp {{ color: {TEXT_MID}; background: #fff; }}
[data-testid="stMainBlockContainer"] {{ max-width: 888px; padding-top: 2.5rem; padding-bottom: 6rem; }}
[data-testid="stHeaderActionElements"] {{ display: none; }}
/* Streamlit compense la marge basse des <p> par -1rem sous chaque bloc Markdown ;
   nos blocs HTML ont des marges nulles, il faut donc annuler cette compensation. */
[data-testid="stMarkdownContainer"]:has(.cls-desc, .flt-legend, .ex-hint, .panier-count, .panier-empty, .step-head,
    .step-title, .alert-error, .alert-success, .intro, .page-foot) {{ margin-bottom: 0 !important; }}
.sr {{ position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }}
a {{ color: {BLUE} !important; }}
a:hover {{ color: {BLUE_HOVER} !important; }}

/* Bandeau de tête sobre (pas le bloc-marque officiel Marianne/RF) */
.dsfr-topbar {{ height: 4px; background: {BLUE}; margin: -1rem -1rem 1rem -1rem; }}

/* En-tête */
.page-title {{ margin: 0 0 8px; font-size: 40px; line-height: 48px; font-weight: 700; color: {TEXT}; padding: 0; }}
.intro {{ display: flex; flex-direction: column; gap: 8px; margin-bottom: 8px; }}
.intro p {{ margin: 0; }}
.intro-lead {{ font-size: 18px; line-height: 28px; color: {TEXT}; }}
.intro-meta {{ display: inline-flex; align-items: center; gap: 8px; font-size: 12px; line-height: 20px; color: {TEXT_MUTE}; }}
.badge-green {{ flex: none; white-space: nowrap; display: inline-flex; align-items: center; padding: 0 6px; height: 20px; border-radius: 4px;
    background: #b8fec9; color: #18753c; font-weight: 700; text-transform: uppercase; }}
@media (max-width: 640px) {{ .page-title {{ font-size: 32px; line-height: 40px; }} }}

/* Étapes */
.step-head {{ display: flex; align-items: center; gap: 12px; scroll-margin-top: 80px; }}
.step-dot {{ flex: none; width: 32px; height: 32px; border-radius: 50%; background: {BLUE}; color: #fff; display: inline-flex;
    align-items: center; justify-content: center; font-size: 16px; font-weight: 700; }}
.step-dot.ok {{ background: #18753c; }}
.step-title {{ margin: 0 !important; font-size: 22px !important; line-height: 28px !important; font-weight: 700; color: {TEXT}; }}
.step-note {{ font-size: 14px; font-weight: 400; color: {TEXT_MUTE}; }}
.step-lead {{ margin: 0 !important; font-size: 14px; line-height: 24px; color: {TEXT_MID}; }}
.ex-hint {{ margin: 0 !important; font-size: 12px; line-height: 20px; color: {TEXT_MUTE}; }}
.st-key-step_donnees, .st-key-step_format {{ border: 1px solid {BORDER}; padding: 24px; gap: 16px; }}
.st-key-step_recap {{ background: {GREY_BG}; padding: 24px; gap: 16px; }}
.st-key-step_donnees, .st-key-step_format, .st-key-step_recap {{ margin-top: 16px; }}
iframe[title="bdtopo_extract.zone_picker.zone_picker"] {{ display: block; }}

/* Champs */
.stTextInput input, .stNumberInput input, .stSelectbox [data-baseweb="select"] > div, .stMultiSelect [data-baseweb="select"] > div {{
    border-radius: 4px 4px 0 0 !important; background: #eee !important; border: 0 !important;
    box-shadow: inset 0 -2px 0 0 {TEXT_MID} !important; color: {TEXT} !important;
}}
.stTextInput [data-baseweb="input"], .stNumberInput [data-baseweb="input"] {{ border: 0 !important; background: transparent !important; border-radius: 4px 4px 0 0 !important; }}
.stTextInput label p, .stNumberInput label p, .stSelectbox label p, .stMultiSelect label p, .stPills label p {{
    font-size: 16px !important; color: {TEXT} !important;
}}
.st-key-class_query input {{ height: 40px; }}

/* Boutons : primaire (plein), secondaire (contour), tertiaire (lien souligné) */
[data-testid="stBaseButton-primary"] {{ background: {BLUE} !important; color: #fff !important; border: 0 !important; border-radius: 0 !important;
    min-height: 48px; padding: 8px 24px !important; font-size: 18px !important; font-weight: 500 !important; }}
[data-testid="stBaseButton-primary"]:hover {{ background: {BLUE_HOVER} !important; }}
[data-testid="stBaseButton-primary"] p {{ font-size: 18px !important; font-weight: 500 !important; }}
[data-testid="stBaseButton-secondary"] {{ background: #fff !important; color: {BLUE} !important; border: 0 !important; border-radius: 0 !important;
    box-shadow: inset 0 0 0 1px {BLUE} !important; min-height: 48px; padding: 8px 24px !important; }}
[data-testid="stBaseButton-secondary"]:hover {{ background: {GREY_BG} !important; }}
[data-testid="stBaseButton-secondary"] p {{ font-size: 16px !important; font-weight: 500 !important; }}
[data-testid="stBaseButton-tertiary"] {{ color: {BLUE} !important; padding: 4px 8px !important; min-height: 32px; border-radius: 0 !important;
    white-space: nowrap; justify-content: flex-start; }}
.st-key-themes_list [data-testid="stBaseButton-tertiary"] {{ margin-left: -8px; }}
[data-testid="stBaseButton-tertiary"] p {{ white-space: nowrap; text-align: left; }}
[data-testid="stBaseButton-tertiary"]:hover {{ background: {GREY_BG} !important; color: {BLUE} !important; }}
[data-testid="stBaseButton-tertiary"] p {{ font-size: 14px !important; font-weight: 500 !important; text-decoration: underline;
    text-underline-offset: 3px; }}
[data-testid="stDownloadButton"] button {{ min-height: 48px; }}

/* Thèmes (accordéons) */
.st-key-themes_list {{ border-bottom: 1px solid {BORDER}; gap: 0; }}
.st-key-themes_list [data-testid="stExpander"] details {{ border: 0 !important; border-top: 1px solid {BORDER} !important; border-radius: 0 !important; }}
.st-key-themes_list summary {{ min-height: 56px; padding: 12px 16px !important; display: flex; align-items: center; gap: 12px; }}
.st-key-themes_list summary:hover {{ background: {GREY_BG}; }}
.st-key-themes_list details[open] > summary {{ background: {BLUE_LIGHT}; }}
.st-key-themes_list summary::before {{ content: ""; flex: none; width: 28px; height: 28px; background-size: contain;
    background-repeat: no-repeat; background-position: center; order: 0; }}
.st-key-themes_list summary > span {{ flex: 1 1 auto; display: flex; align-items: center; gap: 12px; }}
.st-key-themes_list summary > span > div {{ flex: 1 1 auto; order: 1; }}
.st-key-themes_list summary > span > span:has([data-testid="stIconMaterial"]) {{ order: 2; color: {BLUE}; }}
.st-key-themes_list summary [data-testid="stIconMaterial"] {{ font-size: 20px; transition: transform 240ms ease-out; }}
.st-key-themes_list details:not([open]) > summary [data-testid="stIconMaterial"] {{ transform: rotate(90deg); }}
.st-key-themes_list details[open] > summary [data-testid="stIconMaterial"] {{ transform: rotate(180deg); }}
.st-key-themes_list summary p {{ display: flex; align-items: center; gap: 12px; font-size: 16px !important; line-height: 24px !important;
    font-weight: 500 !important; color: {BLUE} !important; }}
.st-key-themes_list summary .stMarkdownColoredBackground {{ margin-left: auto; padding: 0 8px; border-radius: 4px; font-size: 12px;
    line-height: 20px; font-weight: 700; background: #eee !important; color: {TEXT_MID}; }}
.st-key-themes_list summary .stMarkdownColoredBackground:has(strong) {{ background: {BLUE} !important; color: #fff; }}
.st-key-themes_list [data-testid="stExpanderDetails"] {{ padding: 8px 16px 16px !important; }}

/* Classes */
[class*="st-key-cls_row_"] {{ gap: 4px; margin-top: 12px; }}
[class*="st-key-cls_row_"] [data-testid="stCheckbox"] label p {{ font-size: 16px !important; color: {TEXT} !important; }}
.cls-desc {{ margin: 0 0 0 30px !important; font-size: 12px !important; line-height: 20px !important; color: {TEXT_MUTE} !important; }}
[class*="st-key-fbtn_"] {{ margin-left: 30px; }}
[class*="st-key-fbox_"] {{ margin-left: 30px; padding: 16px; background: {GREY_BG}; gap: 16px; }}
.flt-legend {{ margin: 0 0 -8px !important; font-size: 14px; font-weight: 500; color: {TEXT}; }}
[class*="st-key-fbox_"] input {{ background: #fff !important; }}
[class*="st-key-fbox_"] .stNumberInput label p {{ font-size: 12px !important; }}
[class*="st-key-fbox_"] .stPills label p, [class*="st-key-fbox_"] .stMultiSelect label p {{ font-size: 14px !important; font-weight: 500; }}
button[data-variant="pills"] {{ border-radius: 16px !important; border: 0 !important; min-height: 32px; padding: 4px 12px !important;
    background: #fff !important; color: {BLUE} !important; }}
button[data-variant="pills"]:hover {{ filter: brightness(0.95); }}
button[data-variant="pills"][aria-pressed="true"] {{ background: {BLUE} !important; color: #fff !important; }}
button[data-variant="pills"][aria-pressed="true"] p::before {{ content: "✓ "; }}
button[data-variant="pills"] p {{ font-size: 14px !important; line-height: 24px !important; }}

/* Panier */
.st-key-panier {{ background: #f5f5fe; padding: 16px; gap: 12px; }}
.panier-count {{ margin: 0 !important; font-size: 16px !important; font-weight: 700; color: {TEXT}; }}
.st-key-panier_head > [data-testid="stElementContainer"]:has(button) {{ flex: none; width: auto !important; }}
.panier-empty {{ margin: -4px 0 0 !important; font-size: 14px; color: {TEXT_MID}; }}
.st-key-chips button {{ min-height: 32px !important; padding: 0 6px 0 8px !important; border-radius: 16px !important; background: #fff !important;
    box-shadow: inset 0 0 0 1px #cacafb !important; color: {TEXT} !important; gap: 6px; }}
.st-key-chips button:hover {{ background: #f5f5fe !important; }}
.st-key-chips button p {{ font-size: 14px !important; font-weight: 400 !important; }}
.st-key-chips button [data-testid="stIconMaterial"] {{ color: {BLUE}; font-size: 16px; }}
.st-key-chips button::before {{ content: ""; width: 18px; height: 18px; background-size: contain; background-repeat: no-repeat; }}
{_theme_icon_css()}

/* Récapitulatif */
.recap {{ margin: 0; display: grid; grid-template-columns: minmax(0, 120px) minmax(0, 1fr); gap: 8px 16px; font-size: 14px; line-height: 24px; }}
.recap dt {{ color: {TEXT_MUTE}; }}
.recap dd {{ margin: 0; color: {TEXT}; }}
.recap dd.mute {{ color: {TEXT_MUTE}; }}
.alert-error {{ padding: 12px 16px; background: #ffe9e9; box-shadow: inset 4px 0 0 0 #ce0500; font-size: 14px; line-height: 24px; color: {TEXT}; }}
.alert-error p {{ margin: 0 !important; font-weight: 700; }}
.alert-error ul {{ margin: 0; padding-left: 20px; }}
.alert-error a {{ color: {TEXT} !important; }}
.alert-success {{ padding: 16px; background: #b8fec9; box-shadow: inset 4px 0 0 0 #18753c; color: {TEXT}; }}
.alert-success p {{ margin: 0 !important; font-size: 14px; line-height: 24px; }}
.alert-success p.strong {{ font-size: 16px; font-weight: 700; }}
.pbar {{ height: 8px; background: {BLUE_LIGHT}; }}
.pbar > div {{ height: 100%; background: {BLUE}; transition: width 300ms ease-out; }}
[data-testid="stMarkdownContainer"]:has(.pbar) {{ margin-bottom: 0 !important; }}
div[data-testid="stAlert"] {{ border-radius: 0 !important; }}

.preview-title {{ margin-top: 32px !important; }}
.page-foot {{ margin-top: 48px !important; font-size: 12px; line-height: 20px; color: {TEXT_MUTE}; }}
</style>
"""


def inject():
    """À appeler une fois en tête de script (après st.set_page_config)."""
    import streamlit as st

    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown('<div class="dsfr-topbar"></div>', unsafe_allow_html=True)
