"""Accès aux sources officielles via PISTE (portail de l'État) :

- Légifrance (DILA) : textes en vigueur des codes (Code civil, Code de commerce…)
- Judilibre (Cour de cassation) : décisions de justice en open data

Les deux API sont gratuites. Il faut créer une application sur https://piste.gouv.fr,
accepter les CGU de chaque API et récupérer un client_id / client_secret (OAuth2).

Principe anti-hallucination : le modèle peut *proposer* des articles, mais seuls ceux
retrouvés ici sont montrés et cités. Un article introuvable est écarté.
"""
from __future__ import annotations

import html
import re
import time
from dataclasses import dataclass, field
from datetime import date

import requests

ENVIRONMENTS = {
    "production": {"oauth": "https://oauth.piste.gouv.fr/api/oauth/token", "api": "https://api.piste.gouv.fr"},
    "sandbox": {"oauth": "https://sandbox-oauth.piste.gouv.fr/api/oauth/token", "api": "https://sandbox-api.piste.gouv.fr"},
}
LEGIFRANCE_BASE = "/dila/legifrance/lf-engine-app"
JUDILIBRE_BASE = "/cassation/judilibre/v1.0"

ALLOWED_CODES = ["Code civil", "Code de commerce", "Code de la consommation", "Code du travail"]

CHAMBERS = {
    "civ1": "Cass. 1re civ.", "civ2": "Cass. 2e civ.", "civ3": "Cass. 3e civ.",
    "comm": "Cass. com.", "soc": "Cass. soc.", "cr": "Cass. crim.",
    "mi": "Cass. ch. mixte", "pl": "Cass. ass. plén.",
}


class LegalSourceError(Exception):
    pass


@dataclass
class LegalSource:
    kind: str           # "texte" ou "jurisprudence"
    reference: str      # « Article 1231-5 du Code civil » / « Cass. com., 18/01/2023, n° 21-21.474 »
    text: str           # contenu montré au modèle et à l'utilisateur
    url: str
    meta: dict = field(default_factory=dict)


def strip_html(value: str) -> str:
    value = re.sub(r"<br\s*/?>|</p>", "\n", value or "", flags=re.I)
    value = re.sub(r"<[^>]+>", "", value)
    return re.sub(r"[ \t]+", " ", html.unescape(value)).strip()


def _norm_num(num: str) -> str:
    return re.sub(r"\s+", "", (num or "").upper().replace("ART.", "").replace("ARTICLE", ""))


# ------------------------------------------------------------------ OAuth PISTE

class PisteClient:
    def __init__(self, client_id: str, client_secret: str, environment: str = "production",
                 session=None, timeout: int = 30):
        if not client_id or not client_secret:
            raise LegalSourceError("Identifiants PISTE manquants.")
        if environment not in ENVIRONMENTS:
            raise LegalSourceError(f"Environnement PISTE inconnu : {environment}")
        self.client_id, self.client_secret = client_id, client_secret
        self.urls = ENVIRONMENTS[environment]
        self.session = session or requests.Session()
        self.timeout = timeout
        self._token: str | None = None
        self._expires_at = 0.0

    def _get_token(self) -> str:
        if self._token and time.time() < self._expires_at - 60:
            return self._token
        resp = self.session.post(
            self.urls["oauth"],
            data={"grant_type": "client_credentials", "client_id": self.client_id,
                  "client_secret": self.client_secret, "scope": "openid"},
            timeout=self.timeout,
        )
        if resp.status_code >= 400:
            raise LegalSourceError(f"Authentification PISTE refusée ({resp.status_code}). "
                                   "Vérifiez client_id/secret et l'environnement (sandbox/production).")
        payload = resp.json()
        self._token = payload["access_token"]
        self._expires_at = time.time() + int(payload.get("expires_in", 3600))
        return self._token

    def request(self, method: str, path: str, **kwargs) -> dict:
        for attempt in range(2):
            headers = {"Authorization": f"Bearer {self._get_token()}", "Accept": "application/json"}
            resp = self.session.request(method, self.urls["api"] + path, headers=headers,
                                        timeout=self.timeout, **kwargs)
            if resp.status_code == 401 and attempt == 0:
                self._token = None  # jeton expiré : on en redemande un
                continue
            if resp.status_code == 403:
                raise LegalSourceError("Accès refusé (403) : avez-vous accepté les CGU de cette API "
                                       "dans votre application PISTE ?")
            if resp.status_code >= 400:
                raise LegalSourceError(f"Erreur API {resp.status_code} sur {path} : {resp.text[:200]}")
            return resp.json()
        raise LegalSourceError("Authentification PISTE impossible.")


# ------------------------------------------------------------------ Légifrance

class LegifranceClient:
    def __init__(self, piste: PisteClient):
        self.piste = piste

    def _search_article_ids(self, code_name: str, num: str) -> list[str]:
        body = {
            "fond": "CODE_DATE",
            "recherche": {
                "champs": [{
                    "typeChamp": "NUM_ARTICLE",
                    "criteres": [{"typeRecherche": "EXACTE", "valeur": num, "operateur": "ET"}],
                    "operateur": "ET",
                }],
                "filtres": [
                    {"facette": "NOM_CODE", "valeurs": [code_name]},
                    {"facette": "DATE_VERSION", "singleDate": int(time.time() * 1000)},
                ],
                "pageNumber": 1, "pageSize": 5, "operateur": "ET",
                "sort": "PERTINENCE", "typePagination": "ARTICLE",
            },
        }
        data = self.piste.request("POST", f"{LEGIFRANCE_BASE}/search", json=body)
        ids = []
        for result in data.get("results", []) or []:
            for section in result.get("sections", []) or []:
                for extract in section.get("extracts", []) or []:
                    ext_id = extract.get("id", "")
                    if ext_id.startswith("LEGIARTI") and _norm_num(extract.get("num", "")) == _norm_num(num):
                        ids.append(ext_id)
        return ids

    def get_article(self, article_id: str) -> dict:
        data = self.piste.request("POST", f"{LEGIFRANCE_BASE}/consult/getArticle", json={"id": article_id})
        return data.get("article") or {}

    def find_article(self, code_name: str, num: str) -> LegalSource | None:
        """Renvoie l'article en vigueur, ou None s'il n'existe pas (proposition du modèle écartée)."""
        if code_name not in ALLOWED_CODES:
            return None
        for article_id in self._search_article_ids(code_name, num):
            article = self.get_article(article_id)
            if not article:
                continue
            etat = article.get("etat", "")
            if etat and etat not in ("VIGUEUR", "VIGUEUR_DIFF"):
                continue
            text = strip_html(article.get("texteHtml") or article.get("texte") or "")
            if not text:
                continue
            return LegalSource(
                kind="texte",
                reference=f"Article {article.get('num') or num} du {code_name}",
                text=text,
                url=f"https://www.legifrance.gouv.fr/codes/article_lc/{article_id}",
                meta={"id": article_id, "etat": etat or "VIGUEUR", "code": code_name},
            )
        return None


# ------------------------------------------------------------------ Judilibre

# Avec resolve_references=true, Judilibre renvoie le nom complet de la chambre
# (« Chambre commerciale financière et économique ») au lieu du code (« comm »).
CHAMBER_NAMES = [
    ("assembl", "Cass. ass. plén."), ("mixte", "Cass. ch. mixte"),
    ("premi", "Cass. 1re civ."), ("deuxi", "Cass. 2e civ."), ("troisi", "Cass. 3e civ."),
    ("commerc", "Cass. com."), ("social", "Cass. soc."), ("crimin", "Cass. crim."),
]


def chamber_label(value) -> str:
    value = str(value or "").strip()
    if value in CHAMBERS:
        return CHAMBERS[value]
    lowered = value.lower()
    for key, label in CHAMBER_NAMES:
        if key in lowered:
            return label
    return "Cass."


def format_decision(d: dict) -> LegalSource:
    chamber = chamber_label(d.get("chamber"))
    try:
        day = date.fromisoformat(d.get("decision_date", "")[:10]).strftime("%d/%m/%Y")
    except ValueError:
        day = d.get("decision_date", "date inconnue")
    number = d.get("number") or (d.get("numbers") or [""])[0]
    summary = strip_html(d.get("summary") or "")
    highlights = d.get("highlights") or {}
    snippets = []
    if isinstance(highlights, dict):
        for values in highlights.values():
            snippets.extend(strip_html(v) for v in (values or [])[:2])
    text = summary or " […] ".join(snippets) or "Résumé non disponible."
    if summary and snippets:
        text += "\nExtraits : " + " […] ".join(snippets[:2])
    return LegalSource(
        kind="jurisprudence",
        reference=f"{chamber}, {day}, n° {number}".strip().rstrip(","),
        text=text,
        url=f"https://www.courdecassation.fr/decision/{d.get('id', '')}",
        meta={"id": d.get("id"), "solution": d.get("solution"), "publication": d.get("publication")},
    )


class JudilibreClient:
    def __init__(self, piste: PisteClient):
        self.piste = piste

    def search(self, query: str, n: int = 3) -> list[LegalSource]:
        if not query.strip():
            return []
        results = []
        # D'abord tous les mots (précis), puis au moins un mot si rien n'est trouvé.
        for operator in ("and", "or"):
            params = {"query": query, "page_size": n, "operator": operator,
                      "jurisdiction": "cc", "resolve_references": "true"}
            data = self.piste.request("GET", f"{JUDILIBRE_BASE}/search", params=params)
            results = data.get("results", []) or []
            if results:
                break
        return [format_decision(d) for d in results[:n]]
