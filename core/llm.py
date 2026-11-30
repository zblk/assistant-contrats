"""Client minimal pour l'API Mistral (chat completions), sans SDK.

Utiliser directement l'API REST évite les incompatibilités de versions du SDK
et rend explicite ce qui est envoyé au fournisseur.
"""
from __future__ import annotations

import json
import re
import time

import requests

MISTRAL_URL = "https://api.mistral.ai/v1/chat/completions"
DEFAULT_MODEL = "mistral-small-latest"

# Gemini (Google) expose une API compatible avec le même format de requête.
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
GEMINI_DEFAULT_MODEL = "gemini-flash-latest"


class LLMError(Exception):
    """Erreur lisible renvoyée à l'interface."""


def parse_json(text: str) -> dict:
    """Extrait un objet JSON d'une réponse de modèle (tolère les balises ```json)."""
    if not text:
        raise LLMError("Réponse vide du modèle.")
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except json.JSONDecodeError:
                pass
    raise LLMError("Le modèle n'a pas renvoyé un JSON valide.")


class MistralClient:
    def __init__(self, api_key: str, model: str = DEFAULT_MODEL, timeout: int = 90, session=None,
                 url: str = MISTRAL_URL, provider: str = "Mistral"):
        self.provider = provider
        if not api_key:
            raise LLMError(f"Clé API {provider} manquante.")
        self.url = url
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.session = session or requests.Session()

    def chat(self, messages: list[dict], json_mode: bool = False, temperature: float = 0.1,
             max_tokens: int | None = None) -> str:
        payload = {"model": self.model, "messages": messages, "temperature": temperature}
        # Les modèles Gemini « réfléchissent » avant de répondre et ce raisonnement est décompté
        # de max_tokens : une limite basse tronquerait la réponse. On la laisse donc à Gemini.
        if max_tokens and self.provider != "Gemini":
            payload["max_tokens"] = max_tokens
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}

        last_error = ""
        for attempt in range(4):
            try:
                resp = self.session.post(self.url, headers=headers, json=payload, timeout=self.timeout)
            except requests.RequestException as exc:
                last_error = f"Erreur réseau : {exc}"
                time.sleep(2 ** attempt)
                continue
            if resp.status_code in (401, 403):
                raise LLMError(f"Clé API {self.provider} refusée ({resp.status_code}). Vérifiez la clé.")
            if resp.status_code == 429 or resp.status_code >= 500:
                # Offre gratuite : limite de débit atteinte ou service saturé -> on attend et on réessaie.
                last_error = f"{self.provider} indisponible ou limite atteinte ({resp.status_code})."
                time.sleep(2 * 2 ** attempt)
                continue
            if resp.status_code >= 400:
                raise LLMError(f"Erreur {self.provider} {resp.status_code} : {resp.text[:300]}")
            try:
                return resp.json()["choices"][0]["message"]["content"]
            except (KeyError, IndexError, ValueError) as exc:
                raise LLMError(f"Réponse {self.provider} inattendue : {exc}") from exc
        raise LLMError(last_error or f"Échec de l'appel à {self.provider}.")

    def chat_json(self, messages: list[dict], **kwargs) -> dict:
        return parse_json(self.chat(messages, json_mode=True, **kwargs))
