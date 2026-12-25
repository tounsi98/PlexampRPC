#!/usr/bin/env python3
"""Musique (et vidéos, si VIDEOS est réglé) de comptes Plex, quel que soit l'appareil (Plexamp iOS compris) → statut Discord.

  plex_statut.py lier    relie le compte Discord de PLEX_USER (code à saisir sur discord.com/activate), une seule fois
  plex_statut.py         tourne en continu
  plex_statut.py voir    affiche ce qui serait publié, sans Discord

Réglages par variables d'environnement : voir README.md.
"""
import glob
import json
import os
import re
import signal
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
JETONS = f'{DATA}/discord.json'          # écrit par « lier », rangé dans COMPTES au démarrage
COMPTES = f'{DATA}/comptes'              # <identifiant Discord>.json : jetons, compte Plex, réglages
ECHANGE = E('ECHANGE_DIR', '')           # demandes/ et reponses/ : d'autres personnes s'inscrivent (bot Discord) ; vide = désactivé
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


def ecrire(chemin, j):
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    fd = os.open(chemin + '.tmp', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(j, f)
    os.replace(chemin + '.tmp', chemin)
    return j


def garder(j, chemin=JETONS, **plus):
    return ecrire(chemin, plus | {k: j[k] for k in ('access_token', 'refresh_token')} | {'fin': time.time() + j['expires_in']})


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


def qui(jeton_discord):
    """Identifiant du compte Discord qui a donné l'accès."""
    return web(f'{API}/oauth2/userinfo', h={'Authorization': f'Bearer {jeton_discord}'})['sub']


def revoquer(j):
    try:
        urllib.request.urlopen(urllib.request.Request(f'{API}/oauth2/token/revoke', urllib.parse.urlencode(
            {'client_id': CLIENT, 'token': j['refresh_token'], 'token_type_hint': 'refresh_token'}).encode(), UA), timeout=15).close()
        return True
    except (OSError, KeyError) as e:
        log(f'révocation : {type(e).__name__}')
        return False


def jeton(chemin=JETONS):
    """Jeton valide, renouvelé un jour avant la fin. SystemExit si le compte doit être relié de nouveau."""
    try:
        with open(chemin) as f:
            j = json.load(f)
    except FileNotFoundError:
        raise SystemExit('Compte Discord non relié : lance « plex_statut.py lier ».')
    if j['fin'] - time.time() > 86400:
        return j['access_token']
    try:
        return garder(oauth('token', grant_type='refresh_token', refresh_token=j['refresh_token']), chemin, **{
            k: j[k] for k in ('id', 'nom', 'videos') if k in j})['access_token']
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
    if len(_masques) > 200:
        _masques.clear()
    _masques[fiches] = time.time(), r
    return r


def sessions():
    return web(f'{PLEX}/status/sessions', h={'Accept': 'application/json', 'X-Plex-Token': jeton_plex()})['MediaContainer'].get('Metadata', [])


def sien(x, compte):
    """L'identifiant Plex fait foi : le nom affiché dans les lectures n'est pas toujours celui du compte."""
    u = x.get('User', {})
    return str(u.get('id')) == str(compte['id']) if compte.get('id') else u.get('title', '').lower() == compte['nom'].lower()


def lecture(compte=None, en_cours=None):
    """Ce que regarde ou écoute ce compte (la vidéo passe avant la musique), ou None (rien, pause, exclu)."""
    compte = compte or {'nom': COMPTE}
    musique = None
    for x in sessions() if en_cours is None else en_cours:
        if not sien(x, compte) \
                or x.get('Player', {}).get('state') not in ('playing', 'buffering'):
            continue
        t, bib = x.get('type'), x.get('librarySectionTitle', '')
        m = {'cle': x.get('ratingKey'), 'duree': x.get('duration', 0) / 1000, 'debut': time.time() - x.get('viewOffset', 0) / 1000}
        if t == 'track':
            musique = musique or m | {'genre': 'ecoute', 'titre': x['title'], 'album': x.get('parentTitle') or x['title'],
                                      'artiste': x.get('originalTitle') or x.get('grandparentTitle', ''), 'liens': liens(x)}
        elif t not in ('movie', 'episode') or not compte.get('videos', True) or bib not in VIDEOS or masque(x):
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


class Publieur:
    """Le statut d'une personne : un programme Discord par compte."""

    def __init__(self, chemin):
        self.chemin, self.p, self.avant, self.tok, self.essai, self.reprise = chemin, None, None, None, 0, 0
        self.court = os.path.basename(chemin)[-9:-5]                   # fin de l'identifiant, pour le journal

    def tour(self, en_cours):
        if time.time() < self.reprise:
            return
        t = jeton(self.chemin)
        with open(self.chemin) as f:
            compte = json.load(f)
        if self.p is None or self.p.poll() is not None:
            if self.p is not None:
                self.essai, code, self.p = min(self.essai + 1, 6), self.p.returncode, None
                self.reprise = time.time() + 10 * self.essai
                log(f'…{self.court} : programme Discord arrêté (code {code}), relance dans {10 * self.essai} s')
                return
            self.p, self.avant, self.tok = subprocess.Popen([PRESENCE], stdin=subprocess.PIPE, text=True, bufsize=1), None, None
        try:
            if t != self.tok:
                self.p.stdin.write(f'TOKEN\t{t}\n')
                self.tok = t
            m = lecture(compte, en_cours)
            if change(self.avant, m):
                self.p.stdin.write((commande(m) if m else 'CLEAR') + '\n')
                log(f"…{self.court} : {m['genre'] if m else 'plus rien'}")          # pas le titre : c'est la vie privée des autres
                self.avant = m
        except BrokenPipeError:
            pass

    def arreter(self):
        """Fermer l'entrée efface le statut (presence.cpp)."""
        if self.p is None:
            return
        try:
            self.p.stdin.close()
            self.p.wait(5)
        except (OSError, subprocess.TimeoutExpired):
            self.p.kill()
            self.p.wait()
        self.p = None


# ------------------------------------------------------------ inscriptions demandées par le bot
_attente = {}


def repondre(ident, demande, etat, **k):
    ecrire(f'{ECHANGE}/reponses/{ident}.json', {'demande': demande, 'etat': etat, 't': time.time()} | k)


def inscriptions(publieurs):
    """demandes/<identifiant Discord>.json : {"demande", "action": "activer|desactiver", "id", "nom", "videos"}."""
    for f in glob.glob(f'{ECHANGE}/demandes/*.json'):
        ident = os.path.basename(f)[:-5]
        try:
            with open(f) as h:
                d = json.load(h)
        except (OSError, ValueError):
            d = {}
        os.remove(f)
        if not ident.isdigit() or not d.get('demande'):
            continue
        chemin = f'{COMPTES}/{ident}.json'
        try:
            with open(chemin) as h:
                compte = json.load(h)
        except (OSError, ValueError):
            compte = None
        try:
            if d.get('action') == 'desactiver':
                _attente.pop(ident, None)
                if ident in publieurs:
                    publieurs.pop(ident).arreter()
                if compte:
                    os.remove(chemin)
                repondre(ident, d['demande'], 'retire' if compte else 'absent', revoque=bool(compte) and revoquer(compte))
            elif d.get('action') == 'activer' and d.get('id'):
                reglages = {'id': str(d['id']), 'nom': str(d.get('nom', '')), 'videos': bool(d.get('videos'))}
                if compte:
                    ecrire(chemin, compte | reglages)
                    repondre(ident, d['demande'], 'relie')
                    continue
                a = oauth('device/authorize', scope=SCOPES)
                _attente[ident] = {'d': d['demande'], 'code': a['device_code'], 'pause': a.get('interval', 5), 'reglages': reglages,
                                   'prochain': time.time() + a.get('interval', 5), 'fin': time.time() + a['expires_in']}
                repondre(ident, d['demande'], 'code', url=a['verification_uri_complete'], code=a['user_code'], fin=time.time() + a['expires_in'])
        except (OSError, ValueError, KeyError) as e:
            log(f'inscription …{ident[-4:]} : {type(e).__name__}')
            repondre(ident, d['demande'], 'erreur')
    for ident, a in list(_attente.items()):
        if time.time() > a['fin']:
            del _attente[ident]
            repondre(ident, a['d'], 'expire')
        elif time.time() >= a['prochain']:
            a['prochain'] = time.time() + a['pause']
            try:
                j = oauth('token', grant_type='urn:ietf:params:oauth:grant-type:device_code', device_code=a['code'])
            except urllib.error.HTTPError as e:
                try:
                    err = json.loads(e.read() or b'{}').get('error', '')
                except ValueError:
                    err = ''
                if err == 'slow_down':
                    a['pause'] += 5
                elif err != 'authorization_pending' and e.code < 500 and e.code != 429:
                    del _attente[ident]
                    repondre(ident, a['d'], 'refuse')
                continue
            except OSError:
                continue
            del _attente[ident]
            try:
                bon = qui(j['access_token']) == ident                   # sinon le statut irait sur le profil de quelqu'un d'autre
            except (OSError, ValueError, KeyError):
                revoquer(j)
                repondre(ident, a['d'], 'erreur')
                continue
            if bon:
                garder(j, f'{COMPTES}/{ident}.json', **a['reglages'])
                log(f'…{ident[-4:]} : compte relié')
            else:
                revoquer(j)
            repondre(ident, a['d'], 'relie' if bon else 'autre_compte')


def ranger():
    """Compte relié par « lier » → COMPTES, comme les autres."""
    if not os.path.exists(JETONS) or not COMPTE:
        return
    t = jeton()
    with open(JETONS) as f:
        j = json.load(f)
    ecrire(f'{COMPTES}/{qui(t)}.json', j | {'nom': COMPTE, 'videos': True})
    os.remove(JETONS)
    log('compte principal rangé avec les autres')


def boucle():
    publieurs, plex_ko = {}, False
    os.makedirs(COMPTES, exist_ok=True)
    if ECHANGE:
        for d in ('demandes', 'reponses'):
            os.makedirs(f'{ECHANGE}/{d}', exist_ok=True)
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    try:
        while True:
            try:
                ranger()
            except OSError as e:
                log(f'Discord injoignable : {type(e).__name__}')
            if ECHANGE:
                inscriptions(publieurs)
            relies = {os.path.basename(f)[:-5]: f for f in glob.glob(f'{COMPTES}/*.json')}
            for i in set(publieurs) - set(relies):
                publieurs.pop(i).arreter()
            try:
                en_cours, plex_ko = sessions(), False
            except (OSError, ValueError, KeyError) as e:
                if not plex_ko:
                    log(f'Plex injoignable : {type(e).__name__}')
                en_cours, plex_ko = None, True
            for i, f in relies.items():
                p = publieurs.setdefault(i, Publieur(f))
                try:
                    if en_cours is not None:
                        p.tour(en_cours)
                except SystemExit:                                      # accès retiré par la personne dans Discord
                    log(f'…{i[-4:]} : accès retiré, compte oublié')
                    publieurs.pop(i).arreter()
                    os.remove(f)
                except (OSError, ValueError, KeyError) as e:
                    log(f'…{i[-4:]} : {type(e).__name__}')
            time.sleep(INTERVALLE)
    finally:
        for p in publieurs.values():
            p.arreter()


if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else ''
    if not COMPTE and (mode == 'voir' or not ECHANGE and mode != 'lier'):
        sys.exit('PLEX_USER manquant : nom du compte Plex à suivre.')
    if mode == 'voir':
        m = lecture()
        print(commande(m).replace('\t', ' | ') if m else 'Rien à afficher pour ce compte.')
        sys.exit()
    if not CLIENT.isdigit():
        sys.exit('DISCORD_CLIENT_ID manquant.')
    sys.exit(lier() if mode == 'lier' else boucle())
