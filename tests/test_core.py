import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.documents import (excerpt_in_text, excerpt_spans, load_document, reflow_pdf_text,  # noqa: E402
                            split_into_clauses, strip_page_artifacts)  # noqa: E402
from core.export import SHEET_GENERAL, SHEET_RISKS, build_json, excel_bytes  # noqa: E402
from core.extraction import normalize_extraction  # noqa: E402
from core.legal_sources import (JudilibreClient, LegifranceClient, PisteClient,  # noqa: E402
                                format_decision, strip_html)
from core.llm import LLMError, parse_json  # noqa: E402
from core.qa import answer_question, check_citations  # noqa: E402
from core.retrieval import BM25Index  # noqa: E402

SAMPLE = ROOT / "data" / "contrat_exemple.txt"


@pytest.fixture(scope="module")
def chunks():
    return split_into_clauses(load_document(SAMPLE.name, SAMPLE.read_bytes()))


# ------------------------------------------------------------ documents

def test_split_finds_all_articles(chunks):
    titles = [c.title for c in chunks]
    assert sum(t.startswith("Article") for t in titles) == 17
    assert titles[0] == "En-tête et parties"
    assert [c.id for c in chunks] == [f"C{i}" for i in range(1, len(chunks) + 1)]


def test_split_without_structure_uses_windows():
    text = "\n".join(f"Paragraphe numéro {i} " + "texte " * 60 for i in range(20))
    out = split_into_clauses(text, max_chunk_chars=1000)
    assert len(out) > 3 and out[0].title == "Passage 1"


def test_excerpt_verification(chunks):
    full = "\n".join(c.text for c in chunks)
    assert excerpt_in_text("Ces pénalités ont un caractère forfaitaire et libératoire", full)
    assert excerpt_in_text("ces penalites ont un caractere  forfaitaire", full)  # casse/accents
    assert not excerpt_in_text("Le Prestataire garantit une disponibilité de 100 %", full)
    assert not excerpt_in_text("", full)


def test_excerpt_tolerance(chunks):
    full = "\n".join(c.text for c in chunks)
    assert excerpt_in_text("sans que la hausse annuelle puisse excéder 3%", full)           # « 3 % » / « 3% »
    assert excerpt_in_text("ces pénalités ont un caractère « forfaitaire » et libératoire", full)  # guillemets
    assert excerpt_in_text("payable trimestriellement et d’avance […] sans que la hausse annuelle puisse "
                           "excéder 3 %", full)                                              # deux passages
    assert not excerpt_in_text("payable trimestriellement et d'avance [...] hausse plafonnée à 10 %", full)
    text = next(c.text for c in chunks if c.title.startswith("Article 6"))
    (start, end), = excerpt_spans("hausse annuelle puisse excéder 3%", text)
    assert text[start:end] == "hausse annuelle puisse excéder 3 %"



def test_pdf_page_artifacts_removed():
    bodies = [("Objet du contrat.", "Le Prestataire fournit la solution.", "Les annexes en font partie."),
              ("Le prix est payable d'avance.", "Les factures sont dues à 30 jours.", "La révision est annuelle."),
              ("Le contrat est soumis au droit français.", "Les Parties cherchent un accord.", "Fait à Lyon.")]
    pages = [f"Contrat SaaS – Confidentiel\nParaphes : __ __\nPage {i}/3\nArticle {i} – Titre\n"
             + "\n".join(body) + f"\n{i}.1 Sous-article." for i, body in enumerate(bodies, 1)]
    cleaned = "\n".join(strip_page_artifacts(pages))
    assert "Confidentiel" not in cleaned and "Paraphes" not in cleaned and "Page " not in cleaned
    assert cleaned.count("Article") == 3 and "2.1 Sous-article." in cleaned
    assert all(line in cleaned for body in bodies for line in body)


def test_pdf_lines_reflowed_into_paragraphs():
    full = "x" * 70  # longueur d'une ligne pleine
    raw = (f"CONTRAT DE PRESTATION DE SERVICES ET D'ABONNEMENT À UNE SOLUTION\nLOGICIELLE EN MODE SAAS\n"
           f"Article 7 – Pénalités\n7.1 Si le taux de disponibilité {full}\nest inférieur à 99,5 %, des pénalités sont dues.\n"
           f"7.2 Ces pénalités ont un carac-\ntère forfaitaire {full}\net libératoire.\n"
           f"Les Parties conviennent :\n- d'une alerte ;\n- d'un rapport.")
    out = reflow_pdf_text(raw).split("\n")
    assert out[0].startswith("CONTRAT DE PRESTATION") and out[0].endswith("EN MODE SAAS")
    assert out[1] == "Article 7 – Pénalités"
    assert out[2].startswith("7.1 Si le taux") and out[2].endswith("des pénalités sont dues.")
    assert out[3].startswith("7.2 Ces pénalités ont un caractère forfaitaire") and out[3].endswith("et libératoire.")
    assert out[4:] == ["Les Parties conviennent :", "- d'une alerte ;", "- d'un rapport."]


def test_pdf_form_table_checkboxes_and_dots():
    """Formulaire PDF rempli « par-dessus » : tableau champ | valeur, croix sur une case, pointillés."""
    text = load_document("formulaire.pdf", (ROOT / "tests" / "fixtures" / "formulaire.pdf").read_bytes())
    lines = text.split("\n")
    assert "Nom du bailleur : MARTIN Sophie" in lines            # valeur écrite sur les pointillés
    assert "Qualité : Personne physique ☒ SCI ☐" in lines        # la croix coche la bonne case
    assert "Téléphone : …" in lines                              # champ resté vide
    assert "Le présent bail porte sur le logement décrit ci-dessus et sur ses dépendances." in lines
    assert [c.title for c in split_into_clauses(text)][:2] == ["I. IDENTIFICATION DES PARTIES",
                                                               "Article 1 – Objet"]

# ------------------------------------------------------------ recherche

@pytest.mark.parametrize("question,expected", [
    ("Les pénalités de disponibilité sont-elles libératoires ?", "Article 7"),
    ("Quel est le plafond de responsabilité ?", "Article 8"),
    ("Comment résilier pour convenance ?", "Article 13"),
    ("tacite reconduction et préavis", "Article 3"),
    ("embauche d'un salarié du prestataire", "Article 15"),
])
def test_bm25_top_hit(chunks, question, expected):
    top, _ = BM25Index(chunks).search(question, k=1)[0]
    assert top.title.startswith(expected)


# ------------------------------------------------------------ LLM / JSON

def test_parse_json_variants():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('Voici : {"a": [1, 2]} fin') == {"a": [1, 2]}
    with pytest.raises(LLMError):
        parse_json("pas de json")


def test_demo_extraction_excerpts_all_verified(chunks):
    demo = json.loads((ROOT / "data" / "demo_extraction.json").read_text(encoding="utf-8"))
    out = normalize_extraction(demo, chunks)
    bad = [i.get("extrait") for i in out["obligations"] + out["clauses_cles"] if not i["extrait_verifie"]]
    assert bad == [], bad
    assert out["avertissements"] == []


def test_normalize_flags_invented_excerpt(chunks):
    data = {"obligations": [{"debiteur": "Client", "obligation": "x", "source": "C99",
                             "extrait": "texte totalement inventé par le modèle"}]}
    out = normalize_extraction(data, chunks)
    assert out["obligations"][0]["extrait_verifie"] is False
    assert out["obligations"][0]["source"] is None
    assert out["avertissements"]



# ------------------------------------------------------------ exports

def test_exports_general_info_then_risks_by_level(chunks):
    import io as _io
    from openpyxl import load_workbook
    demo = json.loads((ROOT / "data" / "demo_extraction.json").read_text(encoding="utf-8"))
    data = normalize_extraction(demo, chunks)

    js = build_json(data, chunks, "Client", "contrat_exemple.txt")
    assert list(js) == ["informations_generales", "analyse_des_risques"]
    risks = js["analyse_des_risques"]
    assert list(risks) == ["nombre_de_risques", "élevé", "moyen", "faible"]
    assert risks["nombre_de_risques"] == {"élevé": 3, "moyen": 3, "faible": 4}
    assert risks["élevé"][0]["clause_titre"].startswith("Article 7")          # ordre du contrat
    assert "forfaitaire et libératoire" in risks["élevé"][0]["texte_de_la_clause"]

    wb = load_workbook(_io.BytesIO(excel_bytes(data, chunks, "Client", "contrat_exemple.txt")))
    assert wb.sheetnames == [SHEET_GENERAL, SHEET_RISKS]
    general = [[c.value for c in row] for row in wb[SHEET_GENERAL].iter_rows()]
    assert general[0] == ["Rubrique", "Élément", "Valeur"]
    assert ["Contrat", "Point de vue de l'analyse", "Client"] in general
    assert ["Durée", "Durée initiale", "36 mois"] in general
    levels = [row[0].value for row in wb[SHEET_RISKS].iter_rows(min_row=2)]
    assert levels == ["Élevé"] * 3 + ["Moyen"] * 3 + ["Faible"] * 4

# ------------------------------------------------------------ citations

def test_check_citations_removes_unknown():
    text, warnings = check_citations("Selon [C9] et [L1][J4], voir aussi [C9, L7] et [note].", {"C9", "L1"})
    assert "[J4]" not in text and "[L7]" not in text
    assert "[C9]" in text and "[L1]" in text and "[note]" in text
    assert "J4" in warnings[0] and "L7" in warnings[0]


# ------------------------------------------------------------ API publiques (simulées)

class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload, self.status_code, self.text = payload, status, json.dumps(payload)

    def json(self):
        return self._payload


class FakeSession:
    """Simule PISTE : jeton OAuth, recherche Légifrance, getArticle, Judilibre."""

    def __init__(self):
        self.calls = []

    def post(self, url, data=None, timeout=None, **kw):
        self.calls.append(("POST", url))
        return FakeResponse({"access_token": "tok", "expires_in": 3600})

    def request(self, method, url, headers=None, timeout=None, json=None, params=None):
        self.calls.append((method, url))
        assert headers["Authorization"] == "Bearer tok"
        if url.endswith("/search") and method == "POST":
            num = json["recherche"]["champs"][0]["criteres"][0]["valeur"]
            if num != "1231-5":
                return FakeResponse({"results": []})
            return FakeResponse({"results": [{"sections": [{"extracts": [
                {"id": "LEGIARTI000032042000", "num": "1231-5", "values": []}]}]}]})
        if url.endswith("/consult/getArticle"):
            return FakeResponse({"article": {"num": "1231-5", "etat": "VIGUEUR",
                                             "texteHtml": "<p>Lorsque le contrat stipule…</p>"}})
        if url.endswith("/judilibre/v1.0/search"):
            return FakeResponse({"results": [{
                "id": "abc123", "chamber": "comm", "decision_date": "2020-03-04",
                "number": "18-00.000", "summary": "<em>Clause</em> pénale manifestement excessive.",
                "highlights": {"text": ["la <em>clause pénale</em> peut être modérée"]}}]})
        return FakeResponse({}, 404)


def test_legifrance_and_judilibre_parsing():
    piste = PisteClient("id", "secret", "sandbox", session=FakeSession())
    lf = LegifranceClient(piste)
    art = lf.find_article("Code civil", "1231-5")
    assert art.reference == "Article 1231-5 du Code civil"
    assert art.url.endswith("LEGIARTI000032042000")
    assert art.text == "Lorsque le contrat stipule…"
    assert lf.find_article("Code civil", "9999") is None          # article inventé -> écarté
    assert lf.find_article("Code imaginaire", "1") is None        # code non autorisé

    decisions = JudilibreClient(piste).search("clause pénale modération")
    assert decisions[0].reference == "Cass. com., 04/03/2020, n° 18-00.000"
    assert decisions[0].url == "https://www.courdecassation.fr/decision/abc123"


def test_format_decision_tolerates_missing_fields():
    d = format_decision({"id": "x"})
    assert d.reference.startswith("Cass.")
    assert strip_html("<p>a &amp; b</p>") == "a & b"


class FakeLLM:
    def __init__(self):
        self.calls = 0

    def chat_json(self, messages, **kw):
        return {"articles": [{"code": "Code civil", "num": "1231-5"}, {"code": "Code civil", "num": "9999"}],
                "requete_jurisprudence": "clause pénale modération", "question_juridique": True}

    def chat(self, messages, **kw):
        context = messages[-1]["content"]
        assert "[L1]" in context and "[J1]" in context
        return "**Réponse courte** La clause est une clause pénale [C9][L1], modérable [J1]. Voir [L2]."


def test_answer_pipeline_end_to_end(chunks):
    piste = PisteClient("id", "secret", "sandbox", session=FakeSession())
    ans = answer_question("Les pénalités de disponibilité peuvent-elles être réduites ?", chunks,
                          BM25Index(chunks), FakeLLM(), LegifranceClient(piste), JudilibreClient(piste))
    assert {s.id for s in ans.sources} == {"C9", "L1", "J1"}
    assert any("9999" in s for s in ans.steps)                 # article inventé signalé et écarté
    assert any("L2" in w for w in ans.warnings)                 # citation inexistante détectée
    assert "[L2]" not in ans.text
