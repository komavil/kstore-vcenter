# SPDX-License-Identifier: AGPL-3.0-or-later
"""Dépôt des OVA et ISO : taille limitée, espace libre gardé, aucun fichier provisoire laissé par un envoi qui n'aboutit pas."""
import asyncio
import hashlib
import io
import os
import tarfile
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from kvcp import app, config, ova


def une_ova(taille_ovf: int = 0) -> bytes:
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode='w') as t:
        d = b'<Envelope/>'.ljust(taille_ovf)
        i = tarfile.TarInfo('kstore.ovf')
        i.size = len(d)
        t.addfile(i, io.BytesIO(d))
    return b.getvalue()


@pytest.fixture
def depot(tmp_path, monkeypatch):
    d = tmp_path / 'ova'
    monkeypatch.setattr(config, 'OVA_CACHE', str(d))
    monkeypatch.setattr(ova, 'RESERVE', 0)
    monkeypatch.setattr(app.vcsession, 'exiger', lambda *a: None)
    si = SimpleNamespace(content=SimpleNamespace(rootFolder=None))
    app.plugin.dependency_overrides[app.ctx] = lambda: app.Ctx(si, 'EXEMPLE\\exploitant', 'g', 'j')
    yield d
    app.plugin.dependency_overrides.clear()


def envoyer(corps, nom='kstore.ova'):
    return TestClient(app.app, base_url='https://testserver').post('/kvcp/api/ova', params={'nom': nom}, content=corps)


def test_depot_accepte_et_empreinte(depot):
    b = une_ova()
    r = envoyer(b)
    assert r.status_code == 200 and r.json() == {'nom': 'kstore.ova', 'taille': len(b), 'sha256': hashlib.sha256(b).hexdigest()}
    assert sorted(os.listdir(depot)) == ['kstore.ova', 'kstore.ova.sha256'] and ova.lister_cache()[0]['sha256'] == r.json()['sha256']


def test_trop_grand_refuse_annonce_ou_non(depot, monkeypatch):
    monkeypatch.setattr(ova, 'TAILLE_MAX', 100_000)
    assert envoyer(b'x' * 100_001).status_code == 413                             # taille annoncée : refusé avant d'écrire
    r = envoyer(b'x' * 10_000 for _ in range(1000))                               # envoi sans taille annoncée
    assert r.status_code == 413 and 'taille' in r.json()['detail'] and os.listdir(depot) == []


def test_disque_presque_plein(depot, monkeypatch):
    monkeypatch.setattr(ova, 'RESERVE', 1 << 62)
    assert envoyer(une_ova()).status_code == 507 and os.listdir(depot) == []


@pytest.mark.parametrize('nom, corps', [('a.ova', b'quelconque'), ('a.iso', b'x' * 40000), ('b.ova', une_ova((4 << 20) + 1)),
                                        ('../a.ova', b''), ('a.txt', b'')])
def test_fichier_refuse_efface(depot, nom, corps):
    assert envoyer(corps, nom).status_code == 400
    assert not depot.exists() or os.listdir(depot) == []


def test_refus_garde_le_fichier_deja_depose(depot):
    b = une_ova()
    assert envoyer(b).status_code == 200 and envoyer(b'autre').status_code == 400
    assert (depot / 'kstore.ova').read_bytes() == b and len(os.listdir(depot)) == 2


@pytest.mark.parametrize('coupure', ['client', 'annulation'])
def test_envoi_coupe(depot, coupure):
    """Connexion fermée par le navigateur, ou requête annulée à l'arrêt du service."""
    async def essai():
        recu = asyncio.Event()

        async def receive():
            if not recu.is_set():
                recu.set()
                return {'type': 'http.request', 'body': b'x' * 5000, 'more_body': True}
            if coupure == 'client':
                return {'type': 'http.disconnect'}
            await asyncio.Event().wait()

        async def send(_):
            pass
        t = asyncio.create_task(app.plugin({'type': 'http', 'method': 'POST', 'path': '/kvcp/api/ova', 'raw_path': b'/kvcp/api/ova', 'root_path': '',
                                            'scheme': 'https', 'query_string': b'nom=kstore.ova', 'headers': [], 'server': ('t', 443),
                                            'client': ('127.0.0.1', 1), 'http_version': '1.1'}, receive, send))
        await recu.wait()
        for _ in range(200):
            if t.done() or (depot.exists() and any(f.stat().st_size or coupure == 'annulation' for f in depot.iterdir())):
                break
            await asyncio.sleep(0.01)
        if coupure == 'annulation':
            assert os.listdir(depot)                                              # l'envoi était bien en cours
            t.cancel()
        await asyncio.gather(t, return_exceptions=True)
    asyncio.run(essai())
    assert os.listdir(depot) == []


def test_restes_d_un_arret_brutal_effaces_au_demarrage(depot):
    depot.mkdir()
    for n in ('kstore.ova.part', 'kstore.ova.abc.part', 'kstore.ova'):
        (depot / n).write_bytes(b'x')
    ova.nettoyer()
    assert os.listdir(depot) == ['kstore.ova']


class Reponse(io.BytesIO):
    def __init__(self, b, annonce=None):
        super().__init__(b)
        self.headers = {} if annonce is None else {'Content-Length': str(annonce)}


@pytest.mark.parametrize('cas', ['taille', 'empreinte', 'coupure'])
def test_telechargement_en_echec_ne_laisse_rien(depot, monkeypatch, cas):
    b = une_ova()

    class Coupee(Reponse):
        def read(self, n=-1):
            d = super().read(100)
            if not d or self.tell() > 200:
                raise OSError('connexion perdue')
            return d
    monkeypatch.setattr(ova, '_https', lambda *a: Coupee(b) if cas == 'coupure' else Reponse(b))
    if cas == 'taille':
        monkeypatch.setattr(ova, 'TAILLE_MAX', 100)
    with pytest.raises((ova.ErreurOva, OSError)):
        ova.telecharger('https://exemple.test/kstore.ova', '0' * 64, lambda t: None)
    assert os.listdir(depot) == []


def test_telechargement_verifie(depot, monkeypatch):
    b = une_ova()
    monkeypatch.setattr(ova, '_https', lambda *a: Reponse(b, len(b)))
    p = ova.telecharger('https://exemple.test/kstore.ova', hashlib.sha256(b).hexdigest(), lambda t: None)
    assert open(p, 'rb').read() == b and len(os.listdir(depot)) == 2
