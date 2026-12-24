#!/usr/bin/env python3
"""Musique (et vidéos, si VIDEOS est réglé) de UN compte Plex, quel que soit l'appareil (Plexamp iOS compris) → statut Discord.

  plex_statut.py lier    relie le compte Discord (code à saisir sur discord.com/activate), une seule fois
  plex_statut.py         tourne en continu
  plex_statut.py voir    affiche ce qui serait publié, sans Discord

Réglages par variables d'environnement : voir README.md.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

E = os.environ.get
API = 'https://discord.com/api/v10'
PLEX = E('PLEX_URL', 'http://127.0.0.1:32400').rstrip('/')
COMPTE = E('PLEX_USER', '')
DATA = E('DATA_DIR', '/data')
JETONS = f'{DATA}/discord.json'
PRESENCE = E('PRESENCE_BIN', '/app/presence')
CLIENT, SECRET = E('DISCORD_CLIENT_ID', ''), E('DISCORD_CLIENT_SECRET', '')
SCOPES = 'openid sdk.social_layer_presence'
INTERVALLE = 5
VIDEOS = [b.strip() for b in E('VIDEOS', '').split(',') if b.strip()]     # bibliothèques affichées en « Regarde » ; vide = aucune
TMDB = E('TMDB_API_KEY', '')
MASQUES = {b.strip().casefold() for b in E('ETIQUETTES_MASQUEES', '').split(',') if b.strip()}
IMAGE = 'https://raw.githubusercontent.com/Dyvinia/PlexampRPC/master/Resources/PlexIcon.png'
UA = {'User-Agent': 'plex-statut/1.0'}


def log(m):
    print(time.strftime('%F %T'), m, flush=True)


def web(url, data=None, h=None):
    d = urllib.parse.urlencode(data).encode() if data else None
    with urllib.request.urlopen(urllib.request.Request(url, d, {**UA, **(h or {})}), timeout=15) as r:
        return json.load(r)


# ------------------------------------------------------------ Discord : jetons
def oauth(chemin, **data):
    h = {}
    if SECRET:
        import base64
        h['Authorization'] = 'Basic ' + base64.b64encode(f'{CLIENT}:{SECRET}'.encode()).decode()
    else:
        data['client_id'] = CLIENT                    # application « Public Client »
    return web(f'{API}/oauth2/{chemin}', data, h)


def garder(j):
    j = {k: j[k] for k in ('access_token', 'refresh_token')} | {'fin': time.time() + j['expires_in']}
    fd = os.open(JETONS + '.tmp', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(j, f)
    os.replace(JETONS + '.tmp', JETONS)
    return j


def lier():
    d = oauth('device/authorize', scope=SCOPES)
    print(f"Ouvre {d['verification_uri_complete']}\net vérifie le code : {d['user_code']}", flush=True)
    fin, pause = time.time() + d['expires_in'], d.get('interval', 5)
    while time.time() < fin:
        time.sleep(pause)
        try:
            garder(oauth('token', grant_type='urn:ietf:params:oauth:grant-type:device_code', device_code=d['device_code']))
            print('Compte Discord relié.')
            return 0
        except urllib.error.HTTPError as e:
            err = json.loads(e.read() or b'{}').get('error', '')
            if err == 'slow_down':
                pause += 5
            elif err != 'authorization_pending':
                print(f'Refusé par Discord : {err or e.code}')
                return 1
    print('Code expiré, relance la commande.')
    return 1


def jeton():
    """Jeton valide, renouvelé un jour avant la fin. SystemExit si le compte doit être relié de nouveau."""
    try:
        with open(JETONS) as f:
            j = json.load(f)
    except FileNotFoundError:
        raise SystemExit('Compte Discord non relié : lance « plex_statut.py lier ».')
    if j['fin'] - time.time() > 86400:
        return j['access_token']
    try:
        return garder(oauth('token', grant_type='refresh_token', refresh_token=j['refresh_token']))['access_token']
    except urllib.error.HTTPError as e:
        if e.code in (400, 401):
            raise SystemExit('Discord a révoqué l’accès : relance « plex_statut.py lier ».')
        raise


# ------------------------------------------------------------ Plex
def jeton_plex():
    if E('PLEX_TOKEN'):
        return E('PLEX_TOKEN')
    with open(E('PLEX_PREFERENCES', '/plex/Preferences.xml')) as f:
        return re.search(r'PlexOnlineToken="([^"]+)"', f.read())[1]


_serveur = ''


def liens(x):
    """(Plex web, Plexamp mobile), « - » si absent. Aucun jeton : il faut un compte ayant accès à la bibliothèque.

    Plex web n'a pas de page par morceau : page de l'album (comme Tautulli). Le lien Plexamp n'existe que pour les
    morceaux reconnus par Plex (guid plex://track/…) ; sans l'appli mobile, listen.plex.tv peut répondre 401.
    """
    global _serveur
    if E('LIENS', '1') != '1':
        return '-', '-'
    try:
        _serveur = _serveur or web(f'{PLEX}/identity', h={'Accept': 'application/json'})['MediaContainer']['machineIdentifier']
    except (OSError, ValueError, KeyError):
        return '-', '-'
    cle = lambda k: urllib.parse.quote(f'/library/metadata/{k}', safe='')
    album = x.get('parentRatingKey') if x.get('type', 'track') == 'track' else x.get('ratingKey')
    plex = f'https://app.plex.tv/desktop/#!/server/{_serveur}/details?key={cle(album)}' if album else '-'
    m = re.fullmatch(r'plex://track/([0-9a-f]+)', x.get('guid', ''))
    if not m or E('LIEN_PLEXAMP', '0') != '1':        # coupé : sur iPhone, Discord ouvre Safari au lieu de l'appli
        return plex, '-'
    q = {'source': _serveur, 'key': f"/library/metadata/{x.get('ratingKey')}"}
    for k in ('parentGuid', 'grandparentGuid'):
        if x.get(k, '').startswith('plex://'):
            q[k] = x[k].rsplit('/', 1)[1]
    return plex, f'https://listen.plex.tv/track/{m[1]}?{urllib.parse.urlencode(q)}'


_masques = {}


def masque(x):
    """Vrai si le film, l'épisode, sa saison ou sa série porte une étiquette masquée. Dans le doute (Plex muet) : masqué."""
    if not MASQUES:
        return False
    fiches = tuple(x[k] for k in ('ratingKey', 'parentRatingKey', 'grandparentRatingKey') if x.get(k))
    vu = _masques.get(fiches)
    if vu and time.time() - vu[0] < 60:                 # relu chaque minute : une étiquette ajoutée en cours de film compte
        return vu[1]
    try:
        l = web(f"{PLEX}/library/metadata/{','.join(fiches)}", h={'Accept': 'application/json', 'X-Plex-Token': jeton_plex()})
        l = l['MediaContainer']['Metadata']
        r = len(l) < len(set(fiches)) or any(e['tag'].casefold() in MASQUES for f in l for e in f.get('Label', []))
    except Exception as e:
        log(f'étiquettes illisibles, vidéo masquée : {type(e).__name__}')
        return True
    _masques.clear()
    _masques[fiches] = time.time(), r
    return r


def lecture():
    """Ce que regarde ou écoute le compte suivi (la vidéo passe avant la musique), ou None (rien, pause, exclu)."""
    mc = web(f'{PLEX}/status/sessions', h={'Accept': 'application/json', 'X-Plex-Token': jeton_plex()})['MediaContainer']
    musique = None
    for x in mc.get('Metadata', []):
        if x.get('User', {}).get('title', '').lower() != COMPTE.lower() \
                or x.get('Player', {}).get('state') not in ('playing', 'buffering'):
            continue
        t, bib = x.get('type'), x.get('librarySectionTitle', '')
        m = {'cle': x.get('ratingKey'), 'duree': x.get('duration', 0) / 1000, 'debut': time.time() - x.get('viewOffset', 0) / 1000}
        if t == 'track':
            musique = musique or m | {'genre': 'ecoute', 'titre': x['title'], 'album': x.get('parentTitle') or x['title'],
                                      'artiste': x.get('originalTitle') or x.get('grandparentTitle', ''), 'liens': liens(x)}
        elif t not in ('movie', 'episode') or bib not in VIDEOS or masque(x):
            continue
        elif t == 'movie':
            return m | {'genre': 'regarde', 'titre': x['title'], 'artiste': str(x.get('year') or 'Film'), 'album': x['title'],
                        'liens': liens(x), 'fiche': x.get('ratingKey')}
        else:
            serie = x.get('grandparentTitle') or x['title']
            return m | {'genre': 'regarde', 'titre': serie, 'album': serie, 'liens': liens(x), 'fiche': x.get('grandparentRatingKey'),
                        'artiste': f"S{x.get('parentIndex', 0):02d}E{x.get('index', 0):02d} · {x['title']}"}
    return musique


def simple(s):
    return re.sub(r'[\W_]+', '', re.sub(r'\s*[(\[].*?[)\]]', '', s).casefold())


_pochettes = {}


def pochette(m):
    """Pochette publique prise chez Deezer. Jamais une adresse du serveur Plex : elle contiendrait le jeton."""
    k = (m['artiste'], m['album'], m['titre'])
    if k not in _pochettes:
        url, premier = '-', m['artiste'].split(', ')[0]
        try:
            q = urllib.parse.urlencode({'q': f"{premier} {m['titre']}", 'limit': 10})
            l = [x for x in web(f'https://api.deezer.com/search/track?{q}').get('data', [])
                 if simple(x['artist']['name']) == simple(premier) and simple(x['title']) == simple(m['titre'])]
            l.sort(key=lambda x: simple(x['album']['title']) != simple(m['album']))
            url = l[0]['album']['cover_big'] if l else '-'
        except Exception as e:
            log(f'pochette : {e!r}')
            return '-'
        _pochettes[k] = url or '-'
    return _pochettes[k]


def affiche(m):
    """Affiche publique TMDb du film ou de la série, sinon l'image Plex."""
    k = ('video', m['fiche'])
    if k in _pochettes:
        return _pochettes[k]
    chemin = None
    try:
        x = web(f"{PLEX}/library/metadata/{m['fiche']}", h={'Accept': 'application/json', 'X-Plex-Token': jeton_plex()})['MediaContainer']['Metadata'][0]
        ids = dict(g['id'].split('://', 1) for g in x.get('Guid', []) if '://' in g.get('id', ''))
        hama = re.search(r'hama://tvdb\d?-(\d+)', x.get('guid', ''))
        if hama:
            ids.setdefault('tvdb', hama[1])
        genre = 'movie' if x['type'] == 'movie' else 'tv'
        q = urllib.parse.urlencode({'api_key': TMDB, 'language': 'fr-FR'})
        if TMDB and ids.get('tmdb'):
            chemin = web(f"https://api.themoviedb.org/3/{genre}/{ids['tmdb']}?{q}").get('poster_path')
        elif TMDB and ids.get('tvdb'):
            l = web(f"https://api.themoviedb.org/3/find/{ids['tvdb']}?{q}&external_source=tvdb_id").get(f'{genre}_results')
            chemin = l[0].get('poster_path') if l else None
    except Exception as e:
        log(f'affiche : {type(e).__name__}')          # jamais le détail : l'adresse contient la clé
        return IMAGE
    _pochettes[k] = f'https://image.tmdb.org/t/p/w500{chemin}' if chemin else IMAGE
    return _pochettes[k]


# ------------------------------------------------------------ boucle
def champ(s):
    s = re.sub(r'[\t\r\n]+', ' ', s).strip()[:120]
    return s if len(s) > 1 else s + '\u200b' * (2 - len(s))         # Discord : 2 caractères minimum


def commande(m):
    video = m.get('genre') == 'regarde'
    return '\t'.join(['SET', 'regarde' if video else 'ecoute', 'Plex',
                      champ(m['titre']), champ(m['artiste']), champ(m['album']), affiche(m) if video else pochette(m),
                      str(int(m['debut'])), str(int(m['debut'] + m['duree'])), *m.get('liens', ('-', '-'))])


def change(avant, m):
    """Republier ? Autre morceau, arrêt, ou déplacement. La position donnée par le téléphone a jusqu'à 10 s de retard."""
    if not avant or not m:
        return bool(avant) != bool(m)
    d = m['debut'] - avant['debut']
    return m['cle'] != avant['cle'] or d > 20 or d < -5


def boucle():
    p, avant, tok, essai = None, None, None, 0
    while True:
        t = jeton()
        if p is None or p.poll() is not None:
            if p is not None:
                essai = min(essai + 1, 6)
                log(f'programme Discord arrêté (code {p.returncode}), relance dans {10 * essai} s')
                time.sleep(10 * essai)
            p, avant, tok = subprocess.Popen([PRESENCE], stdin=subprocess.PIPE, text=True, bufsize=1), None, None
        try:
            if t != tok:
                p.stdin.write(f'TOKEN\t{t}\n')
                tok = t
            m = lecture()
            if change(avant, m):
                p.stdin.write((commande(m) if m else 'CLEAR') + '\n')
                log(f"{m['artiste']} — {m['titre']}" if m else 'plus rien')
                avant = m
        except BrokenPipeError:
            continue
        except (OSError, ValueError, KeyError) as e:
            log(f'Plex injoignable : {type(e).__name__}')
        time.sleep(INTERVALLE)


if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else ''
    if not COMPTE and mode != 'lier':
        sys.exit('PLEX_USER manquant : nom du compte Plex à suivre.')
    if mode == 'voir':
        m = lecture()
        print(commande(m).replace('\t', ' | ') if m else 'Rien à afficher pour ce compte.')
        sys.exit()
    if not CLIENT.isdigit():
        sys.exit('DISCORD_CLIENT_ID manquant.')
    sys.exit(lier() if mode == 'lier' else boucle())
