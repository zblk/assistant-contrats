"""Serveur MCP de l'assistant en droit des contrats.

Il met les briques fiables du projet à disposition de n'importe quel assistant IA compatible MCP
(Claude Desktop, Claude, Cursor…) : lecture des contrats, vérification des citations, articles de loi
vérifiés sur Légifrance, jurisprudence de la Cour de cassation (Judilibre) et analyse des risques.

Lancer (transport stdio, celui des applications de bureau) :
    python mcp_server.py
Lancer en HTTP (pour un serveur distant) :
    python mcp_server.py --http            # écoute sur http://127.0.0.1:8000/mcp

Les clés sont lues dans .streamlit/secrets.toml (comme l'application) ou dans les variables
d'environnement du même nom.
"""
from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

import requests
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from core.documents import excerpt_in_text, excerpt_spans, load_document, split_into_clauses
from core.export import build_json
from core.extraction import extract_key_information
from core.legal_sources import ALLOWED_CODES, JudilibreClient, LegalSourceError, LegifranceClient, PisteClient
from core.llm import DEFAULT_MODEL, GEMINI_DEFAULT_MODEL, GEMINI_URL, LLMError, MistralClient

ROOT = Path(__file__).parent
POINTS_DE_VUE = ("Client", "Prestataire", "Neutre")

server = MCPServer(
    name="assistant-contrats",
    title="Assistant en droit des contrats",
    version="1.0.0",
    instructions=(
        "Outils de revue de contrats de droit français. Règles à suivre :\n"
        "1. Avant de citer un article de loi, vérifiez-le avec `verifier_article` ; ne citez jamais un article "
        "introuvable et donnez le lien Légifrance renvoyé.\n"
        "2. La jurisprudence ne doit venir que de `chercher_jurisprudence` (Cour de cassation, Judilibre), avec "
        "le lien de la décision.\n"
        "3. Avant de citer le contrat, vérifiez la citation avec `verifier_citation`.\n"
        "4. Désignez les clauses par leur identifiant [C…] renvoyé par `lire_contrat`.\n"
        "Ces outils aident à l'analyse et ne remplacent pas l'avis d'un avocat."
    ),
)


# ------------------------------------------------------------------ configuration

def _secret(name: str, default: str = "") -> str:
    if os.environ.get(name):
        return os.environ[name]
    path = ROOT / ".streamlit" / "secrets.toml"
    if path.exists():
        try:
            import tomllib
        except ImportError:  # Python < 3.11
            import tomli as tomllib
        value = tomllib.loads(path.read_text(encoding="utf-8")).get(name)
        if value:
            return str(value)
    return default


@lru_cache(maxsize=1)
def _legal_clients() -> tuple[LegifranceClient, JudilibreClient]:
    piste = PisteClient(_secret("PISTE_CLIENT_ID"), _secret("PISTE_CLIENT_SECRET"), _secret("PISTE_ENV", "production"))
    return LegifranceClient(piste), JudilibreClient(piste)


def _llm() -> MistralClient:
    if _secret("GEMINI_API_KEY"):
        return MistralClient(_secret("GEMINI_API_KEY"), model=_secret("GEMINI_MODEL", GEMINI_DEFAULT_MODEL),
                             url=GEMINI_URL, provider="Gemini")
    return MistralClient(_secret("MISTRAL_API_KEY"), model=DEFAULT_MODEL)


def _read(chemin_fichier: str):
    path = Path(chemin_fichier).expanduser()
    if not path.is_file():
        raise ToolError(f"Fichier introuvable : {path}. Donnez le chemin complet du contrat.")
    try:
        return path, split_into_clauses(load_document(path.name, path.read_bytes()))
    except ValueError as exc:  # format non pris en charge, PDF scanné…
        raise ToolError(str(exc)) from exc


# ------------------------------------------------------------------ outils

@server.tool(title="Lire un contrat")
def lire_contrat(chemin_fichier: str) -> dict:
    """Lit un contrat (PDF, y compris formulaires, DOCX ou TXT) et le découpe en passages [C1], [C2]…

    Args:
        chemin_fichier: chemin complet du fichier sur cet ordinateur.
    """
    path, chunks = _read(chemin_fichier)
    return {"document": path.name, "nombre_de_passages": len(chunks),
            "passages": [{"id": c.id, "titre": c.title, "texte": c.text} for c in chunks]}


@server.tool(title="Vérifier une citation du contrat")
def verifier_citation(citation: str, chemin_fichier: str) -> dict:
    """Vérifie qu'une citation figure bien dans le contrat (casse, accents, guillemets et espaces ignorés ;
    une citation en plusieurs morceaux reliés par « … » est acceptée si chaque morceau y figure).

    Args:
        citation: le passage cité.
        chemin_fichier: chemin complet du contrat.
    """
    _, chunks = _read(chemin_fichier)
    hits = [c for c in chunks if excerpt_in_text(citation, c.text)]
    found = bool(hits) or excerpt_in_text(citation, "\n".join(c.text for c in chunks))
    passages = []
    for c in hits:
        spans = excerpt_spans(citation, c.text)
        passages.append({"id": c.id, "titre": c.title,
                         "texte_exact": " […] ".join(c.text[a:b] for a, b in spans) or None})
    return {"retrouvee": found, "passages": passages}


@server.tool(title="Vérifier un article de loi sur Légifrance")
def verifier_article(code: str, numero: str) -> dict:
    """Vérifie sur Légifrance qu'un article existe et est en vigueur, et renvoie son texte et son lien.

    Args:
        code: « Code civil », « Code de commerce », « Code de la consommation » ou « Code du travail ».
        numero: numéro exact de l'article, par exemple « 1231-5 » ou « L442-1 ».
    """
    if code not in ALLOWED_CODES:
        return {"trouve": False, "erreur": f"Code non pris en charge. Codes possibles : {', '.join(ALLOWED_CODES)}."}
    try:
        article = _legal_clients()[0].find_article(code, numero.strip())
    except (LegalSourceError, requests.RequestException) as exc:
        return {"trouve": False, "erreur": str(exc)}
    if not article:
        return {"trouve": False, "message": f"Article {numero} du {code} introuvable ou non en vigueur : ne pas le citer."}
    return {"trouve": True, "reference": article.reference, "etat": article.meta.get("etat"),
            "texte": article.text, "lien": article.url}


@server.tool(title="Chercher de la jurisprudence (Cour de cassation)")
def chercher_jurisprudence(requete: str, nombre: int = 3) -> dict:
    """Cherche des décisions de la Cour de cassation sur Judilibre, avec résumé et lien.

    Args:
        requete: 3 à 6 mots-clés juridiques, par exemple « clause pénale modération ».
        nombre: nombre de décisions (1 à 10).
    """
    try:
        decisions = _legal_clients()[1].search(requete, n=max(1, min(int(nombre), 10)))
    except (LegalSourceError, requests.RequestException) as exc:
        return {"decisions": [], "erreur": str(exc)}
    return {"decisions": [{"reference": d.reference, "resume": d.text, "lien": d.url,
                           "solution": d.meta.get("solution")} for d in decisions]}


@server.tool(title="Analyser les risques d'un contrat")
def analyser_contrat(chemin_fichier: str, point_de_vue: str = "Neutre") -> dict:
    """Analyse un contrat avec l'IA configurée (Gemini ou Mistral) : informations générales, puis clauses
    classées par niveau de risque (élevé, moyen, faible). Chaque passage cité est vérifié dans le contrat.

    Args:
        chemin_fichier: chemin complet du contrat.
        point_de_vue: « Client », « Prestataire » ou « Neutre ».
    """
    if point_de_vue not in POINTS_DE_VUE:
        return {"erreur": f"Point de vue inconnu. Valeurs possibles : {', '.join(POINTS_DE_VUE)}."}
    path, chunks = _read(chemin_fichier)
    try:
        data = extract_key_information(_llm(), chunks, point_de_vue)
    except LLMError as exc:
        return {"erreur": str(exc)}
    return build_json(data, chunks, point_de_vue, path.name)


if __name__ == "__main__":
    os.chdir(ROOT)  # chemins relatifs du projet, même lancé depuis une autre application
    if "--http" in sys.argv:
        server.run("streamable-http")
    else:
        server.run()
