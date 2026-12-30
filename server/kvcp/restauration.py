"""Restauration d'une sauvegarde sans état à moitié écrit. L'état tient dans plusieurs fichiers (base, clé des secrets, certificat, réglages) :
une coupure entre deux laisserait une base que la clé ne déchiffre plus.

L'état en place est donc copié dans <données>/appbackup/restauration-avant avant d'être touché. Restauration complète : la copie est retirée
(`valider`). Erreur ou coupure : `reprendre` remet l'état d'avant, tout de suite ou au démarrage suivant, sous le compte du service et avant
toute ouverture de la base. Le renommage du dossier, une seule opération du disque, fait foi dans les deux sens."""
from __future__ import annotations

import os
import shutil
import sqlite3
import stat

from . import config

AVANT = 'restauration-avant'
BASE = 'data/var/kvcp.sqlite'


def _chemin(suffixe: str = '') -> str:
    return os.path.join(config.VAR, 'appbackup', AVANT + suffixe)


def _synchroniser(chemin: str) -> None:
    fd = os.open(chemin, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def garder() -> None:
    """Copie de l'état en place ; erreur (disque plein…) : rien n'est encore touché."""
    from . import appbackup as ab
    avant, prep = _chemin(), _chemin('.partiel')
    for d in (prep, _chemin('.fini')):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(prep, mode=0o700)
    try:
        for nom, d in ab.elements_etat(certificat=not config.APPLIANCE):      # appliance : certificat à root, jamais touché ici
            if nom.startswith(('data/var/', 'data/etc/')):
                ab._ecrire(os.path.join(prep, nom), d)
        for d, _, _ in os.walk(prep, topdown=False):
            _synchroniser(d)
        os.rename(prep, avant)
        _synchroniser(os.path.dirname(avant))
    except BaseException:
        shutil.rmtree(prep, ignore_errors=True)
        raise


def en_attente() -> bool:
    return os.path.lexists(_chemin())


def valider() -> None:
    """Nouvel état complet : la copie de l'ancien ne sera plus reprise."""
    os.rename(_chemin(), _chemin('.fini'))
    _synchroniser(os.path.dirname(_chemin()))
    shutil.rmtree(_chemin('.fini'), ignore_errors=True)


def reprendre() -> bool:
    """État d'avant une restauration interrompue remis en place ; vrai s'il y en avait une. Peut être coupé et recommencé."""
    from . import appbackup as ab
    from . import crypto
    avant = _chemin()
    if not en_attente():
        for reste in ('.partiel', '.fini'):
            shutil.rmtree(_chemin(reste), ignore_errors=True)
        return False
    if not stat.S_ISDIR(os.lstat(avant).st_mode):
        os.unlink(avant)
        return False
    for sous, racine, exclu in (('data/var', config.VAR, ab._exclu_var), ('data/etc', config.ETC, ab._exclu_etc)):
        source = os.path.join(avant, sous)
        voulus = [r for r in ab._fichiers(source, lambda rel: False) if f'{sous}/{r}' != BASE]
        for rel in ab._fichiers(racine, exclu):
            if rel not in voulus:
                os.unlink(os.path.join(racine, rel))
        for rel in voulus:
            p = os.path.join(racine, rel)
            with open(os.path.join(source, rel), 'rb') as f:
                ab._ecrire(p, f.read(), 0o644 if p == config.TLS_CERT else 0o600)
    remplacer_base(os.path.join(avant, BASE))
    crypto._cle = None
    valider()
    return True


def remplacer_base(source: str) -> None:
    """Base remplacée en une seule transaction (API de sauvegarde SQLite), connexions ouvertes comprises."""
    from . import store
    src = sqlite3.connect(f'file:{source}?mode=ro&immutable=1', uri=True)
    try:
        src.backup(store.conn())
    finally:
        src.close()


def au_demarrage() -> bool:
    """Reprise avant l'ouverture de la base ; vrai si une restauration interrompue a été annulée."""
    if not reprendre():
        return False
    from . import store
    store.audit('kstore-vcenter', 'appbackup.restauration', None, 'annulée', {'motif': 'restauration interrompue : état d\'avant remis'})
    return True
