#!/usr/bin/env python3
"""Musique jouée par UN compte Plex, quel que soit l'appareil (Plexamp iOS compris) → statut Discord.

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
    album = x.get('parentRatingKey')
    plex = f'https://app.plex.tv/desktop/#!/server/{_serveur}/details?key={cle(album)}' if album else '-'
    m = re.fullmatch(r'plex://track/([0-9a-f]+)', x.get('guid', ''))
    if not m or E('LIEN_PLEXAMP', '0') != '1':        # coupé : sur iPhone, Discord ouvre Safari au lieu de l'appli
        return plex, '-'
    q = {'source': _serveur, 'key': f"/library/metadata/{x.get('ratingKey')}"}
    for k in ('parentGuid', 'grandparentGuid'):
        if x.get(k, '').startswith('plex://'):
            q[k] = x[k].rsplit('/', 1)[1]
    return plex, f'https://listen.plex.tv/track/{m[1]}?{urllib.parse.urlencode(q)}'


def lecture():
    """Morceau en cours du compte suivi, ou None (rien, pause, autre média)."""
    mc = web(f'{PLEX}/status/sessions', h={'Accept': 'application/json', 'X-Plex-Token': jeton_plex()})['MediaContainer']
    for x in mc.get('Metadata', []):
        if x.get('type') == 'track' and x.get('User', {}).get('title', '').lower() == COMPTE.lower() \
                and x.get('Player', {}).get('state') == 'playing':
            return {'cle': x.get('ratingKey'), 'titre': x['title'], 'album': x.get('parentTitle') or x['title'],
                    'artiste': x.get('originalTitle') or x.get('grandparentTitle', ''),
                    'liens': liens(x), 'duree': x.get('duration', 0) / 1000, 'debut': time.time() - x.get('viewOffset', 0) / 1000}
    return None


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


# ------------------------------------------------------------ boucle
def champ(s):
    s = re.sub(r'[\t\r\n]+', ' ', s).strip()[:120]
    return s if len(s) > 1 else s + '\u200b' * (2 - len(s))         # Discord : 2 caractères minimum


def commande(m):
    return '\t'.join(['SET', champ(m['titre']), champ(m['artiste']), champ(m['album']), pochette(m),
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
                log(f"{m['artiste']} — {m['titre']}" if m else 'plus de musique')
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
        print(commande(m).replace('\t', ' | ') if m else 'Aucune musique en cours pour ce compte.')
        sys.exit()
    if not CLIENT.isdigit():
        sys.exit('DISCORD_CLIENT_ID manquant.')
    sys.exit(lier() if mode == 'lier' else boucle())
