"""Questions-réponses sur les clauses, fondées sur le contrat, Légifrance et Judilibre.

Pipeline (chaque étape est visible dans l'interface) :
1. Recherche des clauses pertinentes du contrat (BM25).
2. Le modèle propose des articles de code et une requête de jurisprudence (planification).
3. Vérification : chaque article est recherché sur Légifrance ; la jurisprudence est
   recherchée sur Judilibre. Ce qui n'est pas retrouvé est écarté.
4. Le modèle rédige la réponse en ne citant que les sources vérifiées [C…], [L…], [J…].
5. Contrôle automatique des citations : toute référence inconnue est signalée.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .documents import Chunk
from .legal_sources import ALLOWED_CODES, JudilibreClient, LegalSourceError, LegifranceClient
from .llm import LLMError, MistralClient
from .retrieval import BM25Index

MAX_ARTICLES = 4
MAX_DECISIONS = 3

PLAN_PROMPT = f"""Tu es un juriste en droit français des contrats. À partir d'une question et des clauses
d'un contrat, identifie les fondements juridiques à vérifier. Réponds UNIQUEMENT en JSON :
{{
  "articles": [{{"code": one of {ALLOWED_CODES}, "num": "numéro exact, ex. 1231-5 ou L442-1"}}],
  "requete_jurisprudence": "3 à 6 mots-clés juridiques pour chercher des arrêts de la Cour de cassation",
  "question_juridique": true|false
}}
Propose au plus {MAX_ARTICLES} articles, les plus directement applicables (droit commun des contrats issu
de l'ordonnance de 2016 lorsque c'est pertinent). Si la question est purement factuelle sur le contrat
(ex. « quel est le prix ? »), mets "question_juridique": false et des listes vides."""

ANSWER_PROMPT = """Tu es un assistant juridique en droit français des contrats, rigoureux et prudent.
Réponds en français à la question posée, en t'appuyant EXCLUSIVEMENT sur les sources fournies :
- [C…] : passages du contrat analysé ;
- [L…] : textes en vigueur vérifiés sur Légifrance ;
- [J…] : décisions de la Cour de cassation issues de Judilibre.

Règles impératives :
- Cite tes sources entre crochets après chaque affirmation, ex. [C7] ou [L1][J2]. N'invente aucune référence,
  aucun numéro d'article ni aucune décision qui ne figure pas dans les sources.
- Si les sources ne suffisent pas pour conclure, dis-le clairement.
- Distingue ce que dit le contrat, ce que dit la loi, et ce qu'en dit la jurisprudence.
- Structure : **Réponse courte** (2-3 phrases), puis **Analyse** (clause, textes, jurisprudence),
  puis **Points d'attention** (risques, pistes de négociation).
- Sois concis (250 mots maximum hors citations)."""


@dataclass
class Source:
    id: str
    kind: str        # contrat / texte / jurisprudence
    label: str
    text: str
    url: str | None = None


@dataclass
class Answer:
    text: str
    sources: list[Source] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)


CITATION_RE = re.compile(r"\[([^\[\]]{1,40})\]")
TOKEN_RE = re.compile(r"^[CLJ]\d{1,3}$")


def check_citations(text: str, valid_ids: set[str]) -> tuple[str, list[str]]:
    """Signale les citations qui ne correspondent à aucune source fournie."""
    unknown: list[str] = []

    def repl(match: re.Match) -> str:
        tokens = [t.strip() for t in re.split(r"[,;\s]+", match.group(1)) if t.strip()]
        if not tokens or not all(TOKEN_RE.match(t) for t in tokens):
            return match.group(0)  # crochets ordinaires, pas une citation
        bad = [t for t in tokens if t not in valid_ids]
        unknown.extend(bad)
        good = [t for t in tokens if t in valid_ids]
        rendered = "".join(f"[{t}]" for t in good)
        return rendered + ("[⚠ source non vérifiée]" if bad else "")

    cleaned = CITATION_RE.sub(repl, text)
    warnings = [f"Référence(s) non vérifiée(s) retirée(s) : {', '.join(sorted(set(unknown)))}"] if unknown else []
    return cleaned, warnings


def answer_question(question: str, chunks: list[Chunk], index: BM25Index, llm: MistralClient,
                    legifrance: LegifranceClient | None = None, judilibre: JudilibreClient | None = None,
                    history: list[dict] | None = None, focus_ids: list[str] | None = None) -> Answer:
    """focus_ids : passages du contrat sur lesquels porte la question (ex. ["C9"]) ; ils sont toujours
    fournis au modèle, en premier, en plus des clauses trouvées par la recherche."""
    answer = Answer(text="")

    # 1. Clauses pertinentes (la clause visée par la question en premier)
    hits = index.search(question, k=4)
    if focus_ids:
        by_id = {c.id: c for c in chunks}
        focus = [(by_id[i], 1.0) for i in focus_ids if i in by_id]
        hits = (focus + [(c, s) for c, s in hits if c.id not in focus_ids])[:4]
    contract_sources = [Source(c.id, "contrat", c.title, c.text) for c, _ in hits]
    answer.steps.append("Clauses retenues : " + ", ".join(f"{s.id} ({s.label})" for s in contract_sources))

    legal_sources: list[Source] = []
    if legifrance or judilibre:
        # 2. Planification
        excerpt = "\n\n".join(f"[{s.id}] {s.label}\n{s.text}" for s in contract_sources)
        try:
            plan = llm.chat_json([
                {"role": "system", "content": PLAN_PROMPT},
                {"role": "user", "content": f"Question : {question}\n\nClauses :\n{excerpt}"},
            ], max_tokens=400)
        except LLMError as exc:
            plan = {}
            answer.warnings.append(f"Planification impossible : {exc}")

        if plan.get("question_juridique", True):
            # 3a. Vérification des articles sur Légifrance
            if legifrance:
                proposed = [a for a in plan.get("articles", []) if isinstance(a, dict)][:MAX_ARTICLES]
                rejected = []
                for art in proposed:
                    code, num = str(art.get("code", "")), str(art.get("num", "")).strip()
                    try:
                        found = legifrance.find_article(code, num)
                    except LegalSourceError as exc:
                        answer.warnings.append(f"Légifrance : {exc}")
                        break
                    if found:
                        legal_sources.append(Source(f"L{len([s for s in legal_sources if s.kind == 'texte']) + 1}",
                                                    "texte", found.reference, found.text, found.url))
                    else:
                        rejected.append(f"{num} ({code})")
                answer.steps.append("Articles vérifiés sur Légifrance : " +
                                    (", ".join(s.label for s in legal_sources) or "aucun"))
                if rejected:
                    answer.steps.append("Articles proposés par l'IA mais introuvables, donc écartés : " +
                                        ", ".join(rejected))
            # 3b. Jurisprudence
            if judilibre:
                query = str(plan.get("requete_jurisprudence", "")).strip()
                try:
                    decisions = judilibre.search(query, n=MAX_DECISIONS) if query else []
                except LegalSourceError as exc:
                    decisions = []
                    answer.warnings.append(f"Judilibre : {exc}")
                for i, d in enumerate(decisions, 1):
                    legal_sources.append(Source(f"J{i}", "jurisprudence", d.reference, d.text, d.url))
                answer.steps.append(f"Jurisprudence Judilibre (requête « {query} ») : {len(decisions)} décision(s)")
        else:
            answer.steps.append("Question factuelle : pas de recherche de textes ni de jurisprudence.")
    else:
        answer.warnings.append("Légifrance/Judilibre non configurés : réponse fondée sur le seul contrat.")

    # 4. Rédaction
    all_sources = contract_sources + legal_sources
    context = "\n\n".join(f"[{s.id}] ({s.kind}) {s.label}\n{s.text[:3000]}" for s in all_sources)
    messages = [{"role": "system", "content": ANSWER_PROMPT}]
    for turn in (history or [])[-4:]:
        messages.append({"role": turn["role"], "content": turn["content"][:1500]})
    messages.append({"role": "user", "content": f"SOURCES :\n{context}\n\nQUESTION : {question}"})
    raw = llm.chat(messages, temperature=0.1, max_tokens=1200)

    # 5. Contrôle des citations
    text, warnings = check_citations(raw, {s.id for s in all_sources})
    answer.text = text
    answer.warnings.extend(warnings)
    cited = set(re.findall(r"\[([CLJ]\d{1,3})\]", text))
    answer.sources = [s for s in all_sources if s.id in cited] or contract_sources
    return answer
