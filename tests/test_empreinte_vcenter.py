# SPDX-License-Identifier: AGPL-3.0-or-later
"""Empreinte épinglée du certificat de vCenter : réellement appliquée par le pyVmomi des images. La version est figée (build-appli.sh,
Dockerfile, requirements-ci) : la 9 ne vérifie plus l'empreinte avec notre contexte TLS sans autorité, un serveur interposé recevrait le mot de
passe. Serveur TLS réel sur 127.0.0.1 ; un certificat inattendu ne doit jamais recevoir un appel."""
import re
import socket
import ssl
import threading
from importlib.metadata import version
from pathlib import Path

import pytest

from kvcp import cli, config, tlspin, vcregister, vcsession

RACINE = Path(__file__).resolve().parents[1]


VERSIONS = (b'<?xml version="1.0"?><namespaces version="1.0"><namespace><name>urn:vim25</name><version>8.0.3.0</version>'
            b'<priorVersions><version>8.0.2.0</version><version>7.0.3.0</version></priorVersions></namespace></namespaces>')


@pytest.fixture
def serveur(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'TLS_CERT', str(tmp_path / 'c.crt'))
    monkeypatch.setattr(config, 'TLS_KEY', str(tmp_path / 'c.key'))
    cli.certificat('127.0.0.1', [])
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(config.TLS_CERT, config.TLS_KEY)
    s = socket.create_server(('127.0.0.1', 0))
    recu: list[bytes] = []

    def servir():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            try:
                c.settimeout(5)
                with ctx.wrap_socket(c, server_side=True) as t:
                    d = t.recv(4096)
                    if d:
                        recu.append(d)
                        c = VERSIONS if d.startswith(b'GET') else b''
                        t.sendall(b'HTTP/1.1 %s X\r\nContent-Type: text/xml\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s'
                                  % (b'200' if c else b'503', len(c), c))
            except OSError:
                pass
    threading.Thread(target=servir, daemon=True).start()
    port = s.getsockname()[1]
    yield port, tlspin.lire_certificat('127.0.0.1', port)[0], recu
    s.close()


def _connecter(port, empreinte):
    vcregister.connecter('127.0.0.1', 'compte', 'secret-exemple', empreinte, port)


def _ouvrir(port, empreinte):
    vcsession.ouvrir({'hote': '127.0.0.1', 'port': port, 'empreinte': empreinte}, 'ticket-exemple')


@pytest.mark.parametrize('ouvrir', [_connecter, _ouvrir])
def test_certificat_inattendu_aucune_requete(serveur, ouvrir):
    port, bonne, recu = serveur
    with pytest.raises(Exception) as e:
        ouvrir(port, ':'.join(['AB'] * 32))
    # la liste publique des versions (GET /sdk/vimServiceVersions.xml, sans identifiant) est lue avant l'épinglage par pyVmomi
    assert all(d.startswith(b'GET /sdk/vimServiceVersions.xml ') for d in recu), 'requête envoyée à un certificat inattendu'
    recu.clear()
    assert 'humbprint' in f'{type(e.value).__name__} {e.value}'
    with pytest.raises(Exception):                   # bonne empreinte : la requête part (le serveur la refuse)
        ouvrir(port, bonne)
    assert any(d.startswith(b'POST /sdk ') for d in recu)


def test_version_figee_partout():
    v = version('pyvmomi')
    assert v.startswith('8.') and f'pyvmomi=={v}\n' in (RACINE / 'tests/requirements-ci.in').read_text()
    for f in ('appliance/build-appli.sh', 'Dockerfile'):
        assert re.findall(r'python3-pyvmomi(\S*)', (RACINE / f).read_text()) == [f'={v}-1'], f
