# SPDX-License-Identifier: AGPL-3.0-or-later
"""Chemins ESXi des datastores d'un système kstore (1.3.1) : contrôle « multipath complet » entre deux nœuds de
« Mettre à jour le cluster » de kstore.

Relevé par l'API vSphere, avec la session de l'utilisateur qui a lancé la mise à jour : pour chaque datastore porté
par le système kstore (correspondance du plugin) et chaque ESXi qui le monte :
- VMFS (LUN iSCSI ; NVMe-TCP de la même façon si l'ESXi l'expose dans multipathInfo) : chemins du LUN dans
  HostStorageDeviceInfo.multipathInfo, par état (active, standby, disabled, dead, unknown) ;
- NFS : montage accessible et monté (DatastoreHostMount.mountInfo) ;
- dans les deux cas : datastore accessible sur l'hôte.
Comparaison avec le relevé fait avant la mise à jour : aucun chemin mort, au moins autant de chemins actifs qu'avant,
rien de démonté ni d'inaccessible. Fonctions de comparaison pures (tests/test_chemins.py)."""
from __future__ import annotations

from pyVmomi import vim

from . import provision, vcops

ACTIFS = ('active', 'standby')        # standby : chemin vivant d'un portail ALUA en attente, compté comme présent


def _datastores(si) -> list:
    v = si.content.viewManager.CreateContainerView(si.content.rootFolder, [vim.Datastore], True)
    try:
        return list(v.view)
    finally:
        v.Destroy()


def releve(si, guid: str, sid: str, acteur: str, rafraichir: bool = True) -> dict:
    """{clé: entrée} ; clé « hôte|datastore » (NFS) ou « hôte|datastore|lun » (VMFS)."""
    liste = _datastores(si)
    par_id = {vcops.urn(d, guid): d for d in liste}
    out = {}
    vus = set()
    for info in provision.correspondance(si, guid, liste, acteur):
        kd = info.get('kstore')
        if not kd or kd.get('systeme') != sid:
            continue
        ds = par_id[info['id']]
        for m in ds.host:
            h = m.key
            mi = m.mountInfo
            base = {'hote': h.name, 'datastore': ds.name, 'accessible': bool(mi and mi.accessible),
                    'monte': bool(mi and mi.mounted), 'connecte': str(h.runtime.connectionState) == 'connected'}
            if info['nfs']:
                out[f'{h.name}|{ds.name}'] = {**base, 'type': 'nfs'}
                continue
            cfg = h.config if base['connecte'] else None
            if rafraichir and cfg and h._moId not in vus:
                vus.add(h._moId)
                try:
                    h.configManager.storageSystem.RefreshStorageSystem()
                    cfg = h.config
                except Exception:  # noqa: BLE001 — relevé fait avec l'état connu
                    pass
            for naa in info['naa'] or []:
                out[f'{h.name}|{ds.name}|{naa}'] = {**base, 'type': 'vmfs', 'lun': naa, **etats_chemins(cfg, naa)}
    return out


def etats_chemins(cfg, naa: str) -> dict:
    """Nombre de chemins du LUN `naa` sur l'hôte, par état."""
    n = {'chemins': 0, 'actifs': 0, 'morts': 0, 'autres': 0}
    if cfg is None:
        return n
    sd = cfg.storageDevice
    cles = {x.key for x in sd.scsiLun or [] if x.canonicalName == naa}
    for lun in (sd.multipathInfo.lun if sd.multipathInfo else []) or []:
        if lun.lun not in cles:
            continue
        for p in lun.path or []:
            e = str(getattr(p, 'pathState', None) or getattr(p, 'state', None) or 'unknown').lower()
            n['chemins'] += 1
            if e in ACTIFS:
                n['actifs'] += 1
            elif e == 'dead':
                n['morts'] += 1
            else:
                n['autres'] += 1
    return n


# ----------------------------------------------------------------------------------------------- comparaison (pure)
def problemes(avant: dict, apres: dict) -> list[str]:
    """Écarts entre deux relevés ; `avant` vide : contrôle du seul relevé courant."""
    out = []
    for k, a in sorted(apres.items()):
        lieu = f'{a["hote"]} : {a["datastore"]}'
        if not a.get('connecte', True):
            out.append(f'{a["hote"]} : hôte non connecté à vCenter')
            continue
        if not a['monte']:
            out.append(f'{lieu} démonté')
        elif not a['accessible']:
            out.append(f'{lieu} inaccessible')
        if a['type'] == 'vmfs':
            b = avant.get(k) or {}
            if a['morts']:
                out.append(f'{lieu} ({a["lun"]}) : {a["morts"]} chemin(s) mort(s)')
            if a['actifs'] < max(1, b.get('actifs') or 0):
                out.append(f'{lieu} ({a["lun"]}) : {a["actifs"]} chemin(s) actif(s) au lieu de {max(1, b.get("actifs") or 0)}')
    for k, b in sorted(avant.items()):
        if k not in apres:
            out.append(f'{b["hote"]} : {b["datastore"]}' + (f' ({b["lun"]})' if b.get('lun') else '')
                       + ' plus vu par l\'hôte')
    return list(dict.fromkeys(out))


def resume(r: dict) -> str:
    hotes = {x['hote'] for x in r.values()}
    dss = {x['datastore'] for x in r.values()}
    vmfs = [x for x in r.values() if x['type'] == 'vmfs']
    txt = f'{len(hotes)} hôte(s), {len(dss)} datastore(s)'
    if vmfs:
        txt += f', {sum(x["actifs"] for x in vmfs)}/{sum(x["chemins"] for x in vmfs)} chemin(s) actif(s)'
    return txt


def verdict(avant: dict, apres: dict) -> tuple[bool, str]:
    """(complet ?, détail) ; détail borné à 2000 caractères (champ du verdict rendu à kstore)."""
    p = problemes(avant, apres)
    if p:
        d = '; '.join(p)
        return False, (d[:1990] + ' …') if len(d) > 2000 else d
    return True, 'chemins complets : ' + resume(apres) if apres else 'aucun datastore de ce kstore dans ce vCenter'
