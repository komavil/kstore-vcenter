"""Emplacements et réglages (surchargeables par l'environnement).

Appliance : KSTORE_VCENTER_DONNEES (ksocle.appliance), certificat du dossier TLS de root, adresse et port donnés par la configuration
signée. Conteneur et essais : KVCP_VAR et KVCP_ETC."""
from __future__ import annotations

import json
import os
import stat
import tempfile

_DONNEES = os.environ.get('KSTORE_VCENTER_DONNEES', '')
APPLIANCE = bool(_DONNEES)                       # code lancé par l'appliance : service, ou commande sous son compte
VAR = _DONNEES or os.environ.get('KVCP_VAR', '/var/lib/kstore-vcenter')
ETC = os.path.join(VAR, 'etc') if APPLIANCE else os.environ.get('KVCP_ETC', '/etc/kstore-vcenter')
DB = os.path.join(VAR, 'kvcp.sqlite')
CLE = os.path.join(VAR, 'cle-donnees')          # clé AES-256 des secrets au repos (0600)
OVA_CACHE = os.path.join(VAR, 'ova')
TLS = os.environ.get('KVCP_TLS') or (os.path.join(os.path.dirname(VAR), 'tls') if APPLIANCE else os.path.join(ETC, 'tls'))
TLS_CERT = os.path.join(TLS, 'cert.pem' if APPLIANCE else 'serveur.crt')
TLS_KEY = os.path.join(TLS, 'key.pem' if APPLIANCE else 'serveur.key')
REGLAGES = os.path.join(ETC, 'reglages.json')
PORT_SERVICE = 8443                              # port d'écoute ; l'appliance publie 443 (redirection de son pare-feu)

# dépôt public des versions du plugin (recherche de mise à jour en conteneur)
KVCP_REPO = os.environ.get('KVCP_REPO', 'komavil/kstore-vcenter')
# dépôt public des versions de kstore (assistant de déploiement)
GITHUB_REPO = os.environ.get('KVCP_GITHUB_REPO', 'komavil/kstore')


def _defauts() -> dict:
    a = os.environ.get('KSTORE_VCENTER_ADRESSE_ANNONCEE', '').split('://', 1)[-1].split('/', 1)[0]
    return {'adresse': a or None, 'port': 443 if APPLIANCE else PORT_SERVICE}


def _lire() -> dict:
    try:
        with open(os.open(REGLAGES, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), encoding='utf-8') as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return {}
            d = json.loads(f.read(65536))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def reglages() -> dict:
    """Adresse et port publiés vers vCenter ; défauts sûrs si le fichier manque."""
    return {**_defauts(), **_lire()}


def ecrire_reglages(d: dict) -> None:
    """Sur l'appliance, seul ce qui diffère de la configuration signée est gardé : une adresse changée à la console suit."""
    if APPLIANCE:
        base = _defauts()
        d = {k: v for k, v in d.items() if v != base.get(k)}
    os.makedirs(ETC, mode=0o750, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=ETC, prefix='.reglages-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            os.fchmod(f.fileno(), 0o640)
            f.write(json.dumps(d, ensure_ascii=False, indent=1))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, REGLAGES)
    except BaseException:
        os.unlink(tmp)
        raise


def service_local(adresse: str, port: int) -> tuple[str, int]:
    """Où joindre ce serveur depuis lui-même : le pare-feu de l'appliance ne redirige 443 que pour ce qui vient du réseau."""
    return ('127.0.0.1', PORT_SERVICE) if APPLIANCE else (adresse, port)
