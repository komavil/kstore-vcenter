# SPDX-License-Identifier: AGPL-3.0-or-later
"""Appliance kstore-vcenter, partie propre (appliance/kstore_vcenter_socle) : vCenter et systèmes kstore dans la configuration signée,
certificat repris d'une sauvegarde, enregistrement au déploiement. Le moteur commun est essayé par appliance/tests/commun.

Lancer : python3 -m pytest appliance/tests -q (depuis la racine du dépôt)."""
from __future__ import annotations

import importlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent / 'commun'))
from test_appliance import APPLIANCE, D, IDENTITE, PAQUET, RACINE, app_conf, env, module, signer, unite  # noqa: E402,F401  (fixture env)

FP = ':'.join(['AB'] * 32)
FP2 = ':'.join(['CD'] * 32)
VC = {'guid': '11111111-2222-3333-4444-555555555555', 'hote': 'vcenter.exemple.fr', 'port': 443, 'empreinte': FP}
SYS = {'id': 's1', 'nom': 'kstore-01a', 'adresse': '192.0.2.10,192.0.2.11', 'port': 443, 'empreinte': f'{FP},{FP2}'}
VIDE = {'vcenters': [], 'systemes': []}


@pytest.fixture
def neuf():
    """Module des listes rechargé avec le moteur d'essai."""
    sys.modules.pop(f'{PAQUET}.listes', None)
    yield
    sys.modules.pop(f'{PAQUET}.listes', None)


@pytest.fixture
def ln(neuf, env, monkeypatch):  # noqa: F811
    """(listes, moteur, socle, dossier) ; `base` : ce que la base du service contient."""
    m, s, t = env
    li = importlib.import_module(f'{PAQUET}.listes')
    li.base, li.ordres = dict(VIDE), []

    def ctl(cmd, entree=None, delai=25, reseau=False):
        li.ordres.append((cmd, entree, reseau))
        if cmd == 'listes-remettre':
            li.base = {k: [x for x in entree[k] if any(x[c] == y[c] for y in li.base[k])] for k, c in (('vcenters', 'guid'), ('systemes', 'id'))}
            return {'ecarts': ['x'], 'manquants': [x[l] for k, l in (('vcenters', 'hote'), ('systemes', 'adresse')) for x in entree[k] if x not in li.base[k]]}
        return li.base
    monkeypatch.setattr(li, '_ctl', ctl)
    signer(m, {'identite': IDENTITE})
    return li, m, s, t


def signee():
    return module('cycle').signee()


def test_declaration():
    assert (D.nom, D.uid, app_conf()['SOCLE_LABEL']) == ('kstore-vcenter', 950, 'KVCP')
    assert D.coupure_garder == ('/kvcp',) and D.redirections == {('tcp', 443): 8443}
    assert set(D.travaux) == set(json.loads((RACINE / 'server/kvcp/travaux.json').read_text()))
    page = {p['cle']: (p['motif'], p.get('secret', False)) for p in json.loads((APPLIANCE / 'setup/setup.json').read_text())['plus']}
    assert page == {p['cle']: (p['motif'], p['secret']) for p in D.setup_plus} and page['vcenter_password'][1] is True


def test_cle_de_publication_figee(tmp_path):
    r = subprocess.run(['gpg', '--homedir', str(tmp_path), '--batch', '--show-keys', '--with-colons',
                        str(APPLIANCE / 'socle/kstore-vcenter-publication.gpg')], capture_output=True, text=True)
    assert '7889F8076FD4473EF97594700A2B7F2E7BEC8F02' in r.stdout


def test_changement_de_l_interface_signe(ln):
    li, m, s, t = ln
    n = signee().n
    r = m.op('listes_enregistrer', avant=VIDE, listes={'vcenters': [VC], 'systemes': [SYS]}, motif='ajout', auteur='adm')
    c = signee()
    assert r['n'] == c.n == n + 1 and c.config['vcenters'] == [VC] and c.config['systemes'] == [SYS]
    assert m.op('listes_comparer', listes={'vcenters': [VC], 'systemes': [SYS]})['conforme'] is True
    assert m.op('listes_enregistrer', avant=li.listes(c.config), listes=li.listes(c.config))['inchange'] is True and signee().n == n + 1


def test_base_modifiee_hors_de_l_interface_jamais_signee(ln):
    """Disque de données monté ailleurs : système pointé vers une autre adresse."""
    li, m, s, t = ln
    m.op('listes_enregistrer', avant=VIDE, listes={'vcenters': [], 'systemes': [SYS]})
    n, faux = signee().n, {'vcenters': [], 'systemes': [{**SYS, 'adresse': '203.0.113.9', 'empreinte': FP2}]}
    assert m.op('listes_comparer', listes=faux)['conforme'] is False
    with pytest.raises(m.Refus):
        m.op('listes_enregistrer', avant=faux, listes={'vcenters': [VC], 'systemes': faux['systemes']})
    assert signee().n == n and signee().config['systemes'] == [SYS]


@pytest.mark.parametrize('mauvais', [{'vcenters': [{**VC, 'hote': 'a b'}]}, {'vcenters': [{**VC, 'port': 0}]}, {'vcenters': [{**VC, 'mdp': 'x'}]},
                                     {'systemes': [{**SYS, 'empreinte': ''}]}, {'systemes': [{**SYS, 'nom': 'a\nb'}]}, {'systemes': [SYS, SYS]},
                                     {'vcenters': 'x'}])
def test_entrees_refusees(ln, mauvais):
    li, m, *_ = ln
    with pytest.raises(ValueError):
        m.FORMAT.valider({'identite': IDENTITE, **mauvais})
    r = m.op('listes_enregistrer', avant=VIDE, listes=mauvais)                 # écartée et dite, jamais un blocage du reste
    assert r.get('inchange') or signee().config['systemes'] == [SYS]


def test_retour_a_une_ancienne_version_ne_rend_rien_de_retire(ln):
    li, m, *_ = ln
    m.op('listes_enregistrer', avant=VIDE, listes={'vcenters': [VC], 'systemes': [SYS]})
    ancienne = signee().config
    m.op('listes_enregistrer', avant=li.listes(ancienne), listes=VIDE)
    d = module('cycle').revenir(signee().config, ancienne)
    assert d['vcenters'] == [] and d['systemes'] == []


def test_remettre_la_version_signee(ln):
    li, m, *_ = ln
    d = m.FORMAT.valider({'identite': IDENTITE, 'systemes': [SYS]})
    li.base = {'vcenters': [VC], 'systemes': [{**SYS, 'adresse': '203.0.113.9'}]}
    r = m.FORMAT.appliquer(d)
    assert r['listes'] and li.base == {'vcenters': [], 'systemes': [SYS]}
    li.ordres.clear()
    m.FORMAT.appliquer(d)
    assert [o[0] for o in li.ordres] == ['listes']                             # conforme : rien n'est écrit
    li.base = dict(VIDE)
    with pytest.raises(RuntimeError, match='à déclarer de nouveau'):           # son jeton n'est pas dans la version signée
        m.FORMAT.appliquer(d)


def test_certificat_repris_d_une_sauvegarde(ln, monkeypatch, tmp_path):
    li, m, *_ = ln
    monkeypatch.setattr(m, '_run', lambda cmd, timeout=60, entree=None, brut=False: subprocess.run(cmd, input=entree, capture_output=True, text=True))

    monkeypatch.setattr(m, 'GID', os.getgid())

    def paire(n):
        k, c = tmp_path / f'{n}.key', tmp_path / f'{n}.crt'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes', '-keyout', k, '-out', c,
                        '-days', '2', '-subj', f'/CN={n}'], check=True, capture_output=True)
        return c.read_text(), k.read_text()
    (c1, k1), (_, k2) = paire('a'), paire('b')
    assert m.op('certificat_reprendre', certificat=c1, cle=k1) == {'change': True}
    assert Path(m.TLS, 'cert.pem').read_text() == c1 and Path(m.TLS, 'key.pem').stat().st_mode & 0o777 == 0o640
    assert m.op('certificat_reprendre', certificat=c1, cle=k1) == {'change': False}
    for c, k in ((c1, k2), ('x', k1)):
        with pytest.raises(m.Refus):
            m.op('certificat_reprendre', certificat=c, cle=k)
    with pytest.raises(ValueError):
        m.op('certificat_reprendre', certificat=c1)
    assert Path(m.TLS, 'key.pem').read_text() == k1


def test_enregistrement_au_deploiement(ln, monkeypatch):
    li, m, *_ = ln
    li.enregistrement_initial({}, '192.0.2.5')
    assert li.ordres == []
    p = {'kstore-vcenter.vcenter': 'vcenter.exemple.fr', 'kstore-vcenter.vcenter_user': 'adm@exemple.fr',
         'kstore-vcenter.vcenter_password': 'secret-exemple', 'kstore-vcenter.vcenter_thumbprint': FP}
    with pytest.raises(ValueError):
        li.enregistrement_initial({**p, 'kstore-vcenter.vcenter_password': ''}, '192.0.2.5')
    with pytest.raises(RuntimeError):
        li.enregistrement_initial(p, None)
    monkeypatch.setattr(li, '_ctl', lambda cmd, e=None, delai=25, reseau=False: li.ordres.append((cmd, e, reseau)) or {'etat': 'fait', 'vcenters': [VC], 'systemes': []})
    n = signee().n
    li.enregistrement_initial(p, '192.0.2.5')
    (cmd, e, reseau), = li.ordres
    assert cmd == 'vcenter-initial' and reseau and e['adresse'] == '192.0.2.5' and e['empreinte'] == FP
    assert signee().n == n + 1 and signee().config['vcenters'] == [VC]
    assert 'secret-exemple' not in json.dumps(signee().config) + ' '.join(m.journaux)


def test_mot_de_passe_jamais_en_argument(neuf, env, monkeypatch):  # noqa: F811
    m, *_ = env
    li, vus = importlib.import_module(f'{PAQUET}.listes'), []
    monkeypatch.setattr(m, 'en_compte', lambda cmd, delai, entree=None, env=None, reseau=False: vus.append((cmd, entree, env)) or
                        subprocess.CompletedProcess(cmd, 0, 'bruit\n{"etat": "fait"}\n', ''))
    assert li._ctl('vcenter-initial', {'mot_de_passe': 'secret-exemple'}, reseau=True) == {'etat': 'fait'}
    (cmd, entree, e), = vus
    assert 'secret-exemple' in entree and 'secret-exemple' not in json.dumps([cmd, e])
    monkeypatch.setattr(m, 'en_compte', lambda *a, **k: subprocess.CompletedProcess([], 0, 'pas du json', ''))
    with pytest.raises(RuntimeError):
        li._ctl('listes')


def test_programmes_de_la_sauvegarde_permis():
    x = unite('kstore-vcenter.service')['Service']['ExecPaths'].split()
    assert {'/usr/bin/smbclient', '/usr/bin/sftp', '/usr/bin/sshpass', '/usr/bin/ssh-keyscan'} <= set(x)


def test_image():
    b = (APPLIANCE / 'build-appli.sh').read_text()
    assert b.index('generer.py') < b.index('sha256sum kstore-vcenter-setup.html >> SHA256SUMS') < b.index('signer "$OUT/SHA256SUMS"')
    assert re.search(r'^[^#]*smbclient', b, re.M) and 'sshpass' in b
