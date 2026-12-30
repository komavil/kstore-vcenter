"""Page Ports (section Ports v2 commune) : données de la page Ports de l'appliance (ports-data.js) à jour et lues par
l'administration, ports relevés dans le code et pare-feu réel de l'appliance (nftables.conf, service systemd).
Le rendu (schémas, tableau 3 colonnes, polices, textes dans les boîtes) est contrôlé par tools/docs/test_ports_schemas.py."""
import ast
import json
import pathlib
import re
import sys

RACINE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / 'tools' / 'docs'))
sys.path.insert(0, str(RACINE / 'server'))
import kvcp  # noqa: E402,F401  (ksocle figé dans kvcp/_vendor)
from ksocle.ports import schema as ports_schema  # noqa: E402
from ports_data import DONNEES  # noqa: E402

ADMIN = RACINE / 'server' / 'kvcp' / 'static' / 'admin'
PORTS_DATA = RACINE / 'tools' / 'docs' / 'ports_data.py'
FLUX = {f['id']: f for f in DONNEES['flows']}


def test_donnees_ui_a_jour(tmp_path):
    ports_schema.generer(DONNEES, tmp_path, ui_js=tmp_path / 'ports-data.js', ui_css=tmp_path / 'ports.css')
    for n in ('ports-data.js', 'ports.css'):
        assert (ADMIN / n).read_bytes() == (tmp_path / n).read_bytes(), 'python3 tools/docs/schema-ports.py'
    for f in (tmp_path / 'docs').rglob('*.*'):
        assert (RACINE / f.relative_to(tmp_path)).read_bytes() == f.read_bytes(), f.name
    # composant commun : celui de ksocle, servi par /static/ (jamais de copie dans le dépôt)
    assert not (ADMIN / 'ports-view.js').exists()
    assert (RACINE / 'server' / 'kvcp' / '_vendor' / 'ksocle' / 'web' / 'ports-view.js').is_file()


def test_page_ports_de_l_administration():
    page = (ADMIN / 'index.html').read_text(encoding='utf-8')
    assert page.index('ports-view.js') < page.index('/static/app.js') and 'ports-data.js' in page
    assert not (RACINE / 'ui' / 'src' / 'assets' / 'ports').exists()        # l'interface du vSphere Client n'en a plus


def test_ports_releves():
    """Chaque flux garde son port et son protocole relevés dans le code (plugin et kstore)."""
    attendu = {
        'admin': ('443', 'TCP'), 'ssh': ('22', 'TCP'), 'client-vc': ('443', 'TCP'), 'vc-appli': ('443', 'TCP'), 'appli-vc': ('443', 'TCP'),
        'appli-kstore': ('443', 'TCP'), 'esxi-nfs-tcp': ('111, 2049, 20048', 'TCP'),
        'esxi-nfs-udp': ('111, 2049, 20048', 'UDP'), 'esxi-iscsi': ('3260', 'TCP'), 'esxi-nvme': ('4420', 'TCP'),
        'appli-esxi': ('443', 'TCP'), 'appli-bmc': ('443', 'TCP'), 'bmc-appli': ('443', 'TCP'),
        'appli-github': ('443', 'TCP'), 'appli-url': ('443', 'TCP'), 'dns-udp': ('53', 'UDP'),
        'dns-tcp': ('53', 'TCP'), 'ntp': ('123', 'UDP'), 'dhcp': ('67 → 68', 'UDP'), 'ha-drbd': ('7789', 'TCP'),
        'ha-pouls': ('7795', 'UDP'), 'ha-temoin': ('7796', 'UDP'),
        'appli-smb': ('445', 'TCP'), 'appli-nfs': ('111, 2049, 20048', 'TCP'), 'appli-sftp': ('22', 'TCP'),
        'syslog': ('514', 'UDP'), 'cve': ('443', 'TCP'),
        'syslog-tcp': ('514', 'TCP'), 'syslog-tls': ('6514', 'TCP'), 'oidc': ('443', 'TCP'), 'ldaps': ('636', 'TCP'),
        'ldap-starttls': ('389', 'TCP'), 'smtp': ('587, 465, 25', 'TCP'),
    }
    assert {k: (f['port'], f['proto']) for k, f in FLUX.items()} == attendu


def test_pare_feu_appliance_coherent():
    nft = (RACINE / 'appliance' / 'nftables.conf').read_text()
    tcp_ouverts = set(re.findall(r'tcp dport (\d+) accept', nft))
    appli = DONNEES['flows'][0]['dst']
    entrants = {f['port'] for f in DONNEES['flows'] if f['dst'] == appli and f['proto'] == 'TCP'}
    assert tcp_ouverts == {'8443'} and 'tcp dport 443 redirect to :8443' in nft and entrants == {'443', '22'}
    assert 'udp sport 67 udp dport 68 accept' in nft and FLUX['dhcp']['dst'] == appli
    assert 'policy drop' in nft
    # le serveur SSH est celui du socle, ouvert pour une durée choisie ; l'image du plugin n'ajoute que le client (sauvegarde vers SFTP)
    construction = (RACINE / 'appliance' / 'build-appli.sh').read_text()
    paquets = construction.split('PAQUETS="', 1)[1].split('"', 1)[0]
    assert 'openssh-server' not in paquets and 'ssh-server' not in paquets and 'openssh-client' in paquets


def test_aucune_adresse_hors_documentation():
    import ipaddress
    doc = [ipaddress.ip_network(n) for n in ('192.0.2.0/24', '198.51.100.0/24', '203.0.113.0/24')]
    # textes de la doc (les SVG et ports.html contiennent des tracés de logos, pas d'adresses)
    textes = [(RACINE / 'docs' / n).read_text(encoding='utf-8') for n in ('ports.md', 'ports.en.md')]
    textes += [str(DONNEES)]
    for t in textes:
        for a in re.findall(r'(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?:/\d+)?(?![\d.])', t):
            assert any(ipaddress.ip_network(a, strict=False).subnet_of(n) for n in doc), a


def _litteral(n, noms):
    """Valeur littérale au sens du lecteur statique du site kapsule (outils/ports_github.py) : constantes, listes,
    tuples, dictionnaires, noms définis plus haut, chaînes jointes par +, nombres négatifs."""
    if isinstance(n, ast.Constant):
        return True
    if isinstance(n, ast.Name):
        return n.id in noms
    if isinstance(n, (ast.List, ast.Tuple)):
        return all(_litteral(e, noms) for e in n.elts)
    if isinstance(n, ast.Dict):
        return None not in n.keys and all(_litteral(e, noms) for e in n.keys + n.values)
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        return _litteral(n.left, noms) and _litteral(n.right, noms)
    return isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub) and isinstance(n.operand, ast.Constant)


def test_donnees_purement_declaratives():
    """ports_data.py n'est fait que de données littérales (aucune fonction, aucun appel, aucun import) : le site
    kapsule le lit sans l'exécuter et affiche sinon son texte de repli au lieu du tableau et des schémas."""
    arbre = ast.parse(PORTS_DATA.read_text(encoding='utf-8'))
    noms = set()
    for i, n in enumerate(arbre.body):
        if i == 0 and isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):
            continue                                   # docstring
        assert isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name), \
            f'instruction refusée : {type(n).__name__} (ligne {n.lineno})'
        assert _litteral(n.value, noms), f'valeur non littérale : {n.targets[0].id} (ligne {n.lineno})'
        noms.add(n.targets[0].id)
    assert 'DONNEES' in noms
