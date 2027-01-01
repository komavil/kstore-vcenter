# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aucun message français des moteurs dans l'interface anglaise : tous les textes levés, rangés en base ou inscrits
au journal ont leur anglais (relevé dans le code, pas dans une liste tenue à la main), la traduction est entière,
et les textes saisis par l'utilisateur ne sont jamais traduits."""
import ast
import re
from pathlib import Path

from fastapi.testclient import TestClient

from kvcp import textes
from kvcp.textes_en import CATALOGUE

RACINE = Path(__file__).resolve().parents[1]
APP = RACINE / "server" / "kvcp"
# modules dont les textes atteignent le vSphere Client ; la page d'administration a ses propres textes, en deux langues
MODULES = {"app.py", "bmc.py", "chemins.py", "crypto.py", "deploy.py", "esxcli.py", "ha.py", "kcfg.py", "kstore.py",
           "kstore_session.py", "operations.py", "ova.py", "physique.py", "planif.py", "provision.py", "reseau.py",
           "systemes.py", "tlspin.py", "vcenter_api.py", "vcops.py", "vcsession.py"}
# appels dont le texte n'atteint pas l'interface : journal du service, console, SQL, actions décrites en deux langues
MUETS = {"exception", "warning", "error", "info", "debug", "execute", "un", "lire", "RuntimeError", "add_argument",
         "Action", "_t", "compile"}
MOTS = re.compile(r"[àâçéèêëîïôûùœÀÉÈÊÇ]|\b(?:le|la|les|un|une|des|du|de|et|ou|pas|non|sans|avec|sur|dans"
                  r"|par|pour|est"
                  r"|sont|vers|deux|aucun|aucune|trop|hors|inconnu|absent|jeton|serveur|fichier|adresse|manque"
                  r"|illisible|invalides?|refus|attendue?s?|inattendue?|impossible|introuvable|injoignable|certificat"
                  r"|connexion"
                  r"|commutateur|pont|envoi|requise?|canal|objet|racine|baies|ressources|facteurs|plateforme|noms"
                  r"|interrompue?|manquante?|vague|sortie|correction|cible|collecte|au plus|commande|parmi|confirmation"
                  r"|restante?s?|restant\(s\)|constructeur)\b|\b[ldnsc]'|\S : |[«»]", re.I)
TECHNIQUE = re.compile(r"\b(?:SELECT|UPDATE|INSERT|DELETE|CREATE)\b|\$\(|/dev/null|/etc/|^ AND |^<svg"
                       r"|^(?:tr |p=|command -v|test -|for f in|if command)|SPDX")
SQL_ERREUR = re.compile(r"\berreur='((?:[^']|'')+)'")

MINIMUM = 330
# écrits pour le journal du service ou traduits par leur code (écran « Connecter le vCenter »)
AILLEURS = {"{} ; {} ; expire le {}", "certificat du vCenter non lu : le relire d'abord",
            "l'empreinte confirmée n'est pas celle du certificat affiché : relire le certificat"}
EXEMPLES = [
    ("hote-1 : rescan", "hote-1: rescan"),
    ("vm-1 : import de l'OVA sur hote-1 / ds-1", "vm-1: importing the OVA on hote-1 / ds-1"),
    ("kstore : retrait de vol1 impossible : job en échec", "kstore: vol1 could not be removed: job failed"),
    ("hote-1 : hôte non connecté à vCenter; hote-2 : ds-1 (naa.6) : 2 chemin(s) mort(s)",
     "hote-1: host not connected to vCenter; hote-2: ds-1 (naa.6): 2 dead path(s)"),
]


def gabarit(n):
    """Texte d'une chaîne, d'une f-string ou d'une concaténation ; « {} » à la place des valeurs."""
    if isinstance(n, ast.Constant):
        return n.value if isinstance(n.value, str) else None
    if isinstance(n, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in n.values)
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        a, b = gabarit(n.left), gabarit(n.right)
        return None if a is None and b is None else ("{}" if a is None else a) + ("{}" if b is None else b)
    return None


def messages_du_code(source: str) -> list[tuple[int, str]]:
    arbre = ast.parse(source)
    ignores = set()
    for n in ast.walk(arbre):
        corps = getattr(n, "body", None)
        if (isinstance(corps, list) and corps and isinstance(corps[0], ast.Expr)
                and isinstance(corps[0].value, ast.Constant)):
            ignores.add(id(corps[0].value))                                          # docstring
        deux = isinstance(n, (ast.Tuple, ast.List)) and len(n.elts) == 2 and all(gabarit(e) for e in n.elts)
        cles = [k.value for k in n.keys if isinstance(k, ast.Constant)] if isinstance(n, ast.Dict) else []
        if deux or "en" in cles or any(str(k).endswith("_en") for k in cles):    # français et anglais côte à côte
            ignores |= {id(c) for c in ast.walk(n)}
    vus = []

    def visite(n, appel):
        if id(n) in ignores or isinstance(n, ast.Compare):
            return
        if isinstance(n, ast.Call):
            # _c(clé, niveau, français, anglais) : contrôle d'un plan, déjà en deux langues
            appel = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
            if appel in MUETS or appel == "_c":
                return
        g = gabarit(n)
        if g is None:
            for c in ast.iter_child_nodes(n):
                visite(c, appel)
            return
        if " " in g.strip() and MOTS.search(g.replace("{}", "x")) and not TECHNIQUE.search(g):
            vus.append((n.lineno, g))
        vus.extend((n.lineno, m.replace("''", "'")) for m in SQL_ERREUR.findall(g) if " " in m)
        for c in ast.walk(n):
            if isinstance(c, ast.FormattedValue):
                visite(c.value, appel)

    visite(arbre, "")
    return vus


def relever():
    for f in sorted(APP.rglob("*.py")):
        if f.name in MODULES and f.parent == APP:
            for ligne, g in messages_du_code(f.read_text(encoding="utf-8")):
                yield f"{f.relative_to(APP)}:{ligne}", g


def test_releve_des_messages():
    """Le relevé voit une f-string, une concaténation et un message imbriqué, pas un texte donné en anglais."""
    vus = [g for _, g in messages_du_code(
        "def f(a):\n    '''aide de la fonction'''\n    x = ('la cible', 'the target')\n"
        "    log.info('service de veille prêt')\n"
        "    raise Erreur('c.x', f'réponse de {a}' + (' (tâche en cours)' if a else ''))\n")]
    assert vus == ["réponse de {}{}"]
    assert len(list(relever())) > MINIMUM, "relevé cassé"


def test_messages_des_moteurs_traduits():
    connus = {fr for fr, _ in CATALOGUE}
    sans = [(ou, g) for ou, g in relever() if g not in connus | AILLEURS]
    assert not sans, f"{len(sans)} message(s) sans anglais dans textes_en.py : {sans[:15]}"


def test_catalogue():
    assert len({fr for fr, _ in CATALOGUE}) == len(CATALOGUE), "message en double"
    for fr, en in CATALOGUE:
        assert fr.count("{}") == en.count("{}"), fr
        assert fr.strip() and en.strip(), fr
        reste = re.sub(r"\{\}|“[^”]*”|<[^>]*>|§.*|cle-maitre|hors-ligne", "", en)
        assert not re.search(r"[éèêàçùœ]|\b(?:le|les|une|des|du|pas|avec|dans|pour|est|aucune?)\b", reste), en


def test_phrase_entiere():
    """Un message imbriqué est traduit jusqu'au bout ; un message inconnu reste tel quel, jamais à moitié."""
    for fr, en in EXEMPLES:
        assert textes.traduire(fr, "en") == en
        assert textes.traduire(fr, "fr") == fr
    for inconnu in ("phrase que personne n'a écrite", "", None, 12):
        assert textes.traduire(inconnu, "en") == inconnu


def test_api_du_plugin_dans_la_langue_du_vsphere_client(monkeypatch):
    """Refus, étape, erreur et journal d'une opération : anglais demandé par le vSphere Client, français sinon ; le nom
    de l'objet n'est jamais traduit, la base garde le français."""
    from kvcp import app, operations
    lue = {"id": "1", "type": "deploiement.vm", "objet": "suivi", "etat": "en_cours", "etape": "démarrage",
           "erreur": "service redémarré pendant l'opération", "resultat": None,
           "journal": [{"t": 1, "m": "hote-1 : rescan"}]}
    monkeypatch.setattr(operations, "lire", lambda oid: dict(lue) if oid == "1" else None)
    app.plugin.dependency_overrides[app.ctx] = lambda: None
    try:
        c = TestClient(app.plugin, base_url="https://testserver")
        en, fr = ({"X-Langue": x} for x in ("en", "fr"))
        r = c.get("/kvcp/api/operations/1", headers=en).json()
        assert (r["etape"], r["erreur"]) == ("starting", "service restarted during the operation")
        assert r["journal"] == [{"t": 1, "m": "hote-1: rescan"}] and r["objet"] == "suivi" and r["etat"] == "en_cours"
        assert c.get("/kvcp/api/operations/1", headers=fr).json() == lue
        assert c.get("/kvcp/api/operations/2", headers=en).json() == {"detail": "unknown operation"}
        assert c.get("/kvcp/api/operations/2", headers=fr).json() == {"detail": "opération inconnue"}
    finally:
        app.plugin.dependency_overrides.clear()


def test_interface_annonce_sa_langue():
    s = (RACINE / "ui" / "src" / "app" / "services" / "api.service.ts").read_text(encoding="utf-8")
    assert "'X-Langue': this.sdk.langue()" in s
    for m in re.finditer(r"new Error\('([^']+)'\)", s):
        assert not MOTS.search(m[1]), m[0]


def test_variables_de_l_administration_declarees():
    """Une variable affectée sans être déclarée arrête l'écran (module JavaScript : « is not defined »)."""
    js = (RACINE / 'server/kvcp/static/admin/app.js').read_text(encoding='utf-8')

    def orphelines(s):
        return sorted({n for n in re.findall(r'^\s*([A-Za-z_$][\w$]*) = ', s, re.M)
                       if not re.search(r'\b(let|const|var)\b[^;]*?(?<![\w$.])' + re.escape(n) + r'(?![\w$])', s)})
    assert orphelines(js) == [] and orphelines(js + '\n  jamaisDeclaree = 1;\n') == ['jamaisDeclaree']
