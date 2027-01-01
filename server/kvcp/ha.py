# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cluster HA kstore depuis le plugin (1.3.1) : schéma alimenté par l'état réel, nœuds (version, mode maintenance,
mise à jour), « Mettre à jour le cluster » de kstore et contrôle des chemins ESXi entre deux nœuds.

Lecture : jeton d'API « vsphere » du système (GET /api/v1/vsphere/ha, /ha/maj-cluster, /capacites de chaque nœud).
Actions : session administrateur kstore de l'utilisateur (kstore_session.py) sur les routes de kstore elles-mêmes
(/api/ha/maintenance, /api/ha/noeud, /api/ha/maj-cluster…), avec les mêmes confirmations que la page HA de kstore
(nom du nœud ou du cluster, code TOTP ou mot de passe frais). Le plugin ne relâche aucune règle de kstore.

Contrôle des chemins ESXi (« multipath complet », idée du 2026-12-26) : **le plugin pilote, kstore garde la main**.
Le plugin lance la mise à jour avec attente_vsphere ; kstore ajoute à chaque nœud l'étape chemins_esxi et attend,
après la reconnexion des clients, le verdict du plugin (30 min au plus, sinon arrêt). Une opération du plugin
(« ha.maj_cluster », journal dans Opérations) suit le plan avec le jeton, relève les chemins par l'API vSphere avec
la session vCenter de l'utilisateur (clonée, gardée active par la boucle de suivi), compare au relevé fait avant le
lancement et rend le verdict (POST /api/v1/vsphere/ha/maj-cluster/chemins). Doc : docs/utilisation.md § Cluster HA."""
from __future__ import annotations

import threading
import time

from . import chemins, crypto, kstore_session as ks, store, systemes
from .kstore import API, ErreurKstore, Kstore

SUIVI = 10                  # période de lecture du plan (s)
ESSAIS_CHEMINS = 25 * 60    # le plugin attend au plus 25 min que les chemins reviennent (kstore : 30 min)
PERTE_PLAN = 45 * 60        # plan illisible sur les deux nœuds plus longtemps : suivi abandonné (kstore s'arrête seul)
FINS = ('fini', 'arrete', 'annule')

_pilotes: dict[str, str] = {}           # système → opération de suivi en cours
_verrou = threading.Lock()


class ErreurHa(Exception):
    def __init__(self, statut: int, detail: str, donnees: dict | None = None):
        super().__init__(detail)
        self.statut, self.detail, self.donnees = statut, detail, donnees or {}


# ----------------------------------------------------------------------------------------------- lecture (jeton)
def _ha_ou_refus(sid: str, acteur: str) -> tuple[Kstore, dict]:
    k = systemes.client(sid, acteur)
    try:
        st = k._ok('GET', API + '/ha')
    except ErreurKstore as e:
        if e.statut == 404:
            raise ErreurHa(400, 'kstore trop ancien : le schéma et les actions de cluster demandent un kstore '
                                'plus récent', {'code': 'kstore.ha_absent'}) from None
        raise
    if not (st.get('agent') or {}).get('enabled'):
        raise ErreurHa(400, 'ce système kstore n\'est pas un cluster HA', {'code': 'kstore.pas_ha'})
    return k, st


def versions(sid: str) -> dict[str, dict]:
    """Version et nom de chaque nœud, lus sur chaque adresse avec son propre jeton : {nom: {adresse, version}}."""
    r = systemes.lire(sid)
    jetons = crypto.dechiffrer(r['jeton'], f'systeme:{sid}')
    out = {}
    for a in r['adresse'].split(','):
        k = Kstore(a, r['port'], r['empreinte'], systemes.valider_un(jetons, r['adresse'], a), timeout=8)
        try:
            st, j, _ = k._requete(a, 'GET', API + '/capacites')
        except OSError as e:
            out[a] = {'adresse': a, 'version': None, 'erreur': str(e)}
            continue
        if st < 400 and isinstance(j, dict) and j.get('hostname'):
            out[j['hostname']] = {'adresse': a, 'version': j.get('kstore')}
        else:
            out[a] = {'adresse': a, 'version': None, 'erreur': f'HTTP {st}'}
    return out


def noeuds_vus(st: dict, vers: dict[str, dict]) -> list[dict]:
    """Nœuds pour l'interface : état rendu par kstore (maintenance, sert, entrée possible) + version + adresse ;
    « mise_a_jour_possible » d'après le nœud visé de kstore (seulement le nœud en maintenance qui ne sert rien)."""
    vise = st.get('vise') or {}
    out = []
    for n in st.get('noeuds') or []:
        v = vers.get(n['node']) or {}
        maj = bool(vise.get('autorise') and vise.get('node') == n['node'])
        out.append({**n, 'version': v.get('version'), 'adresse': v.get('adresse'),
                    'mise_a_jour_possible': maj,
                    'raison_maj': '' if maj else (vise.get('raison') if vise.get('node') == n['node'] else
                                                  f'{n["node"]} n\'est pas en maintenance : le mettre en maintenance d\'abord')})
    return out


def etat(sid: str, utilisateur: str, guid: str) -> dict:
    k, st = _ha_ou_refus(sid, utilisateur)
    try:
        mc = k._ok('GET', API + '/ha/maj-cluster')
    except ErreurKstore as e:
        mc = {'erreur': e.detail}
    vers = versions(sid)
    with _verrou:
        pilote = _pilotes.get(sid)
    return {'systeme': sid, 'cluster': (st.get('agent') or {}).get('cluster'), 'ha': st,
            'noeuds': noeuds_vus(st, vers), 'maj_cluster': mc, 'pilote': pilote,
            'session': ks.etat(utilisateur, guid, sid)}


def clusters() -> list[dict]:
    """Systèmes kstore enregistrés comme clusters HA (par les adresses de leurs nœuds), même injoignables au dernier
    relevé du plugin."""
    return [{'id': s['id'], 'nom': s['nom'], 'cluster': ((s.get('systeme') or {}).get('ha') or {}).get('cluster'),
             'adresse': s['adresse'], 'version': s.get('version')}
            for s in systemes.lister() if ',' in s['adresse']]


# ----------------------------------------------------------------------------------------------- actions (session)
def _noeud(st: dict, node: str) -> dict:
    n = next((x for x in st.get('noeuds') or [] if x['node'] == node), None)
    if not n:
        raise ErreurHa(400, f'nœud inconnu : {node}')
    return n


def maintenance(sid: str, utilisateur: str, guid: str, node: str, on: bool, confirm: str) -> dict:
    """Entrer / sortir du mode maintenance : procédure de kstore (entrée = bascule, synchro coupée
    proprement puis lien HA ; sortie = lien HA, synchro, puis réactivation). Confirmation : nom du nœud."""
    _, st = _ha_ou_refus(sid, utilisateur)
    n = _noeud(st, node)
    if confirm != node:
        raise ErreurHa(400, f'confirmation : saisir le nom du nœud ({node})')
    if on and not n.get('entree_possible'):
        raise ErreurHa(400, n.get('raison') or f'{node} ne peut pas entrer en maintenance')
    if not on and not n.get('maintenance'):
        raise ErreurHa(400, f'{node} n\'est pas en maintenance')
    r = ks.requete(utilisateur, guid, sid, 'POST', '/api/ha/maintenance', {'on': bool(on), 'node': node, 'confirm': node})
    store.audit(utilisateur, 'ha.maintenance', f'{node} {"on" if on else "off"}', 'ok', {'systeme': sid})
    return r


def mettre_a_jour_noeud(sid: str, utilisateur: str, guid: str, node: str, confirm: str, totp: str) -> dict:
    """Mettre à jour un nœud : seulement le nœud en maintenance qui ne sert rien (nœud visé de kstore) ; nom du nœud
    + code TOTP (ou mot de passe) frais ; système immuable : nouvelle image signée, comme la page Système immuable."""
    _, st = _ha_ou_refus(sid, utilisateur)
    vise = st.get('vise') or {}
    if vise.get('node') != node or not vise.get('autorise'):
        raise ErreurHa(400, vise.get('raison') if vise.get('node') == node else
                       f'{node} n\'est pas en maintenance : le mettre en maintenance d\'abord')
    if confirm != node:
        raise ErreurHa(400, f'confirmation : saisir le nom du nœud ({node})')
    r = ks.requete(utilisateur, guid, sid, 'POST', '/api/ha/noeud', {'action': 'update', 'node': node, 'confirm': node,
                                                                'totp': totp or ''}, timeout=180)
    store.audit(utilisateur, 'ha.noeud.update', node, 'ok', {'systeme': sid})
    return r


def _source(s) -> str:
    if s not in (None, '', 'github', 'fichiers'):
        raise ErreurHa(400, 'source : github ou fichiers')
    return s or 'github'


def essai(sid: str, utilisateur: str, si, guid: str, source: str | None) -> dict:
    """Essai à blanc de kstore (contrôles préalables, plan) + contrôle des chemins ESXi du plugin."""
    _ha_ou_refus(sid, utilisateur)
    r = ks.requete(utilisateur, guid, sid, 'POST', '/api/ha/maj-cluster/essai', {'source': _source(source)}, timeout=900)
    ok, detail = chemins.verdict({}, chemins.releve(si, guid, sid, utilisateur))
    r = dict(r)
    r['controles'] = list(r.get('controles') or []) + [{'id': 'chemins_esxi', 'ok': ok, 'detail': detail}]
    r['ok'] = bool(r.get('ok')) and ok
    return r


def lancer(sid: str, utilisateur: str, si, guid: str, confirm: str, totp: str, source: str | None,
           fenetre: dict | None, lancer_suivi) -> dict:
    """Lance « Mettre à jour le cluster » de kstore avec attente_vsphere, après un relevé des chemins ESXi qui doit
    être complet ; puis démarre le suivi (opération du plugin)."""
    _, st = _ha_ou_refus(sid, utilisateur)
    cl = (st.get('agent') or {}).get('cluster')
    if confirm != cl:
        raise ErreurHa(400, f'confirmation : saisir le nom du cluster ({cl})')
    avant = chemins.releve(si, guid, sid, utilisateur)
    ok, detail = chemins.verdict({}, avant)
    if not ok:
        raise ErreurHa(400, 'chemins ESXi incomplets avant la mise à jour : ' + detail, {'code': 'ha.chemins'})
    corps = {'confirm': cl, 'totp': totp or '', 'source': _source(source), 'attente_vsphere': True}
    if fenetre:
        corps['fenetre'] = fenetre
    r = ks.requete(utilisateur, guid, sid, 'POST', '/api/ha/maj-cluster', corps, timeout=900)
    plan = (r or {}).get('plan') or {}
    store.audit(utilisateur, 'ha.maj_cluster', cl, 'ok', {'systeme': sid, 'plan': plan.get('id'),
                                                          'cible': plan.get('cible')})
    oid = lancer_suivi(plan.get('id'), avant)
    return {**r, 'operation': oid}


def arreter(sid: str, utilisateur: str, guid: str) -> dict:
    return ks.requete(utilisateur, guid, sid, 'POST', '/api/ha/maj-cluster/arreter', {})


def acquitter(sid: str, utilisateur: str, guid: str) -> dict:
    return ks.requete(utilisateur, guid, sid, 'POST', '/api/ha/maj-cluster/acquitter', {})


# ----------------------------------------------------------------------------------------------- suivi (pilote)
def a_controler(plan: dict | None, rendus: set[tuple[str, str]]) -> list[str]:
    """Nœuds dont l'étape chemins_esxi est en cours et dont le verdict n'a pas encore été rendu pour ce plan."""
    if not plan or plan.get('etat') != 'en_cours' or not plan.get('attente_vsphere'):
        return []
    return [n for n in plan.get('ordre') or []
            if ((plan['noeuds'].get(n) or {}).get('etapes') or {}).get('chemins_esxi', {}).get('etat') == 'encours'
            and (plan['id'], n) not in rendus]


def lignes_nouvelles(plan: dict | None, vu: float) -> tuple[list[str], float]:
    """Lignes du journal de kstore postérieures à `vu` (recopiées dans le journal de l'opération)."""
    out, dernier = [], vu
    for e in (plan or {}).get('journal') or []:
        t = e.get('t') or 0
        if t > vu:
            out.append(f'kstore {e.get("n")} : {e.get("msg")}')
            dernier = max(dernier, t)
    return out, dernier


def reserver(sid: str, oid: str) -> None:
    with _verrou:
        if sid in _pilotes:
            raise ErreurHa(409, 'le suivi de la mise à jour de ce cluster tourne déjà (opération ' + _pilotes[sid] + ')')
        _pilotes[sid] = oid


def liberer(sid: str) -> None:
    with _verrou:
        _pilotes.pop(sid, None)


def piloter(op, si, guid: str, sid: str, acteur: str, plan_id: str | None, avant: dict,
            dormir=time.sleep, maintenant=time.time) -> dict:
    """Suit le plan de kstore jusqu'à sa fin ; rend le verdict des chemins ESXi de chaque nœud qui l'attend."""
    rendus: set[tuple[str, str]] = set()
    vu, lu, parti = 0.0, maintenant(), False
    op.etape('suivi de la mise à jour du cluster', 1)
    op.log('relevé avant la mise à jour : ' + (chemins.resume(avant) if avant else 'aucun (contrôle du seul état courant)'))
    try:
        while True:
            try:
                si.CurrentTime()                    # garde la session vCenter clonée active
            except Exception as e:  # noqa: BLE001
                op.log(f'session vCenter perdue : {e} — kstore arrêtera la mise à jour faute de verdict')
                raise ErreurHa(502, 'session vCenter perdue pendant le suivi') from None
            try:
                k = systemes.client(sid, acteur)
                k.timeout = 15
                v = k._ok('GET', API + '/ha/maj-cluster')
                lu = maintenant()
            except (ErreurKstore, OSError) as e:
                if maintenant() - lu > PERTE_PLAN:
                    raise ErreurHa(502, f'plan illisible depuis {PERTE_PLAN // 60} min : {e}') from None
                dormir(SUIVI)
                continue
            p = v.get('plan')
            if plan_id and (not p or p.get('id') != plan_id):
                return {'plan': plan_id, 'etat': 'remplace', 'verdicts': sorted(rendus)}
            if p and p.get('etat') == 'en_cours' and not parti:
                parti = True
                op.renouveler()                     # la fenêtre programmée a pu se faire attendre longtemps
                op.proteger('maj_cluster')
            lignes, vu = lignes_nouvelles(p, vu)
            for x in lignes:
                op.log(x)
            if p:
                faits = sum(1 for n in p['noeuds'].values() if n.get('etat') == 'fait')
                op.etape(f'{p["etat"]} — {faits}/{len(p["noeuds"])} nœud(s) en {p.get("cible")}',
                         max(1, min(99, 100 * faits // max(1, len(p['noeuds'])))))
            if not p or p.get('etat') in FINS:
                etat_ = (p or {}).get('etat') or 'absent'
                if etat_ == 'arrete':
                    raise ErreurHa(500, 'mise à jour du cluster arrêtée par kstore : ' + str(p.get('erreur') or '?'))
                return {'plan': (p or {}).get('id'), 'etat': etat_, 'verdicts': sorted(rendus)}
            for n in a_controler(p, rendus):
                ok, detail = attendre_chemins(op, si, guid, sid, acteur, n, avant, dormir, maintenant)
                try:
                    k._ok('POST', API + '/ha/maj-cluster/chemins', {'plan': p['id'], 'noeud': n, 'ok': ok,
                                                                    'detail': detail})
                    rendus.add((p['id'], n))
                    op.log(f'{n} : verdict rendu à kstore — ' + ('chemins complets' if ok else 'chemins incomplets'))
                except (ErreurKstore, OSError) as e:
                    op.log(f'{n} : verdict refusé par kstore : {e}')
            dormir(SUIVI)
    finally:
        liberer(sid)


def attendre_chemins(op, si, guid, sid, acteur, n, avant, dormir=time.sleep, maintenant=time.time) -> tuple[bool, str]:
    """Relève les chemins toutes les SUIVI secondes jusqu'à ce qu'ils soient complets, ESSAIS_CHEMINS au plus."""
    op.log(f'{n} : contrôle des chemins ESXi et des datastores')
    t0, dernier = maintenant(), ''
    while True:
        try:
            ok, detail = chemins.verdict(avant, chemins.releve(si, guid, sid, acteur))
        except Exception as e:  # noqa: BLE001 — relevé impossible : réessayé, puis verdict négatif
            ok, detail = False, f'relevé vSphere impossible : {e}'
        if ok:
            op.log(f'{n} : {detail}')
            return True, detail
        if detail != dernier:
            op.log(f'{n} : en attente — {detail}')
            dernier = detail
        if maintenant() - t0 > ESSAIS_CHEMINS:
            return False, detail
        dormir(SUIVI)
