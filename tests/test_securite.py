"""Secrets au repos (AES-256-GCM lié à l'enregistrement) et empreintes TLS épinglées."""
import os
import socket
import ssl
import subprocess
import threading

import pytest
from cryptography.exceptions import InvalidTag

from kvcp import crypto, tlspin


def test_chiffrement_aller_retour():
    b = crypto.chiffrer('jeton-secret', 'systeme:1')
    assert b.startswith('v1:') and 'jeton-secret' not in b
    assert crypto.dechiffrer(b, 'systeme:1') == 'jeton-secret'


def test_chiffrement_lie_a_l_enregistrement():
    b = crypto.chiffrer('jeton-secret', 'systeme:1')
    with pytest.raises(InvalidTag):
        crypto.dechiffrer(b, 'systeme:2')


def test_cle_privee():
    crypto.chiffrer('x', 'y')
    from kvcp import config
    assert os.stat(config.CLE).st_mode & 0o077 == 0


def test_normaliser():
    h = 'b0ebe3a597bbb34e2ba78e66010d7711da0b947f26e781e8715e567c17d89873'
    assert tlspin.normaliser(h) == ':'.join(h.upper()[i:i + 2] for i in range(0, 64, 2))
    with pytest.raises(ValueError):
        tlspin.normaliser('abcd')
    assert len(tlspin.empreintes(f'{h}, {h.upper()}')) == 2


def _serveur(tmp_path):
    """Serveur TLS local à certificat auto-signé ; renvoie (port, empreinte)."""
    cle, crt = tmp_path / 'k.pem', tmp_path / 'c.pem'
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', cle, '-out', crt,
                    '-days', '1', '-subj', '/CN=kvcp-test', '-addext', 'subjectAltName=IP:127.0.0.1'],
                   check=True, capture_output=True)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(crt, cle)
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    s.listen(4)

    def boucle():
        for _ in range(4):
            try:
                c, _a = s.accept()
                with ctx.wrap_socket(c, server_side=True) as t:
                    t.recv(1024)
                    t.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok')
            except (OSError, ssl.SSLError):
                pass
    threading.Thread(target=boucle, daemon=True).start()
    port = s.getsockname()[1]
    vue, pem = tlspin.lire_certificat('127.0.0.1', port)
    assert 'kvcp-test' in tlspin.decrire(pem)
    return port, vue


def test_epinglage(tmp_path):
    port, bonne = _serveur(tmp_path)
    c = tlspin.ConnexionEpinglee('127.0.0.1', port, bonne)
    c.request('GET', '/')
    assert c.getresponse().read() == b'ok'
    fausse = ':'.join(['00'] * 32)
    c = tlspin.ConnexionEpinglee('127.0.0.1', port, fausse)
    with pytest.raises(tlspin.EmpreinteInattendue):
        c.request('GET', '/')


def test_adresses_multiples():
    from kvcp import systemes
    assert systemes.valider_adresse(' 198.51.100.142, 198.51.100.143 ,198.51.100.142', 443) == ('198.51.100.142,198.51.100.143', 443)
    with pytest.raises(systemes.ErreurSysteme):
        systemes.valider_adresse('a,b,c,d,e', 443)
    with pytest.raises(systemes.ErreurSysteme):
        systemes.valider_adresse('mauvais nom', 443)


def test_bascule_adresse(tmp_path):
    """Première adresse injoignable : le client passe à la suivante (même certificat épinglé)."""
    from kvcp import kstore
    port, emp = _serveur(tmp_path)
    k = kstore.Kstore('127.0.0.2,127.0.0.1', port, emp, timeout=2)
    k.adresses = ['127.0.0.9', '127.0.0.1']; k.adresse = '127.0.0.9'
    st, j, _ = k.requete('GET', '/')
    assert st == 200 and k.adresse == '127.0.0.1'


def test_jetons_par_noeud():
    from kvcp import systemes, kstore
    a, b = 'a' * 24, 'b' * 24
    assert systemes.valider_jetons(f' {a} , {b} ', '10.0.0.1,10.0.0.2') == f'{a},{b}'
    with pytest.raises(systemes.ErreurSysteme):
        systemes.valider_jetons(a, '10.0.0.1,10.0.0.2')          # un seul jeton pour deux nœuds : refusé
    with pytest.raises(systemes.ErreurSysteme):
        systemes.valider_jetons(f'{a},{b}', '10.0.0.1')
    with pytest.raises(systemes.ErreurSysteme):
        systemes.valider_jetons('court', '10.0.0.1')
    k = kstore.Kstore('10.0.0.1,10.0.0.2', 443, 'AA', f'{a},{b}')
    assert k.jeton == a
    k.ordonner('10.0.0.2')
    assert k.jeton == b and k.adresse == '10.0.0.2'
    assert systemes.valider_un(f'{a},{b}', '10.0.0.1,10.0.0.2', '10.0.0.2') == b


def test_session_admin_signee_par_une_cle_en_ram(monkeypatch, tmp_path):
    """T-13 : la clé du disque de données (lisible machine éteinte) ne fabrique pas de session sur l'appliance."""
    from fastapi.testclient import TestClient

    from conftest import compte
    from kvcp import administration, config, crypto
    from kvcp.app import app
    from ksocle.admin import scelles as scelles_socle
    from ksocle.admin.acces import Identite
    copie, ram = {}, tmp_path / 'run' / 'session.key'
    ram.parent.mkdir()

    def moteur(chemin, action, delai=60, **a):
        if action == 'acces_sceller':
            copie['b'] = a['copie']
        return {'partition': True, 'copie': copie.get('b')}
    monkeypatch.setattr(scelles_socle, 'appeler', moteur)
    for a, v in (('VAR', tmp_path / 'var'), ('ETC', tmp_path / 'etc'), ('DB', tmp_path / 'var' / 'kvcp.sqlite'),
                 ('CLE', tmp_path / 'var' / 'cle-donnees'), ('REGLAGES', tmp_path / 'etc' / 'reglages.json')):
        monkeypatch.setattr(config, a, str(v))
    crypto._cle = None

    def demarrer(appliance):
        administration.fermer()
        monkeypatch.setattr(config, 'APPLIANCE', appliance)
        for k, v in (('KSTORE_VCENTER_SCEAU_SOCK', '/run/kstore-vcenter-socle/socle.sock'), ('KSTORE_VCENTER_CLE_SESSION', str(ram))):
            monkeypatch.setenv(k, v) if appliance else monkeypatch.delenv(k, raising=False)
        assert administration.ouvrir() is not None, administration._erreur
        return administration.courante().acces

    def entre(cookie):
        c = TestClient(app, base_url='https://testserver', headers={'Cookie': f'{administration.NOM}_session={cookie}'})
        return c.get('/api/v1/me').status_code == 200
    a = demarrer(False)
    compte()
    qui = Identite(utilisateur='admin', role='admin', methode='local')
    fabrique = a.cookie_session(qui)                               # signé par la clé du disque de données
    disque = tmp_path / 'var' / 'secrets' / 'session.key'
    volee = disque.read_bytes()
    assert entre(fabrique)                                         # image Docker : inchangé
    a = demarrer(True)
    assert not entre(fabrique) and not disque.exists()
    bonne = a.cookie_session(qui)
    assert entre(bonne)
    assert ram.stat().st_mode & 0o777 == 0o600
    disque.write_bytes(volee)                                      # clé reposée sur le disque de données : sans effet
    demarrer(True)
    assert not entre(fabrique) and entre(bonne)
    ram.unlink()                                                   # redémarrage : /run est vidé
    a = demarrer(True)
    assert not entre(bonne) and entre(a.cookie_session(qui))
    administration.fermer()
    crypto._cle = None


# ------------------------------------------------------------------------------------------ interface du plugin (/kvcp/ui/)
ENTETES_CSP = {False: 'Content-Security-Policy-Report-Only', True: 'Content-Security-Policy'}


def _csp(monkeypatch, tmp_path, vcenters, bloquante=False):
    from fastapi.testclient import TestClient

    from kvcp import app, store
    monkeypatch.setattr(app, 'UI', str(tmp_path))
    if bloquante:
        monkeypatch.setattr(app, 'CSP_BLOQUANTE', True)
    (tmp_path / 'index.html').write_text('<!doctype html>')
    monkeypatch.setattr(store, 'q', lambda *a, **k: vcenters)
    r = TestClient(app.app, base_url='https://testserver').get('/kvcp/ui/index.html')
    assert r.status_code == 200 and 'X-Frame-Options' not in r.headers       # il interdirait un vCenter enregistré
    assert [n for n in ENTETES_CSP.values() if n in r.headers] == [ENTETES_CSP[bloquante]]
    d = dict(x.strip().split(' ', 1) for x in r.headers[ENTETES_CSP[bloquante]].split(';'))
    return {k: v.split() for k, v in d.items()}


@pytest.mark.parametrize('bloquante', [False, True], ids=['signalée, réglage livré', 'bloquante'])
def test_interface_du_plugin_encadree_par_les_vcenter_enregistres_seulement(monkeypatch, tmp_path, bloquante):
    """Livrée sans jamais bloquer l'affichage ; même politique une fois CSP_BLOQUANTE passée à True."""
    d = _csp(monkeypatch, tmp_path, [{'hote': 'vc-a.exemple.test', 'port': 443}, {'hote': '192.0.2.9', 'port': 8443}], bloquante)
    assert d['frame-ancestors'] == ["'self'", 'https://vc-a.exemple.test:443', 'https://192.0.2.9:8443']
    assert d['script-src'][0] == "'self'" and not {"'unsafe-inline'", "'unsafe-eval'", '*', 'https:'} & set(d['script-src'])
    assert d['default-src'] == ["'self'"] and d['object-src'] == ["'none'"]


@pytest.mark.parametrize('hote', ["x; script-src *", '*', "a.test https://pirate.test", '', None, 'a\r\nb'])
def test_adresse_de_vcenter_abimee_n_ouvre_pas_la_csp(monkeypatch, tmp_path, hote):
    assert _csp(monkeypatch, tmp_path, [{'hote': hote, 'port': 443}])['frame-ancestors'] == ["'self'"]


def test_base_illisible_l_interface_reste_servie(monkeypatch, tmp_path):
    import sqlite3

    from kvcp import app, store

    def casse(*a, **k):
        raise sqlite3.DatabaseError('illisible')
    monkeypatch.setattr(store, 'q', casse)
    assert app.csp_ui().endswith("frame-ancestors 'self'")


def test_scripts_en_ligne_de_l_interface_construite_permis_un_par_un():
    """L'interface construite n'a pas d'autre script en ligne que celui dont la CSP porte l'empreinte."""
    import re

    from kvcp import app
    p = os.path.join(app.UI, 'index.html')
    if not os.path.isfile(p):
        pytest.skip('interface non construite')
    html = open(p, encoding='utf-8').read()
    assert set(re.findall(r'\son[a-z]+="([^"]*)"', html)) <= {app.STYLE_ONLOAD}
    assert all(not corps.strip() for corps in re.findall(r'<script[^>]*>(.*?)</script>', html, re.S))


def test_jeton_durable_et_gestes_refuses_a_un_jeton():
    """Un jeton d'API, même administrateur, ne crée pas d'autre jeton, n'enregistre pas le plugin et ne touche pas au système ; une session
    sans mot de passe ne crée pas de jeton opérateur."""
    from conftest import compte
    from fastapi.testclient import TestClient
    from kvcp.app import app
    h, mdp = {'X-Requested-With': 'kstore-vcenter'}, 'mot-de-passe-admin-1'
    compte(mdp)
    c = TestClient(app, base_url='https://testserver', headers=h)
    assert c.post('/api/v1/auth/login', json={'username': 'admin', 'password': mdp}).status_code == 200
    for role in ('operator', 'admin'):
        r = c.post('/api/v1/access/tokens', json={'name': 'durable', 'role': role, 'days': 700})
        assert r.status_code == 401 and r.json()['key'] == 'auth.reauth', (role, r.text)
    r = c.post('/api/v1/access/tokens', json={'name': 'supervision', 'role': 'admin', 'days': 1, 'reauth_password': mdp})
    assert r.status_code == 200, r.text
    jeton = {'Authorization': f'Bearer {r.json()["valeur"]}'}
    c.cookies.clear()
    for role in ('operator', 'admin'):
        assert c.post('/api/v1/access/tokens', headers=jeton, json={'name': 'x', 'role': role, 'days': 700}).status_code in (401, 403)
    # toutes les écritures des routes de l'appli, celles ajoutées plus tard comprises
    from kvcp import appbackup_api, vcenter_api
    essais = [(m, r.path) for mod in (appbackup_api, vcenter_api) for r in mod.routeur.routes
              for m in r.methods if m in ('POST', 'PUT', 'PATCH', 'DELETE')]
    assert len(essais) >= 15           # celles du système immuable : essais communs de l'appliance
    for m, u in essais:
        u = u if u.startswith('/api/v1') else '/api/v1' + u
        u = u.replace('{n}', '1').replace('{code}', 'x').replace('{nom:path}', 'local/x.kbak')
        r = c.request(m, u, headers=jeton, json={})
        assert r.status_code == 403, (m, u, r.status_code, r.text)
