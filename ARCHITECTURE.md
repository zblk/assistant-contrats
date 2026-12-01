# Architecture et choix techniques

## Vue d'ensemble

```
            ┌───────────────┐
 Contrat ──▶│ Lecture       │ PDF / DOCX / TXT → texte normalisé
 (fictif)   │ + découpage   │ → passages [C1]…[Cn] (articles du contrat)
            └──────┬────────┘
                   │
     ┌─────────────┴──────────────┐
     ▼                            ▼
┌──────────────┐          ┌──────────────────┐
│ EXTRACTION   │          │ QUESTIONS        │
│ IA, JSON     │          │ 1. BM25 → clauses│
│ + extraits   │          │ 2. IA            │──▶ propose articles + mots-clés
│   vérifiés   │          │ 3. Vérification  │──▶ Légifrance (textes en vigueur)
└──────┬───────┘          │                  │──▶ Judilibre (Cour de cassation)
       ▼                  │ 4. IA rédige     │    avec les seules sources vérifiées
 Tableaux + export        │ 5. Contrôle des  │
 Excel / JSON             │    citations     │
                          └────────┬─────────┘
                                   ▼
                    Réponse sourcée [C…][L…][J…] + liens
```

## Choix et justifications

| Sujet | Choix | Pourquoi |
|---|---|---|
| Modèle d'IA | API Gemini (Google) ou API Mistral, au choix selon la clé renseignée (Gemini en priorité) | Gemini : offre gratuite, adaptée au prototype. Mistral : fournisseur européen, hébergement dans l'UE, pour un usage réel. Les deux acceptent le même format de requête et renvoient du JSON natif : un seul client sert aux deux. Le modèle se règle dans l'interface ou dans les secrets. |
| Appel au modèle | API REST directe, sans SDK | Aucune dépendance à une version de SDK. Les données envoyées sont explicites et auditables. |
| Lecture des PDF | pdfplumber, lecture d'après la position du texte | Les contrats réels sont souvent des formulaires : tableaux, cases à cocher, champs remplis par-dessus des pointillés. Lire chaque caractère avec sa position permet de garder « Champ : valeur » sur une ligne, de rattacher une croix à sa case et d'ignorer les pointillés recouverts, ce qu'une lecture dans l'ordre interne du fichier ne permet pas. |
| Intégration aux assistants IA | Serveur MCP (SDK Python officiel) qui réutilise le cœur du projet | Le MCP est le standard ouvert qui relie les assistants IA à des outils. Exposer la lecture des contrats et la vérification des sources (Légifrance, Judilibre, citations) permet à Claude ou à un autre agent de s'en servir, avec les mêmes garde-fous que l'application, sans dupliquer le code. |
| Recherche dans le contrat | BM25 (plein texte) | Un contrat compte quelques dizaines de clauses : BM25 suffit et reste explicable. Pas de base vectorielle ni de coût d'embeddings. |
| Sources juridiques | API officielles Légifrance et Judilibre (PISTE) | Sources de référence de l'État, gratuites, à jour. On évite de s'appuyer sur la « mémoire » du modèle. |
| Fiabilité | Vérification en 4 points (extraits, articles, décisions, citations) | Le principal risque d'un LLM en droit est l'hallucination. Chaque référence affichée est rattachée à une source réelle. |
| Données | Aucune persistance, aucune base | Le contrat reste en mémoire le temps de la session. Il n'y a rien à purger et rien à sécuriser au repos. |
| Interface | Streamlit | Prototype rapide, déploiement gratuit, adapté à une démonstration métier. |
| Qualité | 24 tests automatisés, API externes simulées | Les tests tournent sans clé ni réseau. On peut donc les brancher sur une intégration continue. |

## Sécurité et conformité (prototype et cible)

- **Prototype** : documents publics ou fictifs uniquement, car les offres gratuites d'IA (Gemini notamment) peuvent réutiliser les données envoyées, avec une relecture humaine possible. Les clés API sont stockées dans les secrets, jamais dans le code.
- **Cible en production** :
  - **Hébergement et IA** : offre payante du fournisseur sans réutilisation des données, ou modèle auto-hébergé (Mistral en open-weights sur une infrastructure interne ou un cloud de confiance).
  - **Contrôle d'accès** : SSO (Entra ID / SAML) et gestion des droits par équipe.
  - **Traçabilité** : journalisation des requêtes (qui, quand, quel document) sans stocker le contenu.
  - **Conformité** : analyse d'impact RGPD (AIPD), registre des traitements, revue par le RSSI, documentation au titre de l'AI Act (système d'aide à la décision juridique).
  - **Run** : suivi des coûts par requête, des quotas API et de la disponibilité de PISTE. Plan de repli si une source est indisponible : l'application le signale déjà et répond alors sur le seul contrat.

## Pistes d'évolution

1. OCR des PDF scannés (Tesseract ou service d'OCR).
2. Évaluation automatique : un jeu de 30 questions-réponses validées par des juristes, avec mesure du taux de bonnes réponses et de bonnes citations à chaque changement de modèle ou de prompt.
3. Comparaison à une bibliothèque de clauses types (playbook) : écarts par rapport à la position de l'entreprise et propositions de rédaction alternative.
4. Intégration au DMS ou au CLM existant (API), au lieu du dépôt manuel des fichiers.
5. Recherche hybride (BM25 + embeddings) pour les très longs contrats et les annexes.
