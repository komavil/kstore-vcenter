"""Sauvegarde de l'application (fichier .kbak, norme commune des applis : docs/norme-sauvegarde-applis.md du workspace).

Le fichier de sauvegarde n'est pas un fichier de configuration : il remet l'appliance **exactement** dans son état
(base complète : systèmes kstore et leurs jetons, vCenter enregistrés, BMC et identifiants chiffrés, politiques de
snapshots et leurs exécutions, opérations, historique de capacité, journal d'audit, réglages ; clé des secrets au
repos ; comptes, jetons d'API et connexions d'entreprise de l'administration ; certificat et clé TLS ; enregistrement préparé au déploiement).

Format binaire .kbak v1 (octet pour octet celui de la norme) :
  1. ``KBAK1\\n`` ;
  2. en-tête JSON sur une ligne terminée par ``\\n`` : ``{"format":1,"app","version","created","host","sha256"
     (hex de l'archive tar.zst en clair),"kdf":{"name":"scrypt","log_n":18,"r":8,"p":1,"salt"},"cipher":
     {"name":"AES-256-GCM","nonce"}}`` ;
  3. le reste : AES-256-GCM (étiquette de 16 octets en fin) de l'archive tar + zstd ; clé = scrypt(phrase UTF-8,
     sel, N=2^18, r=8, p=1, 32 octets ; depuis ksocle 0.5.0, les fichiers en N=2^15 restent lus) ; données
     authentifiées = les octets exacts de la ligne d'en-tête sans ``\\n`` ;
  4. dans le tar : ``manifest.json`` en premier (``{"app","version","created","host","files":[{"path","size",
     "sha256"}]}``) puis les éléments sous ``data/``.

Éléments : ``data/etc/<chemin sous /etc/kstore-vcenter>``, ``data/var/<chemin sous /var/lib/kstore-vcenter>`` (la base
SQLite copiée par l'API de sauvegarde de SQLite, cohérente à chaud), ``data/kvcp/resume.json`` (contenu, pour l'aperçu).
Exclus : cache des OVA, mises à jour, médias virtuels en cours, les sauvegardes elles-mêmes, clé des sessions et code
de premier accès de cette machine.

Depuis 1.2.0, le format .kbak, les destinations et la planification viennent de la bibliothèque commune ksocle (copie
figée dans kvcp/_vendor/) ; ce module garde ce qui est propre à kstore-vcenter (éléments sauvegardés, remise en place,
secrets chiffrés, journal, planificateur). Sauvegarde planifiée (fil du service, comme les politiques de snapshots)
vers SMB 2/3 (smbclient), NFS v3 (libnfs, sans montage ni droit root) ou SFTP (OpenSSH sftp + sshpass), rétention N fichiers de cette appliance. Phrase de passe
et mot de passe de la destination chiffrés par la clé de l'appliance (``crypto``), jamais renvoyés à l'interface.
"""
from __future__ import annotations

import datetime as _dt
import io
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import syslog
import tempfile
import threading
import time

from cryptography.exceptions import InvalidTag
from fastapi import HTTPException

from . import __version__, config, crypto, store, travaux
from ksocle import appbackup as _ab, destinations as _dest, erreurs as _err, kbak as _kbak  # noqa: E402

APP = 'kstore-vcenter'
MAGIC = _kbak.MAGIC
EXTENSION = _kbak.EXTENSION
LOG_N, R, P = _kbak.SCRYPT['log_n'], _kbak.SCRYPT['r'], _kbak.SCRYPT['p']
PHRASE_MIN = _kbak.PHRASE_MIN
TAILLE_MAX = 1 << 30
RETENTION_DEFAUT = _ab.RETENTION_DEFAUT
HEURE_DEFAUT = _ab.HEURE_DEFAUT
LOCAL_GARDER = 3
AVANT_GARDER = 5
PORTS_DESTINATION = {'smb': 445, 'nfs': 2049, 'sftp': 22}
REDEMARRAGE_ATTENDU = 300            # secondes : passé ce délai sans redémarrage, le service accepte de nouveau les opérations

# éléments propres à la machine ou volumineux, jamais sauvegardés (chemins relatifs à VAR / ETC)
EXCLUS_VAR = ('kvcp.sqlite', 'kvcp.sqlite-wal', 'kvcp.sqlite-shm', 'kvcp.sqlite-journal', 'ova', 'maj', 'media', 'appbackup', 'securite', 'travaux', 'etc')
# clé des sessions et code de premier accès : propres à cette machine
SECRETS_MACHINE = ('secrets/session.key', 'secrets/enroll-code')
EXCLUS_ETC: tuple = ()
IDENTITE_ETC = ('tls/serveur.crt', 'tls/serveur.key')
IDENTITE = tuple('data/etc/' + x for x in IDENTITE_ETC)

# Erreurs : celles de ksocle (codes, messages FR / EN) ; codes propres à kstore-vcenter ajoutés sans rien remplacer.
ErreurSauvegarde = _err.ErreurSauvegarde
MESSAGES = _err.MESSAGES
for _code, _msg in {
    'sans_destination': ("Aucune destination réglée.", 'No destination configured.'),
    'fichier': ("Fichier de sauvegarde introuvable.", 'Backup file not found.'),
    'taille': ("Fichier de sauvegarde trop gros (1 Gio au plus).", 'Backup file too large (1 GiB at most).'),
    'en_cours': ("Une sauvegarde ou une restauration est déjà en cours.", 'A backup or restore is already running.'),
    'operations': ("Restauration refusée, son redémarrage couperait ce qui est en cours : {fr}. Attendre la fin, puis recommencer.",
                   'Restore refused, its restart would interrupt what is in progress: {en}. Wait for the end, then try again.'),
    'signature': ("Restauration annulée : la configuration signée du système immuable n'a pas pu être écrite "
                  "({detail}) ; l'état d'avant la restauration est remis.",
                  'Restore cancelled: the signed configuration of the immutable system could not be written '
                  '({detail}); the state from before the restore is back.'),
}.items():
    MESSAGES.setdefault(_code, _msg)


def detail(e: ErreurSauvegarde) -> dict:
    """{code, message, message_en} pour l'interface."""
    return {'code': 'appbackup.' + e.code, 'message': e.message('fr'), 'message_en': e.message('en')}


# ---------------------------------------------------------------------------------------------------------------
# Noms, versions, format .kbak v1 (ksocle.kbak)

def _maintenant() -> _dt.datetime:
    return _dt.datetime.now().astimezone()


def hote() -> str:
    return socket.gethostname() or 'appliance'


_hote_nom = _kbak.hote_propre
NOM_RE = _kbak.NOM_RE
nom_valide = _kbak.nom_valide
version_tuple = _kbak.version_tuple
verifier_phrase = _kbak.verifier_phrase
deriver_cle = _kbak.deriver_cle


def nom_fichier(h: str, version: str, quand: _dt.datetime | None = None) -> str:
    """kstore-vcenter-<nom d'hôte>-<AAAAMMJJ-HHMMSS>-v<version>.kbak (heure locale de l'appliance)."""
    return _kbak.nom_fichier(APP, h, version, quand or _maintenant())


def creer(elements: list[tuple[str, bytes]], phrase: str, *, app: str = APP, version: str = __version__,
          host: str | None = None, quand: _dt.datetime | None = None) -> bytes:
    """Fichier .kbak complet. ``elements`` : (chemin sous data/, contenu)."""
    return _kbak.creer_octets(elements, phrase, app=app, version=version, hote=host or hote(),
                              quand=quand or _maintenant())


def lire_entete(data: bytes) -> tuple[dict, bytes, int]:
    """(en-tête, ligne brute, position du chiffré). Lisible sans phrase de passe."""
    f = io.BytesIO(data)
    h, ligne = _kbak.lire_entete_flux(f)
    return h, ligne, f.tell()


def entete_fichier(chemin: str) -> dict:
    return _kbak.lire_entete(chemin)


def ouvrir(data: bytes, phrase: str, *, app: str = APP, version_installee: str = __version__) -> dict:
    """Contrôle complet (ksocle.kbak.ouvrir_octets). Rend {entete, manifest, elements: {chemin: octets}}."""
    if len(data) > TAILLE_MAX:
        raise ErreurSauvegarde('taille')
    return _kbak.ouvrir_octets(data, phrase or '', app=app, version_installee=version_installee)


# ---------------------------------------------------------------------------------------------------------------
# État de l'appliance : collecte et remise en place

def _exclu_var(rel: str) -> bool:
    premier = rel.split('/', 1)[0]
    return premier in EXCLUS_VAR or rel in SECRETS_MACHINE or rel.endswith(('.tmp', '.part', '.partiel'))


def _exclu_etc(rel: str) -> bool:
    return rel.split('/', 1)[0] in EXCLUS_ETC or rel.endswith(('.tmp', '.part', '.partiel'))


def _fichiers(racine: str, exclu) -> list[str]:
    out = []
    if not os.path.isdir(racine):
        return out
    for d, dossiers, fichiers in os.walk(racine):
        rel_d = os.path.relpath(d, racine)
        dossiers[:] = sorted(x for x in dossiers if not exclu(os.path.normpath(os.path.join(rel_d, x))))
        for f in sorted(fichiers):
            rel = os.path.normpath(os.path.join(rel_d, f)).replace(os.sep, '/')
            p = os.path.join(d, f)
            if not exclu(rel) and os.path.isfile(p) and not os.path.islink(p):
                out.append(rel)
    return out


def copier_sqlite(source: str) -> bytes:
    """Copie cohérente à chaud de la base (API de sauvegarde SQLite)."""
    with tempfile.TemporaryDirectory(prefix='kbak-db-', dir=_dossier('tmp')) as t:
        cible = os.path.join(t, 'kvcp.sqlite')
        src = sqlite3.connect(f'file:{source}?mode=ro', uri=True, timeout=30)
        dst = sqlite3.connect(cible)
        try:
            src.backup(dst)
            dst.execute('PRAGMA journal_mode=DELETE')
        finally:
            dst.close()
            src.close()
        with open(cible, 'rb') as f:
            return f.read()


def _n(table: str) -> int | None:
    try:
        return store.q(f'SELECT COUNT(*) AS n FROM {table}')[0]['n']
    except sqlite3.Error:
        return None


def resume() -> dict:
    """Contenu sauvegardé (aperçu avant restauration)."""
    r = config.reglages()
    return {'adresse': r.get('adresse'), 'port': r.get('port'),
            'systemes': [x['nom'] for x in store.q('SELECT nom FROM systeme ORDER BY nom')],
            'vcenters': [x['hote'] for x in store.q('SELECT hote FROM vcenter ORDER BY hote')],
            'bmc': _n('bmc'), 'politiques': _n('politique'), 'executions': _n('execution'),
            'operations': _n('operation'), 'audit': _n('socle_audit'), 'capacite': _n('capacite'),
            'compte_admin': _compte_admin(),
            'certificat': os.path.exists(config.TLS_CERT)}


def _compte_admin() -> bool:
    try:
        return bool(store.q("SELECT 1 FROM socle_comptes WHERE role='admin' LIMIT 1"))
    except sqlite3.Error:
        return False


def elements_etat(certificat: bool = True) -> list[tuple[str, bytes]]:
    """`certificat` : celui du service et sa clé, sous le même nom que ce serveur soit une appliance ou un conteneur."""
    store.conn()                                    # base créée si absente (schéma complet)
    out = [('data/var/kvcp.sqlite', copier_sqlite(config.DB))]
    for prefixe, racine, exclu in (('data/var/', config.VAR, _exclu_var), ('data/etc/', config.ETC, _exclu_etc)):
        for rel in _fichiers(racine, exclu):
            if prefixe + rel not in IDENTITE:
                with open(os.path.join(racine, rel), 'rb') as f:
                    out.append((prefixe + rel, f.read()))
    for nom, p in zip(IDENTITE, (config.TLS_CERT, config.TLS_KEY), strict=True):
        if certificat and os.path.isfile(p):
            with open(p, 'rb') as f:
                out.append((nom, f.read()))
    out.append(('data/kvcp/resume.json', json.dumps(resume(), ensure_ascii=False, indent=1).encode()))
    return out


def _ecrire(chemin: str, data: bytes, mode: int = 0o600):
    os.makedirs(os.path.dirname(chemin), mode=0o700, exist_ok=True)
    tmp = chemin + '.tmp'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, chemin)


def apercu(o: dict) -> dict:
    h, el = o['entete'], o['elements']
    try:
        contenu = json.loads(el.get('data/kvcp/resume.json', b'{}'))
    except ValueError:
        contenu = {}
    reg = config.reglages()
    actuelle, ailleurs = reg.get('adresse'), config.APPLIANCE and contenu.get('port') not in (None, reg.get('port'))
    return {'app': h['app'], 'version': h['version'], 'created': h['created'], 'host': h['host'],
            'sha256': h['sha256'], 'elements': len(el), 'taille_donnees': sum(len(d) for d in el.values()),
            'contenu': contenu, 'version_installee': __version__, 'hote_actuel': hote(),
            'adresse_actuelle': actuelle,
            'identite_conservee': bool(actuelle and contenu.get('adresse') and (contenu.get('adresse') != actuelle or ailleurs)),
            'migrations': h.get('generation', 0) < _kbak.GENERATION or version_tuple(h['version']) < version_tuple(__version__)}


def remettre(o: dict) -> dict:
    """Remet l'état de la sauvegarde. Les arbres VAR et ETC prennent le contenu de la sauvegarde (hors exclus) ; la
    base est remplacée par l'API de sauvegarde SQLite (connexions ouvertes comprises). Si l'adresse publiée de la
    sauvegarde diffère de celle de cette appliance, l'identité réseau de cette appliance (certificat TLS, adresse
    publiée) est gardée : le plugin est alors à réenregistrer dans vCenter.
    Accès à l'administration : ceux de la sauvegarde. Ceux de cette machine sont gardés si elle n'en porte aucun qui permette
    d'administrer (aucun compte administrateur). Appliance : le certificat est à root, `reprendre_certificat` le lui demande."""
    from . import administration
    el = o['elements']
    ap = apercu(o)
    garder = ap['identite_conservee']
    reg_actuels = config.reglages()
    ecrits, retires = 0, []
    cibles = {}
    gardes = None
    garder_tls = garder or config.APPLIANCE
    if 'data/var/kvcp.sqlite' in el and not administration.porte_des_acces(el['data/var/kvcp.sqlite'], _dossier('tmp')):
        gardes = administration.relever_acces()
    for chemin, d in el.items():
        if chemin.startswith('data/var/') and chemin != 'data/var/kvcp.sqlite':
            rel = os.path.normpath(chemin[len('data/var/'):]).replace(os.sep, '/')
            if rel.startswith('..') or _exclu_var(rel):         # exclus jamais écrits (marques, alertes, état…)
                continue
            cibles[os.path.join(config.VAR, rel)] = d
        elif chemin.startswith('data/etc/'):
            rel = os.path.normpath(chemin[len('data/etc/'):]).replace(os.sep, '/')
            if rel.startswith('..') or _exclu_etc(rel) or (garder_tls and rel in IDENTITE_ETC):
                continue
            cibles[os.path.join(config.ETC, rel)] = d
    for racine, exclu in ((config.VAR, _exclu_var), (config.ETC, _exclu_etc)):
        for rel in _fichiers(racine, exclu):
            p = os.path.join(racine, rel)
            if p in cibles or (garder_tls and racine == config.ETC and rel in IDENTITE_ETC) or \
                    (gardes is not None and racine == config.VAR and rel.startswith('secrets/')):
                continue
            os.unlink(p)
            retires.append(p)
    for p, d in cibles.items():
        _ecrire(p, d, 0o644 if p == config.TLS_CERT else 0o600)
        ecrits += 1
    if 'data/var/kvcp.sqlite' in el:
        with tempfile.TemporaryDirectory(prefix='kbak-db-', dir=_dossier('tmp')) as t:
            src_p = os.path.join(t, 'kvcp.sqlite')
            with open(src_p, 'wb') as f:
                f.write(el['data/var/kvcp.sqlite'])
            src = sqlite3.connect(f'file:{src_p}?mode=ro', uri=True)
            try:
                src.backup(store.conn())
            finally:
                src.close()
        store.conn().executescript(store.SCHEMA)        # sauvegarde d'une version antérieure : tables ajoutées
        administration.reprendre_acces(gardes)
        ecrits += 1
    voulus = reg_actuels if garder else ap['contenu']
    if voulus.get('adresse'):
        config.ecrire_reglages({**config.reglages(), **{k: voulus[k] for k in ('adresse', 'port') if voulus.get(k)}})
    crypto._cle = None                                  # clé des secrets au repos relue (celle de la sauvegarde)
    return {'ecrits': ecrits, 'retires': len(retires), 'identite_conservee': garder, 'acces_conserves': gardes is not None}


# ---------------------------------------------------------------------------------------------------------------
# Dossiers locaux

def _dossier(sous: str = '') -> str:
    d = os.path.join(config.VAR, 'appbackup', sous) if sous else os.path.join(config.VAR, 'appbackup')
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def _local() -> str:
    return _dossier('local')


def _avant() -> str:
    return _dossier('avant-restauration')


def _recus() -> str:
    return _dossier('recus')


def _lister_local(d: str) -> list[dict]:
    out = []
    for n in sorted(os.listdir(d), reverse=True):
        p = os.path.join(d, n)
        if n.endswith(EXTENSION) and os.path.isfile(p):
            try:
                h = entete_fichier(p)
            except (ErreurSauvegarde, OSError):
                h = {'fichier': n, 'taille': os.path.getsize(p)}
            out.append({'nom': n, 'taille': os.path.getsize(p), 'version': h.get('version'),
                        'created': h.get('created'), 'host': h.get('host')})
    return out


def _retenir_local(d: str, garder: int):
    for n in sorted((x for x in os.listdir(d) if x.endswith(EXTENSION)), reverse=True)[garder:]:
        os.unlink(os.path.join(d, n))


def chemin_fichier(nom: str) -> str:
    """Fichier local désigné par l'interface : « local/<nom> », « avant-restauration/<nom> » ou « recus/<nom> »."""
    m = re.fullmatch(r'(local|avant-restauration|recus)/([^/]+)', str(nom or ''))
    if not m:
        raise ErreurSauvegarde('fichier')
    nom_valide(m.group(2))
    p = os.path.join(_dossier(m.group(1)), m.group(2))
    if not os.path.isfile(p):
        raise ErreurSauvegarde('fichier')
    return p


def creer_local(phrase: str, dossier: str | None = None) -> str:
    data = creer(elements_etat(), phrase)
    p = os.path.join(dossier or _local(), nom_fichier(hote(), __version__))
    _ecrire(p, data)
    return p


def deposer(data: bytes) -> dict:
    """Fichier envoyé par le navigateur (restauration) : rangé dans recus/, en-tête rendu (lisible sans phrase)."""
    if len(data) > TAILLE_MAX:
        raise ErreurSauvegarde('taille')
    h, _, _ = lire_entete(data)
    d = _recus()
    _retenir_local(d, 4)
    nom = f'depot-{_maintenant().strftime("%Y%m%d-%H%M%S")}-{secrets.token_hex(4)}{EXTENSION}'
    _ecrire(os.path.join(d, nom), data)
    return dict(h, fichier='recus/' + nom, taille=len(data))


# ---------------------------------------------------------------------------------------------------------------
# Réglages (base : réglage « appbackup ») et secrets (réglage « appbackup.secrets », chiffré par la clé de l'appliance)

HOTE_RE, SEGMENT_RE, UTIL_RE, DOMAINE_RE = _dest.HOTE_RE, _dest.SEGMENT_RE, _dest.UTIL_RE, _dest.DOMAINE_RE


def reglages_defaut() -> dict:
    return _ab.reglages_defaut()


def valider_destination(d: dict) -> dict:
    return _dest.valider_destination(d, tuple(PORTS_DESTINATION))


def valider_reglages(d: dict) -> dict:
    return _ab.valider_reglages(d, tuple(PORTS_DESTINATION))


def reglages() -> dict:
    try:
        return valider_reglages(store.reglage('appbackup', reglages_defaut()))
    except ErreurSauvegarde:
        return reglages_defaut()


def _secrets() -> dict:
    blob = store.reglage('appbackup.secrets')
    if not blob:
        return {}
    try:
        return json.loads(crypto.dechiffrer(blob, 'appbackup.secrets'))
    except (ValueError, InvalidTag):
        return {}


def _mot_de_passe(r: dict, saisi=None) -> str:
    """Mot de passe saisi, sinon celui enregistré : jamais envoyé à une autre machine que celle pour laquelle il l'a été."""
    if saisi:
        return saisi
    garde = _secrets().get('mot_de_passe', '')
    if garde and _dest.mot_de_passe_ailleurs(reglages()['destination'], valider_destination(r)):
        raise ErreurSauvegarde('destination_mdp')
    return garde


def _secrets_ecrire(s: dict):
    store.regler('appbackup.secrets', crypto.chiffrer(json.dumps(s), 'appbackup.secrets'))


def _preparer(saisie) -> tuple[dict, dict, str]:
    """(réglages, secrets, mot de passe saisi) contrôlés, rien d'écrit. saisie = {reglages, phrase?, mot_de_passe?} ; phrase / mot de
    passe absents ou vides = inchangés ; ``effacer_mot_de_passe`` = vrai pour l'effacer."""
    saisie = saisie if isinstance(saisie, dict) else {}
    r = valider_reglages(saisie.get('reglages') or {})
    s = _secrets()
    if saisie.get('phrase'):
        s['phrase'] = verifier_phrase(saisie['phrase'])
    mdp = saisie.get('mot_de_passe')
    mdp = mdp if isinstance(mdp, str) else ''
    if mdp:
        if len(mdp) > 256 or '\n' in mdp:
            raise ErreurSauvegarde('champ', champ='mot_de_passe')
        s['mot_de_passe'] = mdp
    elif saisie.get('effacer_mot_de_passe') or not r['destination'].get('hote'):
        s.pop('mot_de_passe', None)
    else:
        _mot_de_passe(r['destination'])
    if r['actif'] and not s.get('phrase'):
        raise ErreurSauvegarde('phrase_absente')
    return r, s, mdp


def reglages_sensibles(saisie) -> bool:
    """Preuve d'identité exigée ? Oui pour ce qui décide de qui pourra ouvrir la sauvegarde et de l'endroit où elle part (phrase,
    destination, son mot de passe, donné ou effacé), et pour ce qui en prive l'administrateur (planification coupée, moins de copies
    gardées). Heure, fréquence, planification remise, plus de copies : non."""
    r, s, mdp = _preparer(saisie)
    avant = reglages()
    return bool(saisie.get('phrase') or mdp or s.get('mot_de_passe') != _secrets().get('mot_de_passe')
                or r['destination'] != avant['destination'] or avant['actif'] and not r['actif'] or r['retention'] < avant['retention'])


def enregistrer_reglages(saisie: dict, acteur: str) -> dict:
    r, s, mdp = _preparer(saisie)
    store.regler('appbackup', r)
    _secrets_ecrire(s)
    store.audit(acteur, 'appbackup.reglages', r['destination']['type'] if r['destination'].get('hote') else '',
                'ok', {'actif': r['actif'], 'heure': r['heure'], 'frequence': r['frequence'],
                       'retention': r['retention'], 'destination': Destination.decrire_r(r['destination'])
                       if r['destination'].get('hote') else None,
                       'phrase_changee': bool(saisie.get('phrase')), 'mot_de_passe_change': bool(mdp)})
    return etat()


def _etat_exec() -> dict:
    return store.reglage('appbackup.etat', {}) or {}


def etat() -> dict:
    r, s, e = reglages(), _secrets(), _etat_exec()
    prochaine = prochaine_echeance(r, _maintenant())
    return {'reglages': r, 'phrase_definie': bool(s.get('phrase')), 'mot_de_passe_defini': bool(s.get('mot_de_passe')),
            'prochaine': prochaine.isoformat(timespec='minutes') if prochaine else None,
            'derniere_tentative': e.get('derniere_tentative'), 'derniere_reussite': e.get('derniere_reussite'),
            'dernier_echec': e.get('dernier_echec'),
            'en_echec': bool(e.get('dernier_echec') and (e.get('dernier_echec') or {}).get('t', 0) >
                             (e.get('derniere_reussite') or {}).get('t', 0)),
            'historique': e.get('historique') or [], 'locales': _lister_local(_local()),
            'avant_restauration': _lister_local(_avant()), 'restauration': store.reglage('appbackup.restauration'),
            'ports': PORTS_DESTINATION, 'outils': outils()}


def _libnfs_presente() -> bool:
    try:
        return bool(_dest.libnfs())
    except ErreurSauvegarde:
        return False


def outils() -> dict:
    return {'zstd': bool(shutil.which('zstd')), 'smbclient': bool(shutil.which('smbclient')),
            'sftp': bool(shutil.which('sftp')), 'sshpass': bool(shutil.which('sshpass')),
            'libnfs': _libnfs_presente()}


# ---------------------------------------------------------------------------------------------------------------
# Destinations (ksocle.destinations, moteur « cli » : smbclient, libnfs, sftp + sshpass)

class Destination(_dest.Destination):
    """Dossier distant des sauvegardes : envoyer, lister (plus récent d'abord), recuperer, supprimer, tester."""

    def __init__(self, r: dict, mot_de_passe: str = '', delai: int = 60):
        super().__init__(r, mot_de_passe or '', dossier_etat=_dossier('tmp'), delai=delai, moteur='cli',
                         types=tuple(PORTS_DESTINATION))
        self.mdp = mot_de_passe or ''

    decrire_r = staticmethod(_dest.decrire)

    def envoyer(self, local: str, nom: str):
        super().envoyer(local, nom)
        vu = next((e for e in self.lister() if e['nom'] == nom), None)
        if not vu:
            raise ErreurSauvegarde('destination', detail=f'{nom} absent après écriture')
        if vu['taille'] != os.path.getsize(local):
            raise ErreurSauvegarde('destination', detail=f'{nom} : {vu["taille"]} octets écrits, '
                                                         f'{os.path.getsize(local)} attendus')

    def lister(self) -> list[dict]:
        return sorted(super().lister(), key=lambda e: e['nom'], reverse=True)

    def tester(self) -> dict:
        t0 = time.time()
        r = super().tester()
        return dict(r, ms=int((time.time() - t0) * 1000))

    def appliquer_retention(self, h: str, garder: int) -> list[str]:
        return super().appliquer_retention(APP, h, garder)


def a_supprimer(noms: list[str], h: str, garder: int) -> list[str]:
    """Fichiers de CETTE appliance au-delà des ``garder`` plus récents (le nom porte la date)."""
    return _dest.a_supprimer(noms, APP, h, garder)


prochaine_echeance = _ab.prochaine_echeance
a_lancer = _ab.a_lancer


def destination(saisie: dict | None = None) -> Destination:
    """Destination décrite dans la requête (essai avant d'enregistrer) ou celle des réglages ; mot de passe de la
    requête s'il est donné, sinon celui enregistré."""
    saisie = saisie if isinstance(saisie, dict) else {}
    r = saisie.get('destination') or reglages()['destination']
    if not str((r or {}).get('hote') or '').strip():
        raise ErreurSauvegarde('sans_destination')
    return Destination(r, _mot_de_passe(r, saisie.get('mot_de_passe')))


# ---------------------------------------------------------------------------------------------------------------
# Exécution, journal, alerte

_verrou = threading.Lock()


class _marque:
    """Marque « opération en cours » (sauvegarde, restauration) dans le dossier de la sauvegarde : le système
    immuable refuse tout redémarrage (« nettoyage », bascule, mise à jour) tant qu'elle est là (15 min au plus)."""

    def __init__(self, nom: str):
        self.p = os.path.join(_dossier(), nom)

    def __enter__(self):
        _ecrire(self.p, str(time.time()).encode())
        return self

    def __exit__(self, *_):
        try:
            os.unlink(self.p)
        except OSError:
            pass


def _noter(res: dict):
    e = _etat_exec()
    e['derniere_tentative'] = res['t']
    if res['ok']:
        e['derniere_reussite'] = res
    else:
        e['dernier_echec'] = res
    e['historique'] = ([{k: res.get(k) for k in ('t', 'ok', 'fichier', 'taille', 'destination', 'erreur', 'manuel',
                                                    'acteur', 'ms')}] + (e.get('historique') or []))[:30]
    store.regler('appbackup.etat', e)


@travaux.en_cours('sauvegarde')
def lancer(acteur: str, manuel: bool = True, phrase: str | None = None) -> dict:
    """Sauvegarde complète : fichier local (3 copies gardées), copie vers la destination réglée, rétention. Échec =
    journal d'audit + syslog (niveau erreur) + bandeau de la page d'administration."""
    if not _verrou.acquire(blocking=False):
        raise ErreurSauvegarde('en_cours')
    t0 = time.time()
    res = {'t': t0, 'ok': False, 'manuel': manuel, 'acteur': acteur}
    try:
        phrase = phrase or _secrets().get('phrase')
        if not phrase:
            raise ErreurSauvegarde('phrase_absente')
        with _marque('sauvegarde-en-cours'):
            chemin = creer_local(phrase)
        res.update(fichier=os.path.basename(chemin), taille=os.path.getsize(chemin))
        _retenir_local(_local(), LOCAL_GARDER)
        r = reglages()
        if r['destination'].get('hote'):
            d = Destination(r['destination'], _secrets().get('mot_de_passe', ''), delai=120)
            res['destination'] = d.decrire()
            with _marque('sauvegarde-en-cours'):
                d.envoyer(chemin, res['fichier'])
            res['retires'] = d.appliquer_retention(hote(), r['retention'])
        res['ok'] = True
    except ErreurSauvegarde as e:
        res['erreur'], res['erreur_en'] = e.message('fr'), e.message('en')
    except Exception as e:  # noqa: BLE001 — rendu tel quel (journal, bandeau)
        res['erreur'] = res['erreur_en'] = f'{type(e).__name__}: {e}'[:500]
    finally:
        _verrou.release()
    res['ms'] = int((time.time() - t0) * 1000)
    _noter(res)
    store.audit(acteur, 'appbackup.sauvegarde', res.get('fichier', ''), 'ok' if res['ok'] else 'échec',
                {k: res.get(k) for k in ('taille', 'destination', 'retires', 'erreur', 'manuel')})
    try:
        syslog.openlog('kstore-vcenter', 0, syslog.LOG_DAEMON)
        syslog.syslog(syslog.LOG_INFO if res['ok'] else syslog.LOG_ERR,
                      f'appbackup {"ok" if res["ok"] else "ECHEC"} fichier={res.get("fichier", "-")} '
                      f'destination={res.get("destination", "-")} erreur={res.get("erreur", "-")}')
    except OSError:
        pass
    return res


def tester(saisie: dict, acteur: str) -> dict:
    d = destination(saisie)
    try:
        r = d.tester()
    except ErreurSauvegarde as e:
        store.audit(acteur, 'appbackup.tester', d.decrire(), 'échec', {'erreur': e.message('fr')})
        raise
    store.audit(acteur, 'appbackup.tester', d.decrire(), 'ok', {'ms': r['ms']})
    return r


def recuperer(nom: str, saisie: dict | None = None) -> dict:
    d = destination(saisie)
    nom_valide(nom)
    local = os.path.join(_recus(), nom)
    d.recuperer(nom, local + '.part')
    if os.path.getsize(local + '.part') > TAILLE_MAX:
        os.unlink(local + '.part')
        raise ErreurSauvegarde('taille')
    os.replace(local + '.part', local)
    os.chmod(local, 0o600)
    return dict(entete_fichier(local), fichier='recus/' + nom)


def controler(fichier: str, phrase: str) -> dict:
    with open(chemin_fichier(fichier), 'rb') as f:
        data = f.read(TAILLE_MAX + 1)
    return apercu(ouvrir(data, phrase))


def reprendre_certificat(o: dict) -> None:
    """Appliance, même adresse publiée : certificat de la sauvegarde remis par root, qui contrôle que la clé lui correspond."""
    from . import listes
    el = o['elements']
    if listes.MOTEUR.chemin and all(x in el for x in IDENTITE):
        c, k = (el[x].decode('ascii', 'replace') for x in IDENTITE)
        listes.MOTEUR.appeler('certificat_reprendre', certificat=c, cle=k, relancer=False)      # relance : demander_redemarrage


def demander_redemarrage() -> str:
    """Redémarrage du service après une restauration (nouveau certificat, nouvelle clé) : le processus sort, systemd ou Docker le relance.
    Travail annoncé jusqu'à ce redémarrage, qui efface l'annonce : aucune mise en service ne s'intercale."""
    travaux.ouvrir('restauration', suite=True)

    def sortir():
        time.sleep(2)
        os._exit(75)
    threading.Thread(target=sortir, daemon=True).start()
    return 'processus'


@travaux.en_cours('restauration')
def restaurer(fichier: str, phrase: str, acteur: str, redemarrer: bool = True) -> dict:
    """Contrôles complets, sauvegarde automatique de l'état courant (même phrase de passe, dossier
    avant-restauration, 5 gardées), remise en place, entrée au journal d'audit (base restaurée), redémarrage.
    Système immuable : version signée des vCenter et systèmes restaurés, puis copie scellée des accès, écrites avant le
    redémarrage ; échec = état d'avant la restauration remis et erreur (sinon le démarrage annulerait la restauration)."""
    if not _verrou.acquire(blocking=False):
        raise ErreurSauvegarde('en_cours')
    redemarre = False
    try:
        # opérations en cours jamais coupées par le redémarrage du service, aucune nouvelle acceptée jusqu'à lui
        autres = travaux.reserver('restauration')
        if autres:
            raise ErreurSauvegarde('operations', **_ce_qui_tourne(autres))
        r = _restaurer(fichier, phrase, acteur)
        if redemarrer:
            r['redemarrage'] = demander_redemarrage()
            redemarre = True
        return r
    finally:
        travaux.liberer(REDEMARRAGE_ATTENDU if redemarre else 0)
        _verrou.release()


def _ce_qui_tourne(noms: list[str]) -> dict:
    from .travaux import TRAVAUX
    rows = store.q("SELECT type, objet FROM operation WHERE etat='en_cours' ORDER BY cree_le LIMIT 10")
    ops = ', '.join(f'{r["type"]} {r["objet"] or ""}'.strip() for r in rows)
    suite = f' ({ops})' if ops else ''
    return {'fr': ', '.join(TRAVAUX[n]['fr'] for n in noms) + suite, 'en': ', '.join(TRAVAUX[n]['en'] for n in noms) + suite}


def _restaurer(fichier: str, phrase: str, acteur: str) -> dict:
    with open(chemin_fichier(fichier), 'rb') as f:
        data = f.read(TAILLE_MAX + 1)
    o = ouvrir(data, phrase)
    from . import administration, listes, restauration
    listes.restauration_permise()
    with _marque('restauration-en-cours'):
        avant = creer_local(phrase, _avant())
        _retenir_local(_avant(), AVANT_GARDER)
        generation = administration.generation()
        restauration.garder()
        try:
            r = remettre(o)
            sig = listes.apres_restauration(fichier, acteur)
            if not sig.get('config_signee_erreur'):
                e = administration.apres_restauration(generation)
                if e:
                    sig = {**sig, 'config_signee_erreur': e}
            if not sig.get('config_signee_erreur') and not r['identite_conservee']:
                try:
                    reprendre_certificat(o)
                except HTTPException as e:
                    sig = {**sig, 'config_signee_erreur': str(e.detail)[:300]}
        except BaseException:
            restauration.reprendre()
            raise
        if sig.get('config_signee_erreur'):
            restauration.reprendre()
            if sig.get('config_signee') is not None:
                listes.apres_restauration(os.path.basename(avant), acteur)
            administration.apres_restauration(generation)
            store.audit(acteur, 'appbackup.restauration', os.path.basename(fichier), 'refusé', sig)
            raise ErreurSauvegarde('signature', detail=sig['config_signee_erreur'])
        restauration.valider()
        r.update(sig)
    h = o['entete']
    compte_rendu = {'t': time.time(), 'source': os.path.basename(fichier), 'host': h['host'], 'version': h['version'],
                    'created': h['created'], 'avant': os.path.basename(avant), **r}
    store.regler('appbackup.restauration', compte_rendu)
    store.audit(acteur, 'appbackup.restauration', os.path.basename(fichier), 'ok', compte_rendu)
    try:
        syslog.openlog('kstore-vcenter', 0, syslog.LOG_DAEMON)
        syslog.syslog(syslog.LOG_NOTICE, f'appbackup restauration de {os.path.basename(fichier)} '
                                         f'(sauvegarde de {h["host"]} {h["created"]}, avant : {compte_rendu["avant"]})')
    except OSError:
        pass
    return compte_rendu


# ---------------------------------------------------------------------------------------------------------------
# Planificateur (fil du service)

_arret = threading.Event()
_fil: threading.Thread | None = None


def tour(maintenant: _dt.datetime | None = None) -> dict | None:
    r = reglages()
    if not a_lancer(r, _etat_exec().get('derniere_tentative'), maintenant or _maintenant()):
        return None
    try:
        return lancer('planification', manuel=False)
    except travaux.EnPause:
        return None                 # mise en service d'une mise à jour : la sauvegarde reste à faire au tour suivant


def _boucle():
    while not _arret.wait(30):
        try:
            tour()
        except Exception as e:  # noqa: BLE001 — le fil continue ; l'erreur est journalisée
            print(f'appbackup : {type(e).__name__}: {e}', flush=True)


def demarrer():
    global _fil
    if _fil and _fil.is_alive():
        return
    _arret.clear()
    _fil = threading.Thread(target=_boucle, name='appbackup', daemon=True)
    _fil.start()
