# Installation et configuration

Tout ce qu'il faut pour lancer l'application, la configurer avec vos clés et la mettre en ligne. La présentation du projet est dans le [README](README.md), les choix techniques dans [ARCHITECTURE.md](ARCHITECTURE.md).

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

## Serveur MCP (Claude Desktop)

Le fichier `mcp_server.py` met les outils du projet (lecture du contrat, vérification des citations, Légifrance, Judilibre, analyse des risques) à la disposition d'un assistant IA compatible MCP. Il lit les mêmes clés que l'application (`.streamlit/secrets.toml` ou variables d'environnement). Python 3.10 ou plus est nécessaire.

1. Installez les dépendances (le paquet `mcp` en fait partie) :
   ```bash
   python -m pip install -r requirements.txt
   ```
2. Repérez le chemin complet de votre Python : `which python` (par exemple `/opt/anaconda3/bin/python`).
3. Dans Claude Desktop : **Settings → Developer → Edit Config**. Ajoutez le serveur dans le fichier `claude_desktop_config.json`, en adaptant les deux chemins :
   ```json
   {
     "mcpServers": {
       "assistant-contrats": {
         "command": "/opt/anaconda3/bin/python",
         "args": ["/chemin/vers/assistant-contrats/mcp_server.py"]
       }
     }
   }
   ```
4. Quittez complètement Claude Desktop, puis relancez-le. Les cinq outils apparaissent dans le menu des outils de la conversation.
5. Essayez : « Lis le contrat /chemin/vers/contrat.pdf et analyse ses risques pour le client, en vérifiant chaque article sur Légifrance. »

Pour un serveur distant (connecteur personnalisé de Claude, par URL), lancez `python mcp_server.py --http` : le serveur écoute sur `http://127.0.0.1:8000/mcp`. Il faut alors l'héberger derrière une adresse publique en HTTPS, et protéger l'accès, car il utilise vos clés.

## Tests

```bash
python -m pytest -q
```

Les 24 tests tournent sans clé ni réseau et couvrent :
- le découpage en clauses ;
- la recherche ;
- la vérification des extraits et sa tolérance (guillemets, espaces, « % », citations en plusieurs morceaux) ;
- la lecture des PDF : en-têtes et numéros de page retirés, lignes recollées, et un formulaire de test (`tests/fixtures/formulaire.pdf`) avec tableau, case cochée et pointillés ;
- le contrôle des citations ;
- la lecture des réponses Légifrance et Judilibre, avec des API simulées ;
- le circuit complet question → réponse ;
- l'export Excel (deux onglets) et JSON : informations générales, puis risques du plus élevé au plus faible ;
- le serveur MCP, appelé comme le ferait Claude : liste des outils, lecture, vérification des citations, articles et jurisprudence simulés, message clair si le fichier est introuvable.

## Structure du code

```
app.py                  Interface Streamlit (contrat, analyse en face, filtres, chat flottant)
core/documents.py       Lecture PDF (tableaux, cases, pointillés)/DOCX/TXT, découpage en clauses,
                        vérification et repérage des extraits
core/retrieval.py       Recherche des clauses pertinentes (BM25)
core/llm.py             Client API IA (Gemini ou Mistral)
core/extraction.py      Extraction structurée (parties, obligations, clauses, risques) selon le point de vue
core/legal_sources.py   PISTE (OAuth), Légifrance, Judilibre
core/qa.py              Questions-réponses avec sources vérifiées, générales ou sur une clause
core/export.py          Exports Excel (deux onglets) et JSON : informations générales, puis risques
mcp_server.py           Serveur MCP : les outils du projet pour Claude et les autres assistants IA
data/                   Contrat fictif d'exemple et analyse de démonstration (point de vue Client)
tests/                  Tests automatisés (cœur, serveur MCP) et un PDF de test dans tests/fixtures/
```
