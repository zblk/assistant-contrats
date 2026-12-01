# Assistant en droit des contrats

**Assistant d'analyse de contrats propulsé par l'IA, pour le droit français.** Il repère les risques clause par clause, selon la partie que l'on représente, et répond aux questions en citant des sources officielles vérifiées : Légifrance et la jurisprudence de la Cour de cassation.

[![Démo vidéo : voir l'assistant en action (1 min)](docs/demo.png)](https://www.dropbox.com/scl/fi/u9qq0x9wltvf9brm7uvvh/demo-pet-project.mp4?rlkey=gki7lynyync5rfdrafys9ipdp&st=hywid2yp&dl=0)

▶ **[Voir la démo vidéo (1 min)](https://www.dropbox.com/scl/fi/u9qq0x9wltvf9brm7uvvh/demo-pet-project.mp4?rlkey=gki7lynyync5rfdrafys9ipdp&st=hywid2yp&dl=0)**

## En bref

- **Le contrat au centre de l'écran**, avec en face de chaque clause son analyse de risque (élevé, moyen ou faible) et le passage concerné surligné.
- **Une analyse selon le point de vue** : Client, Prestataire ou neutre.
- **Un filtre par niveau de risque** pour n'afficher que les clauses qui comptent.
- **Des questions, générales ou sur une clause précise**, avec des réponses sourcées : au survol d'une référence, la source s'affiche et s'ouvre sur le site officiel.
- **Des contrats PDF, Word ou texte**, y compris des contrats-formulaires (tableaux, cases à cocher, pointillés).
- **Un export Excel ou JSON en deux parties** : les informations générales du contrat, puis les clauses classées du risque le plus élevé au plus faible.
- **Un serveur MCP** : les mêmes outils de vérification sont utilisables depuis Claude ou tout assistant compatible MCP.

> Projet personnel de démonstration. Utilisez uniquement des contrats publics ou fictifs. Cet outil aide à l'analyse et ne remplace pas l'avis d'un avocat.

## Ce qui le distingue d'un simple chatbot

| Risque | Garde-fou dans l'application |
|---|---|
| L'IA invente une clause | Chaque extrait cité est **comparé au contrat**. Retrouvé, il est surligné (✓). Introuvable, la citation de l'IA est affichée pour être vérifiée (⚠️). |
| L'IA invente un article de loi | L'IA *propose* des articles. Chacun est **vérifié sur Légifrance** (texte en vigueur) et ceux qu'on ne retrouve pas sont écartés. |
| L'IA invente un arrêt | La jurisprudence vient **uniquement de Judilibre**, avec un lien vers la décision. |
| Citation fantaisiste dans la réponse | Les références [C…], [L…] et [J…] sont **contrôlées automatiquement**. Une référence inconnue est retirée et signalée. |

La comparaison des extraits ignore les différences sans importance (casse, accents, guillemets, apostrophes, espaces, « 3 % » / « 3% ») et accepte une citation qui relie deux passages par des points de suspension, à condition que chaque passage figure bien dans le contrat.

## Formats de contrat acceptés

| Format | Lecture |
|---|---|
| **PDF** (avec texte) | Le texte est lu d'après sa position sur la page. Les en-têtes, pieds de page et numéros de page répétés sont retirés, et les lignes coupées par la mise en page sont recollées en paragraphes. |
| **PDF formulaire** | Chaque rangée de tableau devient « Champ : valeur ». Une croix posée sur une case ☐ la coche (☒), à côté de son libellé. Une valeur écrite sur des pointillés les remplace ; un champ vide apparaît comme « … ». |
| **Word (.docx)** | Paragraphes et tableaux. |
| **Texte (.txt)** | Tel quel. |

Le contrat est ensuite découpé en passages d'après ses titres : « Article 7 – … », « 7. … », parties en chiffres romains (« II. DESCRIPTION DU LOGEMENT »), préambule, annexes.

## L'interface

| Zone | Contenu |
|---|---|
| En haut à gauche | Nom du contrat, état des connexions (IA, Légifrance, Judilibre), boutons **Changer de contrat**, **Export Excel**, **Export JSON** et ⚙️ réglages (modèle d'IA). |
| En haut à droite | **Analyser les risques pour** : Client · Neutre · Prestataire (Neutre par défaut). **Filtrer le contrat par risque** : Tout · Élevé · Moyen · Faible. |
| Centre (2/3) | Le contrat complet, découpé en passages [C1], [C2]… Les passages cités par l'analyse sont surlignés. |
| Droite (1/3) | En face de chaque clause : sa carte de risque. En haut : la synthèse (dates, prix, préavis, nombre de risques par niveau, cliquables). |
| En bas à droite | **Questions** : chat pour une question générale. ⓘ : la méthode. |

Depuis une carte de risque, **« Poser une question sur cette clause »** ouvre le chat sur cette clause : elle est toujours transmise à l'IA, en premier. Si une réponse cite une clause masquée par le filtre, son texte complet est lisible dans la bulle, et un bouton l'affiche dans le contrat sans retirer le filtre.

## Utilisable comme serveur MCP

Le projet est aussi un **serveur MCP** (Model Context Protocol), le standard qui relie les assistants IA à des outils. Une fois branché à Claude Desktop, on peut demander par exemple « analyse ce contrat du point de vue du client » : Claude lit le contrat, vérifie chaque article sur Légifrance et cherche la jurisprudence lui-même, avec les mêmes garde-fous que l'application.

| Outil | Rôle |
|---|---|
| `lire_contrat` | Lit un PDF (formulaires compris), un DOCX ou un TXT et le découpe en passages [C1], [C2]… |
| `verifier_citation` | Vérifie qu'une citation figure bien dans le contrat. |
| `verifier_article` | Vérifie sur Légifrance qu'un article existe et est en vigueur ; renvoie son texte et son lien. |
| `chercher_jurisprudence` | Cherche des décisions de la Cour de cassation sur Judilibre, avec résumé et lien. |
| `analyser_contrat` | Analyse des risques complète (Client, Prestataire ou Neutre), au format de l'export JSON. |

Branchement à Claude Desktop : voir [INSTALLATION.md](INSTALLATION.md#serveur-mcp-claude-desktop).

## Stack technique

| Brique | Choix |
|---|---|
| Interface | Python, Streamlit (mise en page sur mesure, effet verre dépoli) |
| IA | API Gemini ou Mistral, appelée en REST direct, sans SDK |
| Sources juridiques | API officielles Légifrance et Judilibre (PISTE, OAuth) |
| Lecture des documents | pdfplumber (lecture par position : tableaux, cases, pointillés), python-docx |
| Recherche dans le contrat | BM25, sans base vectorielle |
| Intégration aux assistants IA | Serveur MCP (SDK Python officiel), transport stdio ou HTTP |
| Qualité | 24 tests automatisés, API externes simulées, sans clé ni réseau |

Les choix et leurs raisons sont détaillés dans [ARCHITECTURE.md](ARCHITECTURE.md).

## Lancer le projet

```bash
pip install -r requirements.txt
streamlit run app.py
```

Sans clé, un mode démonstration affiche l'analyse du contrat d'exemple (point de vue Client). Configuration des clés Gemini ou Mistral et Légifrance / Judilibre, mise en ligne, tests et structure du code : voir **[INSTALLATION.md](INSTALLATION.md)**.

## Limites connues

- Pas d'OCR : les PDF scannés ne sont pas lus.
- Dans un PDF, seules les cases à cocher écrites comme caractère (☐) sont reconnues, pas celles dessinées comme de simples carrés.
- Les en-têtes et pieds de page sont repérés parce qu'ils se répètent : ceux d'un PDF d'une seule page restent dans le texte.
- La jurisprudence est limitée à la Cour de cassation (Judilibre). Les cours d'appel n'apparaissent que si elles sont publiées dans Judilibre.
- La recherche de jurisprudence se fait par mots-clés : pertinente, mais pas exhaustive.
- Les contrats très longs (plus de 120 000 caractères) sont tronqués pour l'extraction.
- Rien n'est conservé après la session : analyses et conversation disparaissent à la fermeture de la page.
- L'interface ajuste l'apparence de Streamlit par CSS ; une mise à jour majeure de Streamlit peut demander de petites retouches. Version requise : 1.50 ou plus.
