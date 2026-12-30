"""Menu Datastore > kstore (1.3.1) : actions dynamiques grisées sur un datastore qui ne vient pas d'un kstore
(vSphere Client SDK, dynamic extensions : visible=false = action inactive depuis 8.0 U3)."""
import time

from kvcp import dynamique, manifest


def info(nfs=None, naa=()):
    return {'nfs': nfs, 'naa': list(naa)}


SYS = {'id': 's1', 'nom': 'cl-test', 'adresse': '192.0.2.11,192.0.2.12'}
PAIRES = [(SYS, {'nom': 'vs-nfs', 'nfs': {'chemin': '/srv/vs-nfs', 'serveurs': ['192.0.2.10']}}),
          (SYS, {'nom': 'vs-lun', 'iscsi': {'naa': 'naa.6001405aaaa'}})]


def test_manifeste_actions_dynamiques():
    ds = manifest.manifeste()['objects']['Datastore']['menu']
    assert ds['dynamicUri'] == 'api/dynamique/datastore/actions'
    dyn = [a['id'] for a in ds['actions'] if a.get('dynamic')]
    assert tuple(dyn) == dynamique.ACTIONS_DATASTORE
    # les autres objets ne changent pas (actions toujours actives)
    assert 'dynamicUri' not in manifest.manifeste()['objects']['ClusterComputeResource']['menu']


def test_kstore_ou_non():
    i = [info(nfs={'chemin': '/srv/vs-nfs', 'serveurs': ['192.0.2.10']}), info(naa=['naa.6001405aaaa']),
         info(nfs={'chemin': '/autre', 'serveurs': ['198.51.100.1']}), info(naa=['naa.600aaaa-autre'])]
    assert dynamique.kstore_ou_non(i, PAIRES, set()) == [True, True, False, False]
    # un kstore jamais lu : pas de certitude, l'action reste active
    assert dynamique.kstore_ou_non(i, PAIRES, {'s2'}) == [True, True, None, None]


def test_reponse_grisee_ou_active():
    r = dynamique.reponse(dynamique.ACTIONS_DATASTORE, [False])
    assert r['apiVersion'] == '1.0.0.0'
    assert [x['id'] for x in r['dynamicItems']] == list(dynamique.ACTIONS_DATASTORE)
    assert all(x['visible'] is False and x['relevant'] is True for x in r['dynamicItems'])
    assert all(x['visible'] for x in dynamique.reponse(dynamique.ACTIONS_DATASTORE, [True])['dynamicItems'])
    assert all(x['visible'] for x in dynamique.reponse(dynamique.ACTIONS_DATASTORE, [None])['dynamicItems'])
    # plusieurs datastores choisis : grisé si un seul n'est pas kstore
    assert not any(x['visible'] for x in dynamique.reponse(dynamique.ACTIONS_DATASTORE, [True, False])['dynamicItems'])
    assert all(x['visible'] for x in dynamique.tout_actif()['dynamicItems'])


def test_index_garde_et_relit(monkeypatch):
    lus = []

    class K:
        timeout = 30

        def datastores(self):
            lus.append(time.time())
            return {'datastores': [PAIRES[0][1]]}
    monkeypatch.setattr(dynamique.systemes, 'lister', lambda: [SYS])
    monkeypatch.setattr(dynamique.systemes, 'client', lambda sid, a='': K())
    dynamique.oublier()
    p, inc = dynamique.index('u')
    assert inc == set() and [d['nom'] for _, d in p] == ['vs-nfs'] and len(lus) == 1
    dynamique.index('u')
    assert len(lus) == 1                      # gardé en mémoire
    # datastore non reconnu : inventaire de plus de 15 s relu avant de griser
    dynamique._index['s1'] = (time.time() - 20, SYS, [])
    r = dynamique.decider([info(nfs={'chemin': '/srv/vs-nfs', 'serveurs': ['192.0.2.10']})], 'u')
    assert r == [True] and len(lus) == 2


def test_index_kstore_injoignable(monkeypatch):
    class K:
        timeout = 30

        def datastores(self):
            raise OSError('injoignable')
    monkeypatch.setattr(dynamique.systemes, 'lister', lambda: [SYS])
    monkeypatch.setattr(dynamique.systemes, 'client', lambda sid, a='': K())
    dynamique.oublier()
    p, inc = dynamique.index('u')
    assert p == [] and inc == {'s1'}
    assert dynamique.decider([info(naa=['naa.x'])], 'u') == [None]


def test_route_dynamique_erreur_laisse_actif():
    from fastapi.testclient import TestClient
    from kvcp import app as appmod
    c = TestClient(appmod.app)
    r = c.post('/kvcp/api/dynamique/datastore/actions', json={'apiVersion': '1.0.0.0', 'objectIds': ['x'],
                                                               'locale': 'fr-FR'})
    assert r.status_code == 200 and all(x['visible'] for x in r.json()['dynamicItems'])
    r = c.post('/kvcp/api/dynamique/datastore/actions',
               json={'objectIds': ['urn:vmomi:Datastore:datastore-1:11111111-2222-3333-4444-555555555555']},
               headers={'vmware-api-session-id': 'jeton'})
    assert r.status_code == 200 and all(x['visible'] for x in r.json()['dynamicItems'])   # vCenter non enregistré
