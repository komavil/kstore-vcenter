#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Descripteur OVF et OVA de l'appliance kstore vCenter Plugin : 2 vCPU, 4 Gio, EFI, contrôleur SCSI paravirtuel,
carte vmxnet3, propriétés de déploiement (ProductSection, transport com.vmware.guestInfo) lues au premier
démarrage par ksocle.appliance. Deux disques (appliance/build-appli.sh) : système (ESP, emplacements
A/B du socle et du plugin, configuration signée) et données (KVCP-DATA : état du plugin, cache des OVA kstore), convertis en VMDK
streamOptimized ; OVA complète (OVF + manifeste SHA-256 + certificat de signature si la clé existe, DSP0243 § 5.1).
Usage : ovf.py --version <v> --systeme <systeme.img> --donnees <donnees.img> --sortie <kstore-vcenter-<v>.ova>
        [--signature <dossier signature.key / signature.crt>]   (défaut : variable KVCP_OVA_SIGNATURE, posée par
        build-appli.sh : l'assemblage du socle appelle ce script sans option propre au produit)"""
import argparse
import hashlib
import os
import subprocess
import tarfile
import tempfile
from xml.sax.saxutils import escape

N = 'kstore-vcenter'

# Propriétés communes des appliances (docs/socle-appliances-acces-admin.md du workspace, § 1.2), même ordre, mêmes
# libellés ; textes français dans le descripteur (xml:lang="fr-FR"), anglais dans <Strings xml:lang="en-US">.
# clé, type, qualificatifs, défaut, mot de passe, libellé, description, catégorie, libellé EN, description EN, cat. EN
PROPS = [
    (f'{N}.hostname', 'string', 'MaxLen(253)', '', False, 'Nom d\'hôte',
     'Nom d\'hôte (FQDN conseillé) ; il figure aussi dans le certificat du serveur.', 'Système',
     'Host name', 'Host name (FQDN recommended); it is also included in the server certificate.', 'System'),
    (f'{N}.ntp', 'string', 'MaxLen(255)', '', False, 'Serveurs NTP',
     'Noms ou adresses séparés par des virgules.', 'Système',
     'NTP servers', 'Comma-separated names or addresses.', 'System'),
    (f'{N}.syslog', 'string', 'MaxLen(259)', '', False, 'Serveur syslog',
     'Facultatif : nom ou adresse[:port] (UDP, 514 par défaut) qui reçoit les journaux du système, dont les '
     'commandes de root.', 'Système',
     'Syslog server', 'Optional: name or address[:port] (UDP, 514 by default) receiving the system logs, including '
     'root commands.', 'System'),
    (f'{N}.language', 'string', 'ValueMap{"fr","en"}', 'fr', False, 'Langue',
     'Langue par défaut de l\'interface et de la console (fr ou en).', 'Système',
     'Language', 'Default language of the interface and console (fr or en).', 'System'),
    (f'{N}.ip', 'string', 'MaxLen(43)', '', False, 'Adresse IPv4 / préfixe',
     'Exemple : 192.0.2.20/24. Vide : DHCP.', 'Réseau',
     'IPv4 address / prefix', 'Example: 192.0.2.20/24. Empty: DHCP.', 'Network'),
    (f'{N}.gateway', 'string', 'MaxLen(39)', '', False, 'Passerelle',
     'Passerelle par défaut (adresse statique).', 'Réseau',
     'Gateway', 'Default gateway (static address).', 'Network'),
    (f'{N}.dns', 'string', 'MaxLen(255)', '', False, 'Serveurs DNS',
     'Adresses séparées par des virgules.', 'Réseau',
     'DNS servers', 'Comma-separated addresses.', 'Network'),
    (f'{N}.domain', 'string', 'MaxLen(253)', '', False, 'Domaine de recherche',
     'Domaine DNS de recherche.', 'Réseau',
     'Search domain', 'DNS search domain.', 'Network'),
    (f'{N}.admin_user', 'string', 'MinLen(3),MaxLen(32)', f'{N}-admin', False, 'Identifiant administrateur',
     'Compte de l\'interface d\'administration https://<adresse>/ : minuscules, 3 à 32 caractères, lettre en tête, '
     'puis lettres, chiffres, « _ » ou « - ».', 'Compte administrateur',
     'Administrator username',
     'Account of the administration interface https://<address>/: lowercase, 3 to 32 characters, starting with a '
     'letter, then letters, digits, "_" or "-".', 'Administrator account'),
    (f'{N}.admin_password', 'string', 'MaxLen(200)', '', True, 'Mot de passe administrateur',
     '12 caractères minimum ; c\'est aussi le mot de passe de l\'appliance (confirmations, console). Vide : un code '
     'de premier accès et un mot de passe de l\'appliance sont affichés sur la console de la VM.',
     'Compte administrateur',
     'Administrator password', 'At least 12 characters; it is also the appliance password (confirmations, console). Empty: a '
     'first access code and an appliance password are shown on the VM console.',
     'Administrator account'),
    (f'{N}.admin_totp', 'boolean', '', 'false', False, 'Activer la double authentification (TOTP)',
     'Cochée : la première connexion demande d\'enregistrer une application d\'authentification (QR code), puis '
     'chaque connexion demande le code à 6 chiffres.', 'Compte administrateur',
     'Enable two-factor authentication (TOTP)',
     'Checked: the first sign-in asks to register an authenticator app (QR code), then every sign-in asks for the '
     '6-digit code.', 'Administrator account'),
    (f'{N}.root_password', 'string', 'MaxLen(200)', '', True, 'Mot de passe root de la machine',
     'Facultatif, 12 caractères minimum : menu de la console, puis shell et SSH quand un administrateur ouvre l\'accès '
     'système. Vide : à définir dans l\'interface (Système immuable).', 'Compte administrateur',
     'Root password of the machine', 'Optional, at least 12 characters: console menu, then shell and SSH when an '
     'administrator opens system access. Empty: to be set in the interface (Immutable system).', 'Administrator account'),
    # propres au plugin : après les communes, dans l'ordre déclaré (kstore_vcenter_socle, setup_plus)
    (f'{N}.vcenter', 'string', 'MaxLen(253)', '', False, 'vCenter (facultatif)',
     'Nom DNS ou IP du vCenter où enregistrer le plugin, ex. vcenter.exemple.local (https:// accepté). Vide : '
     'enregistrement depuis l\'interface.', 'Enregistrement dans vCenter',
     'vCenter (optional)',
     'DNS name or IP of the vCenter where the plug-in is registered, e.g. vcenter.example.local (https:// '
     'accepted). Empty: registration from the administration page.', 'vCenter registration'),
    (f'{N}.vcenter_thumbprint', 'string', 'MaxLen(95)', '', False, 'Empreinte SHA-256 du certificat de vCenter (facultatif)',
     'Format AA:BB:… (64 chiffres hexadécimaux). Fournie et identique : enregistrement automatique au premier '
     'démarrage. Vide : la page d\'administration affiche le certificat du vCenter dès la connexion et demande '
     'confirmation (Oui / Non), sans rien ressaisir.', 'Enregistrement dans vCenter',
     'vCenter certificate SHA-256 thumbprint (optional)',
     'Format AA:BB:… (64 hexadecimal digits). Provided and matching: automatic registration at first boot. Empty: '
     'the administration page shows the vCenter certificate right after sign-in and asks for confirmation '
     '(Yes / No), with nothing to type again.', 'vCenter registration'),
    (f'{N}.vcenter_user', 'string', 'MaxLen(255)', '', False, 'Compte vCenter',
     'Compte autorisé à enregistrer une extension : rôle Administrateur, ou privilèges Extension.Register, '
     'Extension.Update et Extension.Unregister, à la racine du vCenter, propagés.', 'Enregistrement dans vCenter',
     'vCenter account',
     'Account allowed to register an extension: Administrator role, or the Extension.Register, Extension.Update '
     'and Extension.Unregister privileges, on the vCenter root, propagated.', 'vCenter registration'),
    (f'{N}.vcenter_password', 'string', 'MaxLen(255)', '', True, 'Mot de passe du compte vCenter',
     'Conservé chiffré dans l\'appliance jusqu\'à l\'enregistrement ; il reste lisible dans les propriétés vApp de '
     'la VM : changez ce mot de passe ensuite, ou laissez vide et enregistrez depuis l\'interface.',
     'Enregistrement dans vCenter',
     'vCenter account password',
     'Kept encrypted in the appliance until registration; it remains readable in the vApp properties of the VM: '
     'change this password afterwards, or leave it empty and register from the administration page.',
     'vCenter registration'),
]


def _msg(identifiant: str, texte: str) -> str:
    return f' ovf:msgid="{identifiant}">{escape(texte)}'


def ovf(v: str, vmdk: str, taille: int, cap: int, donnees: tuple[str, int, int]) -> str:
    """vmdk / taille / cap : disque système ; donnees = (vmdk, taille, capacité) du disque de données."""
    props, en, cat = [], [], None
    for i, (cle, typ, qual, defaut, mdp, lib, desc, c, lib_en, desc_en, c_en) in enumerate(PROPS):
        if c != cat:
            props.append(f'      <Category ovf:msgid="cat.{i}">{escape(c)}</Category>')
            en.append(f'    <Msg ovf:msgid="cat.{i}">{escape(c_en)}</Msg>')
            cat = c
        q = f' ovf:qualifiers="{escape(qual, {chr(34): "&quot;"})}"' if qual else ''
        pw = ' ovf:password="true"' if mdp else ''
        props.append(f'      <Property ovf:key="{cle}" ovf:type="{typ}" ovf:userConfigurable="true" ovf:value="{escape(defaut)}"{q}{pw}>\n'
                     f'        <Label{_msg(cle + ".label", lib)}</Label>\n'
                     f'        <Description{_msg(cle + ".description", desc)}</Description>\n'
                     '      </Property>')
        en.append(f'    <Msg ovf:msgid="{cle}.label">{escape(lib_en)}</Msg>')
        en.append(f'    <Msg ovf:msgid="{cle}.description">{escape(desc_en)}</Msg>')
    chaines = '\n'.join(en)
    p = '\n'.join(props)
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<Envelope xml:lang="fr-FR" xmlns="http://schemas.dmtf.org/ovf/envelope/1" xmlns:ovf="http://schemas.dmtf.org/ovf/envelope/1"
 xmlns:rasd="http://schemas.dmtf.org/wbem/wscim/1/cim-schema/2/CIM_ResourceAllocationSettingData"
 xmlns:vssd="http://schemas.dmtf.org/wbem/wscim/1/cim-schema/2/CIM_VirtualSystemSettingData"
 xmlns:vmw="http://www.vmware.com/schema/ovf" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <References><File ovf:id="disque1" ovf:href="{os.path.basename(vmdk)}" ovf:size="{taille}"/>
    <File ovf:id="disque2" ovf:href="{os.path.basename(donnees[0])}" ovf:size="{donnees[1]}"/></References>
  <DiskSection><Info>Disques virtuels (système ; données)</Info>
    <Disk ovf:diskId="vmdisk1" ovf:fileRef="disque1" ovf:capacity="{cap}" ovf:capacityAllocationUnits="byte"
     ovf:format="http://www.vmware.com/interfaces/specifications/vmdk.html#streamOptimized"/>
    <Disk ovf:diskId="vmdisk2" ovf:fileRef="disque2" ovf:capacity="{donnees[2]}" ovf:capacityAllocationUnits="byte"
     ovf:format="http://www.vmware.com/interfaces/specifications/vmdk.html#streamOptimized"/>
  </DiskSection>
  <NetworkSection><Info>Réseau</Info>
    <Network ovf:name="VM Network"><Description>Réseau d'administration (joignable par vCenter et les navigateurs)</Description></Network>
  </NetworkSection>
  <VirtualSystem ovf:id="kstore-vcenter">
    <Info>kstore vCenter Plugin {v}</Info>
    <Name>kstore-vcenter</Name>
    <ProductSection ovf:required="false">
      <Info>Propriétés de déploiement</Info>
      <Product>kstore vCenter Plugin</Product>
      <Vendor>kstore</Vendor>
      <Version>{v}</Version>
      <FullVersion>{v}</FullVersion>
      <ProductUrl>https://github.com/komavil/kstore-vcenter</ProductUrl>
{p}
    </ProductSection>
    <AnnotationSection ovf:required="false"><Info>Description</Info>
      <Annotation>kstore vCenter Plugin {v} : remote plugin du vSphere Client pour kstore, système immuable (dm-verity, A/B). Administration : https://&lt;adresse&gt;/</Annotation>
    </AnnotationSection>
    <OperatingSystemSection ovf:id="96" ovf:version="11" vmw:osType="debian11_64Guest"><Info>Debian 13 (type invité Debian 11 64 bits : le type Debian 12 exige le matériel vmx-20, ESXi 8.0 ; vmx-19 garde ESXi 7.0 U2 et suivants)</Info></OperatingSystemSection>
    <VirtualHardwareSection ovf:transport="com.vmware.guestInfo"><Info>Matériel virtuel</Info>
      <System><vssd:ElementName>Virtual Hardware Family</vssd:ElementName><vssd:InstanceID>0</vssd:InstanceID>
        <vssd:VirtualSystemIdentifier>kstore-vcenter</vssd:VirtualSystemIdentifier><vssd:VirtualSystemType>vmx-19</vssd:VirtualSystemType></System>
      <Item><rasd:AllocationUnits>hertz * 10^6</rasd:AllocationUnits><rasd:Description>Processeurs virtuels</rasd:Description>
        <rasd:ElementName>2 processeurs virtuels</rasd:ElementName><rasd:InstanceID>1</rasd:InstanceID>
        <rasd:ResourceType>3</rasd:ResourceType><rasd:VirtualQuantity>2</rasd:VirtualQuantity></Item>
      <Item><rasd:AllocationUnits>byte * 2^20</rasd:AllocationUnits><rasd:Description>Mémoire</rasd:Description>
        <rasd:ElementName>4096 Mo de mémoire</rasd:ElementName><rasd:InstanceID>2</rasd:InstanceID>
        <rasd:ResourceType>4</rasd:ResourceType><rasd:VirtualQuantity>4096</rasd:VirtualQuantity></Item>
      <Item><rasd:Address>0</rasd:Address><rasd:ElementName>SCSI 0</rasd:ElementName><rasd:InstanceID>3</rasd:InstanceID>
        <rasd:ResourceSubType>VirtualSCSI</rasd:ResourceSubType><rasd:ResourceType>6</rasd:ResourceType></Item>
      <Item><rasd:AddressOnParent>0</rasd:AddressOnParent><rasd:ElementName>Disque 1 (système)</rasd:ElementName>
        <rasd:HostResource>ovf:/disk/vmdisk1</rasd:HostResource><rasd:InstanceID>4</rasd:InstanceID>
        <rasd:Parent>3</rasd:Parent><rasd:ResourceType>17</rasd:ResourceType></Item>
      <Item><rasd:AddressOnParent>1</rasd:AddressOnParent><rasd:ElementName>Disque 2 (données)</rasd:ElementName>
        <rasd:HostResource>ovf:/disk/vmdisk2</rasd:HostResource><rasd:InstanceID>6</rasd:InstanceID>
        <rasd:Parent>3</rasd:Parent><rasd:ResourceType>17</rasd:ResourceType></Item>
      <Item><rasd:AddressOnParent>7</rasd:AddressOnParent><rasd:AutomaticAllocation>true</rasd:AutomaticAllocation>
        <rasd:Connection>VM Network</rasd:Connection><rasd:ElementName>Carte réseau 1</rasd:ElementName>
        <rasd:InstanceID>5</rasd:InstanceID><rasd:ResourceSubType>VmxNet3</rasd:ResourceSubType>
        <rasd:ResourceType>10</rasd:ResourceType></Item>
      <vmw:Config ovf:required="false" vmw:key="firmware" vmw:value="efi"/>
      <vmw:Config ovf:required="false" vmw:key="bootOptions.efiSecureBootEnabled" vmw:value="false"/>
      <vmw:Config ovf:required="false" vmw:key="tools.syncTimeWithHost" vmw:value="false"/>
      <vmw:ExtraConfig ovf:required="false" vmw:key="disk.EnableUUID" vmw:value="TRUE"/>
    </VirtualHardwareSection>
  </VirtualSystem>
  <Strings xml:lang="en-US">
{chaines}
  </Strings>
</Envelope>
'''


def _vmdk(img: str, dst: str) -> None:
    subprocess.run(['qemu-img', 'convert', '-f', 'raw', '-O', 'vmdk', '-o', 'subformat=streamOptimized', img, dst],
                   check=True)


def _anonyme(ti: tarfile.TarInfo) -> tarfile.TarInfo:
    ti.uid = ti.gid = 0
    ti.uname = ti.gname = ''
    return ti


def _sha256(p: str) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as fh:
        for b in iter(lambda: fh.read(1 << 22), b''):
            h.update(b)
    return h.hexdigest()


def signer(mf: str, cert_sortie: str, sig: str) -> bool:
    """Manifeste signé (DSP0243 § 5.1 : .cert = « SHA256(<nom>.mf)= <signature hex> » puis le certificat X.509 en
    PEM, format de « ovftool --privateKey »), signature contrôlée par la clé publique du certificat. Clé hors dépôt
    (appliance/creer-cle-signature.sh) ; False sans clé."""
    cle, crt = os.path.join(sig, 'signature.key'), os.path.join(sig, 'signature.crt')
    if not (os.access(cle, os.R_OK) and os.access(crt, os.R_OK)):
        return False
    signe = subprocess.run(['openssl', 'dgst', '-sha256', '-sign', cle, mf], check=True, capture_output=True).stdout
    pem = subprocess.run(['openssl', 'x509', '-in', crt, '-outform', 'PEM'], check=True, capture_output=True,
                         text=True).stdout
    with open(cert_sortie, 'w') as f:
        f.write(f'SHA256({os.path.basename(mf)})= {signe.hex()}\n{pem}')
    with tempfile.TemporaryDirectory() as t:
        pub, s = os.path.join(t, 'pub'), os.path.join(t, 'sig')
        with open(pub, 'w') as f:
            f.write(subprocess.run(['openssl', 'x509', '-in', crt, '-pubkey', '-noout'], check=True,
                                   capture_output=True, text=True).stdout)
        with open(s, 'wb') as f:
            f.write(signe)
        subprocess.run(['openssl', 'dgst', '-sha256', '-verify', pub, '-signature', s, mf], check=True)
    return True


def ova(v: str, systeme: str, donnees: str, sortie: str, sig: str | None = None, exigee: bool = False) -> None:
    nom = f'kstore-vcenter-{v}'
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(sortie))) as t:
        d1, d2 = os.path.join(t, f'{nom}-disk1.vmdk'), os.path.join(t, f'{nom}-disk2.vmdk')
        _vmdk(systeme, d1)
        _vmdk(donnees, d2)
        o = os.path.join(t, f'{nom}.ovf')
        with open(o, 'w', encoding='utf-8') as f:
            f.write(ovf(v, d1, os.path.getsize(d1), os.path.getsize(systeme),
                        (d2, os.path.getsize(d2), os.path.getsize(donnees))))
        mf = os.path.join(t, f'{nom}.mf')
        with open(mf, 'w') as m:
            for x in (o, d1, d2):
                m.write(f'SHA256({os.path.basename(x)})= {_sha256(x)}\n')
        cert = os.path.join(t, f'{nom}.cert')
        fichiers = [o, mf]
        if sig and signer(mf, cert, sig):
            fichiers.append(cert)
        elif exigee:
            raise SystemExit(f'clé de signature absente ({sig}/signature.key, signature.crt)')
        else:
            print(f'AVERTISSEMENT : clé de signature absente ({sig}) : OVA non signée')
        # ordre DSP0243 : descripteur, manifeste, certificat, puis les fichiers dans l'ordre de References
        with tarfile.open(sortie + '.part', 'w', format=tarfile.USTAR_FORMAT) as tar:
            for x in (*fichiers, d1, d2):
                tar.add(x, arcname=os.path.basename(x), filter=_anonyme)
        os.chmod(sortie + '.part', 0o644)
        os.replace(sortie + '.part', sortie)
    print(f'{sortie} ({os.path.getsize(sortie) >> 20} Mio)')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--version', required=True)
    ap.add_argument('--systeme', required=True)
    ap.add_argument('--donnees', required=True)
    ap.add_argument('--sortie', required=True)
    ap.add_argument('--signature', default=os.environ.get('KVCP_OVA_SIGNATURE') or None)
    ap.add_argument('--signature-exigee', action='store_true')
    a = ap.parse_args()
    ova(a.version, a.systeme, a.donnees, a.sortie, a.signature, a.signature_exigee)
