"""Image Docker (KVCP_CONTENEUR=1) : jamais l'appliance immuable (/proc/cmdline est celui de l'hôte Docker),
port publié vers vCenter écrit dans les réglages par l'entrypoint, Dockerfile et docker-compose livrés cohérents
(non root uid 950, HEALTHCHECK, labels OCI, HTTPS de bout en bout, ksocle-maj désactivé par défaut)."""
import os
import re
import subprocess
import sys

import pytest

RACINE = os.path.join(os.path.dirname(__file__), '..')


def _lire(*p):
    with open(os.path.join(RACINE, *p), encoding='utf-8') as f:
        return f.read()


def test_jamais_appliance_en_conteneur():
    """Sans les variables de l'unité systemd de l'appliance : ni moteur root, ni accès scellés."""
    code = 'from kvcp import config, listes; print(bool(config.APPLIANCE), repr(listes.MOTEUR.chemin))'
    env = {k: v for k, v in os.environ.items() if not k.startswith('KSTORE_VCENTER_')}
    r = subprocess.run([sys.executable, '-c', code], env={**env, 'KVCP_CONTENEUR': '1', 'PYTHONPATH': os.path.join(RACINE, 'server')},
                       capture_output=True, text=True)
    assert r.stdout.split() == ['False', "''"], r.stderr


def test_entrypoint_port_publie(tmp_path):
    """L'entrypoint écrit KVCP_PORT_PUBLIE dans reglages.json (port vu par vCenter), refuse un port hors limites ;
    certificat déjà présent : pas de régénération. Le service n'est pas lancé (commande « status » sans vCenter :
    argparse sort en erreur, après le travail de l'entrypoint)."""
    etc = tmp_path / 'etc'
    (etc / 'tls').mkdir(parents=True)
    (etc / 'tls' / 'serveur.crt').write_text('x')
    (etc / 'tls' / 'serveur.key').write_text('x')
    env = {**os.environ, 'KVCP_ETC': str(etc), 'KVCP_VAR': str(tmp_path / 'var'), 'KVCP_PORT_PUBLIE': '9443',
           'PYTHONPATH': os.path.join(RACINE, 'server'), 'PATH': os.path.dirname(sys.executable) + ':/usr/bin:/bin'}
    script = os.path.join(RACINE, 'conteneur', 'entrypoint.sh')
    r = subprocess.run(['sh', script, '--version-inconnue'], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode != 0                      # argparse refuse l'argument : seule la préparation a eu lieu
    import json
    assert json.loads((etc / 'reglages.json').read_text())['port'] == 9443
    assert (etc / 'tls' / 'serveur.crt').read_text() == 'x'
    env['KVCP_PORT_PUBLIE'] = '70000'
    r = subprocess.run(['sh', script, '--version-inconnue'], env=env, capture_output=True, text=True, timeout=60)
    assert 'hors limites' in r.stderr


def test_dockerfile():
    d = _lire('Dockerfile')
    assert re.search(r'^USER 950:950$', d, re.M) and 'HEALTHCHECK' in d and 'KVCP_CONTENEUR=1' in d
    for lab in ('title', 'version', 'licenses', 'source', 'description'):
        assert f'org.opencontainers.image.{lab}' in d, lab


def test_compose():
    yaml = pytest.importorskip('yaml')
    c = yaml.safe_load(_lire('deploiement', 'docker-compose.yml'))
    s = c['services']
    app = s['kstore-vcenter']
    assert 'profiles' not in app and app['read_only'] is True and app['cap_drop'] == ['ALL']
    assert 'no-new-privileges:true' in app['security_opt']
    for n in ('ksocle-maj', 'ksocle-maj-proxy', 'ksocle-maj-init'):
        assert s[n]['profiles'] == ['maj'], n
    assert not any('docker.sock' in v for v in app.get('volumes', []))
    # HTTPS de bout en bout : le port publié est celui annoncé à vCenter
    assert app['ports'] == ['${KVCP_ECOUTE:-0.0.0.0}:${KVCP_PORT_HTTPS:-443}:8443']
    assert app['environment']['KVCP_PORT_PUBLIE'] == '${KVCP_PORT_HTTPS:-443}'
    assert s['ksocle-maj']['environment']['KSOCLE_MAJ_SERVICES'] == 'kstore-vcenter'
