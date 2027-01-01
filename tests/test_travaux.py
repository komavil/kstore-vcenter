# SPDX-License-Identifier: AGPL-3.0-or-later
"""Travaux du plugin annoncés au moteur de l'appliance (kvcp/travaux.py sur ksocle.appliance.travaux) : opérations vCenter, politiques
de snapshots, sauvegardes, routes qui écrivent ; refus pendant une mise en service ; santé du service."""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
import types
from pathlib import Path

import pytest

from fastapi.testclient import TestClient

from conftest import H
from kvcp import __version__ as VERSION, administration, app, appbackup, config, ha, listes, operations, planif, store, travaux

RACINE = Path(__file__).resolve().parents[1]


@pytest.fixture
def service(tmp_path, monkeypatch):
    """Annonces et pause dans des dossiers d'essai."""
    monkeypatch.setattr(config, 'VAR', str(tmp_path / 'donnees'))
    monkeypatch.setenv('KSTORE_VCENTER_PAUSE', str(tmp_path / 'pause.json'))
    os.makedirs(config.VAR)
    travaux.demarrer(config.VAR)
    yield types.SimpleNamespace(d=Path(config.VAR) / 'travaux')
    travaux._commun._dossier, travaux._commun._pause = None, ''
    travaux._ouverts.clear()
    travaux.liberer()


def annonces(ici) -> list[str]:
    return sorted(p.name.split('-')[0] for p in ici.d.iterdir()) if ici.d.is_dir() else []


def en_pause(oui=True):
    f = Path(os.environ['KSTORE_VCENTER_PAUSE'])
    f.write_text(json.dumps({'fin': time.clock_gettime(time.CLOCK_BOOTTIME) + 600})) if oui else f.unlink()


# ============================================================================================== service : travaux du plugin
@pytest.fixture
def base(service, tmp_path, monkeypatch):
    """Base du plugin dans les dossiers d'essai."""
    monkeypatch.setattr(config, 'DB', os.path.join(config.VAR, 'kvcp.db'))
    c = getattr(store._local, 'c', None)
    store._local.__dict__.clear()
    store.q('SELECT 1')
    yield service
    n = getattr(store._local, 'c', None)
    if n is not None:
        n.close()
    store._local.__dict__.clear()
    if c is not None:
        c.close()


def finie(oid) -> dict:
    t = operations._threads.get(oid)
    if t:
        t.join(10)
    return operations.lire(oid) if hasattr(operations, 'lire') else store.q('SELECT * FROM operation WHERE id=?', (oid,))[0]


@pytest.mark.parametrize('type_, nom', [('datastore.creer', 'operation'), ('deploiement.vm', 'deploiement'), ('ha.maj_cluster', 'cluster')])
def test_operation_annoncee_jusqu_a_sa_fin(base, type_, nom):
    """Toute tâche vCenter du plugin passe par operations.lancer : annoncée avant de commencer, retirée réussie comme échouée."""
    for echec in (False, True):
        suite, vus = threading.Event(), []

        def travail(op):
            assert suite.wait(10)
            vus.append(annonces(base))
            if echec:
                raise RuntimeError('refus de vCenter')
        oid = operations.lancer(type_, 'essai', 'essai', 'g', travail)
        assert annonces(base) == [nom]
        t = operations._threads[oid]
        suite.set()
        t.join(10)
        assert vus == [[nom]] and annonces(base) == []
        assert store.q('SELECT etat FROM operation WHERE id=?', (oid,))[0]['etat'] == ('echec' if echec else 'termine')


def test_operation_refusee_pendant_la_pause_celle_en_cours_finit(base):
    suite = threading.Event()
    oid = operations.lancer('datastore.etendre', 'essai', 'essai', 'g', lambda op: suite.wait(10))
    t = operations._threads[oid]
    en_pause()
    with pytest.raises(travaux.EnPause):
        operations.lancer('datastore.creer', 'essai', 'essai', 'g', lambda op: None)
    assert annonces(base) == ['operation'] and len(store.q('SELECT id FROM operation')) == 1       # rien d'écrit pour la refusée
    suite.set()
    t.join(10)
    assert store.q('SELECT etat FROM operation WHERE id=?', (oid,))[0]['etat'] == 'termine' and annonces(base) == []
    # suivi d'une mise à jour de cluster que kstore a déjà acceptée : jamais laissé tomber
    t = operations._threads.get(operations.lancer('ha.maj_cluster', 'essai', 'essai', 'g', lambda op: None, suite=True))
    if t:
        t.join(10)
    assert annonces(base) == []


def test_operation_impossible_a_lancer_annonce_retiree(base, monkeypatch):
    monkeypatch.setattr(operations.threading.Thread, 'start', lambda self: (_ for _ in ()).throw(RuntimeError("can't start new thread")))
    with pytest.raises(RuntimeError):
        operations.lancer('datastore.creer', 'essai', 'essai', 'g', lambda op: None)
    assert annonces(base) == [] and store.q('SELECT etat FROM operation')[0]['etat'] == 'echec'
    monkeypatch.setattr(store, 'x', lambda *a: (_ for _ in ()).throw(RuntimeError('disque plein')))
    with pytest.raises(RuntimeError):
        operations.lancer('datastore.creer', 'essai', 'essai', 'g', lambda op: None)
    assert annonces(base) == []


def test_cluster_date_de_son_vrai_debut(service, monkeypatch):
    """Plan programmé longtemps à l'avance : l'attente compte à part, la mise à jour elle-même est protégée en entier."""
    op = operations.Op('x', travaux.ouvrir('cluster'))
    f = next(service.d.iterdir())
    os.utime(f, (time.time() - travaux.TRAVAUX['cluster']['duree'] - 60,) * 2)
    en_pause()
    monkeypatch.setattr(travaux._commun, 'ouvrir', lambda *a, **k: 1 / 0)          # disque plein : l'annonce en place est redatée, jamais perdue
    op.renouveler()
    assert time.time() - f.stat().st_mtime < 60 and annonces(service) == ['cluster']
    op.terminer()
    assert annonces(service) == []
    assert "p.get('etat') == 'en_cours' and not parti" in Path(ha.__file__).read_text()


def test_mise_a_jour_de_cluster_intouchable_une_fois_commencee(base):
    op = operations.Op('x', travaux.ouvrir('cluster'))
    assert annonces(base) == ['cluster']
    en_pause()                                              # suite d'un travail accepté : jamais refusée
    op.proteger('maj_cluster')
    op.proteger('maj_cluster')
    assert sorted(annonces(base)) == ['cluster', 'maj_cluster']
    op.terminer()
    assert annonces(base) == []


def _politique(prochaine):
    store.x('DELETE FROM politique')
    cols = {r['name']: r for r in store.q('PRAGMA table_info(politique)')}
    d = {'prochaine': prochaine, 'actif': 1}
    for n, r in cols.items():
        if n not in d and (r['notnull'] and r['dflt_value'] is None or r['pk']):
            d[n] = 0 if r['type'] in ('INTEGER', 'REAL') else 'x'
    d = {k: x for k, x in d.items() if k in cols}
    store.x(f"INSERT INTO politique({', '.join(d)}) VALUES({', '.join('?' * len(d))})", tuple(d.values()))


def test_politique_de_snapshots_annoncee_echeance_gardee(base, monkeypatch):
    vus = []
    monkeypatch.setattr(planif, 'executer', lambda p: vus.append(annonces(base)))
    monkeypatch.setattr(planif, 'prochaine', lambda p, t: t + 3600)
    _politique(time.time() - 10)
    avant = store.q('SELECT prochaine FROM politique')[0]['prochaine']
    en_pause()
    planif.tour_politiques()
    assert vus == [] and store.q('SELECT prochaine FROM politique')[0]['prochaine'] == avant       # pas perdue
    en_pause(False)
    planif.tour_politiques()
    assert vus == [['snapshot']] and annonces(base) == [] and store.q('SELECT prochaine FROM politique')[0]['prochaine'] > avant


def test_sauvegarde_planifiee_reportee(service, monkeypatch):
    en_pause()
    for f, a in ((appbackup.lancer, ('essai',)), (appbackup.restaurer, ('x', 'y'))):
        with pytest.raises(travaux.EnPause):
            f(*a)
    assert annonces(service) == [] and 'travaux' in appbackup.EXCLUS_VAR
    monkeypatch.setattr(appbackup, 'lancer', lambda *a, **k: (_ for _ in ()).throw(travaux.EnPause()))
    s = Path(appbackup.__file__).read_text()
    assert s.count("@travaux.en_cours('sauvegarde')") == s.count("@travaux.en_cours('restauration')") == 1 and 'except travaux.EnPause:' in s


# routes qui écrivent sur vCenter ou kstore sans passer par une opération, et leur travail
ECRITURES = {('POST', '/kvcp/api/politique/executer'): 'snapshot', ('PUT', '/kvcp/api/unmap'): 'operation', ('POST', '/kvcp/api/ova'): 'depot',
             ('POST', '/kvcp/api/ha/s1/maintenance'): 'kstore', ('POST', '/kvcp/api/ha/s1/noeud/maj'): 'kstore',
             ('POST', '/kvcp/api/ha/s1/maj-cluster'): 'kstore', ('POST', '/kvcp/api/ha/s1/maj-cluster/suivre'): 'kstore'}


@pytest.fixture
def plugin(service):
    app.plugin.dependency_overrides[app.ctx] = lambda: app.Ctx(types.SimpleNamespace(content=types.SimpleNamespace(rootFolder=None)), 'EXEMPLE\\exploitant', 'g', 'j')
    yield TestClient(app.app, base_url='https://testserver', headers=H, raise_server_exceptions=False)
    app.plugin.dependency_overrides.clear()


def test_extension_refus_en_clair_dans_les_deux_langues(plugin, service):
    en_pause()
    for (methode, chemin) in ECRITURES:
        r = plugin.request(methode, chemin, json={})
        assert r.status_code == 503 and r.headers['Retry-After'], (chemin, r.text)
        assert r.json() == {'detail': travaux.EnPause.detail, 'detail_en': travaux.EnPause.detail_en, 'code': 'travaux.pause'}, chemin
    assert annonces(service) == []
    assert plugin.get('/kvcp/plugin.json').status_code == 200                        # l'extension s'affiche toujours
    ts = (RACINE / 'ui/src/app/services/api.service.ts').read_text()                 # une seule porte : requêtes et envoi d'OVA
    assert "d?.code === 'travaux.pause'" in ts and ts.count('enClair(') == 3



def test_annonce_retiree_quand_la_route_echoue(plugin, service, monkeypatch):
    vus = []
    monkeypatch.setattr(app.Ctx, 'exiger', lambda *a: vus.append(annonces(service)) or 1 / 0)
    for (methode, chemin), nom in ECRITURES.items():
        vus.clear()
        r = plugin.request(methode, chemin, json={}, params={'nom': 'x.ova'})
        assert r.status_code >= 400 and annonces(service) == [], chemin
        assert vus in ([], [[nom]]), chemin


def test_envoi_annonce_des_le_premier_octet(plugin, service, monkeypatch):
    import asyncio
    vus = []
    monkeypatch.setattr(app.Ctx, 'exiger', lambda *a: None)
    monkeypatch.setattr(config, 'OVA_CACHE', str(service.d.parent / 'ova'))
    monkeypatch.setattr(store, 'audit', lambda *a, **k: None)

    async def recevoir():
        vus.append(annonces(service))
        return {'type': 'http.disconnect'} if len(vus) > 1 else {'type': 'http.request', 'body': b'x', 'more_body': True}

    async def envoyer(m):
        pass
    asyncio.run(app.plugin({'type': 'http', 'method': 'POST', 'path': '/kvcp/api/ova', 'raw_path': b'/kvcp/api/ova', 'root_path': '', 'scheme': 'https',
                            'query_string': b'nom=x.ova', 'headers': [], 'http_version': '1.1', 'server': ('x', 443), 'client': ('192.0.2.1', 1)},
                           recevoir, envoyer))
    assert vus[:2] == [['depot'], ['depot']] and annonces(service) == []
    # mêmes envois dans l'administration : sauvegarde déposée ou reprise d'un partage
    for f, chemin in (('appbackup_api.py', "post('/deposer'"), ('appbackup_api.py', "post('/destination/recuperer'")):
        assert f"@routeur.{chemin}, dependencies=[travail('depot')])" in (Path(app.__file__).parent / f).read_text()



def test_restauration_annoncee_jusqu_au_redemarrage_du_service(service, monkeypatch):
    """« ok » rendu, le service redémarre deux secondes plus tard : une mise en service qui passerait entre les deux le couperait."""
    monkeypatch.setattr(appbackup, 'threading', types.SimpleNamespace(Thread=lambda **k: types.SimpleNamespace(start=lambda: None)))
    assert appbackup.demander_redemarrage() == 'processus' and annonces(service) == ['restauration']
    travaux.demarrer(config.VAR)                            # service relancé
    assert annonces(service) == []


def test_session_controlee_avant_d_annoncer(service):
    c = TestClient(app.app, base_url='https://testserver', headers=H)
    en_pause()
    for (methode, chemin) in ECRITURES:
        assert c.request(methode, chemin, json={}).status_code in (400, 401, 403), chemin


def test_chaque_ecriture_vers_vcenter_ou_kstore_est_annoncee(service):
    """Route ajoutée plus tard sans annonce : à classer ici. Toutes les autres passent par operations.lancer (annoncé là-bas) ou
    n'écrivent que la base du plugin."""
    from fastapi.routing import APIRoute
    annoncees = {(m, r.path) for r in app.plugin.routes if isinstance(r, APIRoute) for m in r.methods if r.dependencies}
    attendues = {(m, c.replace('/kvcp', app.BASE, 1).replace('/s1/', '/{sid}/')) for m, c in ECRITURES}
    assert annoncees == attendues


def test_travail_annonce_avant_de_lire_la_pause(service, monkeypatch):
    """Le moteur pose la pause puis lit les annonces : l'ordre inverse laisserait passer un travail."""
    vus = []
    monkeypatch.setattr(travaux._commun, 'en_pause', lambda: vus.append(annonces(service)) or False)
    with travaux.en_cours('sauvegarde'), travaux.en_cours('snapshot'):
        pass
    assert vus == [['sauvegarde'], ['sauvegarde', 'snapshot']] and annonces(service) == []


def test_disque_plein_ou_restes_pieges(service, tmp_path):
    shutil.rmtree(service.d, ignore_errors=True)
    service.d.write_text('')                                # impossible d'annoncer : le travail se fait quand même
    with travaux.en_cours('operation'):
        pass
    travaux.demarrer(config.VAR)
    assert not os.path.lexists(service.d)
    (service.d / 'operation-1').mkdir(parents=True)
    service.d.chmod(0)
    travaux.demarrer(config.VAR)
    assert not service.d.exists()
    (tmp_path / 'garde').mkdir()
    (tmp_path / 'garde' / 'x').touch()
    service.d.symlink_to(tmp_path / 'garde')
    travaux.demarrer(config.VAR)
    assert not os.path.lexists(service.d) and (tmp_path / 'garde' / 'x').exists()


# ============================================================================================== santé
def test_route_de_sante(connecter, monkeypatch):
    c = connecter()
    r = c.get('/health')
    assert r.status_code == 200 and r.json()['ok'] is True and r.json()['version'] == VERSION and r.json()['administration'] == 'ok'
    fil = threading.Thread(target=lambda: None)
    fil.start()
    fil.join()
    monkeypatch.setattr(app.app.state, 'fils', [fil])                                         # tâche de fond morte
    assert (c.get('/health').status_code, c.get('/health').json()['defauts']) == (503, ['taches'])
    monkeypatch.setattr(app.app.state, 'fils', [])
    monkeypatch.setattr(store, 'q', lambda *a: (_ for _ in ()).throw(RuntimeError('/var/lib/kvcp.db illisible')))
    r = c.get('/health')
    assert r.status_code == 503 and r.json()['defauts'] == ['base'] and 'kvcp.db' not in r.text


def test_taches_suivies_pendant_la_vie_du_service(connecter, monkeypatch):
    c = connecter()
    arret = threading.Event()

    def fil():
        t = threading.Thread(target=arret.wait, daemon=True)
        t.start()
        return t
    monkeypatch.setattr(app, '_demarrage', lambda: [setattr(x, '_fil', fil()) for x in (planif, appbackup)])
    for x in (planif, appbackup):
        monkeypatch.setattr(x, '_fil', None)

    async def boucles():
        import asyncio
        await asyncio.sleep(3600)
    monkeypatch.setattr(administration, 'boucles', boucles)
    with TestClient(app.app, base_url='https://testserver', headers=H) as c:
        assert len(app.app.state.taches) == 1 and app.app.state.fils == [planif._fil, appbackup._fil] and c.get('/health').status_code == 200
        arret.set()
        planif._fil.join(5)
        assert c.get('/health').status_code == 503
    assert app.app.state.taches == [] and app.app.state.fils == []


def test_attente_ou_erreur_de_l_administration(connecter, monkeypatch):
    """Appliance : accès pas encore comparés à leur copie scellée, la mise à jour qui démarre ainsi est annulée."""
    c = connecter()
    monkeypatch.setattr(config, 'APPLIANCE', True)
    for etat, code in (('attente', 503), ('erreur', 503), ('coupee', 200), ('ok', 200)):
        monkeypatch.setattr(administration, 'etat', lambda e=etat: e)
        assert c.get('/health').status_code == code, etat


def test_boucle_des_listes_ne_meurt_pas(monkeypatch, capsys):
    e, vus = listes.Enregistreur(), []

    def tour():
        vus.append(1)
        if len(vus) == 2:
            raise SystemExit
        raise ValueError('base verrouillée')
    monkeypatch.setattr(e, 'tour', tour)
    monkeypatch.setattr(e.reveil, 'wait', lambda s: None)
    with pytest.raises(SystemExit):
        e.boucle()
    assert len(vus) == 2 and 'ValueError' in capsys.readouterr().out
