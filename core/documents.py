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
        import pdfplumber

        with pdfplumber.open(io.BytesIO(data)) as pdf:
            pages = ["\n".join(pdf_page_lines(page)) for page in pdf.pages]
        if not "".join(pages).replace(ROW, "").strip():
            raise ValueError("PDF sans texte exploitable (document scanné ?). Un OCR serait nécessaire.")
        text = reflow_pdf_text("\n".join(strip_page_artifacts(pages))).replace(ROW, "")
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


# ---------------------------------------------------------------- lecture d'une page de PDF
#
# Le texte est lu d'après sa position sur la page (et non dans l'ordre interne du fichier) :
# - un tableau donne une ligne par rangée : « Champ : valeur » ;
# - une croix posée sur une case ☐ devient ☒ (la case reste à côté de son libellé) ;
# - des pointillés recouverts par une valeur sont retirés ; des pointillés vides deviennent « … ».

ROW = "\x1e"  # marque interne d'une rangée de tableau : elle n'est jamais recollée à une autre ligne
BOXES = "☐□❑"
MARKS = "xX✓✔✗✘×"


def _center_in(obj: dict, box: dict, margin: float = 1.0) -> bool:
    cx, cy = (obj["x0"] + obj["x1"]) / 2, (obj["top"] + obj["bottom"]) / 2
    return box["x0"] - margin <= cx <= box["x1"] + margin and box["top"] - margin <= cy <= box["bottom"] + margin


def _overlaps(a: dict, b: dict) -> bool:
    return a["x0"] < b["x1"] - 0.5 and b["x0"] < a["x1"] - 0.5 and a["top"] < b["bottom"] - 0.5 and b["top"] < a["bottom"] - 0.5


def _clean_chars(chars: list[dict]) -> list[dict]:
    """Cases cochées et pointillés : renvoie les caractères à garder, dans l'ordre de lecture."""
    chars = [dict(c) for c in chars if c["text"].strip()]
    gone: set[int] = set()

    # Une croix posée sur une case ☐ -> ☒
    for b in (c for c in chars if c["text"] in BOXES):
        for i, m in enumerate(chars):
            if i not in gone and m["text"] in MARKS and _center_in(m, b):
                b["text"] = "☒"
                gone.add(i)

    # Pointillés : suites d'au moins 4 points sur une même ligne
    dots = sorted((i for i, c in enumerate(chars) if c["text"] == "."),
                  key=lambda i: (round(chars[i]["top"]), chars[i]["x0"]))
    runs: list[list[int]] = []
    for i in dots:
        last = runs[-1][-1] if runs else None
        if last is not None and abs(chars[i]["top"] - chars[last]["top"]) < 2 and -1.5 <= chars[i]["x0"] - chars[last]["x1"] < 3:
            runs[-1].append(i)
        else:
            runs.append([i])
    others = [c for i, c in enumerate(chars) if c["text"] != "." and i not in gone]
    # un point isolé sur lequel une valeur est écrite est un reste de pointillé
    gone.update(i for i in dots if any(_overlaps(o, chars[i]) for o in others))
    for run in (r_ for r_ in runs if len(r_) >= 4):
        box = {"x0": chars[run[0]]["x0"], "x1": chars[run[-1]]["x1"],
               "top": min(chars[i]["top"] for i in run), "bottom": max(chars[i]["bottom"] for i in run)}
        gone.update(run[1:])
        if any(_overlaps(o, box) for o in others):   # une valeur est écrite par-dessus : champ rempli
            gone.add(run[0])
        else:                                        # champ vide : un seul « … »
            chars[run[0]]["text"] = "…"
            chars[run[0]]["x1"] = chars[run[0]]["x0"] + 4
    return [c for i, c in enumerate(chars) if i not in gone]


def _lines(chars: list[dict], tolerance: float = 3.0) -> list[tuple[float, str]]:
    """Regroupe des caractères en lignes : [(position verticale, texte)]."""
    from pdfplumber.utils import extract_text

    out: list[tuple[float, list[dict]]] = []
    for c in sorted(chars, key=lambda c: c["top"]):
        if out and abs(c["top"] - out[-1][0]) <= tolerance:
            out[-1][1].append(c)
        else:
            out.append((c["top"], [c]))
    lines = []
    for top, group in out:
        text = " ".join(extract_text(sorted(group, key=lambda c: c["x0"]), x_tolerance=1.5).split())
        if text:
            lines.append((top, text))
    return lines


def pdf_page_lines(page) -> list[str]:
    """Lignes de texte d'une page de PDF, dans l'ordre visuel ; une rangée de tableau = une ligne."""
    chars = _clean_chars(page.chars)
    blocks: list[tuple[float, str]] = []
    used: set[int] = set()
    for table in page.find_tables():
        for row in table.rows:
            cells = []
            for cell in row.cells:
                if not cell:
                    continue
                box = {"x0": cell[0], "top": cell[1], "x1": cell[2], "bottom": cell[3]}
                inside = [i for i, c in enumerate(chars) if i not in used and _center_in(c, box, 0)]
                used.update(inside)
                text = " ".join(t for _, t in _lines([chars[i] for i in inside]))
                if text:
                    cells.append(text)
            if cells:
                line = f"{cells[0]} : {cells[1]}" if len(cells) == 2 else " | ".join(cells)
                blocks.append((row.bbox[1], ROW + line))
    blocks += _lines([c for i, c in enumerate(chars) if i not in used])
    return [text for _, text in sorted(blocks, key=lambda b: b[0])]


# ---------------------------------------------------------------- nettoyage des PDF
#
# Un PDF stocke son texte ligne par ligne, tel qu'il est mis en page, avec en-têtes, pieds de page et
# numéros de page. On retire ces éléments répétés, puis on recolle les lignes en paragraphes.

PAGE_NUMBER_RE = re.compile(r"^\s*(?:-\s*)?(?:page\s*)?\d{1,4}(?:\s*(?:/|sur|of)\s*\d{1,4})?(?:\s*-)?\s*$",
                            re.IGNORECASE)
EDGE_LINES = 3  # lignes examinées en haut et en bas de chaque page


def _line_key(line: str) -> str:
    """Forme comparable d'une ligne : chiffres neutralisés (« Page 3 » et « Page 4 » se ressemblent)."""
    return re.sub(r"\d+", "#", re.sub(r"\s+", " ", line.strip().lower()))


def strip_page_artifacts(pages: list[str]) -> list[str]:
    """Retire les numéros de page et les en-têtes / pieds de page répétés sur plusieurs pages."""
    split = [[ln for ln in pg.split("\n")] for pg in pages]

    def edges(lines: list[str]) -> list[int]:
        idx = [i for i, ln in enumerate(lines) if ln.strip()]
        return idx[:EDGE_LINES] + idx[-EDGE_LINES:]

    counts: dict[str, int] = {}
    for lines in split:
        for key in {_line_key(lines[i]) for i in edges(lines)}:
            counts[key] = counts.get(key, 0) + 1
    # répétée sur au moins la moitié des pages (et au moins 2) : en-tête ou pied de page
    threshold = max(2, (len(pages) + 1) // 2)

    cleaned = []
    for lines in split:
        drop = {i for i in edges(lines)
                if not _is_heading(lines[i]) and not SUBCLAUSE_RE.match(lines[i])  # jamais un titre d'article
                and (PAGE_NUMBER_RE.match(lines[i])
                     or (len(pages) > 1 and counts[_line_key(lines[i])] >= threshold))}
        cleaned.append("\n".join(ln for i, ln in enumerate(lines) if i not in drop))
    return cleaned


SUBCLAUSE_RE = re.compile(r"^\s*\d+(?:\.\d+)+\.?\s")            # « 7.2 Ces pénalités… »
BULLET_RE = re.compile(r"^\s*(?:[-–—•*▪☐☒□]|[a-z]\)|\d+\)|[ivx]+\))\s", re.IGNORECASE)


def _is_upper(line: str) -> bool:
    letters = [ch for ch in line if ch.isalpha()]
    return len(letters) >= 2 and all(ch.isupper() for ch in letters)


def reflow_pdf_text(text: str) -> str:
    """Recolle en paragraphes les lignes coupées par la mise en page du PDF.

    Un retour à la ligne est gardé avant un titre (« Article 7 – … »), un sous-article (« 7.2 »), une puce,
    une ligne en majuscules, et après une ligne courte terminée par une ponctuation forte (fin de paragraphe).
    """
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # césures de fin de ligne
    lines = [ln.rstrip() for ln in text.split("\n")]
    lengths = sorted(len(ln) for ln in lines if len(ln.strip()) > 20)
    typical = lengths[int(len(lengths) * 0.75)] if lengths else 80  # longueur d'une ligne pleine

    out: list[str] = []
    last = ""  # dernière ligne physique lue (avant recollage)
    for line in lines:
        if not out:
            out.append(line)
            last = line
            continue
        prev = out[-1]
        keep_break = (
            not line.strip() or not prev.strip()
            or line.startswith(ROW) or last.startswith(ROW)
            or _is_heading(line.lstrip(ROW)) or _is_heading(prev.lstrip(ROW))
            or SUBCLAUSE_RE.match(line) or BULLET_RE.match(line)
            or ((_is_upper(line) or _is_upper(last))
                # un titre en majuscules coupé sur deux lignes reste un seul titre
                and not (_is_upper(line) and _is_upper(last) and len(last) >= 0.6 * typical
                         and not re.search(r"[.;:!?]\s*$", last)))
            or last.rstrip().endswith(":")
            or (len(last) < 0.8 * typical and re.search(r"[.;!?»)]\s*$", last))
        )
        if keep_break:
            out.append(line)
        else:
            out[-1] = prev.rstrip() + " " + line.lstrip()
        last = line
    return "\n".join(out)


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
# « I. IDENTIFICATION DES PARTIES » : numéro romain suivi d'un titre en majuscules
ROMAN_RE = re.compile(r"^\s*[IVXL]{1,6}\s*[.\-–—)]\s*[A-ZÉÈÀÂÎÔÛÇ'’ ,\-–]{3,80}$")


def _is_heading(line: str) -> bool:
    if len(line) > 110:
        return False
    return bool(ARTICLE_RE.match(line) or NUMBERED_RE.match(line) or SPECIAL_RE.match(line)
                or ROMAN_RE.match(line))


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
