import io, json, os, stat, sys, tempfile, time, unittest, urllib.error
T = tempfile.mkdtemp()
os.environ.update(PLEX_USER='Moi', DATA_DIR=T, DISCORD_CLIENT_ID='1', PLEX_TOKEN='x', PRESENCE_BIN=f'{T}/faux')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import plex_statut as S


def piste(u='Moi', etat='playing', typ='track', **k):
    return dict({'type': typ, 'ratingKey': '5', 'title': 'T', 'grandparentTitle': 'A', 'parentTitle': 'Alb', 'duration': 200000,
                 'viewOffset': 50000, 'User': {'title': u}, 'Player': {'state': etat}}, **k)


class Tests(unittest.TestCase):
    def setUp(s):
        s.web = S.web
    def tearDown(s):
        S.web = s.web
    def lit(s, *l):
        S.web = lambda *a, **k: {'MediaContainer': {'Metadata': list(l)}}
        return S.lecture()
    def test_filtre(s):
        s.assertIsNone(s.lit(piste(u='Autre'), piste(etat='paused'), piste(typ='movie')))
        m = s.lit(piste(u='Autre'), piste(originalTitle='X, Y'))
        s.assertEqual(m['artiste'], 'X, Y')
        s.assertAlmostEqual(time.time() - m['debut'], 50, delta=1)
    def test_liens(s):
        S._serveur = ''
        S.web = lambda *a, **k: {'MediaContainer': {'machineIdentifier': 'SRV'}}
        x = {'ratingKey': '5', 'parentRatingKey': '4', 'guid': 'plex://track/ab12', 'parentGuid': 'plex://album/c3', 'grandparentGuid': 'local://9'}
        s.assertEqual(S.liens(x)[1], '-')
        os.environ['LIEN_PLEXAMP'] = '1'
        s.addCleanup(os.environ.pop, 'LIEN_PLEXAMP')
        p, a = S.liens(x)
        s.assertEqual(p, 'https://app.plex.tv/desktop/#!/server/SRV/details?key=%2Flibrary%2Fmetadata%2F4')
        s.assertEqual(a, 'https://listen.plex.tv/track/ab12?source=SRV&key=%2Flibrary%2Fmetadata%2F5&parentGuid=c3')
        s.assertEqual(S.liens(dict(x, guid='local://5')), (p, '-'))
        s.assertNotIn('oken', p + a)
    def test_video(s):
        film = piste(typ='movie', title='Film', year=1999, librarySectionTitle='Films', ratingKey='7')
        ep = piste(typ='episode', title='Ép', grandparentTitle='Série', parentIndex=2, index=5, librarySectionTitle='Reacts', grandparentRatingKey='8')
        s.assertIsNone(s.lit(film, ep))                              # désactivé par défaut
        S.VIDEOS = ['Films', 'Séries']
        s.addCleanup(setattr, S, 'VIDEOS', [])
        s.assertIsNone(s.lit(ep))                                    # bibliothèque exclue
        s.assertEqual(s.lit(piste(), film)['artiste'], '1999')       # la vidéo passe avant la musique
        m = s.lit(dict(ep, librarySectionTitle='Séries'))
        s.assertEqual((m['titre'], m['artiste'], m['fiche']), ('Série', 'S02E05 · Ép', '8'))
        S.TMDB = 'k'
        def web(u, *a, **k):
            if 'themoviedb' in u: return {'tv_results': [{'poster_path': '/p.jpg'}]}
            return {'MediaContainer': {'Metadata': [{'type': 'show', 'guid': 'com.plexapp.agents.hama://tvdb-72454?lang=fr'}]}}
        S.web = web
        c = S.commande(m).split('\t')
        s.assertEqual(c[1:5] + [c[6]], ['regarde', 'Plex', 'Série', 'S02E05 · Ép', 'https://image.tmdb.org/t/p/w500/p.jpg'])
    def test_masque(s):
        S.VIDEOS, S.MASQUES = ['Séries'], {'tqt', 'famille'}
        s.addCleanup(setattr, S, 'VIDEOS', [])
        s.addCleanup(setattr, S, 'MASQUES', set())
        ep = piste(typ='episode', librarySectionTitle='Séries', parentRatingKey='6', grandparentRatingKey='8', index=1, parentIndex=1)
        def cas(fiches, *autres):
            S._masques.clear()
            def web(u, *a, **k):
                if 'sessions' in u: return {'MediaContainer': {'Metadata': [ep, *autres]}}
                if 'metadata/5,6,8' in u:
                    if fiches is None: raise OSError
                    return {'MediaContainer': {'Metadata': fiches}}
                return {'MediaContainer': {'machineIdentifier': 'S'}}
            S.web = web
            return S.lecture()
        s.assertIsNotNone(cas([{}, {}, {'Label': [{'tag': 'Overlay'}]}]))
        s.assertIsNone(cas([{}, {}, {'Label': [{'tag': 'Overlay'}, {'tag': 'Tqt'}]}]))
        s.assertIsNone(cas([{'Label': [{'tag': 'FAMILLE'}]}, {}, {}]))
        s.assertIsNone(cas(None))                                    # Plex muet : masqué
        s.assertIsNone(cas([{}]))                                    # réponse incomplète : masqué
        s.assertEqual(cas([{}, {}, {'Label': [{'tag': 'tqt'}]}], piste())['genre'], 'ecoute')
    def test_change(s):
        a = {'cle': '1', 'debut': 1000}
        for b, v in ((None, True), (dict(a, debut=1010), False), (dict(a, debut=1030), True), (dict(a, debut=990), True), (dict(a, cle='2'), True)):
            s.assertEqual(S.change(a, b), v)
        s.assertFalse(S.change(None, None))
    def test_commande(s):
        S.web = lambda *a, **k: {'data': [{'artist': {'name': 'A'}, 'title': 'Q', 'album': {'title': 'Autre', 'cover_big': 'u1'}},
                                          {'artist': {'name': 'A'}, 'title': 'Q (Live)', 'album': {'title': 'Alb\tum', 'cover_big': 'u2'}}]}
        c = S.commande({'titre': 'Q', 'artiste': 'A, B', 'album': 'Alb\tum', 'debut': 10, 'duree': 5}).split('\t')
        s.assertEqual((len(c), len(c[3]), c[5], c[6], c[7], c[8]), (11, 2, 'Alb um', 'u2', '10', '15'))
    def test_jetons(s):
        S.garder({'access_token': 'a', 'refresh_token': 'r', 'expires_in': 999999})
        s.assertEqual(stat.S_IMODE(os.stat(S.JETONS).st_mode), 0o600)
        s.assertEqual(S.jeton(), 'a')
        S.garder({'access_token': 'a', 'refresh_token': 'r', 'expires_in': 5})
        S.web = lambda *a, **k: {'access_token': 'b', 'refresh_token': 'r2', 'expires_in': 999999}
        s.assertEqual(S.jeton(), 'b')
        S.garder({'access_token': 'a', 'refresh_token': 'r', 'expires_in': 5})
        def ko(*a, **k): raise urllib.error.HTTPError('u', 400, 'x', {}, io.BytesIO(b'{}'))
        S.web = ko
        s.assertRaises(SystemExit, S.jeton)
    def test_comptes(s):
        l = [piste(u='Pseudo', User={'title': 'Prénom Nom', 'id': '42'}), piste(u='Moi', User={'title': 'Moi', 'id': '1'}, title='M')]
        S.web = lambda *a, **k: {'MediaContainer': {'machineIdentifier': 'S'}}
        s.assertEqual(S.lecture({'id': '42', 'nom': 'Pseudo'}, l)['titre'], 'T')
        s.assertIsNone(S.lecture({'id': '43', 'nom': 'Prénom Nom'}, l))         # l'identifiant fait foi
        s.assertEqual(S.lecture({'nom': 'moi'}, l)['titre'], 'M')
        S.VIDEOS = ['Films']
        s.addCleanup(setattr, S, 'VIDEOS', [])
        f = [piste(typ='movie', librarySectionTitle='Films', User={'id': '42'})]
        s.assertIsNone(S.lecture({'id': '42', 'nom': 'x', 'videos': False}, f))
        s.assertIsNotNone(S.lecture({'id': '42', 'nom': 'x', 'videos': True}, f))
    def boucle(s, lectures):
        with open(S.PRESENCE, 'w') as f: f.write(f'#!/bin/sh\ncat >> {T}/recu$$\n')
        os.chmod(S.PRESENCE, 0o755)
        suite, anc = iter(lectures), (S.sessions, S.pochette, S.INTERVALLE)
        S.sessions, S.pochette, S.INTERVALLE = lambda: next(suite), lambda m: '-', .05
        try: s.assertRaises(StopIteration, S.boucle)
        finally: S.sessions, S.pochette, S.INTERVALLE = anc
        return sorted([[l.split('\t')[0] for l in open(f'{T}/{n}')] for n in os.listdir(T) if n.startswith('recu')])
    def test_boucle(s):
        S.web = lambda *a, **k: {'sub': '777', 'MediaContainer': {'machineIdentifier': 'S'}}
        S.garder({'access_token': 'JET', 'refresh_token': 'r', 'expires_in': 999999})
        S.garder({'access_token': 'J2', 'refresh_token': 'r', 'expires_in': 999999}, f'{S.COMPTES}/888.json', id='42', nom='b', videos=True)
        a, b = piste(User={'title': 'Moi', 'id': '1'}), piste(User={'title': 'zz', 'id': '42'})
        r = s.boucle([[], [a], [a], [a, b], []])
        s.assertEqual([[c.strip() for c in x] for x in r], [['TOKEN', 'SET', 'CLEAR']] * 2)
        s.assertFalse(os.path.exists(S.JETONS))
        s.assertEqual(sorted(os.listdir(S.COMPTES)), ['777.json', '888.json'])
    def test_inscriptions(s):
        S.ECHANGE = f'{T}/ech'
        s.addCleanup(setattr, S, 'ECHANGE', '')
        lu = lambda i: json.load(open(f'{S.ECHANGE}/reponses/{i}.json'))['etat']
        def demande(i, **k):
            S.ecrire(f'{S.ECHANGE}/demandes/{i}.json', {'demande': 'n1', 'id': 42, 'nom': 'x', 'videos': True} | k); S.inscriptions({})
        rev, etat = [], ['authorization_pending']
        def web(u, data=None, h=None):
            if 'device/authorize' in u: return {'device_code': 'd', 'user_code': 'ABCD', 'verification_uri_complete': 'https://x', 'expires_in': 600, 'interval': 0}
            if 'userinfo' in u: return {'sub': '500'}
            if etat[0]: raise urllib.error.HTTPError('u', 400, 'x', {}, io.BytesIO(json.dumps({'error': etat[0]}).encode()))
            return {'access_token': 'a', 'refresh_token': 'r', 'expires_in': 999999}
        S.web, anc = web, S.revoquer
        S.revoquer = lambda j: rev.append(j) or True
        s.addCleanup(setattr, S, 'revoquer', anc)
        demande('500', action='activer'); s.assertEqual(lu('500'), 'code')
        etat[0] = ''; S.inscriptions({}); s.assertEqual(lu('500'), 'relie')
        c = json.load(open(f'{S.COMPTES}/500.json')); s.assertEqual((c['id'], c['videos']), ('42', True))
        demande('500', action='activer', videos=False); s.assertEqual(lu('500'), 'relie')
        c = json.load(open(f'{S.COMPTES}/500.json')); s.assertEqual((c['access_token'], c['videos']), ('a', False))
        demande('501', action='activer'); S.inscriptions({}); s.assertEqual(lu('501'), 'autre_compte')
        s.assertFalse(os.path.exists(f'{S.COMPTES}/501.json')); s.assertEqual(len(rev), 1)
        etat[0] = 'access_denied'; demande('502', action='activer'); s.assertEqual(lu('502'), 'refuse')
        demande('500', action='desactiver'); s.assertEqual(lu('500'), 'retire'); s.assertFalse(os.path.exists(f'{S.COMPTES}/500.json'))
        demande('500', action='desactiver'); s.assertEqual(lu('500'), 'absent')
        s.assertEqual(os.listdir(f'{S.ECHANGE}/demandes'), [])


unittest.main()
