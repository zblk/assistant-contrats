"""Extraction structurée des informations clés d'un contrat."""
from __future__ import annotations

from .documents import Chunk, contract_for_prompt, excerpt_in_text
from .llm import MistralClient

CATEGORIES = [
    "Durée et renouvellement", "Prix et paiement", "Pénalités", "Responsabilité",
    "Résiliation", "Force majeure", "Confidentialité", "Données personnelles",
    "Propriété intellectuelle", "Non-sollicitation / non-concurrence", "Réversibilité",
    "Cession / sous-traitance", "Droit applicable / litiges", "Autre",
]

SYSTEM_PROMPT = f"""Tu es un juriste spécialisé en droit français des contrats.
Tu analyses le contrat fourni et tu renvoies UNIQUEMENT un objet JSON valide, sans texte autour.

Règles impératives :
- N'utilise que le contenu du contrat. N'invente rien. Si une information est absente, mets null (ou une liste vide).
- Pour chaque obligation et chaque clause, indique "source" = l'identifiant de passage entre crochets (ex. "C7")
  et "extrait" = une citation EXACTE et courte (10 à 30 mots) recopiée du contrat, sans la reformuler.
- Rédige en français, de façon concise et professionnelle.
- "niveau_risque" s'apprécie du point de vue de la partie indiquée dans "point_de_vue".

Schéma attendu :
{{
  "type_contrat": str, "titre": str|null, "date_signature": str|null, "objet": str,
  "parties": [{{"nom": str, "role": str, "forme_juridique": str|null, "siege": str|null,
               "immatriculation": str|null, "representant": str|null}}],
  "duree": {{"date_effet": str|null, "duree_initiale": str|null, "renouvellement": str|null,
            "preavis": str|null, "source": str|null}},
  "prix": {{"montant": str|null, "modalites_paiement": str|null, "revision": str|null,
           "retard_paiement": str|null, "source": str|null}},
  "obligations": [{{"debiteur": str, "obligation": str, "nature": "résultat"|"moyens"|"non précisée",
                   "echeance": str|null, "source": str, "extrait": str}}],
  "clauses_cles": [{{"categorie": one of {CATEGORIES}, "titre": str, "resume": str,
                    "niveau_risque": "faible"|"moyen"|"élevé", "commentaire": str,
                    "source": str, "extrait": str}}],
  "droit_applicable": str|null, "juridiction": str|null,
  "points_attention": [str]
}}"""


def extract_key_information(llm: MistralClient, chunks: list[Chunk], point_de_vue: str) -> dict:
    contract_text, truncated = contract_for_prompt(chunks)
    user = (f"Point de vue pour l'analyse des risques : {point_de_vue}.\n\n"
            f"CONTRAT (passages balisés) :\n{contract_text}")
    data = llm.chat_json(
        [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}],
        max_tokens=6000,
    )
    result = normalize_extraction(data, chunks)
    if truncated:
        result["avertissements"].append("Contrat très long : seule la première partie a été analysée.")
    return result


def normalize_extraction(data: dict, chunks: list[Chunk]) -> dict:
    """Complète les champs manquants et vérifie chaque extrait cité dans le texte du contrat."""
    by_id = {c.id: c for c in chunks}
    full_text = "\n".join(c.text for c in chunks)
    data = dict(data or {})
    for key, default in [("parties", []), ("obligations", []), ("clauses_cles", []),
                         ("points_attention", []), ("duree", {}), ("prix", {})]:
        if not isinstance(data.get(key), type(default)):
            data[key] = default
    data.setdefault("avertissements", [])

    unverified = 0
    for item in data["obligations"] + data["clauses_cles"]:
        if not isinstance(item, dict):
            continue
        source = str(item.get("source") or "").strip("[] ")
        item["source"] = source if source in by_id else None
        item["clause"] = by_id[source].title if source in by_id else "—"
        scope = by_id[source].text if source in by_id else full_text
        item["extrait_verifie"] = excerpt_in_text(item.get("extrait"), scope) or \
            excerpt_in_text(item.get("extrait"), full_text)
        if not item["extrait_verifie"]:
            unverified += 1
    if unverified:
        data["avertissements"].append(
            f"{unverified} extrait(s) cité(s) par l'IA introuvable(s) mot pour mot dans le contrat : à vérifier.")
    return data
