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
│ Mistral, JSON│          │ 1. BM25 → clauses│
│ + extraits   │          │ 2. Mistral       │──▶ propose articles + mots-clés
│   vérifiés   │          │ 3. Vérification  │──▶ Légifrance (textes en vigueur)
└──────┬───────┘          │                  │──▶ Judilibre (Cour de cassation)
       ▼                  │ 4. Mistral rédige│    avec les seules sources vérifiées
 Tableaux + export        │ 5. Contrôle des  │
 Excel / JSON             │    citations     │
                          └────────┬─────────┘
                                   ▼
                    Réponse sourcée [C…][L…][J…] + liens
```

## Choix et justifications

| Sujet | Choix | Pourquoi |
|---|---|---|
| Modèle d'IA | API Mistral (`mistral-small` par défaut) | Fournisseur européen, hébergement dans l'UE, offre gratuite, sortie JSON native. Le modèle se change dans l'interface. |
| Appel au modèle | API REST directe, sans SDK | Aucune dépendance à une version de SDK. Les données envoyées sont explicites et auditables. |
| Recherche dans le contrat | BM25 (plein texte) | Un contrat compte quelques dizaines de clauses : BM25 suffit et reste explicable. Pas de base vectorielle ni de coût d'embeddings. |
| Sources juridiques | API officielles Légifrance et Judilibre (PISTE) | Sources de référence de l'État, gratuites, à jour. On évite de s'appuyer sur la « mémoire » du modèle. |
| Fiabilité | Vérification en 4 points (extraits, articles, décisions, citations) | Le principal risque d'un LLM en droit est l'hallucination. Chaque référence affichée est rattachée à une source réelle. |
| Données | Aucune persistance, aucune base | Le contrat reste en mémoire le temps de la session. Il n'y a rien à purger et rien à sécuriser au repos. |
| Interface | Streamlit | Prototype rapide, déploiement gratuit, adapté à une démonstration métier. |
| Qualité | 15 tests automatisés, API externes simulées | Les tests tournent sans clé ni réseau. On peut donc les brancher sur une intégration continue. |

## Sécurité et conformité (prototype et cible)

- **Prototype** : documents publics ou fictifs uniquement. Les clés API sont stockées dans les secrets, jamais dans le code.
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
