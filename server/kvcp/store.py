"""Base SQLite locale : systèmes kstore, vCenter enregistrés, opérations, politiques de snapshots et leurs exécutions,
historique de capacité, réglages. Comptes, jetons, accès centralisé et journal d'audit sont ceux du socle commun (tables
socle_* de la même base, kvcp/administration.py) ; la table `audit` d'une version d'avant reste en place : un retour à
l'image d'avant la retrouve."""
from __future__ import annotations

import contextvars
import json
import os
import re
import sqlite3
import threading
import time

from . import config

_local = threading.local()
# rappels après une écriture des tables reprises dans la configuration signée du système immuable (vCenter
# enregistrés, systèmes kstore déclarés) : kvcp/listes.py y branche l'enregistrement d'une nouvelle version
rappels: list = []
SIGNEES = re.compile(r'^\s*(INSERT|REPLACE|DELETE|UPDATE)\b(\s+OR\s+\w+)?(\s+INTO|\s+FROM)?\s+(systeme|vcenter)\b', re.I)
COLONNES_SIGNEES = re.compile(r'\b(nom|adresse|port|empreinte|hote|guid)\s*=', re.I)
SCHEMA = """
CREATE TABLE IF NOT EXISTS systeme(
  id TEXT PRIMARY KEY, nom TEXT NOT NULL, adresse TEXT NOT NULL, port INTEGER NOT NULL DEFAULT 443,
  empreinte TEXT NOT NULL, jeton TEXT NOT NULL, ajoute_par TEXT, ajoute_le REAL, version TEXT,
  vu_le REAL, etat TEXT, vm TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS systeme_adresse ON systeme(adresse, port);
CREATE TABLE IF NOT EXISTS vcenter(
  guid TEXT PRIMARY KEY, hote TEXT NOT NULL, port INTEGER NOT NULL DEFAULT 443, empreinte TEXT NOT NULL,
  nom TEXT, enregistre_le REAL, version_plugin TEXT);
CREATE TABLE IF NOT EXISTS operation(
  id TEXT PRIMARY KEY, type TEXT NOT NULL, objet TEXT, etat TEXT NOT NULL, etape TEXT, progression INTEGER DEFAULT 0,
  journal TEXT NOT NULL DEFAULT '[]', erreur TEXT, resultat TEXT, acteur TEXT, vcenter TEXT, cree_le REAL, fin_le REAL);
CREATE TABLE IF NOT EXISTS audit_attente(id INTEGER PRIMARY KEY AUTOINCREMENT, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS politique(
  id TEXT PRIMARY KEY, systeme TEXT NOT NULL, datastore TEXT NOT NULL, nom_vc TEXT, frequence TEXT NOT NULL,
  heure TEXT NOT NULL DEFAULT '00:00', jour INTEGER NOT NULL DEFAULT 0, intervalle INTEGER NOT NULL DEFAULT 1,
  retention INTEGER NOT NULL, fuseau TEXT NOT NULL DEFAULT 'Europe/Paris', actif INTEGER NOT NULL DEFAULT 1,
  prochaine REAL, modifie_par TEXT, modifie_le REAL);
CREATE UNIQUE INDEX IF NOT EXISTS politique_ds ON politique(systeme, datastore);
CREATE TABLE IF NOT EXISTS execution(
  id INTEGER PRIMARY KEY AUTOINCREMENT, politique TEXT NOT NULL, t REAL NOT NULL, fin REAL, etat TEXT NOT NULL,
  snapshot TEXT, supprimes TEXT NOT NULL DEFAULT '[]', erreur TEXT);
CREATE INDEX IF NOT EXISTS execution_pol ON execution(politique, t);
CREATE TABLE IF NOT EXISTS snap_auto(
  politique TEXT NOT NULL, systeme TEXT NOT NULL, datastore TEXT NOT NULL, nom TEXT NOT NULL, cree_le REAL NOT NULL,
  PRIMARY KEY(systeme, datastore, nom));
CREATE TABLE IF NOT EXISTS capacite(
  t REAL NOT NULL, systeme TEXT NOT NULL, type TEXT NOT NULL, cle TEXT NOT NULL, total INTEGER, utilise INTEGER);
CREATE INDEX IF NOT EXISTS capacite_idx ON capacite(systeme, type, cle, t);
CREATE TABLE IF NOT EXISTS reglage(cle TEXT PRIMARY KEY, valeur TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bmc(id TEXT PRIMARY KEY, adresse TEXT NOT NULL, port INTEGER NOT NULL, empreinte TEXT NOT NULL,
  identifiants TEXT NOT NULL, famille TEXT, modele TEXT, serie TEXT, cree_par TEXT, cree_le REAL,
  UNIQUE(adresse, port));
CREATE TABLE IF NOT EXISTS media(jeton TEXT PRIMARY KEY, chemin TEXT NOT NULL, operation TEXT, expire REAL NOT NULL);
"""


def conn() -> sqlite3.Connection:
    c = getattr(_local, 'c', None)
    if c is None or getattr(_local, 'chemin', None) != config.DB:
        os.makedirs(os.path.dirname(config.DB), exist_ok=True)
        c = sqlite3.connect(config.DB, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript(SCHEMA)
        try:
            os.chmod(config.DB, 0o600)
        except OSError:
            pass
        _local.c, _local.chemin = c, config.DB
    return c


def q(sql: str, args: tuple = ()) -> list[dict]:
    return [dict(r) for r in conn().execute(sql, args).fetchall()]


def x(sql: str, args: tuple = ()) -> int:
    n = conn().execute(sql, args).rowcount
    m = SIGNEES.match(sql)
    if n and m and rappels and (m.group(1).upper() != 'UPDATE' or COLONNES_SIGNEES.search(sql.split('WHERE')[0])):
        for f in list(rappels):
            try:
                f()
            except Exception as e:  # noqa: BLE001 - jamais bloquant pour l'écriture faite
                print(f'kstore-vcenter : rappel {getattr(f, "__name__", f)} : {type(e).__name__}: {e}', flush=True)
    return n


# contexte de la requête d'administration en cours : méthode de connexion (local, oidc, ad, jeton) et adresse du client
CONTEXTE: contextvars.ContextVar[dict] = contextvars.ContextVar('kvcp_audit', default={})
_journal = None                 # ksocle.admin.audit.Audit, posé par l'administration ouverte (kvcp/administration.py)
_verrou_journal = threading.Lock()


def methode(acteur: str | None) -> str:
    """Origine d'une action notée sans session d'administration : service lui-même, console, ou vSphere Client."""
    a = acteur or ''
    if a in ('admin', 'admin@appliance'):
        return 'local'
    if a.startswith('cli:'):
        return 'console'
    return 'vsphere' if '@' in a or '\\' in a else 'systeme'


def brancher(journal) -> None:
    """Journal d'audit du socle ; les entrées notées sans lui y sont versées."""
    global _journal
    _journal = journal
    verser()


def verser() -> int:
    """Entrées notées hors du service (premier démarrage, kstore-vcenter-ctl) ou avant l'ouverture de l'administration."""
    if _journal is None:
        return 0
    with _verrou_journal:
        lignes = q('SELECT id, json FROM audit_attente ORDER BY id')
        for r in lignes:
            _journal.ecrire(**json.loads(r['json']))
            x('DELETE FROM audit_attente WHERE id=?', (r['id'],))
    return len(lignes)


def audit(acteur: str, action: str, objet: str = '', resultat: str = 'ok', detail: dict | None = None) -> None:
    """Entrée du journal d'audit chaîné ; mise en attente dans la base si l'administration n'est pas ouverte ici."""
    c = CONTEXTE.get()
    r = {'ts': time.time(), 'acteur': acteur or '?', 'methode': c.get('methode') or methode(acteur), 'action': action, 'objet': objet or '',
         'detail': detail or None, 'resultat': resultat, 'adresse': c.get('adresse', '')}
    if _journal is not None:
        _journal.ecrire(**r)
    else:
        x('INSERT INTO audit_attente(json) VALUES(?)', (json.dumps(r, ensure_ascii=False),))


def reglage(cle: str, defaut=None):
    r = q('SELECT valeur FROM reglage WHERE cle=?', (cle,))
    return json.loads(r[0]['valeur']) if r else defaut


def regler(cle: str, valeur) -> None:
    x('INSERT INTO reglage(cle, valeur) VALUES(?,?) ON CONFLICT(cle) DO UPDATE SET valeur=excluded.valeur',
      (cle, json.dumps(valeur)))
