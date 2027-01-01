"""Sauvegarde de l'application (.kbak) : format de la norme octet pour octet (relu par une lecture indépendante),
aller-retour complet de l'état, refus (phrase, appli, version, altération, troncature), identité réseau gardée,
planification, rétention, API (session, CSRF, mot de passe exigé pour restaurer)."""
import base64
import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import datetime as dt

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from conftest import H, compte, ouvre
from kvcp import __version__, administration, appbackup as ab, cli, config, crypto, store

PHRASE = 'phrase de passe de test 2026'


def _vider():
    administration.fermer()
    for d in (config.ETC, config.VAR):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
    store._local.__dict__.clear()
    crypto._cle = None


def _peupler(nom='kvcp-01a', adresse='192.0.2.40'):
    """État représentatif : système kstore (jeton chiffré), vCenter, BMC, politique, audit, compte admin, TLS."""
    store.x('INSERT INTO systeme(id, nom, adresse, port, empreinte, jeton) VALUES(?,?,?,?,?,?)',
            ('s1', nom, '192.0.2.11', 443, 'AA:BB', crypto.chiffrer('jeton-secret', 's1')))
    store.x('INSERT INTO vcenter(guid, hote, port, empreinte, nom) VALUES(?,?,?,?,?)',
            ('g1', 'vcenter.exemple.local', 443, 'CC:DD', 'VC'))
    store.x('INSERT INTO bmc(id, adresse, port, empreinte, identifiants) VALUES(?,?,?,?,?)',
            ('b1', '192.0.2.50', 443, 'EE:FF', crypto.chiffrer('{"u":"root","p":"x"}', 'b1')))
    store.x("INSERT INTO politique(id, systeme, datastore, frequence, retention) VALUES('p1','s1','ds1','jour',7)")
    store.audit('admin', 'essai', 'objet')
    compte('mot-de-passe-admin-1')
    cli.certificat(adresse, [])
    config.ecrire_reglages({'adresse': adresse, 'port': 443})
    os.makedirs(config.OVA_CACHE, exist_ok=True)
    with open(os.path.join(config.OVA_CACHE, 'gros.ova'), 'wb') as f:
        f.write(b'x' * 1000)


def _empreinte_etat() -> dict:
    out = {}
    for racine, exclu in ((config.VAR, ab._exclu_var), (config.ETC, ab._exclu_etc)):
        for rel in ab._fichiers(racine, exclu):
            with open(os.path.join(racine, rel), 'rb') as f:
                out[racine + '/' + rel] = hashlib.sha256(f.read()).hexdigest()
    # base : tout sauf les traces de la restauration elle-même (journal d'audit et son ancre, compte rendu, sessions fermées)
    traces = ('appbackup.restauration', 'INTO "socle_audit"', "VALUES('session_gen'", "VALUES('audit_ancre'", 'sqlite_sequence')
    out['db'] = '\n'.join(sorted(x for x in store.conn().iterdump() if not any(s in x for s in traces)))
    return out


@pytest.fixture(autouse=True)
def propre():
    _vider()
    yield
    _vider()


# ------------------------------------------------------------------------------------------------- format

def lecture_independante(data: bytes, phrase: str) -> tuple[dict, list]:
    """Lecture écrite d'après le texte de la norme seulement (pas les fonctions du module)."""
    assert data[:6] == b'KBAK1\n'
    fin = data.index(b'\n', 6)
    ligne = data[6:fin]
    h = json.loads(ligne)
    k = h['kdf']
    cle = hashlib.scrypt(phrase.encode('utf-8'), salt=base64.b64decode(k['salt']), n=2 ** k['log_n'], r=k['r'],
                         p=k['p'], maxmem=320 << 20, dklen=32)   # ksocle 0.5.0 : N=2^18 (256 Mio)
    zst = AESGCM(cle).decrypt(base64.b64decode(h['cipher']['nonce']), data[fin + 1:], ligne)
    assert hashlib.sha256(zst).hexdigest() == h['sha256']
    brut = subprocess.run(['zstd', '-d', '-c', '-q'], input=zst, capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(brut)) as t:
        membres = [(m.name, t.extractfile(m).read()) for m in t]
    return h, membres


def test_format_norme_octet_pour_octet():
    _peupler()
    administration.courante().acces.ecrire_secret('oidc-secret', 'secret-oidc')
    quand = dt.datetime(2026, 12, 26, 10, 0, 0).astimezone()
    data = ab.creer(ab.elements_etat(), PHRASE, host='kvcp-01a', quand=quand)
    h, membres = lecture_independante(data, PHRASE)
    assert list(h) == ['format', 'generation', 'app', 'version', 'created', 'host', 'sha256', 'kdf', 'cipher']
    assert h['format'] == 1 and h['app'] == 'kstore-vcenter' and h['version'] == __version__
    assert h['created'] == quand.isoformat(timespec='seconds') and h['host'] == 'kvcp-01a'
    assert list(h['kdf']) == ['name', 'log_n', 'r', 'p', 'salt']
    assert (h['kdf']['name'], h['kdf']['log_n'], h['kdf']['r'], h['kdf']['p']) == ('scrypt', 18, 8, 1)   # ksocle 0.5.0 (N=2^15 encore lu)
    assert len(base64.b64decode(h['kdf']['salt'])) == 16
    assert h['cipher']['name'] == 'AES-256-GCM' and len(base64.b64decode(h['cipher']['nonce'])) == 12
    assert b'\n' not in data[6:data.index(b'\n', 6)]
    assert membres[0][0] == 'manifest.json'
    m = json.loads(membres[0][1])
    assert list(m) == ['app', 'version', 'created', 'host', 'files']
    assert {k: m[k] for k in ('app', 'version', 'created', 'host')} == {k: h[k] for k in ('app', 'version', 'created', 'host')}
    assert [f['path'] for f in m['files']] == [n for n, _ in membres[1:]]
    for (n, d), f in zip(membres[1:], m['files']):
        assert n.startswith('data/') and f['size'] == len(d) and f['sha256'] == hashlib.sha256(d).hexdigest()
    noms = {n for n, _ in membres}
    assert {'data/var/kvcp.sqlite', 'data/var/cle-donnees', 'data/var/secrets/oidc-secret', 'data/etc/reglages.json',
            'data/etc/tls/serveur.crt', 'data/etc/tls/serveur.key', 'data/kvcp/resume.json'} <= noms
    assert not any(n.startswith(('data/var/ova', 'data/var/appbackup')) or n == 'data/var/secrets/session.key' for n in noms)


def test_lecture_fichier_ecrit_selon_la_norme_par_un_tiers():
    """Fichier fabriqué ici à la main d'après la norme (autre écrivain) : relu par le module."""
    m = json.dumps({'app': 'kstore-vcenter', 'version': '1.0.0', 'created': '2026-12-26T10:00:00+01:00',
                    'host': 'autre', 'files': [{'path': 'data/x', 'size': 3,
                                                'sha256': hashlib.sha256(b'abc').hexdigest()}]}).encode()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w') as t:
        for n, d in (('manifest.json', m), ('data/x', b'abc')):
            ti = tarfile.TarInfo(n)
            ti.size = len(d)
            t.addfile(ti, io.BytesIO(d))
    zst = subprocess.run(['zstd', '-q', '-c'], input=buf.getvalue(), capture_output=True, check=True).stdout
    sel, nonce = os.urandom(16), os.urandom(12)
    ligne = json.dumps({'format': 1, 'app': 'kstore-vcenter', 'version': '1.0.0',
                        'created': '2026-12-26T10:00:00+01:00', 'host': 'autre',
                        'sha256': hashlib.sha256(zst).hexdigest(),
                        'kdf': {'name': 'scrypt', 'log_n': 15, 'r': 8, 'p': 1, 'salt': base64.b64encode(sel).decode()},
                        'cipher': {'name': 'AES-256-GCM', 'nonce': base64.b64encode(nonce).decode()}}).encode()
    cle = hashlib.scrypt(PHRASE.encode(), salt=sel, n=2 ** 15, r=8, p=1, maxmem=128 << 20, dklen=32)
    data = b'KBAK1\n' + ligne + b'\n' + AESGCM(cle).encrypt(nonce, zst, ligne)
    o = ab.ouvrir(data, PHRASE)
    assert o['elements'] == {'data/x': b'abc'} and o['entete']['host'] == 'autre'


def test_refus():
    _peupler()
    data = ab.creer(ab.elements_etat(), PHRASE)
    with pytest.raises(ab.ErreurSauvegarde) as e:
        ab.ouvrir(data, 'mauvaise phrase de passe')
    assert e.value.code == 'phrase'
    # en-tête modifié (AAD) : refusé même avec la bonne phrase
    fin = data.index(b'\n', 6)
    h = json.loads(data[6:fin])
    h['host'] = 'falsifie'
    faux = b'KBAK1\n' + json.dumps(h, separators=(',', ':')).encode() + data[fin:]
    with pytest.raises(ab.ErreurSauvegarde) as e:
        ab.ouvrir(faux, PHRASE)
    assert e.value.code == 'phrase'
    with pytest.raises(ab.ErreurSauvegarde) as e:
        ab.ouvrir(data[:-5], PHRASE)
    assert e.value.code == 'phrase'
    altere = bytearray(data)
    altere[-40] ^= 1
    with pytest.raises(ab.ErreurSauvegarde):
        ab.ouvrir(bytes(altere), PHRASE)
    with pytest.raises(ab.ErreurSauvegarde) as e:
        ab.ouvrir(b'PK\x03\x04', PHRASE)
    assert e.value.code == 'magic'
    with pytest.raises(ab.ErreurSauvegarde) as e:
        ab.ouvrir(ab.creer(ab.elements_etat(), PHRASE, version='99.0.0'), PHRASE)
    assert e.value.code == 'version' and '99.0.0' in e.value.message('en')
    with pytest.raises(ab.ErreurSauvegarde) as e:
        ab.ouvrir(ab.creer(ab.elements_etat(), PHRASE, app='kbmc'), PHRASE)
    assert e.value.code == 'appli'
    with pytest.raises(ab.ErreurSauvegarde) as e:
        ab.creer([], 'court')
    assert e.value.code == 'phrase_courte'


# ------------------------------------------------------------------------------------------------- aller-retour

def test_aller_retour_etat_complet():
    _peupler()
    ab.enregistrer_reglages({'reglages': {'actif': True, 'heure': '02:00', 'destination': {
        'type': 'smb', 'hote': 'nas.exemple.local', 'partage': 'sauvegardes', 'utilisateur': 'svc'}},
        'phrase': PHRASE, 'mot_de_passe': 'mdp-nas'}, 'essai')
    attendu = _empreinte_etat()
    p = ab.creer_local(PHRASE)
    nom = 'local/' + os.path.basename(p)
    # l'état change complètement après la sauvegarde
    store.x('DELETE FROM systeme')
    store.x('DELETE FROM bmc')
    store.x("INSERT INTO systeme(id, nom, adresse, port, empreinte, jeton) VALUES('s9','autre','192.0.2.99',443,'x','y')")
    compte('autre-mot-de-passe-2')
    compte('intrus-mot-de-passe-3', 'ajoute-apres')
    os.unlink(os.path.join(config.ETC, 'reglages.json'))
    with open(os.path.join(config.VAR, 'fichier-recent.json'), 'w') as f:
        f.write('{}')
    os.unlink(config.CLE)
    crypto._cle = None
    crypto.cle()                                      # nouvelle clé : les anciens secrets ne se liraient plus
    assert _empreinte_etat() != attendu
    ap = ab.controler(nom, PHRASE)
    assert ap['contenu']['systemes'] == ['kvcp-01a'] and ap['contenu']['bmc'] == 1
    assert ap['identite_conservee'] is False
    r = ab.restaurer(nom, PHRASE, 'essai', redemarrer=False)
    assert _empreinte_etat() == attendu
    assert crypto.dechiffrer(store.q("SELECT jeton FROM systeme WHERE id='s1'")[0]['jeton'], 's1') == 'jeton-secret'
    assert ouvre('mot-de-passe-admin-1') and not store.q("SELECT 1 FROM socle_comptes WHERE utilisateur='ajoute-apres'")
    assert ab._secrets() == {'phrase': PHRASE, 'mot_de_passe': 'mdp-nas'}
    assert ab.reglages()['actif'] is True
    # sauvegarde de l'état d'avant la restauration, journal d'audit dans la base restaurée
    assert r['avant'] and os.path.exists(os.path.join(ab._avant(), r['avant']))
    assert store.q("SELECT resultat FROM socle_audit WHERE action='appbackup.restauration'")[0]['resultat'] == 'ok'
    assert administration.courante().audit.verifier()['ok']
    # état d'avant relisible : il contenait le système « autre »
    ap2 = ab.controler('avant-restauration/' + r['avant'], PHRASE)
    assert ap2['contenu']['systemes'] == ['autre']
    # fichiers exclus non touchés
    assert os.path.exists(os.path.join(config.OVA_CACHE, 'gros.ova'))
    assert store.conn().execute('PRAGMA journal_mode').fetchone()[0] == 'wal'


class _Coupure(BaseException):
    pass


@pytest.mark.parametrize('ecriture', [1, 2, 3, 'base'])
@pytest.mark.parametrize('coupure', [True, False], ids=['coupure', 'erreur'])
def test_restauration_interrompue_etat_d_avant_remis(monkeypatch, ecriture, coupure):
    """Coupure ou erreur entre deux fichiers : jamais une base que la clé en place ne déchiffre pas."""
    from kvcp import restauration
    _peupler()
    nom = 'local/' + os.path.basename(ab.creer_local(PHRASE))
    store.x('DELETE FROM systeme')
    os.unlink(config.CLE)
    crypto._cle = None
    crypto.cle()
    store.x("INSERT INTO systeme(id, nom, adresse, port, empreinte, jeton) VALUES('s9','autre','192.0.2.99',443,'x',?)", (crypto.chiffrer('neuf', 's9'),))
    avant = _empreinte_etat()
    vrai, n = ab._ecrire, [0]

    def ecrire(p, d, mode=0o600):
        if restauration.en_attente():
            n[0] += 1
            if n[0] == ecriture:
                raise (_Coupure if coupure else OSError)('disque')
        return vrai(p, d, mode)
    with monkeypatch.context() as m:
        m.setattr(ab, '_ecrire', ecrire)
        if ecriture == 'base':
            m.setattr(administration, 'reprendre_acces',
                      lambda g: (_ for _ in ()).throw((_Coupure if coupure else OSError)('disque')))
        if coupure:                                 # machine éteinte : rien n'est remis tout de suite
            m.setattr(restauration, 'reprendre', lambda: False)
        with pytest.raises((_Coupure, OSError)):
            ab.restaurer(nom, PHRASE, 'essai', redemarrer=False)
    assert restauration.en_attente() is coupure
    crypto._cle = None
    assert restauration.au_demarrage() is coupure
    assert _empreinte_etat() == avant and not restauration.en_attente()
    assert crypto.dechiffrer(store.q("SELECT jeton FROM systeme WHERE id='s9'")[0]['jeton'], 's9') == 'neuf'
    assert restauration.au_demarrage() is False
    assert ab.restaurer(nom, PHRASE, 'essai', redemarrer=False)['avant'] and not restauration.en_attente()


def test_identite_reseau_gardee_si_adresse_differente():
    _peupler(adresse='192.0.2.40')
    p = ab.creer_local(PHRASE)
    nom = 'local/' + os.path.basename(p)
    with open(p, 'rb') as f:
        fichier = f.read()
    # nouvelle appliance (autre adresse, autre certificat)
    _vider()
    cli.certificat('192.0.2.41', [])
    neuf = open(config.TLS_CERT).read()
    config.ecrire_reglages({'adresse': '192.0.2.41', 'port': 443})
    with open(os.path.join(ab._local(), os.path.basename(p)), 'wb') as f:
        f.write(fichier)
    ap = ab.controler(nom, PHRASE)
    assert ap['identite_conservee'] is True
    r = ab.restaurer(nom, PHRASE, 'essai', redemarrer=False)
    assert r['identite_conservee'] is True
    assert open(config.TLS_CERT).read() == neuf
    assert config.reglages()['adresse'] == '192.0.2.41'
    assert [x['nom'] for x in store.q('SELECT nom FROM systeme')] == ['kvcp-01a']


# ------------------------------------------------------------------------------------------------- réglages, planification

def test_reglages_et_secrets_jamais_rendus():
    with pytest.raises(ab.ErreurSauvegarde) as e:
        ab.enregistrer_reglages({'reglages': {'actif': True, 'destination': {'type': 'nfs', 'hote': 'nas',
                                                                              'export': '/sauv'}}}, 'essai')
    assert e.value.code == 'phrase_absente'
    e = ab.enregistrer_reglages({'reglages': {'actif': True, 'destination': {'type': 'nfs', 'hote': 'nas',
                                                                              'export': '/sauv'}},
                                 'phrase': PHRASE, 'mot_de_passe': 'secret-nas'}, 'essai')
    texte = json.dumps(e)
    assert PHRASE not in texte and 'secret-nas' not in texte
    assert e['phrase_definie'] and e['mot_de_passe_defini'] and e['reglages']['retention'] == 14
    assert PHRASE not in json.dumps(store.q('SELECT * FROM reglage'))
    for mauvais in ({'type': 'smb', 'hote': 'nas;rm', 'partage': 'x'}, {'type': 'smb', 'hote': 'nas', 'partage': 'a"b'},
                    {'type': 'nfs', 'hote': 'nas', 'export': '../x'}, {'type': 'sftp', 'hote': 'nas', 'port': 70000,
                                                                       'utilisateur': 'u'},
                    {'type': 'ftp', 'hote': 'nas'}):
        with pytest.raises(ab.ErreurSauvegarde):
            ab.valider_destination(mauvais)


def test_planification_et_retention():
    r = ab.valider_reglages({'actif': True, 'heure': '02:00', 'destination': {'type': 'sftp', 'hote': 'nas',
                                                                              'utilisateur': 'u'}})
    tz = dt.datetime.now().astimezone().tzinfo
    t = dt.datetime(2026, 12, 26, 2, 0, 30, tzinfo=tz)
    assert ab.a_lancer(r, (t - dt.timedelta(hours=1)).timestamp(), t)
    assert not ab.a_lancer(r, t.timestamp(), t + dt.timedelta(minutes=5))
    assert not ab.a_lancer(dict(r, actif=False), None, t)
    assert ab.prochaine_echeance(r, t).isoformat().startswith('2026-12-27T02:00')
    noms = [f'kstore-vcenter-kvcp-01a-202612{j:02d}-020000-v1.1.6.kbak' for j in range(1, 20)] + \
           ['kstore-vcenter-autre-20261201-020000-v1.1.6.kbak', 'notes.kbak']
    partis = ab.a_supprimer(noms, 'kvcp-01a', 14)
    assert len(partis) == 5 and all('-kvcp-01a-202612' in n for n in partis)
    assert 'kstore-vcenter-kvcp-01a-20261219-020000-v1.1.6.kbak' not in partis


def test_lancer_sans_destination_et_echec_note():
    _peupler()
    res = ab.lancer('essai')
    assert not res['ok'] and 'phrase' in res['erreur'].lower()
    assert ab.etat()['en_echec'] is True
    ab.enregistrer_reglages({'reglages': {}, 'phrase': PHRASE}, 'essai')
    res = ab.lancer('essai')
    assert res['ok'] and res['fichier'].startswith('kstore-vcenter-') and res['fichier'].endswith('.kbak')
    e = ab.etat()
    assert e['en_echec'] is False and e['derniere_reussite']['fichier'] == res['fichier']
    assert e['locales'][0]['nom'] == res['fichier']
    for _ in range(4):
        ab.lancer('essai')
    assert len(ab.etat()['locales']) <= ab.LOCAL_GARDER


def test_smb_liste_analysee():
    ligne = '  kstore-vcenter-kvcp-01a-20261226-020000-v1.1.6.kbak      A    12345  Sat Dec 26 02:00:01 2026'
    from ksocle import destinations as kd     # analyse de « smbclient ls » : ksocle depuis 1.2.0
    m = kd._Smb.LS.match(ligne)
    assert m and m.group(1).endswith('.kbak') and m.group(3) == '12345'


# ------------------------------------------------------------------------------------------------- API

def test_api_appbackup():
    from fastapi.testclient import TestClient
    from kvcp.app import app
    _peupler()
    c = TestClient(app, base_url='https://testserver')
    assert c.get('/api/v1/appbackup').status_code == 401
    assert c.post('/api/v1/auth/login', json={'username': 'admin', 'password': 'mot-de-passe-admin-1'}, headers=H).status_code == 200
    assert c.put('/api/v1/appbackup/reglages', json={'reglages': {}, 'phrase': PHRASE}).status_code == 403   # sans X-Requested-With
    c.headers.update(H)
    e = c.put('/api/v1/appbackup/reglages', json={'reglages': {}, 'phrase': PHRASE, 'reauth_password': 'mot-de-passe-admin-1'}).json()
    assert e['phrase_definie'] and PHRASE not in json.dumps(e)
    res = c.post('/api/v1/appbackup/lancer', json={}).json()
    assert res['ok']
    fichier = 'local/' + res['fichier']
    d = c.get('/api/v1/appbackup/fichiers/' + fichier)
    assert d.status_code == 200 and d.content.startswith(b'KBAK1\n')
    assert c.get('/api/v1/appbackup/fichiers/local/..%2Fkvcp.sqlite').status_code in (400, 404)
    dep = c.post('/api/v1/appbackup/deposer', content=d.content).json()
    assert dep['host'] and dep['fichier'].startswith('recus/')
    gros = ab.creer([('data/gros', os.urandom(3 << 20))], PHRASE)               # plus de 1 Mio : ksocle.corps laisse passer cette route
    assert len(gros) > 3 << 20 and c.post('/api/v1/appbackup/deposer', content=gros).json()['fichier'].startswith('recus/')
    bad = c.post('/api/v1/appbackup/apercu', json={'fichier': dep['fichier'], 'phrase': 'pas la bonne phrase'})
    assert bad.status_code == 403 and bad.json()['key'] == 'appbackup.phrase'
    ap = c.post('/api/v1/appbackup/apercu', json={'fichier': dep['fichier'], 'phrase': PHRASE}).json()
    assert ap['contenu']['systemes'] == ['kvcp-01a']
    for faux in ({}, {'mot_de_passe': 'faux'}):
        refus = c.post('/api/v1/appbackup/restaurer', json={'fichier': dep['fichier'], 'phrase': PHRASE, **faux})
        assert refus.status_code == 401 and refus.json()['key'] == 'auth.reauth'
    sans = c.post('/api/v1/appbackup/tester', json={})
    assert sans.status_code == 400 and sans.json()['key'] == 'appbackup.sans_destination'
    actions = [a['action'] for a in store.q('SELECT action FROM socle_audit')]
    assert 'appbackup.reglages' in actions and 'appbackup.sauvegarde' in actions and 'appbackup.telechargement' in actions
    assert c.get('/api/v1/status').json()['sauvegarde']['derniere_reussite']['fichier'] == res['fichier']


def test_sauvegarde_refusee_aux_autres_roles_et_aux_jetons():
    """Le fichier porte les secrets : administrateur connecté seulement."""
    from fastapi.testclient import TestClient
    from kvcp.app import app
    compte('mot-de-passe-admin-1')
    compte('mot-de-passe-lecteur', 'lecteur', 'reader')
    compte('mot-de-passe-operateur', 'operateur', 'operator')
    c = TestClient(app, base_url='https://testserver', headers=H)
    c.post('/api/v1/auth/login', json={'username': 'admin', 'password': 'mot-de-passe-admin-1'})
    r = c.post('/api/v1/access/tokens', json={'name': 'supervision', 'role': 'admin', 'days': 1, 'reauth_password': 'mot-de-passe-admin-1'})
    assert r.status_code == 200, r.text
    jeton = {'Authorization': f'Bearer {r.json()["valeur"]}'}
    essais = [('GET', ''), ('PUT', '/reglages'), ('POST', '/tester'), ('POST', '/lancer'), ('GET', '/fichiers/local/x.kbak'),
              ('POST', '/deposer'), ('POST', '/destination/fichiers'), ('POST', '/destination/recuperer'), ('POST', '/apercu'),
              ('POST', '/restaurer')]
    c.cookies.clear()
    for m, u in essais:
        assert c.request(m, '/api/v1/appbackup' + u, headers=jeton).status_code == 403, u
    for qui, mdp in (('lecteur', 'mot-de-passe-lecteur'), ('operateur', 'mot-de-passe-operateur')):
        c.cookies.clear()
        assert c.post('/api/v1/auth/login', json={'username': qui, 'password': mdp}).status_code == 200
        for m, u in essais:
            assert c.request(m, '/api/v1/appbackup' + u).status_code == 403, (qui, u)


def test_mot_de_passe_du_nas_jamais_envoye_ailleurs(monkeypatch):
    """Destination changée sans ressaisir le mot de passe : refus avant toute connexion, à l'enregistrement, à l'essai et à la
    liste des fichiers ; même machine, autre dossier : mot de passe enregistré réutilisé."""
    from fastapi.testclient import TestClient
    from kvcp.app import app
    d = {'type': 'smb', 'hote': 'nas.exemple.lan', 'partage': 'sauvegardes', 'chemin': '', 'utilisateur': 'svc'}
    ab.enregistrer_reglages({'reglages': {'actif': False, 'destination': d}, 'phrase': PHRASE, 'mot_de_passe': 'secret-nas'}, 'essai')
    vus = []

    class Fausse:
        def __init__(self, r, mdp=''):
            vus.append((r['hote'], mdp))

        def __getattr__(self, n):
            return lambda *a, **k: [] if n == 'lister' else 'x'
    monkeypatch.setattr(ab, 'Destination', Fausse)
    compte('mot-de-passe-admin-1')
    c = TestClient(app, base_url='https://testserver', headers=H)
    c.post('/api/v1/auth/login', json={'username': 'admin', 'password': 'mot-de-passe-admin-1'})
    regle = ab.reglages()['destination']
    for change in ({'hote': 'ailleurs.exemple.lan'}, {'type': 'sftp', 'port': 22}, {'type': 'sftp', 'port': 2222}):
        for u in ('/tester', '/destination/fichiers', '/destination/recuperer'):
            r = c.post('/api/v1/appbackup' + u, json={'destination': {**d, **change}, 'nom': 'x.kbak'})
            assert r.status_code == 400 and r.json()['key'] == 'appbackup.destination_mdp', (u, r.text)
        r = c.put('/api/v1/appbackup/reglages', json={'reglages': {'actif': False, 'destination': {**d, **change}}})
        assert r.status_code == 400 and r.json()['key'] == 'appbackup.destination_mdp', r.text
    assert vus == [] and ab.reglages()['destination'] == regle
    assert c.post('/api/v1/appbackup/destination/fichiers', json={'destination': {**d, 'chemin': 'autre'}}).status_code == 200
    assert vus == [('nas.exemple.lan', 'secret-nas')]
    c.post('/api/v1/appbackup/destination/fichiers', json={'destination': {**d, 'hote': 'ailleurs.exemple.lan'}, 'mot_de_passe': 'saisi'})
    assert vus[-1] == ('ailleurs.exemple.lan', 'saisi')


def test_session_volee_ne_choisit_ni_la_phrase_ni_la_destination():
    """Cookie d'un administrateur sans son mot de passe : ni phrase ni destination choisies, donc aucune sauvegarde lisible."""
    from fastapi.testclient import TestClient
    from kvcp import administration
    from kvcp.app import app
    mdp = 'mot-de-passe-admin-1'
    d = {'type': 'smb', 'hote': 'nas.exemple.lan', 'partage': 'sauvegardes', 'chemin': '', 'utilisateur': 'svc'}
    ab.enregistrer_reglages({'reglages': {'actif': False, 'destination': d}, 'phrase': PHRASE, 'mot_de_passe': 'secret-nas'}, 'essai')
    compte(mdp)
    c = TestClient(app, base_url='https://testserver', headers=H)
    c.post('/api/v1/auth/login', json={'username': 'admin', 'password': mdp})
    avant = (store.reglage('appbackup'), store.reglage('appbackup.secrets'))
    voleur = 'phrase-du-voleur-1234'
    reg = {'actif': False, 'destination': d}
    essais = [('PUT', '/reglages', {'reglages': reg, 'phrase': voleur}), ('PUT', '/reglages', {'reglages': {**reg, 'destination': {**d, 'chemin': 'x'}}}),
              ('PUT', '/reglages', {'reglages': {**reg, 'destination': {**d, 'hote': 'pirate.exemple.lan'}}, 'mot_de_passe': 'x'}),
              ('PUT', '/reglages', {'reglages': {'actif': False}}),                     # destination retirée
              ('PUT', '/reglages', {}), ('PUT', '/reglages', {'reglages': {}}),          # champ absent = retiré : jamais en silence
              ('PUT', '/reglages', {'reglages': reg, 'effacer_mot_de_passe': True}),
              ('PUT', '/reglages', {'reglages': {**reg, 'retention': 5}}),               # moins de copies gardées
              ('PUT', '/reglages', {'reglages': reg, 'mot_de_passe': mdp}),              # mot de passe du partage : pas une preuve
              ('POST', '/lancer', {'phrase': voleur})]
    for m, u, corps in essais:
        for faux in ({}, {'reauth_password': 'faux'}):
            r = c.request(m, '/api/v1/appbackup' + u, json={**corps, **faux})
            assert r.status_code == 401 and r.json()['key'] == 'auth.reauth', (u, corps, r.text)
            administration.courante().acces._frein._essais.clear()                 # cinq essais permis : ce frein a ses propres tests
    assert (store.reglage('appbackup'), store.reglage('appbackup.secrets')) == avant and not ab.etat()['locales']
    # comme avant : réglages de planification et lancement avec la phrase déjà réglée, téléchargement
    assert c.put('/api/v1/appbackup/reglages', json={'reglages': {**reg, 'heure': '03:15', 'retention': 30}}).status_code == 200
    # planification : la mettre ne demande rien, la couper ou garder moins de copies demande la preuve
    assert c.put('/api/v1/appbackup/reglages', json={'reglages': {**reg, 'actif': True, 'retention': 30}}).status_code == 200
    for moins in ({'actif': False, 'retention': 30}, {'actif': True, 'retention': 29}):
        corps = {'reglages': {**reg, **moins}}
        r = c.put('/api/v1/appbackup/reglages', json=corps)
        assert r.status_code == 401 and r.json()['key'] == 'auth.reauth' and ab.reglages()['actif'] and ab.reglages()['retention'] >= 30
    assert c.put('/api/v1/appbackup/reglages', json={**corps, 'reauth_password': mdp}).status_code == 200 and ab.reglages()['retention'] == 29


def test_reglages_et_lancement_prouves(monkeypatch):
    from fastapi.testclient import TestClient
    from kvcp.app import app
    mdp = 'mot-de-passe-admin-1'
    compte(mdp)
    c = TestClient(app, base_url='https://testserver', headers=H)
    c.post('/api/v1/auth/login', json={'username': 'admin', 'password': mdp})
    assert c.put('/api/v1/appbackup/reglages', json={'reglages': {}, 'phrase': PHRASE, 'reauth_password': mdp}).status_code == 200
    f = c.post('/api/v1/appbackup/lancer', json={}).json()
    assert f['ok'] and c.get('/api/v1/appbackup/fichiers/local/' + f['fichier']).status_code == 200
    autre = 'une-autre-phrase-1234'
    g = c.post('/api/v1/appbackup/lancer', json={'phrase': autre, 'reauth_password': mdp})
    assert g.status_code == 200 and g.json()['ok'], g.text
    assert ab.controler('local/' + g.json()['fichier'], autre)['elements']


# ------------------------------------------------------------------------------------------------- lecture croisée

DONNEES = os.path.join(os.path.dirname(__file__), 'donnees')
PHRASE_REFERENCE = 'phrase de test ksocle'      # phrase des fichiers de référence de ksocle (tests/donnees, sans secret)


def test_fichier_117_lu_par_120():
    """Fichier écrit par le code de kstore-vcenter 1.1.7 (ksocle/tests/donnees, empreintes connues) : lu par la 1.2.0."""
    import hashlib
    data = open(os.path.join(DONNEES, 'kvcp-1.1.7.kbak'), 'rb').read()
    o = ab.ouvrir(data, PHRASE_REFERENCE, app='kvcp', version_installee='1.2.0')
    assert o['entete']['version'] == '1.1.7'
    attendu = {'data/a.json': '75e5c187d371d79bf1e1d2fbe55935df2a0528d0f346ccc5078f8b33e87e9b0a',
               'data/sous/b.bin': '715c64bae4071789d847319b999d2ff169a991507d04fd2013c07fe1aa4bded3',
               'data/base.sqlite': '8cba9bef56f7073ff25296248f6a2899b795d23eb1f85d63e8d460a9bcd27dc1'}
    assert {k: hashlib.sha256(v).hexdigest() for k, v in o['elements'].items()} == attendu
    with pytest.raises(ab.ErreurSauvegarde):
        ab.ouvrir(data, PHRASE_REFERENCE + 'x', app='kvcp', version_installee='1.2.0')


def test_interop_reference_commune(tmp_path):
    """Référence commune (kbmc/kbmc/appbackup.py, copiée dans kbak_reference.py) dans les deux sens."""
    import kbak_reference as ref
    d = tmp_path / 'ref'
    os.makedirs(d / 'etc')
    (d / 'kvcp.sqlite').write_bytes(os.urandom(50000))
    (d / 'etc' / 'cle.json').write_text('{"a": "é"}', encoding='utf-8')
    f1 = tmp_path / 'depuis-reference.kbak'
    ref.creer(str(f1), appli=ab.APP, version='1.1.7', hote='appliance-ref', phrase=PHRASE, dossier=str(d))
    o = ab.ouvrir(f1.read_bytes(), PHRASE, version_installee='1.2.0')
    assert o['entete']['host'] == 'appliance-ref'
    assert o['elements']['data/kvcp.sqlite'] == (d / 'kvcp.sqlite').read_bytes()
    assert o['elements']['data/etc/cle.json'] == (d / 'etc' / 'cle.json').read_bytes()
    f2 = tmp_path / 'depuis-kvcp.kbak'
    f2.write_bytes(ab.creer([('data/kvcp.sqlite', (d / 'kvcp.sqlite').read_bytes()), ('data/etc/cle.json', b'{"b": 1}')], PHRASE,
                            version='1.2.0', host='appliance-kvcp'))
    e2, m2 = ref.ouvrir(str(f2), PHRASE, str(tmp_path / 'o2'))
    ref.verifier_compatibilite(e2, ab.APP, '1.2.0')
    assert e2['host'] == 'appliance-kvcp'
    assert (tmp_path / 'o2' / 'kvcp.sqlite').read_bytes() == (d / 'kvcp.sqlite').read_bytes()
    with pytest.raises(ref.ErreurSauvegarde):
        ref.ouvrir(str(f2), PHRASE + 'x', str(tmp_path / 'o3'))
