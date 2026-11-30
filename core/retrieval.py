"""Recherche des clauses pertinentes (BM25), sans base vectorielle ni coût d'API.

Pour un contrat de quelques dizaines de clauses, BM25 suffit et reste explicable :
on voit pourquoi une clause a été retenue (mots en commun avec la question).
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

from .documents import Chunk

STOPWORDS = set("""
a afin ai ainsi alors au aucun aussi autre aux avec avoir c ce ceci cela celle celles celui ces cet cette
chaque comme comment d dans de des du dont doit donc elle elles en entre est et etc etre eu fait faire
il ils je la le les leur leurs lui m ma mais me meme mes moi mon ne ni nos notre nous on ou par pas
pendant peut peuvent plus pour pourquoi qu quand que quel quelle quelles quels qui sa sans se selon ses
si son sont sous sur ta te tes toi ton tous tout toute toutes tres tu un une vos votre vous y
clause clauses contrat article articles partie parties
""".split())


def tokenize(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    tokens = re.findall(r"[a-z0-9]+", text)
    out = []
    for tok in tokens:
        if tok in STOPWORDS or len(tok) < 3:
            continue
        # racinisation très légère : pluriels et féminins courants
        for suffix in ("ements", "ement", "ites", "ite", "aux", "es", "s", "e"):
            if tok.endswith(suffix) and len(tok) - len(suffix) >= 4:
                tok = tok[: -len(suffix)]
                break
        out.append(tok)
    return out


class BM25Index:
    def __init__(self, chunks: list[Chunk], k1: float = 1.5, b: float = 0.75):
        self.chunks = chunks
        self.k1, self.b = k1, b
        # le titre de la clause compte double : il résume souvent son objet
        self.docs = [tokenize(f"{c.title} {c.title} {c.text}") for c in chunks]
        self.tf = [Counter(d) for d in self.docs]
        self.avgdl = (sum(len(d) for d in self.docs) / len(self.docs)) if self.docs else 0
        df = Counter(t for d in self.docs for t in set(d))
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def score(self, query: str) -> list[float]:
        q = tokenize(query)
        scores = []
        for tf, doc in zip(self.tf, self.docs):
            s, dl = 0.0, len(doc)
            for t in q:
                if t not in tf:
                    continue
                f = tf[t]
                s += self.idf.get(t, 0) * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1)))
            scores.append(s)
        return scores

    def search(self, query: str, k: int = 4) -> list[tuple[Chunk, float]]:
        scored = sorted(zip(self.chunks, self.score(query)), key=lambda x: x[1], reverse=True)
        hits = [(c, s) for c, s in scored if s > 0][:k]
        return hits or [(c, 0.0) for c in self.chunks[:k]]
