# SPDX-License-Identifier: AGPL-3.0-or-later
"""Module du service (`uvicorn kvcp.main:app`). Une restauration coupée en route est annulée avant toute ouverture de la base."""
from . import restauration

if restauration.au_demarrage():
    print('restauration interrompue par une coupure : état d\'avant remis', flush=True)

from . import administration  # noqa: E402
from .app import app  # noqa: E402,F401


def __getattr__(nom: str):
    """`socle` : administration commune, ouverte au premier besoin (le plugin fonctionne même si elle ne s'ouvre pas)."""
    if nom != 'socle':
        raise AttributeError(nom)
    if administration.ouvrir() is None:
        raise RuntimeError('administration non ouverte')
    return administration.courante()
