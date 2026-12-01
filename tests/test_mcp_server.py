"""Tests du serveur MCP : les outils sont appelés comme le ferait Claude, via un client MCP en mémoire.
Aucune clé ni réseau : Légifrance et Judilibre sont simulés."""
import json
import sys
from pathlib import Path

import anyio
import pytest

pytest.importorskip("mcp")
from mcp import Client  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import mcp_server  # noqa: E402
from core.legal_sources import JudilibreClient, LegifranceClient, PisteClient  # noqa: E402
from test_core import FakeSession  # noqa: E402

SAMPLE = str(ROOT / "data" / "contrat_exemple.txt")


def call(name: str, args: dict):
    async def run():
        async with Client(mcp_server.server) as client:
            result = await client.call_tool(name, args)
            if result.is_error:
                return result.content[0].text, True
            return result.structured_content or json.loads(result.content[0].text), False
    return anyio.run(run)


def test_tools_are_listed():
    async def run():
        async with Client(mcp_server.server) as client:
            return [t.name for t in (await client.list_tools()).tools]
    assert anyio.run(run) == ["lire_contrat", "verifier_citation", "verifier_article",
                              "chercher_jurisprudence", "analyser_contrat"]


def test_lire_contrat_and_verifier_citation():
    data, err = call("lire_contrat", {"chemin_fichier": SAMPLE})
    assert not err and data["nombre_de_passages"] == 19 and data["passages"][8]["id"] == "C9"
    ok, _ = call("verifier_citation", {"citation": "ces pénalités ont un caractère « forfaitaire » et libératoire",
                                       "chemin_fichier": SAMPLE})
    assert ok["retrouvee"] and ok["passages"][0]["id"] == "C9"
    ko, _ = call("verifier_citation", {"citation": "le Prestataire garantit 100 % de disponibilité",
                                       "chemin_fichier": SAMPLE})
    assert ko == {"retrouvee": False, "passages": []}


def test_missing_file_gives_clear_error():
    text, err = call("lire_contrat", {"chemin_fichier": "/nexiste/pas.pdf"})
    assert err and "Fichier introuvable" in text


def test_verifier_article_and_jurisprudence(monkeypatch):
    piste = PisteClient("id", "secret", "sandbox", session=FakeSession())
    monkeypatch.setattr(mcp_server, "_legal_clients", lambda: (LegifranceClient(piste), JudilibreClient(piste)))
    found, _ = call("verifier_article", {"code": "Code civil", "numero": "1231-5"})
    assert found["trouve"] and found["reference"] == "Article 1231-5 du Code civil" and "legifrance" in found["lien"]
    missing, _ = call("verifier_article", {"code": "Code civil", "numero": "9999"})
    assert missing["trouve"] is False
    juris, _ = call("chercher_jurisprudence", {"requete": "clause pénale modération", "nombre": 2})
    assert juris["decisions"][0]["reference"].startswith("Cass. com.")
