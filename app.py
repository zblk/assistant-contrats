"""Assistant en droit des contrats — prototype de démonstration.

Lancer :  streamlit run app.py

Mise en page : le contrat occupe les deux tiers de l'écran et défile ; en face de chaque clause,
dans le tiers droit, son analyse de risque. Le choix du point de vue et le filtre par niveau de
risque sont en haut de la colonne d'analyse. Le chat et la méthode s'ouvrent dans des fenêtres
flottantes (boutons en bas à droite).
"""
from __future__ import annotations

import html
import io
import re
import json
import os
from pathlib import Path

import pandas as pd
import streamlit as st

from core.documents import excerpt_spans, load_document, normalize_text, split_into_clauses
from core.extraction import extract_key_information, normalize_extraction
from core.legal_sources import JudilibreClient, LegalSourceError, LegifranceClient, PisteClient
from core.llm import DEFAULT_MODEL, GEMINI_DEFAULT_MODEL, GEMINI_URL, LLMError, MistralClient
from core.qa import answer_question
from core.retrieval import BM25Index

DATA = Path(__file__).parent / "data"
SAMPLE = DATA / "contrat_exemple.txt"

st.set_page_config(page_title="Assistant contrats", page_icon="⚖️", layout="wide",
                   initial_sidebar_state="collapsed")


def secret(name: str, default: str = "") -> str:
    try:
        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:  # pas de fichier secrets.toml
        pass
    return os.environ.get(name, default)


# ------------------------------------------------------------------ configuration

MISTRAL_KEY = secret("MISTRAL_API_KEY")
# Gemini est utilisé en priorité si sa clé est renseignée ; sinon, Mistral.
GEMINI_KEY = secret("GEMINI_API_KEY")
GEMINI_MODEL = secret("GEMINI_MODEL", GEMINI_DEFAULT_MODEL)
PROVIDER = "Gemini" if GEMINI_KEY else "Mistral"
AI_KEY = GEMINI_KEY or MISTRAL_KEY
PISTE_ID, PISTE_SECRET = secret("PISTE_CLIENT_ID"), secret("PISTE_CLIENT_SECRET")
PISTE_ENV = secret("PISTE_ENV", "production")

POVS = ["Client", "Neutre", "Prestataire"]  # « Neutre » au milieu
LEVELS = ["élevé", "moyen", "faible"]
LEVEL_LABELS = {"élevé": "Élevé", "moyen": "Moyen", "faible": "Faible"}
LEVEL_COLORS = {"élevé": ("#fdecea", "#a5281b"), "moyen": ("#fff6d6", "#7a5a00"), "faible": ("#e8f5ee", "#17633f")}


@st.cache_resource
def legal_clients(client_id: str, client_secret: str, env: str):
    piste = PisteClient(client_id, client_secret, env)
    return LegifranceClient(piste), JudilibreClient(piste)


ss = st.session_state
ss.setdefault("extractions", {})        # une analyse par point de vue
ss.setdefault("analysis_errors", {})
ss.setdefault("analysis_requested", False)
ss.setdefault("messages", [])
ss.setdefault("panel", None)            # "chat", "method" ou None
ss.setdefault("chat_scope", None)       # clause visée par la question (None = question générale)
# Choix mémorisés dans des clés à part : un contrôle non affiché (écran d'accueil) perd son état,
# on le remet donc à chaque exécution à partir de ces valeurs.
ss.setdefault("pov", "Neutre")
ss.setdefault("level", "all")
ss.setdefault("pinned", set())          # clauses affichées depuis le chat malgré le filtre


# ------------------------------------------------------------------ style (verre dépoli)

st.markdown("""
<style>
.stApp{background:radial-gradient(900px 500px at 85% 8%,#dfe6ff 0%,rgba(223,230,255,0) 70%),
  radial-gradient(700px 420px at 8% 92%,#f3e6ff 0%,rgba(243,230,255,0) 70%),#eef1f7}
header[data-testid="stHeader"]{background:transparent}
.block-container{padding-top:2.4rem;padding-bottom:0;max-width:100%}
.st-key-topbar,.st-key-povbox,.st-key-chatpanel,.st-key-methodpanel{
  background:rgba(255,255,255,.42);backdrop-filter:blur(22px) saturate(180%);
  -webkit-backdrop-filter:blur(22px) saturate(180%);border:1px solid rgba(255,255,255,.65);
  box-shadow:inset 0 1px 0 rgba(255,255,255,.9),inset 0 -1px 0 rgba(255,255,255,.3),0 14px 40px rgba(20,24,33,.14);
  border-radius:16px;padding:10px 16px}
.st-key-povbox{box-shadow:inset 0 1px 0 rgba(255,255,255,.9),0 6px 18px rgba(20,24,33,.08);padding:10px 12px;gap:10px!important}
.st-key-povbox [data-testid="stWidgetLabel"] p{font-size:12px;font-weight:600;letter-spacing:.04em;color:#5b6270}
.st-key-povbox [data-testid="stButtonGroup"] button{min-height:34px;padding:2px 6px;font-size:13px;white-space:nowrap}
.st-key-pov_widget button[kind="segmented_controlActive"]{background:#2f5bea;color:#fff;border-color:#2f5bea}
.st-key-topbar{gap:8px!important;padding:10px 14px}
.titlerow{display:flex;align-items:center;gap:18px;flex-wrap:wrap;line-height:1.4;min-height:28px;padding-bottom:calc(1rem + 8px)}
.titlerow b{font-size:16px}.fileinfo{font-size:14px;color:#5b6270}
.status{display:inline-flex;align-items:center;gap:6px;font-size:13px;color:#5b6270}
.status i{width:8px;height:8px;border-radius:50%;display:inline-block}
[class*="st-key-tb_"] button{min-height:40px;height:40px;border-radius:10px;font-size:14px;font-weight:600;
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
[class*="st-key-tb_"] button p{white-space:nowrap}
.st-key-tb_change button{background:#1f5eff;color:#fff;border:1px solid #1f5eff;box-shadow:0 6px 16px rgba(31,94,255,.3)}
.st-key-tb_change button:hover{background:#1749d6;border-color:#1749d6;color:#fff}
.st-key-tb_xlsx button,.st-key-tb_json button{background:rgba(31,94,255,.08);color:#1f5eff;border:1px solid rgba(31,94,255,.28)}
.st-key-tb_xlsx button:hover,.st-key-tb_json button:hover{background:rgba(31,94,255,.16);color:#1749d6;border-color:#1f5eff}
.st-key-tb_xlsx button:disabled,.st-key-tb_json button:disabled{background:rgba(255,255,255,.5);color:#9aa0ab;border-color:#e4e6eb}
.st-key-tb_settings button{background:rgba(255,255,255,.6);border:1px solid rgba(31,36,48,.15);padding:0}
.col-label{font-size:12px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;color:#5b6270}
.st-key-contract_scroll{height:calc(100vh - 360px);min-height:360px;overflow-y:auto;overflow-x:hidden;
  border-radius:14px;border:1px solid #e4e6eb;background:rgba(255,255,255,.5);gap:0!important;flex-wrap:nowrap}
[class*="st-key-row_"]{border-bottom:1px solid #e4e6eb;gap:0!important}
[class*="st-key-row_"] [data-testid="stHorizontalBlock"]{gap:0!important}
[class*="st-key-row_"] [data-testid="stColumn"]:first-child{background:rgba(255,255,255,.9);padding:20px 28px}
[class*="st-key-row_"] [data-testid="stColumn"]:last-child{background:rgba(250,251,252,.55);
  border-left:1px solid #e4e6eb;padding:16px 18px}
[class*="st-key-row_"] [data-testid="stColumn"] [data-testid="stColumn"]{background:transparent!important;
  padding:0!important;border-left:0!important;min-width:0}
[class*="st-key-row_"] [data-testid="stColumn"] [data-testid="stHorizontalBlock"]{gap:1.25rem!important}
.kv{font-size:13px;font-weight:600;margin-bottom:10px;overflow-wrap:anywhere;line-height:1.4}
[class*="st-key-count_"] button{width:100%;min-height:36px;white-space:nowrap;font-size:13px;font-weight:600;border-radius:999px}
.st-key-count_élevé button{background:#fdecea;color:#a5281b;border-color:#f5c2bc}
.st-key-count_moyen button{background:#fff6d6;color:#7a5a00;border-color:#f0d98a}
.st-key-count_faible button{background:#e8f5ee;color:#17633f;border-color:#b9e0cb}
.clause-title{font-size:15px;font-weight:600;margin:0 0 8px}.clause-title span{color:#8a909c;font-weight:500}
.clause-text{font-size:14px;line-height:1.65;color:#2b303b;white-space:pre-line;margin:0}
mark{background:#fff1b8;color:inherit;padding:0 2px;border-radius:3px}
.card{background:#fff;border:1px solid #e4e6eb;border-radius:10px;padding:12px 14px}
.badge{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;padding:3px 8px;border-radius:999px}
.st-key-fab{position:fixed;right:24px;bottom:24px;z-index:1001;width:auto!important;
  flex-direction:row!important;align-items:center;gap:10px}
.st-key-fab button{border-radius:999px!important;min-height:50px;backdrop-filter:blur(18px) saturate(180%);
  -webkit-backdrop-filter:blur(18px) saturate(180%);box-shadow:inset 0 1px 0 rgba(255,255,255,.8),0 10px 28px rgba(20,24,33,.18)}
.st-key-fab_method button{background:rgba(255,255,255,.55)!important;border:1px solid rgba(255,255,255,.7)!important}
.st-key-fab_chat button{background:#1f5eff!important;color:#fff!important;backdrop-filter:none;
  border:1px solid #1f5eff!important;padding:0 22px!important;font-weight:600;box-shadow:0 10px 26px rgba(31,94,255,.45)}
.st-key-fab_chat button:hover{background:#1749d6!important;border-color:#1749d6!important}
.st-key-close_chat,.st-key-close_method{position:absolute!important;top:10px;right:12px;width:auto!important;z-index:2}
.st-key-close_chat button,.st-key-close_method button{width:34px;height:34px;min-height:34px;padding:0;border-radius:10px;
  background:rgba(255,255,255,.7);border:1px solid rgba(31,36,48,.15)}
.cite{position:relative;display:inline-block;color:#1f5eff;font-weight:600;cursor:pointer;
  background:rgba(31,94,255,.08);border-radius:4px;padding:0 3px;outline:none}
/* Bulle d'une source : dans le chat, elle s'ouvre sur toute la largeur de la fenêtre, juste au-dessus du champ
   de saisie (la fenêtre du chat, avec son flou, sert de repère) : elle n'est jamais coupée par le défilement.
   Elle reste affichée un instant quand la souris quitte la référence, le temps de l'atteindre. */
.cite-pop{display:block;visibility:hidden;opacity:0;position:absolute;z-index:60;top:calc(100% + 6px);left:0;
  width:260px;background:#fff;border:1px solid #e4e6eb;border-radius:10px;box-shadow:0 12px 30px rgba(20,24,33,.18);
  padding:10px 12px;font-weight:400;color:#1f2430;font-size:12px;line-height:1.45;text-align:left;white-space:normal;
  transition:opacity .15s ease,visibility 0s linear .45s}
.st-key-chatpanel .cite-pop{position:fixed;top:auto;left:14px;right:14px;bottom:78px;width:auto;
  max-height:min(320px,60%);overflow-y:auto}
.cite:hover .cite-pop,.cite:focus .cite-pop,.cite:focus-within .cite-pop{visibility:visible;opacity:1;transition-delay:0s}
.cite-pop b{display:block;font-size:13px;margin-bottom:2px}.cite-kind{display:block;color:#5b6270;margin-bottom:6px}
.cite-txt{display:block;color:#3a4050;margin-bottom:8px;max-height:110px;overflow:hidden}
.cite-full{max-height:200px;overflow-y:auto;white-space:pre-line;padding-right:4px}
.cite-note{display:block;color:#7a5a00;background:#fff6d6;border-radius:6px;padding:5px 8px}
.cite-pop a{display:inline-block;font-weight:600;color:#fff!important;background:#1f5eff;padding:5px 10px;
  border-radius:8px;text-decoration:none}
button[kind="primary"]{background:#1f5eff!important;border-color:#1f5eff!important;color:#fff!important}
button[kind="primary"]:hover{background:#1749d6!important;border-color:#1749d6!important}
.panel-title{font-size:16px;font-weight:700;padding-right:44px;margin:2px 0 6px}
.scope{font-size:13px;line-height:1.45;padding:8px 10px;border-radius:10px;background:rgba(255,255,255,.65);color:#3a4050}
.scope-clause{background:rgba(31,94,255,.1);border:1px solid rgba(31,94,255,.25)}.scope span{color:#5b6270}
.st-key-chatpanel{position:fixed;right:24px;bottom:88px;width:420px!important;z-index:1000}
.st-key-methodpanel{position:fixed;right:24px;bottom:88px;width:380px!important;z-index:1000}
.st-key-level_widget [data-testid="stButtonGroup"] button:nth-child(1)[kind="segmented_controlActive"]{background:#1f2430;color:#fff;border-color:#1f2430}
.st-key-level_widget [data-testid="stButtonGroup"] button:nth-child(2)[kind="segmented_controlActive"]{background:#c0392b;color:#fff;border-color:#c0392b}
.st-key-level_widget [data-testid="stButtonGroup"] button:nth-child(3)[kind="segmented_controlActive"]{background:#f2c94c;color:#3d2e00;border-color:#f2c94c}
.st-key-level_widget [data-testid="stButtonGroup"] button:nth-child(2)[kind="segmented_control"]{color:#a5281b}
.st-key-level_widget [data-testid="stButtonGroup"] button:nth-child(3)[kind="segmented_control"]{color:#7a5a00}
.st-key-level_widget [data-testid="stButtonGroup"] button:nth-child(4)[kind="segmented_control"]{color:#17633f}
.st-key-level_widget [data-testid="stButtonGroup"] button:nth-child(4)[kind="segmented_controlActive"]{background:#1e7a4f;color:#fff;border-color:#1e7a4f}
</style>
""", unsafe_allow_html=True)


# ------------------------------------------------------------------ actions (callbacks)

def set_level(level: str) -> None:
    ss.level = level
    ss.pinned = set()


def pin_clause(clause_id: str) -> None:
    ss.pinned = set(ss.pinned) | {clause_id}


def unpin_clause(clause_id: str) -> None:
    ss.pinned = set(ss.pinned) - {clause_id}


def on_pov_change() -> None:
    if ss.get("pov_widget"):  # un clic sur le choix actif le désélectionne : on garde l'ancien
        ss.pov = ss.pov_widget


def on_level_change() -> None:
    ss.level = ss.get("level_widget") or "all"
    ss.pinned = set()


def toggle_panel(name: str) -> None:
    ss.panel = None if ss.panel == name else name


KIND_INFO = {
    "texte": ("Légifrance · texte en vigueur", "Ouvrir sur Légifrance ↗"),
    "jurisprudence": ("Judilibre · Cour de cassation", "Ouvrir la décision ↗"),
    "contrat": ("Contrat analysé", "Voir la clause dans le contrat ↓"),
}


def render_answer(text: str, sources: list[dict], hidden: set | None = None,
                  clauses: dict | None = None) -> str:
    """Réponse du chat avec des références [C…][L…][J…] survolables : une bulle montre la source
    et un lien vers le site officiel (ou vers la clause du contrat)."""
    by_id = {s["id"]: s for s in sources}
    out = html.escape(text, quote=False)

    def cite(m):
        src = by_id.get(m.group(1))
        if not src:
            return m.group(0)
        kind, link_label = KIND_INFO.get(src["kind"], ("Source", "Ouvrir ↗"))
        if src["kind"] == "contrat":
            # texte intégral de la clause, lisible dans la bulle même si le filtre la masque
            body = f"<span class='cite-txt cite-full'>{html.escape((clauses or {}).get(src['id'], src.get('text', '')))}</span>"
            if src["id"] in (hidden or set()):
                link = ("<span class='cite-note'>Masquée par le filtre actuel : bouton « Afficher dans le "
                        "contrat » sous la réponse.</span>")
            else:
                link = f"<a href='#clause-{html.escape(src['id'])}' target='_self'>{link_label}</a>"
        else:
            full = src.get("text", "")
            body = f"<span class='cite-txt'>{html.escape(full[:280])}{'…' if len(full) > 280 else ''}</span>"
            link = (f"<a href='{html.escape(src.get('url') or '#')}' target='_blank' "
                    f"rel='noopener noreferrer'>{link_label}</a>")
        bubble = (f"<span class='cite' tabindex='0'>[{src['id']}]<span class='cite-pop'>"
                  f"<b>{html.escape(src['label'])}</b><span class='cite-kind'>{kind}</span>{body}{link}</span></span>")
        # La bulle doit tenir sur une seule ligne du texte Markdown : une ligne vide (fréquente entre deux
        # alinéas d'une clause) couperait la balise et ferait apparaître son contenu dans la réponse.
        return re.sub(r"\s*\n\s*", "<br>", bubble)

    return re.sub(r"\[([CLJ]\d{1,3})\]", cite, out)


def show_hidden_buttons(sources: list[dict], key_prefix: str) -> None:
    """Sous une réponse : un bouton par clause citée que le filtre masque."""
    for src in sources:
        if src["kind"] == "contrat" and src["id"] in hidden_ids:
            st.button(f"📌 Afficher [{src['id']}] {src['label']} dans le contrat", key=f"{key_prefix}_{src['id']}",
                      on_click=pin_clause, args=(src["id"],), type="tertiary")


def close_panel() -> None:
    ss.panel = None


def open_general_chat() -> None:
    """Bouton bleu « Questions » : question générale sur l'ensemble du contrat."""
    if ss.panel == "chat" and ss.get("chat_scope") is None:
        ss.panel = None
    else:
        ss.panel, ss.chat_scope = "chat", None


def open_chat_on(clause_id: str, clause_title: str, risk_title: str) -> None:
    """« Poser une question » sur une carte : la question porte sur cette clause."""
    ss.panel = "chat"
    ss.chat_scope = {"id": clause_id, "title": clause_title, "risk": risk_title}


def request_analysis() -> None:
    ss.analysis_requested = True
    ss.analysis_errors = {}


# ------------------------------------------------------------------ en-tête : outils à gauche, analyse à droite

head_left, head_right = st.columns([2, 1], gap="small", vertical_alignment="bottom")
piste_ok = bool(PISTE_ID and PISTE_SECRET)


def status(ok: bool, name: str) -> str:
    return (f"<span class='status'><i style='background:{'#1e9e5a' if ok else '#b8bcc6'}'></i>{name}</span>")


with head_left:
    with st.container(key="topbar"):
        title_row = st.empty()
        statuses = status(bool(AI_KEY), PROVIDER) + status(piste_ok, "Légifrance") + status(piste_ok, "Judilibre")

        def show_title_row(file_info: str = "") -> None:
            title_row.markdown(
                "<div class='titlerow'><b>⚖️ Assistant contrats</b>"
                f"<span class='fileinfo'>{html.escape(file_info)}</span>"
                f"<span style='flex:1'></span>{statuses}</div>", unsafe_allow_html=True)

        show_title_row()
        # Trois actions principales de même taille + réglages en bouton carré
        r2 = st.columns([1, 1, 1, 0.28], gap="small", vertical_alignment="center")
        with r2[0].container(key="tb_change"):
            with st.popover("📄 Changer de contrat", width="stretch"):
                uploaded = st.file_uploader("Déposez un contrat (PDF, DOCX ou TXT)", type=["pdf", "docx", "txt"])
                use_sample = st.button("Utiliser le contrat d'exemple", width="stretch")
                st.caption("⚠️ Utilisez uniquement des contrats publics ou fictifs.")
        export_xlsx = r2[1].container(key="tb_xlsx").empty()
        export_json = r2[2].container(key="tb_json").empty()
        with r2[3].container(key="tb_settings"):
            with st.popover("⚙️", help="Réglages", width="stretch"):
                if PROVIDER == "Gemini":
                    model = st.selectbox("Modèle Gemini", [GEMINI_MODEL])
                else:
                    model = st.selectbox("Modèle Mistral",
                                         [DEFAULT_MODEL, "mistral-medium-latest", "mistral-large-latest"])
                st.caption("Outil d'aide à l'analyse : il ne remplace pas l'avis d'un avocat.")
    label_slot = st.container()

if GEMINI_KEY:
    llm = MistralClient(GEMINI_KEY, model=model, url=GEMINI_URL, provider="Gemini")
elif MISTRAL_KEY:
    llm = MistralClient(MISTRAL_KEY, model=model)
else:
    llm = None
legifrance = judilibre = None
if piste_ok:
    try:
        legifrance, judilibre = legal_clients(PISTE_ID, PISTE_SECRET, PISTE_ENV)
    except LegalSourceError as exc:
        st.error(str(exc))

# ------------------------------------------------------------------ chargement du contrat

source_name = None
if uploaded is not None:
    source_name, raw = uploaded.name, uploaded.getvalue()
elif use_sample or ss.pop("start_sample", False) or ss.get("source") == SAMPLE.name:
    source_name, raw = SAMPLE.name, SAMPLE.read_bytes()

if source_name and ss.get("source") != source_name:
    try:
        text = load_document(source_name, raw)
    except ValueError as exc:
        st.error(str(exc))
        st.stop()
    chunks = split_into_clauses(normalize_text(text))
    ss.update(source=source_name, chunks=chunks, index=BM25Index(chunks), extractions={}, analysis_errors={},
              analysis_requested=False, messages=[], level="all", pinned=set())

if "chunks" not in ss:
    st.write("")
    st.info("Chargez un contrat avec « Changer de contrat » (en haut), ou commencez avec le contrat d'exemple.")
    st.button("Utiliser le contrat d'exemple", type="primary", key="sample_start",
              on_click=lambda: ss.update(start_sample=True))
    st.stop()

chunks = ss["chunks"]
show_title_row(f"{ss['source']} · {len(chunks)} passages")

# ------------------------------------------------------------------ analyse (une par point de vue)

pov = ss.pov

if pov not in ss.extractions:
    if llm and ss.analysis_requested and pov not in ss.analysis_errors:
        with st.spinner(f"Analyse du contrat du point de vue : {pov}…"):
            try:
                ss.extractions[pov] = extract_key_information(llm, chunks, pov)
            except LLMError as exc:
                ss.analysis_errors[pov] = str(exc)
    elif not llm and ss["source"] == SAMPLE.name and pov == "Client":
        demo = json.loads((DATA / "demo_extraction.json").read_text(encoding="utf-8"))
        ss.extractions[pov] = normalize_extraction(demo, chunks)
        ss.extractions[pov]["avertissements"].insert(
            0, "Mode démonstration : analyse pré-calculée (point de vue du Client).")

data = ss.extractions.get(pov)

# Clauses de risque rattachées à chaque passage du contrat
by_chunk: dict[str, list[dict]] = {}
unattached: list[dict] = []
if data:
    for c in data["clauses_cles"]:
        if not isinstance(c, dict):
            continue
        if c.get("niveau_risque") not in LEVELS:
            c["niveau_risque"] = "moyen"
        (by_chunk.setdefault(c["source"], []) if c.get("source") else unattached).append(c)
counts = {lvl: sum(1 for items in by_chunk.values() for c in items if c["niveau_risque"] == lvl) for lvl in LEVELS}

# ------------------------------------------------------------------ en-têtes des deux colonnes

level = ss.level
visible_ids = [c.id for c in chunks if level == "all" or c.id in ss.pinned
               or any(i["niveau_risque"] == level for i in by_chunk.get(c.id, []))]
hidden_ids = {c.id for c in chunks} - set(visible_ids)
clause_texts = {c.id: c.text for c in chunks}

with head_right:
    with st.container(key="povbox"):
        parties = {str(p.get("role", "")).lower(): p.get("nom") for p in (data or {}).get("parties", [])
                   if isinstance(p, dict)}
        if pov == "Neutre":
            note = "équilibre entre les parties"
        else:
            note = next((n for r, n in parties.items() if pov.lower() in r and n), "")
        ss.pov_widget = pov
        st.segmented_control("ANALYSER LES RISQUES POUR" + (f" · {note}" if note else ""), POVS,
                             key="pov_widget", on_change=on_pov_change, width="stretch")

        if data:
            labels = {"all": f"Tout ({len(chunks)})",
                      **{lvl: f"{LEVEL_LABELS[lvl]} ({counts[lvl]})" for lvl in LEVELS}}
            ss.level_widget = level
            st.segmented_control("FILTRER LE CONTRAT PAR RISQUE", list(labels), format_func=labels.get,
                                 key="level_widget", on_change=on_level_change, width="stretch")
        elif pov in ss.analysis_errors:
            st.error(ss.analysis_errors[pov])
            st.button("Réessayer l'analyse", on_click=request_analysis, type="primary", width="stretch")
        elif llm:
            st.button(f"Analyser le contrat ({pov})", on_click=request_analysis, type="primary", width="stretch")
        else:
            st.info("Une clé API (Gemini ou Mistral) est nécessaire pour analyser ce contrat "
                    "de ce point de vue.")

with label_slot:
    lc1, lc2 = st.columns([3, 1], vertical_alignment="center")
    if level == "all":
        lc1.markdown('<div class="col-label">Contrat · texte intégral</div>', unsafe_allow_html=True)
    else:
        n = len(visible_ids)
        lc1.markdown(f'<div class="col-label">Contrat · risque {level} · {n} clause{"s" if n > 1 else ""} '
                     f'sur {len(chunks)}</div>', unsafe_allow_html=True)
        lc2.button("Afficher tout le contrat", on_click=set_level, args=("all",), width="stretch")

# ------------------------------------------------------------------ contrat + analyse en face


def highlight(text: str, excerpts: list[str]) -> str:
    spans = sorted(sp for ex in excerpts for sp in excerpt_spans(ex, text))
    out, pos = [], 0
    for start, end in spans:
        if start < pos:  # chevauchement avec un passage déjà surligné
            start = pos
        if start >= end:
            continue
        out.append(html.escape(text[pos:start]) + "<mark>" + html.escape(text[start:end]) + "</mark>")
        pos = end
    out.append(html.escape(text[pos:]))
    return "".join(out)


def risk_card(c: dict) -> str:
    bg, fg = LEVEL_COLORS[c["niveau_risque"]]
    if c.get("extrait_verifie"):
        check = "<span style='color:#17633f'>✓ Extrait surligné dans le contrat</span>"
    else:
        tip = ("L'IA a cité ce passage, mais il est introuvable tel quel dans le contrat (citation reformulée "
               "ou assemblée). Comparez-le avec le texte de la clause.")
        quote = html.escape(str(c.get("extrait") or "—"))
        check = (f"<div title=\"{tip}\"><span style='color:#7a5a00;font-weight:600'>⚠️ Citation de l'IA "
                 f"introuvable telle quelle dans le contrat</span>"
                 f"<div style='margin-top:4px;padding:6px 8px;border-radius:6px;background:#fff6d6;color:#3a4050;"
                 f"font-style:italic'>« {quote} »</div>"
                 f"<div style='margin-top:4px;color:#5b6270'>À comparer avec le texte de la clause, à gauche.</div></div>")
    return (f"<div class='card'><div style='display:flex;align-items:center;gap:8px;margin-bottom:6px'>"
            f"<span class='badge' style='background:{bg};color:{fg}'>{html.escape(c['niveau_risque'])}</span>"
            f"<span style='font-size:12px;color:#5b6270'>{html.escape(str(c.get('categorie') or ''))}</span></div>"
            f"<div style='font-size:14px;font-weight:600;margin-bottom:4px'>{html.escape(str(c.get('titre') or ''))}</div>"
            f"<div style='font-size:13px;line-height:1.5;color:#3a4050;margin-bottom:8px'>"
            f"{html.escape(str(c.get('resume') or ''))} {html.escape(str(c.get('commentaire') or ''))}</div>"
            f"<div style='font-size:12px'>{check}</div></div>")


def synthesis() -> None:
    duree, prix = data.get("duree") or {}, data.get("prix") or {}
    st.markdown(f"**Synthèse · {'analyse neutre' if pov == 'Neutre' else 'pour le ' + pov}**")
    st.caption(data.get("type_contrat") or "")
    g1, g2 = st.columns(2, gap="medium")
    for col, (label, value) in zip([g1, g2, g1, g2], [
            ("Date d'effet", duree.get("date_effet")), ("Durée initiale", duree.get("duree_initiale")),
            ("Prix", prix.get("montant")), ("Préavis", duree.get("preavis"))]):
        col.markdown(f"<div style='font-size:12px;color:#5b6270'>{label}</div>"
                     f"<div class='kv'>{html.escape(str(value or '—'))}</div>",
                     unsafe_allow_html=True)
    b = st.columns(3, gap="small", vertical_alignment="center")
    for col, lvl in zip(b, LEVELS):
        col.button(f"{counts[lvl]} {lvl}{'s' if counts[lvl] > 1 else ''}", key=f"count_{lvl}",
                   on_click=set_level, args=(lvl,), width="stretch")
    for w in data.get("avertissements", []):
        st.warning(w)
    with st.expander("Parties, obligations et points d'attention"):
        if data["parties"]:
            st.dataframe(pd.DataFrame(data["parties"]), hide_index=True, width="stretch")
        if data["obligations"]:
            st.dataframe(pd.DataFrame([{
                "Débiteur": o.get("debiteur"), "Obligation": o.get("obligation"), "Nature": o.get("nature"),
                "Clause": o.get("clause")} for o in data["obligations"] if isinstance(o, dict)]).fillna("—"),
                hide_index=True, width="stretch")
        for p in data.get("points_attention", []):
            st.markdown(f"- {p}")
        for c in unattached:
            st.markdown(risk_card(c), unsafe_allow_html=True)


with st.container(key="contract_scroll"):
    for idx, c in enumerate(chunks):
        if c.id not in visible_ids:
            continue
        items = [i for i in by_chunk.get(c.id, []) if level == "all" or i["niveau_risque"] == level]
        with st.container(key=f"row_{c.id}"):
            left, right = st.columns([2, 1], gap="small")
            left.markdown(f"<div class='clause-title' id='clause-{c.id}'><span>[{c.id}]</span> {html.escape(c.title)}</div>"
                          f"<p class='clause-text'>{highlight(c.text, [i.get('extrait') for i in items])}</p>",
                          unsafe_allow_html=True)
            with right:
                if level != "all" and c.id in ss.pinned:
                    st.caption("📌 Clause affichée depuis le chat, hors filtre.")
                    st.button("Retirer de l'affichage", key=f"unpin_{c.id}", on_click=unpin_clause, args=(c.id,),
                              type="tertiary")
                if idx == 0 and data and level == "all":
                    synthesis()
                for j, item in enumerate(items):
                    st.markdown(risk_card(item), unsafe_allow_html=True)
                    st.button("Poser une question sur cette clause", key=f"ask_{c.id}_{j}",
                              on_click=open_chat_on, args=(c.id, c.title, str(item.get("titre") or "")))
                if data and not items and idx != 0 and not (level != "all" and c.id in ss.pinned):
                    st.caption("Aucun point de vigilance relevé.")
    st.markdown("<div style='height:110px'></div>", unsafe_allow_html=True)

# ------------------------------------------------------------------ exports

if data:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        pd.DataFrame(data["parties"]).to_excel(writer, sheet_name="Parties", index=False)
        pd.DataFrame([o for o in data["obligations"] if isinstance(o, dict)]).to_excel(
            writer, sheet_name="Obligations", index=False)
        pd.DataFrame(data["clauses_cles"]).to_excel(writer, sheet_name="Clauses clés", index=False)
    export_xlsx.download_button("⬇ Export Excel", buffer.getvalue(), f"analyse_contrat_{pov.lower()}.xlsx",
                                width="stretch")
    export_json.download_button("⬇ Export JSON", json.dumps(data, ensure_ascii=False, indent=2),
                                f"analyse_contrat_{pov.lower()}.json", "application/json", width="stretch")
else:
    export_xlsx.button("⬇ Export Excel", disabled=True, width="stretch", key="xlsx_off",
                       help="Disponible après l'analyse")
    export_json.button("⬇ Export JSON", disabled=True, width="stretch", key="json_off",
                       help="Disponible après l'analyse")

# ------------------------------------------------------------------ fenêtres flottantes

with st.container(key="fab"):
    st.button("ⓘ", key="fab_method", help="Méthode", on_click=toggle_panel, args=("method",))
    st.button("💬 Questions", key="fab_chat", on_click=open_general_chat, help="Question générale sur le contrat")

if ss.panel == "method":
    with st.container(key="methodpanel"):
        st.markdown("<div class='panel-title'>Comment l'assistant limite les erreurs</div>", unsafe_allow_html=True)
        st.button("✕", key="close_method", on_click=close_panel, help="Fermer")
        st.markdown("""
1. **Extraction** : chaque extrait cité est comparé *mot pour mot* au contrat (✓ / ⚠️).
2. **Questions** : les clauses pertinentes sont retrouvées par recherche plein texte (BM25).
3. Les articles de code proposés par l'IA sont **vérifiés sur Légifrance** ; les autres sont écartés.
4. La jurisprudence vient uniquement de **Judilibre** (Cour de cassation), avec lien vers la décision.
5. Toute référence inconnue dans une réponse est **détectée et retirée**.

**Pile technique** : Python, Streamlit, IA via l'API Gemini (Google) ou l'API Mistral (hébergement UE),
au choix selon la clé renseignée ; API Légifrance et Judilibre via PISTE (gratuites, État français).
Aucune base de données : rien n'est conservé après la session.

**Limites** : pas d'OCR pour les PDF scannés ; jurisprudence limitée à la Cour de cassation ;
les offres gratuites d'IA (Gemini notamment) imposent des limites de débit et peuvent utiliser les données
pour améliorer les modèles, avec une relecture humaine possible : n'utiliser que des documents publics ou fictifs.
""")

if ss.panel == "chat":
    with st.container(key="chatpanel"):
        scope = ss.get("chat_scope")
        st.button("✕", key="close_chat", on_click=close_panel, help="Fermer le chat")
        if scope:
            st.markdown(
                "<div class='panel-title'>Question sur une clause</div>"
                f"<div class='scope scope-clause'>📌 <b>[{html.escape(scope['id'])}] {html.escape(scope['title'])}</b>"
                + (f"<br><span>Point analysé : {html.escape(scope['risk'])}</span>" if scope.get("risk") else "")
                + "</div>", unsafe_allow_html=True)
            st.button("Poser plutôt une question générale", key="scope_clear", on_click=open_general_chat,
                      type="tertiary")
        else:
            st.markdown("<div class='panel-title'>Question générale</div>"
                        "<div class='scope'>💬 Sur l'ensemble du contrat, sans clause précise.</div>",
                        unsafe_allow_html=True)
        history_box = st.container(height=340, border=False)
        with history_box:
            if not ss.messages:
                if scope:
                    st.caption("Exemples : « Cette clause est-elle valable ? » · « Quel risque pour moi ? » · "
                               "« Comment la renégocier ? »")
                else:
                    st.caption("Exemples : « La clause de pénalités est-elle valable et peut-elle être réduite par "
                               "le juge ? » · « Comment résilier le contrat et à quel coût ? »")
            for m_idx, msg in enumerate(ss.messages):
                with st.chat_message(msg["role"]):
                    if msg.get("scope"):
                        st.caption(f"📌 {msg['scope']}")
                    if msg.get("sources") is not None:
                        st.markdown(render_answer(msg["content"], msg["sources"], hidden_ids, clause_texts),
                                    unsafe_allow_html=True)
                        show_hidden_buttons(msg["sources"], f"pin_{m_idx}")
                    else:
                        st.markdown(msg["content"])
        if not llm:
            st.info("Les questions nécessitent une clé API Gemini ou Mistral (voir le README).")
        elif question := st.chat_input("Votre question sur cette clause…" if scope else
                                       "Votre question sur le contrat…", key="chat_q"):
            scope_label = f"[{scope['id']}] {scope['title']}" if scope else ""
            ss.messages.append({"role": "user", "content": question, "scope": scope_label})
            ans = None
            with history_box:
                with st.chat_message("user"):
                    if scope_label:
                        st.caption(f"📌 {scope_label}")
                    st.markdown(question)
                with st.chat_message("assistant"):
                    with st.status("Recherche dans le contrat, Légifrance et Judilibre…", expanded=False) as status:
                        try:
                            history = [{"role": m["role"], "content": m["content"]} for m in ss.messages[:-1]]
                            asked = (f"Question portant sur la clause {scope_label}"
                                     + (f" (point analysé : {scope['risk']})" if scope.get("risk") else "")
                                     + f" : {question}") if scope else question
                            ans = answer_question(asked, chunks, ss["index"], llm, legifrance, judilibre, history,
                                                  focus_ids=[scope["id"]] if scope else None)
                            for step in ans.steps:
                                st.write("• " + step)
                            status.update(label="Recherche terminée", state="complete")
                        except LLMError as exc:
                            status.update(label="Erreur", state="error")
                            st.error(str(exc))
                    if ans:
                        src_list = [{"id": s_.id, "kind": s_.kind, "label": s_.label, "url": s_.url,
                                     "text": s_.text[:400]} for s_ in ans.sources]
                        st.markdown(render_answer(ans.text, src_list, hidden_ids, clause_texts),
                                    unsafe_allow_html=True)
                        show_hidden_buttons(src_list, "pin_new")
                        for w in ans.warnings:
                            st.warning(w)
                        with st.expander(f"📚 Sources citées ({len(ans.sources)})"):
                            for s_ in ans.sources:
                                st.markdown(f"**[{s_.id}] {s_.label}**" + (f" — [ouvrir]({s_.url})" if s_.url else ""))
                                st.caption(s_.text[:1200] + ("…" if len(s_.text) > 1200 else ""))
            if ans:
                ss.messages.append({"role": "assistant", "content": ans.text, "sources": src_list})
            else:
                ss.messages.pop()  # question sans réponse : on ne la garde pas
