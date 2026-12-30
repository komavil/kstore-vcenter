"""Flux réseau du kstore vCenter Plugin : source unique de la page Ports (administration de
l'appliance, docs/ports.md, docs/ports.en.md, docs/ports.html, schémas docs/images/ports-*.svg).

Relevé dans le code (aucun port supposé) :
  - appliance : appliance/nftables.conf (entrée : 443/TCP redirigé vers 8443 et réponses DHCP 67 → 68/UDP ; 22/TCP
    ouvert par le socle pendant un accès système avec SSH), server/kvcp/administration.py, vcregister.py, app.py ;
  - vers vCenter : vcsession.py, esxcli.py (esxcli relayé par vCenter), vcregister.py ; vSphere Client :
    ui/src/app/services/api.service.ts, manifest.py (le navigateur passe par le proxy de vCenter) ;
  - vers kstore : kstore.py, systemes.py, deploy.py, physique.py (API /api/v1/vsphere, 443) ;
  - ESXi → kstore : provision.py ; ports de kstore : kstore/agent/network.py (NFS 3 : 111, 2049, 20048 TCP et UDP ;
    iSCSI 3260 ; NVMe/TCP 4420, non utilisé par le plugin), HA : kstore/configfile.py, kstore/had.py,
    kstore/agent/ha.py (DRBD 7789/TCP, surveillance 7795/UDP, témoin 7796/UDP) ;
  - déploiement : ova.py (bail HttpNfcLease vers l'hôte ESXi, URL https://), bmc.py, physique.py (Redfish, ISO en
    média virtuel lue par la BMC sur /kvcp/media/<jeton>.iso) ;
  - mises à jour par image (socle et plugin) du système immuable : ksocle.appliance, appliance/socle-immuable
    (systemd-sysupdate, attestation : GitHub ou miroir HTTPS) ; OVA kstore : ova.py, config.py (GitHub, redirections
    vers release-assets.githubusercontent.com) ; renvoi syslog facultatif : ksocle.appliance (rsyslog, UDP) ;
  - sauvegarde de l'application (.kbak) : appbackup.py (SMB 445/TCP par smbclient, NFS v3 par libnfs : rpcbind 111,
    nfsd 2049, mountd donné par rpcbind (20048 sur kstore), SFTP 22/TCP par le client OpenSSH, port réglable) ;
  - système : ksocle.appliance, configurer-systeme.sh, socle immuable (DNS systemd-resolved, NTP systemd-timesyncd, DHCP) ;
  - administration (ksocle.admin) : OIDC (issuer https://, port de l'URL), Active Directory (LDAPS 636, StartTLS 389),
    alertes SMTP (587, 465 ou 25), syslog de l'audit (514 UDP ou TCP, 6514 TLS), failles connues (Debian Security Tracker,
    OSV) : tout est désactivé par défaut.
Adresses : aucune dans les schémas (exemples RFC 5737 seulement s'il en faut).
Données littérales seulement (aucune fonction, aucun appel, aucun import) : le site public les lit sans exécuter le
fichier ; tests/test_ports.py le vérifie.
"""


APPLI = {'fr': 'Appliance du plugin', 'en': 'Plugin appliance'}
NAV_ADMIN = {'fr': "Navigateur (page d'administration)", 'en': 'Browser (administration page)'}
NAV_VSC = {'fr': 'Navigateur (vSphere Client)', 'en': 'Browser (vSphere Client)'}
ESXI = {'fr': 'Hôtes ESXi (VMkernel de stockage)', 'en': 'ESXi hosts (storage VMkernel)'}
KSTORE_STO = {'fr': 'kstore (adresse de stockage ou du cluster)', 'en': 'kstore (storage or cluster address)'}
SI_NFS = {'fr': 'datastores NFS', 'en': 'NFS datastores'}
AD = {'fr': 'Contrôleurs de domaine Active Directory', 'en': 'Active Directory domain controllers'}
SYSLOG = {'fr': 'Serveur syslog', 'en': 'Syslog server'}
SMTP = {'fr': 'Serveur SMTP', 'en': 'SMTP server'}
SAUV = {'fr': 'Destination des sauvegardes (NAS)', 'en': 'Backup destination (NAS)'}

DONNEES = {
    'id': 'kstore-vcenter',
    'name': 'kstore vCenter Plugin',
    # icône de l'appliance (logo kstore simplifié : pile de trois disques et les deux bras du « k »)
    'icon_app': 'M4.5 3.5h5v4.5h-5z M4.5 9.75h5v4.5h-5z M4.5 16h5v4.5h-5z M12.5 12l7-7 M12.5 12l7 7',
    'intro': {'fr': "L'appliance n'écoute que sur 443/TCP, plus 22/TCP pendant un accès système ouvert avec SSH. Le navigateur du vSphere Client ne la joint pas : il passe par "
                    "le proxy de vCenter. Les flux ESXi → kstore et ceux du cluster HA sont ouverts par kstore.",
              'en': 'The appliance listens on 443/TCP only, plus 22/TCP while system access is open with SSH. The vSphere Client browser does not reach it: it goes through '
                    'the vCenter proxy. ESXi → kstore and HA cluster flows are opened by kstore.'},
    'flows': [
        {'id': 'admin', 'src': NAV_ADMIN, 'dst': APPLI, 'port': '443', 'proto': 'TCP', 'required': True},
        {'id': 'ssh', 'src': NAV_ADMIN, 'dst': APPLI, 'port': '22', 'proto': 'TCP', 'required': False, 'hors_schema': True,
         'note': {'fr': 'SSH de root, seulement pendant un accès système ouvert avec SSH', 'en': 'root SSH, only while system access is open with SSH'}},
        {'id': 'client-vc', 'src': NAV_VSC, 'dst': 'vCenter Server', 'port': '443', 'proto': 'TCP', 'required': True},
        {'id': 'vc-appli', 'src': 'vCenter Server', 'dst': APPLI, 'port': '443', 'proto': 'TCP', 'required': True,
         'note': {'fr': 'manifeste, vues et API du plugin relayées', 'en': 'plugin manifest, relayed views and API'}},
        {'id': 'appli-vc', 'src': APPLI, 'dst': 'vCenter Server', 'port': '443', 'proto': 'TCP', 'required': True,
         'note': {'fr': 'SDK vSphere, esxcli relayé, import OVA, enregistrement',
                  'en': 'vSphere SDK, relayed esxcli, OVA import, registration'}},
        {'id': 'appli-kstore', 'src': APPLI,
         'dst': {'fr': 'kstore (management de chaque nœud)', 'en': 'kstore (management of each node)'},
         'port': '443', 'proto': 'TCP', 'required': True,
         'note': {'fr': 'API kstore, jeton de rôle vsphere', 'en': 'kstore API, vsphere role token'}},
        {'id': 'esxi-nfs-tcp', 'src': ESXI, 'dst': KSTORE_STO, 'port': '111, 2049, 20048', 'proto': 'TCP',
         'required': False, 'note': SI_NFS},
        {'id': 'esxi-nfs-udp', 'src': ESXI, 'dst': KSTORE_STO, 'port': '111, 2049, 20048', 'proto': 'UDP',
         'required': False, 'note': SI_NFS},
        {'id': 'esxi-iscsi', 'src': ESXI, 'dst': KSTORE_STO, 'port': '3260', 'proto': 'TCP', 'required': False,
         'note': {'fr': 'datastores VMFS (iSCSI)', 'en': 'VMFS datastores (iSCSI)'}},
        {'id': 'esxi-nvme', 'src': {'fr': 'Hôtes ESXi', 'en': 'ESXi hosts'}, 'dst': 'kstore', 'port': '4420',
         'proto': 'TCP', 'required': False, 'hors_schema': True,
         'note': {'fr': 'NVMe/TCP de kstore, non utilisé par le plugin', 'en': 'kstore NVMe/TCP, not used by the plugin'}},
        {'id': 'appli-esxi', 'src': APPLI, 'dst': {'fr': 'Hôte ESXi cible', 'en': 'Target ESXi host'}, 'port': '443',
         'proto': 'TCP', 'required': False,
         'note': {'fr': "déploiement en VM : disques de l'OVA (bail NFC)",
                  'en': 'VM deployment: OVA disks (NFC lease)'}},
        {'id': 'appli-bmc', 'src': APPLI, 'dst': 'BMC (iDRAC / iLO)', 'port': '443', 'proto': 'TCP',
         'required': False, 'note': {'fr': 'serveurs physiques : Redfish (port réglable)',
                                     'en': 'physical servers: Redfish (port can be set)'}},
        {'id': 'bmc-appli', 'src': 'BMC (iDRAC / iLO)', 'dst': APPLI, 'port': '443', 'proto': 'TCP',
         'required': False,
         'note': {'fr': 'serveurs physiques : ISO en média virtuel', 'en': 'physical servers: ISO as virtual media'}},
        {'id': 'appli-github', 'src': APPLI,
         'dst': 'api.github.com, github.com, release-assets.githubusercontent.com', 'port': '443', 'proto': 'TCP',
         'required': False, 'note': {'fr': "images du socle et du plugin, OVA kstore, attestation (ou miroir)",
                                     'en': 'base and plugin images, kstore OVAs, attestation (or a mirror)'}},
        {'id': 'cve', 'src': APPLI, 'dst': {'fr': 'Bases de failles (Debian, OSV)', 'en': 'Vulnerability databases (Debian, OSV)'},
         'port': '443', 'proto': 'TCP', 'required': False,
         'note': {'fr': 'security-tracker.debian.org, api.osv.dev ; après accord, ou import par fichier',
                  'en': 'security-tracker.debian.org, api.osv.dev; once allowed, or file import'}},
        {'id': 'syslog', 'src': APPLI, 'dst': SYSLOG, 'port': '514', 'proto': 'UDP', 'required': False,
         'note': {'fr': "journaux du système (kstore-vcenter.syslog) et journal d'audit (page Journaux)",
                  'en': 'system logs (kstore-vcenter.syslog) and audit log (Logs page)'}},
        {'id': 'syslog-tcp', 'src': APPLI, 'dst': SYSLOG, 'port': '514', 'proto': 'TCP', 'required': False,
         'note': {'fr': "journal d'audit (page Journaux)", 'en': 'audit log (Logs page)'}},
        {'id': 'syslog-tls', 'src': APPLI, 'dst': SYSLOG, 'port': '6514', 'proto': 'TCP', 'required': False,
         'note': {'fr': "journal d'audit, syslog sur TLS", 'en': 'audit log, syslog over TLS'}},
        {'id': 'oidc', 'src': APPLI, 'dst': {'fr': "Fournisseur d'identité OIDC", 'en': 'OIDC identity provider'}, 'port': '443',
         'proto': 'TCP', 'required': False, 'note': {'fr': "administration ; ou port écrit dans l'URL",
                                                     'en': 'administration; or the port in the URL'}},
        {'id': 'ldaps', 'src': APPLI, 'dst': AD, 'port': '636', 'proto': 'TCP', 'required': False,
         'note': {'fr': 'administration : LDAPS', 'en': 'administration: LDAPS'}},
        {'id': 'ldap-starttls', 'src': APPLI, 'dst': AD, 'port': '389', 'proto': 'TCP', 'required': False,
         'note': {'fr': 'administration : StartTLS', 'en': 'administration: StartTLS'}},
        {'id': 'smtp', 'src': APPLI, 'dst': SMTP, 'port': '587, 465, 25', 'proto': 'TCP', 'required': False,
         'note': {'fr': 'alertes par e-mail', 'en': 'e-mail alerts'}},
        {'id': 'appli-url', 'src': APPLI,
         'dst': {'fr': "Serveur HTTPS indiqué dans l'assistant", 'en': 'HTTPS server given in the wizard'},
         'port': '443', 'proto': 'TCP', 'required': False,
         'note': {'fr': "OVA kstore par URL ; ou port écrit dans l'URL",
                  'en': 'kstore OVA from a URL; or the port in the URL'}},
        {'id': 'dns-udp', 'src': APPLI, 'dst': {'fr': 'Serveurs DNS', 'en': 'DNS servers'}, 'port': '53', 'proto': 'UDP',
         'required': False, 'note': {'fr': 'si des noms sont utilisés', 'en': 'if names are used'}},
        {'id': 'dns-tcp', 'src': APPLI, 'dst': {'fr': 'Serveurs DNS', 'en': 'DNS servers'}, 'port': '53', 'proto': 'TCP',
         'required': False, 'note': {'fr': 'si des noms sont utilisés', 'en': 'if names are used'}},
        {'id': 'ntp', 'src': APPLI, 'dst': {'fr': 'Serveurs NTP', 'en': 'NTP servers'}, 'port': '123', 'proto': 'UDP',
         'required': False, 'note': {'fr': 'recommandé', 'en': 'recommended'}},
        {'id': 'dhcp', 'src': {'fr': 'Serveur DHCP', 'en': 'DHCP server'}, 'dst': APPLI, 'port': '67 → 68', 'proto': 'UDP',
         'required': False, 'note': {'fr': 'propriété OVF kstore-vcenter.ip vide', 'en': 'OVF property kstore-vcenter.ip left empty'}},
        {'id': 'appli-smb', 'src': APPLI, 'dst': SAUV, 'port': '445', 'proto': 'TCP', 'required': False,
         'note': {'fr': "sauvegarde de l'application vers SMB", 'en': 'application backup to SMB'}},
        {'id': 'appli-nfs', 'src': APPLI, 'dst': SAUV, 'port': '111, 2049, 20048', 'proto': 'TCP', 'required': False,
         'note': {'fr': "sauvegarde vers NFS v3 (mountd selon le serveur)",
                  'en': 'backup to NFS v3 (mountd depends on the server)'}},
        {'id': 'appli-sftp', 'src': APPLI, 'dst': SAUV, 'port': '22', 'proto': 'TCP', 'required': False,
         'note': {'fr': "sauvegarde vers SFTP (port réglable)", 'en': 'backup to SFTP (port can be set)'}},
        {'id': 'ha-drbd', 'src': {'fr': 'Nœud kstore', 'en': 'kstore node'},
         'dst': {'fr': 'Nœud pair', 'en': 'Peer node'}, 'port': '7789', 'proto': 'TCP', 'required': False,
         'note': {'fr': 'cluster HA : réplication DRBD', 'en': 'HA cluster: DRBD replication'}},
        {'id': 'ha-pouls', 'src': {'fr': 'Nœud kstore', 'en': 'kstore node'},
         'dst': {'fr': 'Nœud pair', 'en': 'Peer node'}, 'port': '7795', 'proto': 'UDP', 'required': False,
         'note': {'fr': 'cluster HA : surveillance mutuelle', 'en': 'HA cluster: mutual monitoring'}},
        {'id': 'ha-temoin', 'src': {'fr': 'Nœud kstore', 'en': 'kstore node'},
         'dst': {'fr': 'Témoin', 'en': 'Witness'}, 'port': '7796', 'proto': 'UDP', 'required': False,
         'note': {'fr': 'mode actif / actif de kstore', 'en': 'kstore active / active mode'}},
    ],
    'notes': [
        {'fr': "Pare-feu de l'appliance : entrée refusée sauf 443/TCP et réponses DHCP ; aucun serveur SSH "
               "(système immuable : accès de maintenance à la console de la VM seulement).",
         'en': 'Appliance firewall: inbound denied except 443/TCP and DHCP replies; no SSH server (immutable system: '
               'maintenance access on the VM console only).'},
        {'fr': 'Ports HA réglables dans kstore (port_drbd, port_ha, port_temoin) ; le plugin crée des clusters '
               'actif / passif.',
         'en': 'HA ports can be changed in kstore (port_drbd, port_ha, port_temoin); the plugin creates '
               'active / passive clusters.'},
    ],
    'deployments': [
        {'id': 'seul', 'title': {'fr': 'Plugin et un kstore', 'en': 'Plugin and one kstore'},
         'nodes': [
             {'id': 'client', 'col': 0, 'row': 0, 'rows': 2, 'icon': 'navigateur',
              'label': {'fr': 'Navigateur', 'en': 'Browser'},
              'sub': ['vSphere Client']},
             {'id': 'admin', 'col': 0, 'row': 2, 'rows': 2, 'icon': 'navigateur',
              'label': {'fr': 'Navigateur', 'en': 'Browser'},
              'sub': [{'fr': "page d'administration", 'en': 'administration page'}]},
             {'id': 'dhcp', 'col': 0, 'row': 5, 'rows': 1, 'icon': 'reseau',
              'label': {'fr': 'Serveur DHCP', 'en': 'DHCP server'}},
             {'id': 'nas', 'col': 0, 'row': 7, 'rows': 3, 'icon': 'sauvegarde',
              'label': {'fr': 'Sauvegardes', 'en': 'Backups'},
              'sub': [{'fr': 'NAS : SMB, NFS, SFTP', 'en': 'NAS: SMB, NFS, SFTP'}]},
             {'id': 'esxi', 'col': 0, 'row': 15, 'rows': 2, 'icon': 'vmware',
              'label': {'fr': 'Hôtes ESXi', 'en': 'ESXi hosts'},
              'sub': [{'fr': 'VMkernel de stockage', 'en': 'storage VMkernel'}]},
             {'id': 'appli', 'col': 1, 'row': 2, 'rows': 13, 'icon': 'self', 'label': APPLI,
              'sub': [{'fr': 'écoute 443/TCP', 'en': 'listens on 443/TCP'}]},
             {'id': 'vc', 'col': 2, 'row': 0, 'rows': 4, 'icon': 'vmware', 'label': 'vCenter Server'},
             {'id': 'github', 'col': 2, 'row': 4, 'rows': 2, 'icon': 'github', 'label': 'GitHub',
              'sub': [{'fr': 'versions publiées', 'en': 'published versions'}]},
             {'id': 'cve', 'col': 2, 'row': 6, 'rows': 2, 'icon': 'internet',
              'label': {'fr': 'Bases de failles', 'en': 'Vulnerability data'},
              'sub': [{'fr': 'Debian, OSV, facultatif', 'en': 'Debian, OSV, optional'}]},
             {'id': 'dns', 'col': 2, 'row': 8, 'rows': 2, 'icon': 'dns',
              'label': {'fr': 'Serveurs DNS', 'en': 'DNS servers'}},
             {'id': 'ntp', 'col': 2, 'row': 10, 'rows': 1, 'icon': 'horloge',
              'label': {'fr': 'Serveurs NTP', 'en': 'NTP servers'}},
             {'id': 'syslog', 'col': 2, 'row': 12, 'rows': 1, 'icon': 'journal',
              'label': {'fr': 'Serveur syslog', 'en': 'Syslog server'},
              'sub': [{'fr': 'facultatif', 'en': 'optional'}]},
             {'id': 'kstore', 'col': 2, 'row': 14, 'rows': 4, 'icon': 'stockage', 'label': 'kstore',
              'sub': [{'fr': 'management, stockage', 'en': 'management, storage'}]},
         ],
         'links': [
             {'from': 'admin', 'to': 'appli', 'port': '443', 'proto': 'tcp', 'flow': 'admin'},
             {'from': 'client', 'to': 'vc', 'port': '443', 'proto': 'tcp', 'flow': 'client-vc'},
             {'from': 'vc', 'to': 'appli', 'port': '443', 'proto': 'tcp', 'flow': 'vc-appli'},
             {'from': 'appli', 'to': 'vc', 'port': '443', 'proto': 'tcp', 'flow': 'appli-vc'},
             {'from': 'dhcp', 'to': 'appli', 'port': '67 → 68', 'proto': 'udp', 'flow': 'dhcp'},
             {'from': 'appli', 'to': 'kstore', 'port': '443', 'proto': 'tcp', 'flow': 'appli-kstore'},
             {'from': 'appli', 'to': 'nas', 'port': '445', 'proto': 'tcp', 'flow': 'appli-smb'},
             {'from': 'appli', 'to': 'nas', 'port': '111 · 2049 · 20048', 'proto': 'tcp', 'flow': 'appli-nfs'},
             {'from': 'appli', 'to': 'nas', 'port': '22', 'proto': 'tcp', 'flow': 'appli-sftp'},
             {'from': 'appli', 'to': 'github', 'port': '443', 'proto': 'tcp', 'flow': 'appli-github'},
             {'from': 'appli', 'to': 'cve', 'port': '443', 'proto': 'tcp', 'flow': 'cve'},
             {'from': 'appli', 'to': 'dns', 'port': '53', 'proto': 'tcp', 'flow': 'dns-tcp'},
             {'from': 'appli', 'to': 'dns', 'port': '53', 'proto': 'udp', 'flow': 'dns-udp'},
             {'from': 'appli', 'to': 'ntp', 'port': '123', 'proto': 'udp', 'flow': 'ntp'},
             {'from': 'appli', 'to': 'syslog', 'port': '514', 'proto': 'udp', 'flow': 'syslog'},
             {'from': 'esxi', 'to': 'kstore', 'port': '111 · 2049 · 20048', 'proto': 'tcp', 'flow': 'esxi-nfs-tcp'},
             {'from': 'esxi', 'to': 'kstore', 'port': '111 · 2049 · 20048', 'proto': 'udp', 'flow': 'esxi-nfs-udp'},
             {'from': 'esxi', 'to': 'kstore', 'port': '3260', 'proto': 'tcp', 'flow': 'esxi-iscsi'},
         ]},
        {'id': 'ha', 'title': {'fr': 'Plugin et un cluster HA kstore', 'en': 'Plugin and a kstore HA cluster'},
         'desc': {'fr': "NFS et iSCSI vers l'adresse du cluster, portée par le nœud actif. vCenter et vSphere Client : "
                        "comme pour un seul kstore.",
                  'en': 'NFS and iSCSI to the cluster address, carried by the active node. vCenter and vSphere Client: '
                        'same as for one kstore.'},
         'zones': [{'label': {'fr': 'Cluster HA kstore', 'en': 'kstore HA cluster'}, 'nodes': ['a', 'b']}],
         'nodes': [
             {'id': 'esxi', 'col': 0, 'row': 0, 'rows': 2, 'icon': 'vmware',
              'label': {'fr': 'Hôtes ESXi', 'en': 'ESXi hosts'},
              'sub': [{'fr': 'VMkernel de stockage', 'en': 'storage VMkernel'}]},
             {'id': 'appli', 'col': 0, 'row': 3, 'rows': 4, 'icon': 'self', 'label': APPLI},
             {'id': 'temoin', 'col': 0, 'row': 8, 'rows': 1, 'icon': 'serveur',
              'label': {'fr': 'Témoin', 'en': 'Witness'},
              'sub': [{'fr': 'mode actif / actif', 'en': 'active / active mode'}]},
             {'id': 'a', 'col': 1, 'row': 0, 'rows': 4, 'icon': 'stockage',
              'label': {'fr': 'kstore — nœud A', 'en': 'kstore — node A'},
              'sub': [{'fr': 'actif, adresse du cluster', 'en': 'active, cluster address'}]},
             {'id': 'b', 'col': 2, 'row': 0, 'rows': 9, 'icon': 'stockage',
              'label': {'fr': 'kstore — nœud B', 'en': 'kstore — node B'},
              'sub': [{'fr': 'passif', 'en': 'passive'}]},
         ],
         'links': [
             {'from': 'esxi', 'to': 'a', 'port': '111 · 2049 · 20048', 'proto': 'tcp', 'flow': 'esxi-nfs-tcp'},
             {'from': 'esxi', 'to': 'a', 'port': '111 · 2049 · 20048', 'proto': 'udp', 'flow': 'esxi-nfs-udp'},
             {'from': 'esxi', 'to': 'a', 'port': '3260', 'proto': 'tcp', 'flow': 'esxi-iscsi'},
             {'from': 'appli', 'to': 'a', 'port': '443', 'proto': 'tcp', 'flow': 'appli-kstore'},
             {'from': 'appli', 'to': 'b', 'port': '443', 'proto': 'tcp', 'flow': 'appli-kstore'},
             {'from': 'a', 'to': 'b', 'port': '7789', 'proto': 'tcp', 'flow': 'ha-drbd'},
             {'from': 'b', 'to': 'a', 'port': '7789', 'proto': 'tcp', 'flow': 'ha-drbd'},
             {'from': 'a', 'to': 'b', 'port': '7795', 'proto': 'udp', 'flow': 'ha-pouls'},
             {'from': 'b', 'to': 'a', 'port': '7795', 'proto': 'udp', 'flow': 'ha-pouls'},
             {'from': 'b', 'to': 'temoin', 'port': '7796', 'proto': 'udp', 'flow': 'ha-temoin'},
         ]},
        {'id': 'deploiement', 'title': {'fr': "Déploiement d'un kstore", 'en': 'kstore deployment'},
         'desc': {'fr': 'Par le plugin : en VM (OVA) ou sur un serveur physique par sa BMC.',
                  'en': 'By the plugin: as a VM (OVA) or on a physical server through its BMC.'},
         'nodes': [
             {'id': 'github', 'col': 0, 'row': 0, 'rows': 2, 'icon': 'github', 'label': 'GitHub',
              'sub': [{'fr': 'OVA ou ISO de kstore', 'en': 'kstore OVA or ISO'}]},
             {'id': 'url', 'col': 0, 'row': 2, 'rows': 2, 'icon': 'internet',
              'label': {'fr': 'Serveur HTTPS', 'en': 'HTTPS server'},
              'sub': [{'fr': "URL donnée dans l'assistant", 'en': 'URL given in the wizard'}]},
             {'id': 'appli', 'col': 1, 'row': 0, 'rows': 10, 'icon': 'self', 'label': APPLI},
             {'id': 'vc', 'col': 2, 'row': 0, 'rows': 2, 'icon': 'vmware', 'label': 'vCenter Server',
              'sub': [{'fr': 'import, réglages de la VM', 'en': 'import, VM settings'}]},
             {'id': 'esxi', 'col': 2, 'row': 2, 'rows': 2, 'icon': 'vmware',
              'label': {'fr': 'Hôte ESXi cible', 'en': 'Target ESXi host'},
              'sub': [{'fr': "disques de l'OVA", 'en': 'OVA disks'}]},
             {'id': 'vm', 'col': 2, 'row': 4, 'rows': 2, 'icon': 'vm', 'label': {'fr': 'VM kstore', 'en': 'kstore VM'},
              'sub': [{'fr': 'finalisation, ajout au plugin', 'en': 'completion, added to the plugin'}]},
             {'id': 'bmc', 'col': 2, 'row': 6, 'rows': 2, 'icon': 'bmc', 'label': 'BMC Redfish',
              'sub': ['iDRAC 9, iLO 5 / 6', {'fr': 'ISO en média virtuel', 'en': 'ISO as virtual media'}]},
             {'id': 'phys', 'col': 2, 'row': 8, 'rows': 2, 'icon': 'serveur',
              'label': {'fr': 'Serveur physique', 'en': 'Physical server'},
              'sub': [{'fr': 'kstore installé', 'en': 'kstore installed'}]},
         ],
         'links': [
             {'from': 'appli', 'to': 'github', 'port': '443', 'proto': 'tcp', 'flow': 'appli-github'},
             {'from': 'appli', 'to': 'url', 'port': '443', 'proto': 'tcp', 'flow': 'appli-url'},
             {'from': 'appli', 'to': 'vc', 'port': '443', 'proto': 'tcp', 'flow': 'appli-vc'},
             {'from': 'appli', 'to': 'esxi', 'port': '443', 'proto': 'tcp', 'flow': 'appli-esxi'},
             {'from': 'appli', 'to': 'vm', 'port': '443', 'proto': 'tcp', 'flow': 'appli-kstore'},
             {'from': 'appli', 'to': 'bmc', 'port': '443', 'proto': 'tcp', 'flow': 'appli-bmc'},
             {'from': 'bmc', 'to': 'appli', 'port': '443', 'proto': 'tcp', 'flow': 'bmc-appli'},
             {'from': 'appli', 'to': 'phys', 'port': '443', 'proto': 'tcp', 'flow': 'appli-kstore'},
         ]},
        {'id': 'administration', 'title': {'fr': "Connexions et alertes de l'administration",
                                           'en': 'Administration sign-in and alerts'},
         'desc': {'fr': 'Facultatif, selon les réglages (Accès et sécurité, Alertes, Journaux). Le plugin du vSphere Client '
                        "n'en dépend pas.",
                  'en': 'Optional, depending on the settings (Access and security, Alerts, Logs). The vSphere Client plugin '
                        'does not depend on them.'},
         'nodes': [
             {'id': 'admin', 'col': 0, 'row': 2, 'rows': 2, 'icon': 'navigateur',
              'label': {'fr': 'Navigateur', 'en': 'Browser'},
              'sub': [{'fr': "page d'administration", 'en': 'administration page'}]},
             {'id': 'appli', 'col': 1, 'row': 0, 'rows': 10, 'icon': 'self', 'label': APPLI},
             {'id': 'oidc', 'col': 2, 'row': 0, 'rows': 2, 'icon': 'keycloak',
              'label': {'fr': "Fournisseur d'identité", 'en': 'Identity provider'}, 'sub': ['OIDC']},
             {'id': 'ad', 'col': 2, 'row': 2, 'rows': 2, 'icon': 'annuaire', 'label': 'Active Directory',
              'sub': ['LDAPS, StartTLS']},
             {'id': 'smtp', 'col': 2, 'row': 4, 'rows': 2, 'icon': 'mail', 'label': SMTP,
              'sub': [{'fr': 'alertes', 'en': 'alerts'}]},
             {'id': 'syslog', 'col': 2, 'row': 6, 'rows': 3, 'icon': 'journal', 'label': SYSLOG, 'sub': ['RFC 5424']},
         ],
         'links': [
             {'from': 'admin', 'to': 'appli', 'port': '443', 'proto': 'tcp', 'flow': 'admin'},
             {'from': 'appli', 'to': 'oidc', 'port': '443', 'proto': 'tcp', 'flow': 'oidc'},
             {'from': 'appli', 'to': 'ad', 'port': '636', 'proto': 'tcp', 'flow': 'ldaps'},
             {'from': 'appli', 'to': 'ad', 'port': '389', 'proto': 'tcp', 'flow': 'ldap-starttls'},
             {'from': 'appli', 'to': 'smtp', 'port': '587, 465, 25', 'proto': 'tcp', 'flow': 'smtp'},
             {'from': 'appli', 'to': 'syslog', 'port': '514', 'proto': 'udp', 'flow': 'syslog'},
             {'from': 'appli', 'to': 'syslog', 'port': '514', 'proto': 'tcp', 'flow': 'syslog-tcp'},
             {'from': 'appli', 'to': 'syslog', 'port': '6514', 'proto': 'tcp', 'flow': 'syslog-tls'},
         ]},
    ],
}
