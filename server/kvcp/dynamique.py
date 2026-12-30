# SPDX-License-Identifier: AGPL-3.0-or-later
"""Actions dynamiques du menu Datastore > kstore (1.3.1) : grisées sur un datastore qui ne vient pas d'un kstore.

vSphere Client SDK, « Dynamic Extensions for Remote Plug-ins » (VMware vSphere SDKs and Tools 9.0, chapitre du
vSphere Client SDK 8.0) : une action déclarée `"dynamic": true` sous un `menu` qui porte `dynamicUri` est demandée au
serveur du plugin à chaque ouverture du menu Actions (POST JSON {apiVersion, objectIds, locale}, en-têtes
vmware-api-session-id et vmware-api-ui-endpoint-url) ; la réponse {apiVersion, dynamicItems: [{id, visible,
relevant}]} décide. Depuis vSphere 8.0 U3 : visible=false laisse l'action dans le menu mais **inactive (grisée)**,
relevant=false la retire. Sans réponse à temps, le client masque l'action. Les choix des actions ne sont pas gardés
en cache par le client.

Règle du plugin : action grisée seulement quand on est sûr que le datastore n'est pas porté par un kstore enregistré ;
si un système kstore est injoignable et que son inventaire n'a jamais été lu, l'action reste active et la fenêtre
dit ce qu'il en est (« Ce datastore ne vient pas d'une appliance kstore » ou l'erreur). Avant 8.0 U3 (visible=false
masquait l'action) : même réponse, la fenêtre reste le garde-fou.

L'inventaire des datastores de chaque kstore est gardé 2 min en mémoire et relu en tâche de fond au-delà, pour
répondre vite (le client attend la réponse pour afficher le menu)."""
from __future__ import annotations

import threading
import time

from . import provision, systemes

API = '1.0.0.0'
ACTIONS_DATASTORE = ('kvcp.ds.agrandir', 'kvcp.ds.snapshot', 'kvcp.ds.presenter', 'kvcp.ds.supprimer')
FRAIS = 120          # inventaire d'un kstore relu au-delà (s)
BUDGET = 6           # attente au plus pour un kstore jamais lu (s)
TIMEOUT = 5          # délai d'une requête vers kstore pour ce menu (s)

_index: dict[str, tuple[float, dict, list]] = {}       # système → (lu le, système publié, datastores kstore)
_en_cours: set[str] = set()
_verrou = threading.Lock()


def _lire(sid: str, acteur: str) -> None:
    try:
        s = next((x for x in systemes.lister() if x['id'] == sid), None)
        if not s:
            return
        k = systemes.client(sid, acteur)
        k.timeout = TIMEOUT
        d = k.datastores().get('datastores') or []
        with _verrou:
            _index[sid] = (time.time(), s, d)
    except Exception:  # noqa: BLE001 — kstore injoignable : l'ancien inventaire reste (ou rien)
        pass
    finally:
        with _verrou:
            _en_cours.discard(sid)


def _relire(sid: str, acteur: str) -> threading.Thread | None:
    with _verrou:
        if sid in _en_cours:
            return None
        _en_cours.add(sid)
    t = threading.Thread(target=_lire, args=(sid, acteur), daemon=True, name=f'dyn-{sid}')
    t.start()
    return t


def index(acteur: str = '', age_max: float | None = None) -> tuple[list[tuple[dict, dict]], set[str]]:
    """(paires (système, datastore kstore) connues, systèmes dont l'inventaire est inconnu). Inventaire plus vieux
    que FRAIS : relu en tâche de fond (l'ancien sert) ; jamais lu, ou plus vieux que `age_max` : relu en attendant
    BUDGET secondes au plus."""
    sids = [s['id'] for s in systemes.lister()]
    maintenant, attendre = time.time(), []
    for sid in sids:
        e = _index.get(sid)
        if not e or maintenant - e[0] > FRAIS or (age_max is not None and maintenant - e[0] > age_max):
            t = _relire(sid, acteur)
            if t and (not e or (age_max is not None and maintenant - e[0] > age_max)):
                attendre.append(t)
    fin = time.time() + BUDGET
    for t in attendre:
        t.join(max(0.0, fin - time.time()))
    with _verrou:
        for sid in [x for x in _index if x not in sids]:       # système retiré du plugin
            _index.pop(sid, None)
        paires = [(_index[sid][1], d) for sid in sids if sid in _index for d in _index[sid][2]]
        inconnus = {sid for sid in sids if sid not in _index}
    return paires, inconnus


def oublier(sid: str | None = None) -> None:
    """Inventaire à relire (datastore créé ou supprimé par le plugin, système retiré)."""
    with _verrou:
        if sid is None:
            _index.clear()
        else:
            _index.pop(sid, None)


def kstore_ou_non(infos: list[dict], paires: list[tuple[dict, dict]], inconnus: set[str]) -> list[bool | None]:
    """Pour chaque datastore (vcops.datastore_infos) : True porté par un kstore enregistré, False sûrement pas, None
    inconnu (un kstore n'a jamais répondu)."""
    out = []
    for i in infos:
        if provision.associer(i, paires):
            out.append(True)
        else:
            out.append(None if inconnus else False)
    return out


def decider(infos: list[dict], acteur: str = '') -> list[bool | None]:
    """kstore_ou_non avec l'inventaire en mémoire ; un datastore non reconnu fait relire les inventaires de plus de
    15 s (datastore créé depuis la dernière lecture) avant de griser."""
    paires, inconnus = index(acteur)
    r = kstore_ou_non(infos, paires, inconnus)
    if False in r:
        paires, inconnus = index(acteur, age_max=15)
        r = kstore_ou_non(infos, paires, inconnus)
    return r


def reponse(actions: tuple[str, ...], kstore: list[bool | None]) -> dict:
    """Réponse du filtre : actions actives si tous les datastores choisis sont (ou peuvent être) kstore, sinon
    grisées (visible=false, relevant=true : l'action reste dans le menu, inactive)."""
    actif = bool(kstore) and all(k is not False for k in kstore)
    return {'apiVersion': API, 'dynamicItems': [{'id': a, 'visible': actif, 'relevant': True} for a in actions]}


def tout_actif(actions: tuple[str, ...] = ACTIONS_DATASTORE) -> dict:
    """Erreur côté plugin (session, vCenter non enregistré) : actions laissées actives, la fenêtre explique."""
    return reponse(actions, [None])
