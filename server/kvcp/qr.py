"""QR code SVG (côté serveur) de l'URI otpauth:// d'un compte TOTP de kstore.

Depuis 1.2.0 : ksocle.acces (bibliothèque commune). La bibliothèque « qrcode » (BSD) vient du paquet Debian
python3-qrcode de l'image (système immuable, 1.3.0 : chaque mise à jour remplace toute l'image), sinon d'une copie
kvcp/_vendor/qrcode si elle existe (installation de développement). Aucune dépendance à Pillow (image SvgPathImage)."""
from __future__ import annotations

import os

from ksocle import acces as _acces

_VENDOR = os.path.join(os.path.dirname(__file__), '_vendor')


def otpauth(secret: str, utilisateur: str, hote: str = '') -> str:
    """URI otpauth:// (RFC 6238 : SHA-1, 6 chiffres, 30 s) ; libellé « kstore (<hôte>):<compte> » comme kstore."""
    if len(secret or '') > 64:               # secrets de kstore : 16 à 64 caractères base32
        raise ValueError('secret TOTP invalide')
    return _acces.totp_uri(secret, utilisateur, 'kstore', hote)


def svg(donnees: str) -> str:
    """SVG du QR code (chemin noir, fond transparent : l'interface le pose sur un cadre blanc)."""
    return _acces.qr_svg(donnees, _VENDOR if os.path.isdir(os.path.join(_VENDOR, 'qrcode')) else None)
