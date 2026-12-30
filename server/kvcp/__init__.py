"""kstore vCenter Plugin : remote plugin du vSphere Client qui pilote un ou plusieurs systèmes kstore."""
import os as _os


def _version() -> str:
    """Version : fichier VERSION posé par la construction (appliance), sinon KVCP_VERSION (développement)."""
    try:
        with open(_os.path.join(_os.path.dirname(__file__), 'VERSION'), encoding='ascii') as f:
            return f.read().strip()
    except OSError:
        return _os.environ.get('KVCP_VERSION', '0.0.1-alpha')


__version__ = _version()
EXTENSION_KEY = 'io.github.gregoryrochevirt.kstore-vcenter'

# Bibliothèque commune ksocle (sauvegarde .kbak, destinations, TOTP / QR, composant Ports), copie figée par
# ksocle/tools/integrer.py dans _vendor/ : prioritaire sur toute autre copie installée.
import sys as _sys
_VENDOR = _os.path.join(_os.path.dirname(__file__), '_vendor')
if _os.path.isdir(_VENDOR) and _VENDOR not in _sys.path:
    _sys.path.insert(0, _VENDOR)
PROFIL_KSOCLE = 'local'


def version_ksocle() -> str:
    """Version de la bibliothèque commune figée dans kvcp/_vendor (affichée dans « À propos »)."""
    import ksocle
    return ksocle.__version__
