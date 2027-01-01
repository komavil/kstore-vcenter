"""Environnement de test : dossiers de l'appliance dans un répertoire temporaire, paquet server/ importable."""
import os
import sys
import tempfile

import pytest

_TMP = tempfile.mkdtemp(prefix='kvcp-test-')
os.environ['KVCP_ETC'] = os.path.join(_TMP, 'etc')
os.environ['KVCP_VAR'] = os.path.join(_TMP, 'var')
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'server'))
MDP = 'mot-de-passe-1234'
MDP_ADMIN = 'mot-de-passe-admin-1'
H = {'X-Requested-With': 'kstore-vcenter'}


@pytest.fixture(autouse=True)
def _administration_fermee():
    """Chaque test ouvre sa propre administration (base et secrets de ses dossiers)."""
    yield
    if 'kvcp.administration' in sys.modules:
        sys.modules['kvcp.administration'].fermer()


@pytest.fixture
def connecter(tmp_path, monkeypatch):
    """connecter() -> client HTTPS de la page d'administration, premier compte créé avec le code de premier accès."""
    from fastapi.testclient import TestClient
    from kvcp import administration, app, config, crypto

    def neuf():
        for a, v in (('VAR', 'var'), ('ETC', 'etc')):
            monkeypatch.setattr(config, a, str(tmp_path / v))
            os.makedirs(tmp_path / v, exist_ok=True)
        monkeypatch.setattr(config, 'DB', os.path.join(config.VAR, 'kvcp.sqlite'))
        monkeypatch.setattr(config, 'CLE', os.path.join(config.VAR, 'cle-donnees'))
        monkeypatch.setattr(config, 'REGLAGES', os.path.join(config.ETC, 'reglages.json'))
        monkeypatch.setattr(config, 'TLS_CERT', os.path.join(config.ETC, 'tls', 'serveur.crt'))
        monkeypatch.setattr(config, 'TLS_KEY', os.path.join(config.ETC, 'tls', 'serveur.key'))
        crypto._cle = None
        administration.fermer()
    neuf()

    def ouvrir(mdp=MDP):
        c = TestClient(app.app, base_url='https://testserver', headers=H)
        assert administration.ouvrir() is not None, administration._erreur
        enroler(c, mdp)
        return c
    yield ouvrir
    administration.fermer()
    crypto._cle = None


def enroler(c, mdp=MDP, utilisateur='admin'):
    from kvcp import administration
    s = administration.courante()
    if s.acces.besoin_enrolement():
        r = c.post('/api/v1/setup/start', json={'code': s.acces.code_enrolement()})
        assert r.status_code == 200, r.text
        ss = r.json()['session']
        r = c.post('/api/v1/setup/account', json={'session': ss, 'username': utilisateur, 'password': mdp,
                                                  'confirmation': mdp, 'totp': False})
        assert r.status_code == 200, r.text
        r = c.post('/api/v1/setup/finish', json={'session': ss})
        assert r.status_code == 200, r.text
        return
    r = c.post('/api/v1/auth/login', json={'username': utilisateur, 'password': mdp})
    assert r.status_code == 200, r.text


def compte(mdp=MDP, utilisateur='admin', role='admin'):
    """Compte local dans la base de l'administration (créé, ou mot de passe changé)."""
    from kvcp import administration
    assert administration.ouvrir() is not None, administration._erreur
    a = administration.courante().acces
    if a.stock.lire('SELECT 1 FROM socle_comptes WHERE utilisateur=?', (utilisateur,)):
        if ouvre(mdp, utilisateur):
            return                      # déjà ce mot de passe : une autre empreinte serait un changement sans preuve pour root
        from ksocle.admin.acces import hacher
        a.stock.ecrire('UPDATE socle_comptes SET hash=? WHERE utilisateur=?', (hacher(mdp), utilisateur))
    else:
        a._inserer(utilisateur, mdp, role, 'off', 'web')
    if a.garde is not None:
        a.garde.valider()


def ouvre(mdp, utilisateur='admin') -> bool:
    """Ce mot de passe est-il celui du compte dans la base ?"""
    from ksocle.admin.acces import verifier_mdp

    from kvcp import store
    r = store.q('SELECT hash FROM socle_comptes WHERE utilisateur=?', (utilisateur,))
    return bool(r) and verifier_mdp(mdp, r[0]['hash'])
