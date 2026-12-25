# Version serveur Linux

PlexampRPC d'origine est une application Windows : elle a besoin de Discord ouvert sur le même PC.
Ce dossier contient un programme indépendant, sans code repris de l'original, qui tourne sur un serveur Linux.
Il affiche sur Discord la musique d'un ou plusieurs comptes Plex, même si elle est jouée par **Plexamp sur iPhone** et qu'aucun PC n'est allumé.

- `plex_statut.py` lit les lectures en cours de Plex et choisit la pochette (Deezer, jamais une adresse du serveur Plex).
- `presence.cpp` publie le statut avec le [Social SDK de Discord](https://docs.discord.com/developers/discord-social-sdk/overview). Aucun jeton de compte Discord personnel n'est utilisé.

## Installation
1. Sur le [portail développeur](https://discord.com/developers/applications), crée une équipe puis une application. Son nom s'affichera après « Écoute ».
2. Onglet OAuth2 : active **Public Client**.
3. Onglet Discord Social SDK : remplis le formulaire, puis télécharge le SDK **C++**.
4. Décompresse-le dans `sdk/` pour obtenir `sdk/discord_social_sdk/include/discordpp.h`. Le SDK n'est pas inclus ici.
5. Crée `.env` avec `PLEX_USER`, `DISCORD_CLIENT_ID` et `PLEX_PREFERENCES` (chemin de `Preferences.xml`).
6. `mkdir -p data && docker compose build && docker compose run --rm plexamp-discord python plex_statut.py lier`
7. `docker compose up -d`

`docker compose run --rm plexamp-discord python plex_statut.py voir` montre ce qui serait publié.

Le titre, la pochette et un bouton ouvrent l'album dans Plex.
`LIEN_PLEXAMP: "1"` ajoute un bouton Plexamp pour téléphone, coupé par défaut : depuis Discord sur iPhone, il ouvre Safari.
Ces liens rendent public l'identifiant du serveur Plex (sans donner d'accès) : `LIENS: "0"` dans `docker-compose.yml` les retire.

Vidéos : `VIDEOS=Films,Séries` dans `.env` affiche « Regarde Plex » pour ces bibliothèques (vide : musique seulement) ; `TMDB_API_KEY` ajoute les affiches. `ETIQUETTES_MASQUEES=Privé` cache les vidéos portant cette étiquette Plex (film, épisode, saison ou série).

Plusieurs personnes : le service suit un compte par fichier de `data/comptes/`. Un autre programme (un bot Discord, par exemple) inscrit
quelqu'un en déposant `demandes/<identifiant Discord>.json` dans le dossier d'échange (`ECHANGE` dans l'environnement, `./data/echange` par défaut) :
`{"demande": "abc", "action": "activer", "id": <identifiant Plex>, "nom": "…", "videos": true}`. La réponse arrive dans `reponses/` : lien et code à valider,
puis `relie`. Le compte Discord qui valide doit être celui du nom de fichier. `"action": "desactiver"` efface le statut, les jetons et l'autorisation.
Les jetons ne quittent jamais ce service.

Tests : `python3 tests/test_statut.py`
