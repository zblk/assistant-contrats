"""Lecture des contrats (PDF, DOCX, TXT) et découpage en clauses."""
from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass

MAX_CHARS = 120_000  # au-delà, on tronque (et on prévient l'utilisateur)


@dataclass
class Chunk:
    id: str      # identifiant stable cité dans les réponses : C1, C2...
    title: str   # ex. « Article 7 – Niveaux de service et pénalités »
    text: str


# ---------------------------------------------------------------- lecture

def load_document(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
        if not text.strip():
            raise ValueError("PDF sans texte exploitable (document scanné ?). Un OCR serait nécessaire.")
    elif name.endswith(".docx"):
        import docx

        document = docx.Document(io.BytesIO(data))
        parts = [p.text for p in document.paragraphs]
        for table in document.tables:
            for row in table.rows:
                parts.append(" | ".join(cell.text.strip() for cell in row.cells))
        text = "\n".join(parts)
    elif name.endswith((".txt", ".md")):
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
    else:
        raise ValueError("Format non pris en charge. Formats acceptés : PDF, DOCX, TXT.")
    return normalize_text(text)


def normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace(" ", " ")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)          # césures de fin de ligne (PDF)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ---------------------------------------------------------------- découpage

ARTICLE_RE = re.compile(r"^\s*(?:article|art\.)\s+(\d+[\w.\-]*|premier|1er)\b.*$", re.IGNORECASE)
# « 7. Responsabilité » ou « 7 – RESPONSABILITÉ » : titre numéroté court, sensible à la casse.
NUMBERED_RE = re.compile(r"^\s*\d{1,2}\s*[.\-–—)]\s*[A-ZÉÈÀÂÎÔÛÇ][^\n]{2,70}$")
SPECIAL_RE = re.compile(r"^\s*(pr[ée]ambule|annexe\s+\w+|expos[ée] pr[ée]alable)\b.*$", re.IGNORECASE)


def _is_heading(line: str) -> bool:
    if len(line) > 110:
        return False
    return bool(ARTICLE_RE.match(line) or NUMBERED_RE.match(line) or SPECIAL_RE.match(line))


def split_into_clauses(text: str, max_chunk_chars: int = 2500) -> list[Chunk]:
    lines = text.split("\n")
    sections: list[tuple[str, list[str]]] = [("En-tête et parties", [])]
    headings = 0
    for line in lines:
        if _is_heading(line):
            headings += 1
            sections.append((line.strip(), []))
        else:
            sections[-1][1].append(line)

    if headings < 2:  # pas de structure en articles : fenêtres de paragraphes
        return _window_chunks(text, max_chunk_chars)

    chunks: list[Chunk] = []
    for title, body in sections:
        body_text = "\n".join(body).strip()
        if not body_text and title == "En-tête et parties":
            continue
        for i, part in enumerate(_split_long(body_text, max_chunk_chars)):
            suffix = f" (suite {i})" if i else ""
            chunks.append(Chunk(id=f"C{len(chunks) + 1}", title=title + suffix, text=part))
    return chunks


def _split_long(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts, current = [], ""
    for para in text.split("\n"):
        if current and len(current) + len(para) > limit:
            parts.append(current.strip())
            current = ""
        current += para + "\n"
    if current.strip():
        parts.append(current.strip())
    return parts


def _window_chunks(text: str, limit: int) -> list[Chunk]:
    return [Chunk(id=f"C{i + 1}", title=f"Passage {i + 1}", text=part)
            for i, part in enumerate(_split_long(text, limit))]


def contract_for_prompt(chunks: list[Chunk], max_chars: int = MAX_CHARS) -> tuple[str, bool]:
    """Texte balisé [C1]… envoyé au modèle, et indicateur de troncature."""
    out, total, truncated = [], 0, False
    for c in chunks:
        block = f"[{c.id}] {c.title}\n{c.text}\n"
        if total + len(block) > max_chars:
            truncated = True
            break
        out.append(block)
        total += len(block)
    return "\n".join(out), truncated


# ---------------------------------------------------------------- vérification d'extraits

def _canon(s: str) -> str:
    """Forme de comparaison : sans accents ni casse ; ponctuation, guillemets, apostrophes et espaces
    (y compris insécables) ramenés à un seul espace ; « 3 % » et « 3% » deviennent identiques."""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^\w%]+", " ", s.lower())
    s = re.sub(r"\s+%", "%", s)
    return re.sub(r"\s+", " ", s).strip()


# Le modèle relie parfois deux passages par des points de suspension : « … », « [...] », « (…) ».
ELLIPSIS_RE = re.compile(r"\[\s*(?:…|\.{3})\s*\]|\(\s*(?:…|\.{3})\s*\)|…|\.{3,}")


def excerpt_parts(excerpt: str | None) -> list[str]:
    """Morceaux d'une citation séparés par des points de suspension (au moins 8 caractères utiles)."""
    return [p.strip() for p in ELLIPSIS_RE.split(excerpt or "") if len(_canon(p)) >= 8]


def excerpt_in_text(excerpt: str | None, text: str) -> bool:
    """Vrai si l'extrait cité par le modèle figure réellement dans le contrat (chaque morceau, s'il y en a
    plusieurs)."""
    if not excerpt or len(excerpt.strip()) < 8:
        return False
    parts = excerpt_parts(excerpt)
    if not parts:
        return False
    t = _canon(text)
    for part in parts:
        e = _canon(part)
        if e in t:
            continue
        # Tolérance : le modèle coupe ou raccourcit parfois l'extrait -> on teste son début et sa fin.
        if len(e) > 60 and e[:50] in t and e[-30:] in t:
            continue
        return False
    return True


def excerpt_spans(excerpt: str | None, text: str) -> list[tuple[int, int]]:
    """Positions (début, fin) des morceaux de la citation dans le texte original, pour le surlignage."""
    spans = []
    sep = r"[^\w%]*"
    for part in excerpt_parts(excerpt):
        tokens = re.findall(r"\w+|%", part)
        if not tokens:
            continue
        m = re.search(sep.join(map(re.escape, tokens)), text, flags=re.IGNORECASE)
        if not m and len(tokens) >= 10:  # citation raccourcie : on surligne du début à la fin
            m = re.search(sep.join(map(re.escape, tokens[:6])) + r"[\s\S]{0,400}?"
                          + sep.join(map(re.escape, tokens[-4:])), text, flags=re.IGNORECASE)
        if m:
            spans.append(m.span())
    return spans
