"""Chemins ESXi des datastores d'un kstore (1.3.1) : comptage par état, comparaison avant / après, verdict."""
from types import SimpleNamespace as NS

from kvcp import chemins


def cfg(chemins_par_lun):
    """Configuration d'hôte simulée : {naa: [états des chemins]}."""
    luns, mp = [], []
    for i, (naa, etats) in enumerate(chemins_par_lun.items()):
        luns.append(NS(key=f'k{i}', canonicalName=naa))
        mp.append(NS(lun=f'k{i}', path=[NS(pathState=e, state=None) for e in etats]))
    return NS(storageDevice=NS(scsiLun=luns, multipathInfo=NS(lun=mp)))


def vmfs(hote, actifs, morts=0, chemins_=None, accessible=True, monte=True, connecte=True):
    return {'hote': hote, 'datastore': 'vs-lun', 'type': 'vmfs', 'lun': 'naa.1', 'accessible': accessible,
            'monte': monte, 'connecte': connecte, 'chemins': chemins_ if chemins_ is not None else actifs + morts,
            'actifs': actifs, 'morts': morts, 'autres': 0}


def test_etats_chemins():
    c = cfg({'naa.1': ['active', 'active', 'dead', 'standby', 'disabled'], 'naa.2': ['active']})
    assert chemins.etats_chemins(c, 'naa.1') == {'chemins': 5, 'actifs': 3, 'morts': 1, 'autres': 1}
    assert chemins.etats_chemins(c, 'naa.3') == {'chemins': 0, 'actifs': 0, 'morts': 0, 'autres': 0}
    assert chemins.etats_chemins(None, 'naa.1')['chemins'] == 0


def test_complet_apres_la_mise_a_jour():
    avant = {'esx1|vs-lun|naa.1': vmfs('esx1', 4), 'esx2|vs-nfs': {'hote': 'esx2', 'datastore': 'vs-nfs',
                                                                    'type': 'nfs', 'accessible': True, 'monte': True}}
    ok, d = chemins.verdict(avant, dict(avant))
    assert ok and d.startswith('chemins complets : 2 hôte(s), 2 datastore(s), 4/4')


def test_chemins_morts_ou_manquants():
    avant = {'esx1|vs-lun|naa.1': vmfs('esx1', 4)}
    ok, d = chemins.verdict(avant, {'esx1|vs-lun|naa.1': vmfs('esx1', 2, morts=2)})
    assert not ok and '2 chemin(s) mort(s)' in d and '2 chemin(s) actif(s) au lieu de 4' in d
    ok, d = chemins.verdict(avant, {'esx1|vs-lun|naa.1': vmfs('esx1', 3)})
    assert not ok and 'au lieu de 4' in d


def test_datastore_perdu_inaccessible_hote_deconnecte():
    avant = {'esx1|vs-lun|naa.1': vmfs('esx1', 2), 'esx2|vs-lun|naa.1': vmfs('esx2', 2)}
    ok, d = chemins.verdict(avant, {'esx1|vs-lun|naa.1': vmfs('esx1', 2, accessible=False)})
    assert not ok and 'esx1 : vs-lun inaccessible' in d and 'esx2 : vs-lun (naa.1) plus vu' in d
    ok, d = chemins.verdict({}, {'esx1|vs-lun|naa.1': vmfs('esx1', 2, connecte=False)})
    assert not ok and 'non connecté' in d
    ok, d = chemins.verdict({}, {'esx2|vs-nfs': {'hote': 'esx2', 'datastore': 'vs-nfs', 'type': 'nfs',
                                                 'accessible': True, 'monte': False}})
    assert not ok and 'démonté' in d


def test_sans_releve_avant():
    ok, _ = chemins.verdict({}, {'esx1|vs-lun|naa.1': vmfs('esx1', 1)})
    assert ok
    ok, d = chemins.verdict({}, {'esx1|vs-lun|naa.1': vmfs('esx1', 0, chemins_=0)})
    assert not ok and '0 chemin(s) actif(s) au lieu de 1' in d
    assert chemins.verdict({}, {}) == (True, 'aucun datastore de ce kstore dans ce vCenter')


def test_detail_borne():
    apres = {f'esx{i}|vs-lun|naa.1': vmfs(f'esx{i}', 0, morts=3) for i in range(200)}
    ok, d = chemins.verdict({}, apres)
    assert not ok and len(d) <= 2000
