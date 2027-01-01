"""Cluster HA kstore depuis le plugin (1.3.1) : nœuds (version, maintenance, mise à jour), « Mettre à jour le
cluster » et son suivi (verdict des chemins ESXi rendu à kstore), session administrateur kstore."""
import pytest

from kvcp import chemins, ha, kstore_session as ks
from kvcp.kstore import ErreurKstore

ST = {'agent': {'enabled': True, 'cluster': 'cl-test', 'node': '01a', 'peer': '01b'},
      'noeuds': [{'node': '01a', 'local': True, 'maintenance': False, 'sert': True, 'entree_possible': True, 'raison': ''},
                 {'node': '01b', 'local': False, 'maintenance': True, 'sert': False, 'entree_possible': False,
                  'raison': ''}],
      'vise': {'node': '01b', 'autorise': True, 'raison': '01b est en maintenance'}}


def test_noeuds_vus():
    n = ha.noeuds_vus(ST, {'01a': {'adresse': '192.0.2.11', 'version': '1.9.7'},
                           '01b': {'adresse': '192.0.2.12', 'version': '1.9.6'}})
    assert [(x['node'], x['version'], x['mise_a_jour_possible']) for x in n] == [('01a', '1.9.7', False), ('01b', '1.9.6', True)]
    assert 'pas en maintenance' in n[0]['raison_maj']


@pytest.fixture
def faux(monkeypatch):
    appels = []
    monkeypatch.setattr(ha, '_ha_ou_refus', lambda sid, u: (None, ST))
    monkeypatch.setattr(ha.ks, 'requete', lambda u, g, sid, m, ch, corps=None, timeout=120: (appels.append((m, ch, corps)),
                                                                                          {'ok': True, 'plan': {'id': 'p1'}})[1])
    monkeypatch.setattr(ha.store, 'audit', lambda *a, **k: None)
    return appels


def test_maintenance_confirmee_par_le_nom(faux):
    with pytest.raises(ha.ErreurHa, match='saisir le nom du nœud'):
        ha.maintenance('s1', 'u', 'g', '01a', True, '01b')
    with pytest.raises(ha.ErreurHa, match='pas en maintenance'):
        ha.maintenance('s1', 'u', 'g', '01a', False, '01a')
    with pytest.raises(ha.ErreurHa, match='nœud inconnu'):
        ha.maintenance('s1', 'u', 'g', '01z', True, '01z')
    ha.maintenance('s1', 'u', 'g', '01a', True, '01a')
    assert faux[-1] == ('POST', '/api/ha/maintenance', {'on': True, 'node': '01a', 'confirm': '01a'})


def test_entree_refusee_si_un_autre_est_en_maintenance(faux, monkeypatch):
    st = {**ST, 'noeuds': [dict(ST['noeuds'][0], entree_possible=False, raison='01b déjà en maintenance : un nœud à la fois'),
                           ST['noeuds'][1]]}
    monkeypatch.setattr(ha, '_ha_ou_refus', lambda sid, u: (None, st))
    with pytest.raises(ha.ErreurHa, match='un nœud à la fois'):
        ha.maintenance('s1', 'u', 'g', '01a', True, '01a')


def test_mise_a_jour_seulement_le_noeud_en_maintenance(faux):
    with pytest.raises(ha.ErreurHa, match='pas en maintenance'):
        ha.mettre_a_jour_noeud('s1', 'u', 'g', '01a', '01a', '123456')
    with pytest.raises(ha.ErreurHa, match='saisir le nom'):
        ha.mettre_a_jour_noeud('s1', 'u', 'g', '01b', '01a', '123456')
    ha.mettre_a_jour_noeud('s1', 'u', 'g', '01b', '01b', '123456')
    assert faux[-1] == ('POST', '/api/ha/noeud', {'action': 'update', 'node': '01b', 'confirm': '01b', 'totp': '123456'})


def test_lancer_exige_des_chemins_complets_et_attente_vsphere(faux, monkeypatch):
    avant = {'esx1|vs|naa.1': {'hote': 'esx1', 'datastore': 'vs', 'type': 'vmfs', 'lun': 'naa.1', 'accessible': True,
                               'monte': True, 'chemins': 2, 'actifs': 1, 'morts': 1, 'autres': 0}}
    monkeypatch.setattr(chemins, 'releve', lambda si, g, sid, u: avant)
    with pytest.raises(ha.ErreurHa, match='saisir le nom du cluster'):
        ha.lancer('s1', 'u', None, 'g', 'autre', '1', None, None, lambda p, a: 'op')
    with pytest.raises(ha.ErreurHa, match='chemins ESXi incomplets'):
        ha.lancer('s1', 'u', None, 'g', 'cl-test', '1', None, None, lambda p, a: 'op')
    avant['esx1|vs|naa.1'].update(actifs=2, morts=0)
    suivis = []
    r = ha.lancer('s1', 'u', None, 'g', 'cl-test', '654321', 'github', None, lambda p, a: (suivis.append((p, a)), 'op1')[1])
    m, ch, corps = faux[-1]
    assert ch == '/api/ha/maj-cluster' and corps['attente_vsphere'] is True and corps['confirm'] == 'cl-test'
    assert corps['totp'] == '654321' and r['operation'] == 'op1' and suivis == [('p1', avant)]


def test_essai_ajoute_le_controle_des_chemins(faux, monkeypatch):
    monkeypatch.setattr(chemins, 'releve', lambda si, g, sid, u: {})
    monkeypatch.setattr(ha.ks, 'requete', lambda *a, **k: {'ok': True, 'controles': [{'id': 'replication', 'ok': True}]})
    r = ha.essai('s1', 'u', None, 'g', None)
    assert r['ok'] and r['controles'][-1]['id'] == 'chemins_esxi'


# ----------------------------------------------------------------------------------------------- suivi
def plan(etat='en_cours', e_b='attente', journal=()):
    def n(e):
        return {'etat': 'en_cours', 'etapes': {'chemins_esxi': {'etat': e}}}
    return {'id': 'p1', 'etat': etat, 'attente_vsphere': True, 'ordre': ['01b', '01a'], 'cible': '1.9.8',
            'noeuds': {'01b': n(e_b), '01a': n('attente')}, 'journal': list(journal)}


def test_a_controler():
    assert ha.a_controler(plan(e_b='encours'), set()) == ['01b']
    assert ha.a_controler(plan(e_b='encours'), {('p1', '01b')}) == []
    assert ha.a_controler(dict(plan(e_b='encours'), attente_vsphere=False), set()) == []
    assert ha.a_controler(plan(etat='planifie', e_b='encours'), set()) == []


def test_lignes_nouvelles():
    p = plan(journal=[{'t': 1, 'n': '01b', 'msg': 'a'}, {'t': 2, 'n': '01b', 'msg': 'b'}])
    l, vu = ha.lignes_nouvelles(p, 1)
    assert l == ['kstore 01b : b'] and vu == 2


class Op:
    def __init__(self):
        self.lignes, self.etapes = [], []

    def log(self, m):
        self.lignes.append(m)

    def etape(self, nom, p=None):
        self.etapes.append((nom, p))

    def renouveler(self):
        self.renouvele = getattr(self, 'renouvele', 0) + 1

    def proteger(self, nom):
        self.protege = nom


class SI:
    def CurrentTime(self):
        return 0


def test_piloter_rend_le_verdict_puis_finit(monkeypatch):
    plans = [plan(e_b='attente'), plan(e_b='encours'), plan(e_b='encours'), dict(plan(e_b='encours'), etat='fini')]
    postes = []

    class K:
        timeout = 30

        def _ok(self, m, ch, corps=None):
            if m == 'POST':
                postes.append(corps)
                return {'ok': True}
            return {'plan': plans.pop(0) if len(plans) > 1 else plans[0]}
    monkeypatch.setattr(ha.systemes, 'client', lambda sid, a='': K())
    releves = [{'esx1|vs|naa.1': {'hote': 'esx1', 'datastore': 'vs', 'type': 'vmfs', 'lun': 'naa.1', 'accessible': True,
                                  'monte': True, 'chemins': 2, 'actifs': n, 'morts': 2 - n, 'autres': 0, 'connecte': True}}
               for n in (1, 2)]
    monkeypatch.setattr(chemins, 'releve', lambda si, g, sid, u: releves.pop(0) if len(releves) > 1 else releves[0])
    avant = {'esx1|vs|naa.1': dict(releves[1]['esx1|vs|naa.1'])}
    ha.reserver('s1', 'op')
    op = Op()
    r = ha.piloter(op, SI(), 'g', 's1', 'u', 'p1', avant, dormir=lambda s: None)
    assert r['etat'] == 'fini' and r['verdicts'] == [('p1', '01b')]
    assert postes == [{'plan': 'p1', 'noeud': '01b', 'ok': True, 'detail': postes[0]['detail']}]
    assert postes[0]['detail'].startswith('chemins complets')
    assert op.protege == 'maj_cluster'                         # commencée : plus jamais interrompue
    assert any('en attente' in x for x in op.lignes)          # premier relevé : un chemin mort
    assert 's1' not in ha._pilotes                             # suivi libéré


def test_piloter_verdict_negatif_apres_le_delai(monkeypatch):
    t = [0.0]
    plans = [plan(e_b='encours'), dict(plan(e_b='encours'), etat='arrete', erreur='chemins incomplets')]
    postes = []

    class K:
        timeout = 30

        def _ok(self, m, ch, corps=None):
            if m == 'POST':
                postes.append(corps)
                return {'ok': True}
            return {'plan': plans.pop(0) if len(plans) > 1 else plans[0]}
    monkeypatch.setattr(ha.systemes, 'client', lambda sid, a='': K())
    monkeypatch.setattr(chemins, 'releve', lambda si, g, sid, u: {})
    monkeypatch.setattr(chemins, 'verdict', lambda a, b: (False, 'esx1 : 2 chemin(s) mort(s)'))

    def dormir(s):
        t[0] += s
    ha.reserver('s1', 'op')
    with pytest.raises(ha.ErreurHa, match='arrêtée par kstore'):
        ha.piloter(Op(), SI(), 'g', 's1', 'u', 'p1', {}, dormir=dormir, maintenant=lambda: t[0])
    assert postes and postes[0]['ok'] is False and 'mort' in postes[0]['detail']
    assert 's1' not in ha._pilotes


def test_un_seul_suivi_par_cluster():
    ha.reserver('s9', 'op1')
    with pytest.raises(ha.ErreurHa, match='tourne déjà'):
        ha.reserver('s9', 'op2')
    ha.liberer('s9')


# ----------------------------------------------------------------------------------------------- session kstore
class FauxKstore:
    """Kstore simulé : connexion locale, /api/me, routes protégées par le cookie et le jeton CSRF."""
    reponses = {}

    def __init__(self, adresse, port, empreinte, jeton=None, acteur='', timeout=30):
        self.adresse = adresse

    def requete(self, methode, chemin, corps=None, entetes=None):
        return self._requete(self.adresse, methode, chemin, corps, entetes)

    def _requete(self, adresse, methode, chemin, corps=None, entetes=None):
        FauxKstore.vu.append((methode, chemin, corps, dict(entetes or {})))
        if chemin == '/api/login/local':
            if corps['password'] != 'bon':
                return 401, {'key': 'auth.refus'}, {}
            if not corps['totp']:
                return 401, {'key': 'auth.totp_requis'}, {}
            return 200, {'ok': True}, {'Set-Cookie': 'kstore_session=C1; HttpOnly; Secure; Path=/'}
        if chemin == '/api/me':
            return 200, {'name': 'kstore-admin', 'role': FauxKstore.role, 'csrf': 'X1', 'totp': True,
                         'method_label': 'Compte local'}, {}
        return FauxKstore.reponses.get(chemin, (200, {'ok': True}, {}))


@pytest.fixture
def kstore_faux(monkeypatch):
    FauxKstore.vu, FauxKstore.role, FauxKstore.reponses = [], 'admin', {}
    monkeypatch.setattr(ks, 'Kstore', FauxKstore)
    monkeypatch.setattr(ks.systemes, 'lire', lambda sid: {'adresse': '192.0.2.11,192.0.2.12', 'port': 443,
                                                          'empreinte': 'aa'})
    monkeypatch.setattr(ks.systemes, 'client', lambda sid, a='': FauxKstore('192.0.2.11', 443, 'aa'))
    monkeypatch.setattr(ks.store, 'audit', lambda *a, **k: None)
    ks._sessions.clear()
    return FauxKstore


def test_session_ouverte_gardee_en_memoire(kstore_faux):
    with pytest.raises(ks.ErreurSessionKstore) as e:
        ks.ouvrir('VSPHERE.LOCAL\\admin', 'g', 's1', 'kstore-admin', 'bon', '')
    assert e.value.code == 'kstore.session.totp_requis'
    with pytest.raises(ks.ErreurSessionKstore) as e:
        ks.ouvrir('VSPHERE.LOCAL\\admin', 'g', 's1', 'kstore-admin', 'faux', '123456')
    assert e.value.statut == 401
    s = ks.ouvrir('VSPHERE.LOCAL\\admin', 'g', 's1', 'kstore-admin', 'bon', '123456')
    assert s == {'ouverte': True, 'compte': 'kstore-admin', 'adresse': '192.0.2.11', 'totp': True,
                 'methode': 'Compte local', 'depuis': s['depuis']}
    assert 'cookie' not in s and 'csrf' not in s
    assert ks.etat('vsphere.local\\ADMIN', 'g', 's1')['ouverte']          # même utilisateur, casse indifférente
    assert not ks.etat('autre', 'g', 's1')['ouverte']                      # session propre à chaque utilisateur
    assert ks.etat('VSPHERE.LOCAL\\admin', 'G', 's1')['ouverte']      # GUID, casse indifférente
    assert not ks.etat('VSPHERE.LOCAL\\admin', 'autre', 's1')['ouverte']   # même nom sur un autre vCenter : autre personne
    ks.requete('VSPHERE.LOCAL\\admin', 'g', 's1', 'POST', '/api/ha/maintenance', {'on': True})
    _, ch, _, h = kstore_faux.vu[-1]
    assert ch == '/api/ha/maintenance' and h == {'Cookie': 'kstore_session=C1', 'X-CSRF-Token': 'X1'}


def test_compte_non_admin_refuse(kstore_faux):
    kstore_faux.role = 'operator'
    with pytest.raises(ks.ErreurSessionKstore) as e:
        ks.ouvrir('u', 'g', 's1', 'op', 'bon', '123456')
    assert e.value.code == 'kstore.session.droits' and not ks.etat('u', 'g', 's1')['ouverte']
    assert kstore_faux.vu[-1][1] == '/api/logout'


def test_session_expiree_ou_reauth_refusee(kstore_faux):
    ks.ouvrir('u', 'g', 's1', 'kstore-admin', 'bon', '123456')
    kstore_faux.reponses['/api/ha/noeud'] = (401, {'key': 'auth.reauth'}, {})
    with pytest.raises(ks.ErreurSessionKstore) as e:
        ks.requete('u', 'g', 's1', 'POST', '/api/ha/noeud', {})
    assert e.value.code == 'kstore.session.reauth' and ks.etat('u', 'g', 's1')['ouverte']     # code faux : session gardée
    kstore_faux.reponses['/api/ha/noeud'] = (401, {'key': 'auth.session'}, {})
    with pytest.raises(ks.ErreurSessionKstore) as e:
        ks.requete('u', 'g', 's1', 'POST', '/api/ha/noeud', {})
    assert e.value.code == 'kstore.session.expiree' and not ks.etat('u', 'g', 's1')['ouverte']
    with pytest.raises(ks.ErreurSessionKstore) as e:
        ks.requete('u', 'g', 's1', 'GET', '/api/ha', None)
    assert e.value.code == 'kstore.session.absente'


def test_erreur_kstore_rendue(kstore_faux):
    ks.ouvrir('u', 'g', 's1', 'kstore-admin', 'bon', '123456')
    kstore_faux.reponses['/api/ha/maj-cluster'] = (400, {'detail': 'contrôles préalables en échec : réplication'}, {})
    with pytest.raises(ErreurKstore, match='réplication'):
        ks.requete('u', 'g', 's1', 'POST', '/api/ha/maj-cluster', {})


def test_inactivite_et_deconnexion(kstore_faux, monkeypatch):
    ks.ouvrir('u', 'g', 's1', 'kstore-admin', 'bon', '123456')
    ks._sessions[('u', 'g', 's1')]['vu'] -= ks.INACTIVITE + 1
    assert not ks.etat('u', 'g', 's1')['ouverte']
    ks.ouvrir('u', 'g', 's1', 'kstore-admin', 'bon', '123456')
    ks.fermer('u', 'g', 's1')
    assert not ks.etat('u', 'g', 's1')['ouverte'] and kstore_faux.vu[-1][1] == '/api/logout'


def test_cookie_de():
    assert ks.cookie_de({'set-cookie': 'kstore_session=abc.def; HttpOnly; Path=/'}) == 'abc.def'
    assert ks.cookie_de({'Content-Type': 'x'}) is None


def test_clusters_par_adresses(monkeypatch):
    monkeypatch.setattr(ha.systemes, 'lister', lambda: [
        {'id': 's1', 'nom': 'cl-a', 'adresse': '192.0.2.11,192.0.2.12', 'version': '1.9.7', 'systeme': None},
        {'id': 's2', 'nom': 'seul', 'adresse': '192.0.2.20', 'version': '1.9.7', 'systeme': {'ha': None}}])
    assert [c['id'] for c in ha.clusters()] == ['s1']


@pytest.mark.parametrize('methode, route, corps', [
    ('POST', 'maintenance', {'node': '01a', 'on': True, 'confirm': '01a'}),
    ('POST', 'noeud/maj', {'node': '01b', 'confirm': '01b', 'totp': '123456'}),
    ('POST', 'maj-cluster/essai', {}), ('POST', 'maj-cluster', {'confirm': 'cl-test', 'totp': '123456'}),
    ('POST', 'maj-cluster/arreter', {}), ('POST', 'maj-cluster/acquitter', {}), ('DELETE', 'session', None)])
def test_session_kstore_d_un_autre_vcenter_refusee(kstore_faux, monkeypatch, methode, route, corps):
    """Même nom d'utilisateur sur deux vCenter enregistrés : la session kstore ouverte depuis A ne sert jamais depuis B."""
    from fastapi.testclient import TestClient

    from kvcp import app
    a, b = 'aaaaaaaa-0000-4000-8000-000000000001', 'bbbbbbbb-0000-4000-8000-000000000002'
    monkeypatch.setattr(app.vcsession, 'session', lambda jeton, guid: (type('Si', (), {'content': type('C', (), {'rootFolder': None})})(),
                                                                       'VSPHERE.LOCAL\\Administrator'))
    monkeypatch.setattr(app.vcsession, 'exiger', lambda *a: None)
    monkeypatch.setattr(ha, '_ha_ou_refus', lambda sid, u: (None, ST))
    monkeypatch.setattr(ha.chemins, 'releve', lambda *a: {})
    monkeypatch.setattr(ha.chemins, 'verdict', lambda *a: (True, ''))
    c = TestClient(app.app, base_url='https://testserver')

    def h(guid):
        return {'X-Kvcp-Session': 'jeton-' + guid[:4], 'X-Kvcp-Vc': guid}
    r = c.post('/kvcp/api/ha/s1/session', json={'compte': 'kstore-admin', 'mot_de_passe': 'bon', 'code': '123456'}, headers=h(a))
    assert r.status_code == 200 and r.json()['ouverte'], r.text
    n = len(kstore_faux.vu)
    r = c.request(methode, '/kvcp/api/ha/s1/' + route, json=corps, headers=h(b))
    if route == 'session':
        assert r.status_code == 200
    else:
        assert (r.status_code, r.json()['code']) == (401, 'kstore.session.absente'), r.text
    assert len(kstore_faux.vu) == n                                     # rien n'est parti vers kstore
    assert ks.etat('vsphere.local\\administrator', a.upper(), 's1')['ouverte']      # celle de A reste ouverte
