"""Exports de l'analyse : Excel (deux onglets) et JSON (deux sections), dans le même ordre :

1. Informations générales : le contrat, les parties, la durée, le prix, le droit applicable,
   les obligations et les points d'attention.
2. Analyse des risques : les clauses classées du risque le plus élevé au plus faible, avec le passage
   cité par l'IA, s'il a été retrouvé dans le contrat, et le texte de la clause.
"""
from __future__ import annotations

import io
import json

from .documents import Chunk

LEVELS = ["élevé", "moyen", "faible"]
SHEET_GENERAL = "Informations générales"
SHEET_RISKS = "Analyse des risques"

# Libellés lisibles des champs de l'extraction
DUREE = [("date_effet", "Date d'effet"), ("duree_initiale", "Durée initiale"), ("renouvellement", "Renouvellement"),
         ("preavis", "Préavis")]
PRIX = [("montant", "Montant"), ("modalites_paiement", "Modalités de paiement"), ("revision", "Révision"),
        ("retard_paiement", "Retard de paiement")]
PARTIE = [("role", "Rôle"), ("forme_juridique", "Forme juridique"), ("siege", "Siège"),
          ("immatriculation", "Immatriculation"), ("representant", "Représentant")]


def _txt(value) -> str:
    return "" if value is None else str(value).strip()


def _risk_items(data: dict, chunks: list[Chunk]) -> list[dict]:
    """Clauses à risque, de la plus grave à la moins grave, puis dans l'ordre du contrat."""
    by_id = {c.id: c for c in chunks}
    order = {c.id: i for i, c in enumerate(chunks)}
    items = []
    for c in data.get("clauses_cles", []):
        if not isinstance(c, dict):
            continue
        level = c.get("niveau_risque") if c.get("niveau_risque") in LEVELS else "moyen"
        chunk = by_id.get(c.get("source") or "")
        items.append({
            "niveau_risque": level,
            "categorie": _txt(c.get("categorie")),
            "point_analyse": _txt(c.get("titre")),
            "resume": _txt(c.get("resume")),
            "commentaire": _txt(c.get("commentaire")),
            "clause_id": chunk.id if chunk else "",
            "clause_titre": chunk.title if chunk else "Non rattachée à une clause",
            "passage_cite": _txt(c.get("extrait")),
            "passage_retrouve_dans_le_contrat": bool(c.get("extrait_verifie")),
            "texte_de_la_clause": chunk.text if chunk else "",
        })
    items.sort(key=lambda i: (LEVELS.index(i["niveau_risque"]), order.get(i["clause_id"], len(order))))
    return items


def build_json(data: dict, chunks: list[Chunk], point_de_vue: str, document: str) -> dict:
    duree, prix = data.get("duree") or {}, data.get("prix") or {}
    items = _risk_items(data, chunks)
    return {
        "informations_generales": {
            "document": document,
            "point_de_vue_de_l_analyse": point_de_vue,
            "type_de_contrat": _txt(data.get("type_contrat")),
            "titre": _txt(data.get("titre")),
            "date_de_signature": _txt(data.get("date_signature")),
            "objet": _txt(data.get("objet")),
            "parties": [p for p in data.get("parties", []) if isinstance(p, dict)],
            "duree": {k: _txt(duree.get(k)) for k, _ in DUREE},
            "prix": {k: _txt(prix.get(k)) for k, _ in PRIX},
            "droit_applicable": _txt(data.get("droit_applicable")),
            "juridiction": _txt(data.get("juridiction")),
            "obligations": [{k: o.get(k) for k in ("debiteur", "obligation", "nature", "echeance", "clause")}
                            for o in data.get("obligations", []) if isinstance(o, dict)],
            "points_d_attention": list(data.get("points_attention", [])),
            "avertissements": list(data.get("avertissements", [])),
        },
        "analyse_des_risques": {
            "nombre_de_risques": {lvl: sum(i["niveau_risque"] == lvl for i in items) for lvl in LEVELS},
            **{lvl: [i for i in items if i["niveau_risque"] == lvl] for lvl in LEVELS},
        },
    }


def json_bytes(data: dict, chunks: list[Chunk], point_de_vue: str, document: str) -> bytes:
    return json.dumps(build_json(data, chunks, point_de_vue, document), ensure_ascii=False, indent=2).encode("utf-8")


def general_rows(data: dict, point_de_vue: str, document: str) -> list[tuple[str, str, str]]:
    """Lignes de l'onglet « Informations générales » : (rubrique, élément, valeur)."""
    g = build_json(data, [], point_de_vue, document)["informations_generales"]
    rows = [("Contrat", "Document analysé", g["document"]),
            ("Contrat", "Point de vue de l'analyse", g["point_de_vue_de_l_analyse"]),
            ("Contrat", "Type de contrat", g["type_de_contrat"]),
            ("Contrat", "Titre", g["titre"]),
            ("Contrat", "Date de signature", g["date_de_signature"]),
            ("Contrat", "Objet", g["objet"])]
    for p in g["parties"]:
        name = _txt(p.get("nom")) or "Partie"
        rows += [(f"Partie : {name}", label, _txt(p.get(k))) for k, label in PARTIE if _txt(p.get(k))]
    rows += [("Durée", label, g["duree"][k]) for k, label in DUREE]
    rows += [("Prix", label, g["prix"][k]) for k, label in PRIX]
    rows += [("Droit et litiges", "Droit applicable", g["droit_applicable"]),
             ("Droit et litiges", "Juridiction", g["juridiction"])]
    for o in g["obligations"]:
        detail = " · ".join(x for x in (_txt(o.get("nature")), _txt(o.get("echeance")), _txt(o.get("clause")))
                            if x and x != "—")
        rows.append((f"Obligations : {_txt(o.get('debiteur')) or '—'}", _txt(o.get("obligation")), detail))
    rows += [("Points d'attention", f"{n}.", _txt(p)) for n, p in enumerate(g["points_d_attention"], 1)]
    rows += [("Avertissements", f"{n}.", _txt(w)) for n, w in enumerate(g["avertissements"], 1)]
    return [(a, b, c or "—") for a, b, c in rows]


RISK_COLUMNS = [("Niveau de risque", 14), ("Clause", 34), ("Catégorie", 22), ("Point analysé", 32),
                ("Analyse", 60), ("Passage cité", 50), ("Passage retrouvé dans le contrat", 16),
                ("Texte de la clause", 80)]
FILLS = {"élevé": "FDECEA", "moyen": "FFF6D6", "faible": "E8F5EE"}
FONTS = {"élevé": "A5281B", "moyen": "7A5A00", "faible": "17633F"}


def excel_bytes(data: dict, chunks: list[Chunk], point_de_vue: str, document: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    head_font, head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F5EFF")
    wrap = Alignment(wrap_text=True, vertical="top")

    wb = Workbook()
    # Onglet 1 : informations générales
    ws = wb.active
    ws.title = SHEET_GENERAL
    ws.append(["Rubrique", "Élément", "Valeur"])
    for row in general_rows(data, point_de_vue, document):
        ws.append(list(row))
    for col, width in zip("ABC", (26, 34, 90)):
        ws.column_dimensions[col].width = width
    previous = None
    for r in ws.iter_rows(min_row=2):
        for cell in r:
            cell.alignment = wrap
        if r[0].value != previous:  # nom de rubrique en gras à sa première ligne
            r[0].font = Font(bold=True)
            previous = r[0].value

    # Onglet 2 : analyse des risques, du plus élevé au plus faible
    wr = wb.create_sheet(SHEET_RISKS)
    wr.append([name for name, _ in RISK_COLUMNS])
    for i in _risk_items(data, chunks):
        clause = f"[{i['clause_id']}] {i['clause_titre']}" if i["clause_id"] else i["clause_titre"]
        analyse = " ".join(x for x in (i["resume"], i["commentaire"]) if x)
        wr.append([i["niveau_risque"].capitalize(), clause, i["categorie"], i["point_analyse"], analyse,
                   i["passage_cite"], "Oui" if i["passage_retrouve_dans_le_contrat"] else "Non, à vérifier",
                   i["texte_de_la_clause"]])
        level_cell = wr.cell(row=wr.max_row, column=1)
        level_cell.fill = PatternFill("solid", fgColor=FILLS[i["niveau_risque"]])
        level_cell.font = Font(bold=True, color=FONTS[i["niveau_risque"]])
    for n, (_, width) in enumerate(RISK_COLUMNS, 1):
        wr.column_dimensions[wr.cell(row=1, column=n).column_letter].width = width
    for r in wr.iter_rows(min_row=2):
        for cell in r:
            cell.alignment = wrap

    for sheet in (ws, wr):
        for cell in sheet[1]:
            cell.font, cell.fill = head_font, head_fill
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
