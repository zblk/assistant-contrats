# Assistant en droit des contrats

Prototype d'assistant IA qui analyse un contrat de droit français et en signale les risques, clause par clause.

- **Le contrat au centre de l'écran.** Le texte intégral défile sur les deux tiers de l'écran. En face de chaque clause, dans le tiers droit, s'affiche son analyse de risque (élevé, moyen ou faible), avec le passage concerné surligné dans le contrat.
- **Une analyse selon le point de vue.** Risques évalués pour le **Client**, le **Prestataire** ou de façon **neutre** (équilibre entre les parties). Chaque point de vue a sa propre analyse.
- **Un filtre par niveau de risque.** Un clic n'affiche que les clauses à risque élevé, moyen ou faible.
- **Des questions avec sources vérifiées.** Un chat répond aux questions, générales ou sur une clause précise, en s'appuyant sur :
  - le texte du contrat ;
  - les **textes en vigueur** récupérés sur **Légifrance** ;
  - la **jurisprudence de la Cour de cassation** récupérée sur **Judilibre**.

  Chaque affirmation porte sa référence : au survol, une bulle montre la source et ouvre le site officiel.
- **Une synthèse exportable.** Parties, durée, prix, préavis et obligations, en Excel ou en JSON.
- **Des contrats PDF, Word ou texte**, y compris des contrats-formulaires (tableaux, cases à cocher, pointillés).

> Projet personnel de démonstration. Utilisez uniquement des contrats publics ou fictifs. Cet outil aide à l'analyse et ne remplace pas l'avis d'un avocat.

## Ce qui le distingue d'un simple chatbot

| Risque | Garde-fou dans l'application |
|---|---|
| L'IA invente une clause | Chaque extrait cité est **comparé au contrat**. Retrouvé, il est surligné (✓). Introuvable, la citation de l'IA est affichée pour être vérifiée (⚠️). |
| L'IA invente un article de loi | L'IA *propose* des articles. Chacun est **vérifié sur Légifrance** (texte en vigueur) et ceux qu'on ne retrouve pas sont écartés. |
| L'IA invente un arrêt | La jurisprudence vient **uniquement de Judilibre**, avec un lien vers la décision. |
| Citation fantaisiste dans la réponse | Les références [C…], [L…] et [J…] sont **contrôlées automatiquement**. Une référence inconnue est retirée et signalée. |

La comparaison des extraits ignore les différences sans importance (casse, accents, guillemets, apostrophes, espaces, « 3 % » / « 3% ») et accepte une citation qui relie deux passages par des points de suspension, à condition que chaque passage figure bien dans le contrat.

L'architecture et les choix techniques sont détaillés dans [ARCHITECTURE.md](ARCHITECTURE.md).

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

## Essayer en 2 minutes (mode démonstration, sans clé)

```bash
pip install -r requirements.txt
streamlit run app.py
```

Cliquez sur **« Utiliser le contrat d'exemple »**, puis choisissez le point de vue **Client** : l'analyse pré-calculée du contrat fictif `data/contrat_exemple.txt` s'affiche. Sans clé d'IA, seul ce point de vue est disponible et le chat est désactivé.

Avec une clé d'IA, cliquez sur **« Analyser le contrat »**. Ensuite, chaque changement de point de vue relance l'analyse automatiquement, et les analyses déjà faites restent en mémoire pendant la session.

## Configurer les API gratuites

### 1. IA : Gemini ou Mistral

L'application utilise **Gemini** si `GEMINI_API_KEY` est renseignée, sinon **Mistral**.

**Gemini (Google, offre gratuite)**

1. Ouvrez <https://aistudio.google.com/apikey> avec votre compte Google (et non gemini.google.com, qui est l'application de chat).
2. Cliquez sur **Create API key**, puis copiez la clé dans `GEMINI_API_KEY`.
3. Indiquez dans `GEMINI_MODEL` le nom d'un modèle Flash gratuit affiché dans AI Studio (par défaut : `gemini-flash-latest`). Avec l'offre gratuite, les modèles « Flash-Lite » répondent souvent bien plus vite que les grands modèles : en cas de délai dépassé, essayez-en un.
4. Avec l'offre gratuite, Google peut utiliser les données envoyées pour améliorer ses produits, et des relecteurs humains peuvent les lire. D'où l'usage exclusif de documents publics ou fictifs.

L'offre gratuite limite le nombre de requêtes par minute et par jour. Une analyse de contrat compte pour 1 requête, une question dans le chat pour 2. Au-delà, l'application affiche « limite atteinte (429) » : il suffit d'attendre.

**Mistral (fournisseur européen)**

1. Créez un compte sur <https://console.mistral.ai>.
2. Avec l'offre Free, activez **API pay-as-you-go** dans **Subscription** (usage payant), de préférence avec un plafond de dépenses dans **Limits**.
3. Générez une **clé API** dans **API Keys** et copiez-la dans `MISTRAL_API_KEY`.

### 2. Légifrance et Judilibre (PISTE, gratuit)

1. Créez un compte sur <https://piste.gouv.fr>.
2. Dans **API → Consentement CGU API**, **acceptez les CGU** de **Légifrance** et de **JUDILIBRE**, pour l'environnement que vous utiliserez (Sandbox et Production sont distincts). C'est indispensable : sans cela, les appels renvoient une erreur 403.
3. Dans **Applications**, ouvrez votre application (Sandbox : « APPSANDBOX… », créée d'office ; Production : à créer), puis **Modifier l'application** et cochez **Légifrance** et **JUDILIBRE**. Une API dont les CGU ne sont pas acceptées reste grisée.
4. Récupérez le **client_id** et le **client_secret** (OAuth) de cette application.
5. Indiquez `PISTE_ENV = "sandbox"` si vos identifiants viennent du bac à sable, et `"production"` sinon. Les données du bac à sable peuvent être incomplètes.

### 3. Renseigner les clés

```bash
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
# puis éditez .streamlit/secrets.toml
```

```toml
GEMINI_API_KEY = "votre-cle-gemini"
GEMINI_MODEL = "nom-du-modele-flash"     # facultatif
MISTRAL_API_KEY = "votre-cle-mistral"    # facultatif si Gemini est renseigné
PISTE_CLIENT_ID = "votre-client-id"
PISTE_CLIENT_SECRET = "votre-client-secret"
PISTE_ENV = "production"
```

Vous pouvez aussi passer par des variables d'environnement portant les mêmes noms.

## Mettre en ligne gratuitement

**Streamlit Community Cloud** (le plus simple) :

1. Publiez le dossier sur GitHub. Le fichier `secrets.toml` est exclu par `.gitignore`.
2. Sur <https://share.streamlit.io>, créez une app à partir du dépôt, avec `app.py` comme point d'entrée.
3. Dans **Advanced settings → Secrets** (ou, après coup, **Settings → Secrets**), collez le contenu de votre `secrets.toml`.

Bon à savoir :
- Une app sans visite pendant 12 heures se met en veille ; la première visite la réveille en une minute environ.
- Une app publique utilise **vos** clés : chaque visiteur consomme vos quotas Gemini et PISTE, et un document téléversé part chez le fournisseur d'IA. Pour une démonstration publique, protégez l'accès ou limitez-la au contrat d'exemple.
- Vérifiez les conditions de l'offre gratuite de votre fournisseur d'IA pour une application ouverte à d'autres utilisateurs, en particulier dans l'Union européenne.

**Hugging Face Spaces** (alternative) : créez un Space de type Streamlit, importez les fichiers, puis ajoutez les clés dans **Settings → Variables and secrets**.

## Tests

```bash
python -m pytest -q
```

Les 19 tests tournent sans clé ni réseau et couvrent :
- le découpage en clauses ;
- la recherche ;
- la vérification des extraits et sa tolérance (guillemets, espaces, « % », citations en plusieurs morceaux) ;
- la lecture des PDF : en-têtes et numéros de page retirés, lignes recollées, et un formulaire de test (`tests/fixtures/formulaire.pdf`) avec tableau, case cochée et pointillés ;
- le contrôle des citations ;
- la lecture des réponses Légifrance et Judilibre, avec des API simulées ;
- le circuit complet question → réponse.

## Structure

```
app.py                  Interface Streamlit (contrat, analyse en face, filtres, chat flottant)
core/documents.py       Lecture PDF (tableaux, cases, pointillés)/DOCX/TXT, découpage en clauses,
                        vérification et repérage des extraits
core/retrieval.py       Recherche des clauses pertinentes (BM25)
core/llm.py             Client API IA (Gemini ou Mistral)
core/extraction.py      Extraction structurée (parties, obligations, clauses, risques) selon le point de vue
core/legal_sources.py   PISTE (OAuth), Légifrance, Judilibre
core/qa.py              Questions-réponses avec sources vérifiées, générales ou sur une clause
data/                   Contrat fictif d'exemple et analyse de démonstration (point de vue Client)
tests/                  Tests automatisés (et un PDF de test dans tests/fixtures/)
```

## Limites connues

- Pas d'OCR : les PDF scannés ne sont pas lus.
- Dans un PDF, seules les cases à cocher écrites comme caractère (☐) sont reconnues, pas celles dessinées comme de simples carrés.
- Les en-têtes et pieds de page sont repérés parce qu'ils se répètent : ceux d'un PDF d'une seule page restent dans le texte.
- La jurisprudence est limitée à la Cour de cassation (Judilibre). Les cours d'appel n'apparaissent que si elles sont publiées dans Judilibre.
- La recherche de jurisprudence se fait par mots-clés : pertinente, mais pas exhaustive.
- Les contrats très longs (plus de 120 000 caractères) sont tronqués pour l'extraction.
- Rien n'est conservé après la session : analyses et conversation disparaissent à la fermeture de la page.
- L'interface ajuste l'apparence de Streamlit par CSS ; une mise à jour majeure de Streamlit peut demander de petites retouches. Version requise : 1.50 ou plus.
