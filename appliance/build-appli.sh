#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# kstore vCenter Plugin « système immuable » à deux images : ce script construit l'image de l'APPLI (serveur du plugin,
# interface, ksocle figé, paquets Debian du plugin, unités), superposée au démarrage à l'image du SOCLE, commune à toutes les
# appliances et construite à part (appliance/socle-immuable/construction/build-socle.sh). Documentation :
# docs/systeme-immuable.md ; appliance/socle-immuable/README.md, « Deux images ».
#
# Usage (root, via sudo : la signature se fait sous le compte appelant) :
#   sudo appliance/build-appli.sh image <version> --socle DIR [--socle-precedent DIR] {--signature GNUPGHOME | --sans-signature}
#                                 {--interface DIR | KVCP_NODE=<dossier de node>} [--out DIR]
#       image de l'appli construite sur le socle publié de DIR → dist/appli-<v>/ : kstore-vcenter_<v>_<uuid>.appli.raw,
#       .appli-verity.raw, kstore-vcenter_<v>.manifeste(.sig), couche.env, paquets-kstore-vcenter-<v>.txt
#       --socle-precedent  socle d'avant : l'image accepte les deux (mise à jour de l'appli avant celle du socle)
#       --sans-signature   manifeste signé plus tard (flux GitHub : travail séparé, environnement protégé)
#       --interface DIR    interface déjà compilée (contenu de server/kvcp/static/ui), au lieu de la compiler ici sous
#                          le compte appelant avec le node de KVCP_NODE ; aucun Node.js dans l'image
#       --phrase-fd N      phrase de passe de la clé lue (une ligne) sur le descripteur N au lieu du clavier (0 avec sudo)
#       --cles-essai DIR   essai (flux GitHub sans secret) : kstore-vcenter.gpg et socle.gpg de DIR, clés publiques jetables,
#                          remplacent celles du dépôt ; livrables nommés kstore-vcenter-essai-…, avec ESSAI.txt, jamais à publier
#   sudo appliance/build-appli.sh livrables <version> --socle DIR [--appli DIR] {--signature GNUPGHOME | --sans-signature}
#                                 [--out DIR] [--formats iso,ova,usb] [--ova-signature DIR]
#       livrables assemblés à partir des deux images signées, sans rien reconstruire → dist/livrables-<v>/ :
#         kstore-vcenter-<v>.ova                   VM EFI : disque système 8 Gio + disque de données 32 Gio (à la demande)
#         kstore-vcenter-<v>-amd64.iso             installation EFI (serveur physique, Proxmox VE, Hyper-V, KVM, XCP-ng)
#         kstore-vcenter-<v>-usb-amd64.img.xz      appliance complète sur clé USB
#         kstore-vcenter-<v>-usb-arm64.img.xz       socle arm64 : ce seul livrable (Raspberry Pi), avec --formats usb
#         SHA256SUMS(.gpg)
#       --ova-signature DIR  signature.key / signature.crt (X.509, appliance/creer-cle-signature.sh) : manifeste de l'OVA
#                            signé, vu par vCenter au déploiement ; défaut ~/.local/share/kstore-vcenter-signing, sans
#                            clé : OVA non signée, avec un avertissement
# Entre les deux : paire (socle, appli) ajoutée à dist/appli-<v>/kstore-vcenter.paires par
# appliance/socle-immuable/outils/paires.py, puis signée ; refus des livrables sans elle.
# Hôte : paquets squashfs-tools zstd fdisk dosfstools e2fsprogs xorriso mtools qemu-utils xz-utils gnupg curl kmod git
set -euo pipefail
umask 022
ICI="$(cd "$(dirname "$0")" && pwd)"
RACINE="$(cd "$ICI/.." && pwd)"
SOCLE="$ICI/socle-immuable"
CLE="$ICI/socle/kstore-vcenter-publication.gpg"
CLE_SOCLE="$ICI/socle/socle-publication.gpg"
MODE="${1:-}"
case "$MODE" in image|livrables) shift ;; *) echo "usage : $0 image|livrables <version> …" >&2; exit 2 ;; esac
V="${1:?version attendue (ex. 0.6.1)}"; shift
[[ "$V" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-(alpha|beta|rc))?$ ]] || { echo "version x.y.z ou x.y.z-alpha attendue" >&2; exit 2; }
SIGN="" SANS=0 PHRASE_FD="" OUT="" DSOCLE="" PREC="" DAPPLI="" FORMATS=iso,ova,usb UI="" OVASIG="" ESSAI=""
while [ $# -gt 0 ]; do
  case "$1" in
    --signature) SIGN="$2"; shift 2 ;;
    --sans-signature) SANS=1; shift ;;
    --phrase-fd) PHRASE_FD="$2"; shift 2 ;;
    --socle) DSOCLE="$2"; shift 2 ;;
    --socle-precedent) PREC="$2"; shift 2 ;;
    --appli) DAPPLI="$2"; shift 2 ;;
    --formats) FORMATS="$2"; shift 2 ;;
    --interface) UI="$2"; shift 2 ;;
    --cles-essai) ESSAI="$2"; shift 2 ;;
    --ova-signature) OVASIG="$2"; shift 2 ;;
    --out) OUT="$2"; shift 2 ;;
    *) echo "option inconnue : $1" >&2; exit 2 ;;
  esac
done
# construction d'essai : clés jetables à la place des clés de publication ; contrôles de signature inchangés
[ -z "$ESSAI" ] || { ESSAI="$(cd "$ESSAI" && pwd)"; CLE="$ESSAI/kstore-vcenter.gpg"; CLE_SOCLE="$ESSAI/socle.gpg"; }
[ "$(id -u)" = 0 ] || { echo "à lancer en root (sudo)" >&2; exit 1; }
[ -n "${SUDO_USER:-}" ] || { echo "lancer par sudo (signature sous le compte appelant)" >&2; exit 1; }
[ "$SANS" = 1 ] || [ -d "$SIGN" ] || { echo "--signature <GNUPGHOME> requis (clé de signature des images, hors dépôt)" >&2; exit 2; }
[ -f "$DSOCLE/socle.env" ] || { echo "--socle <dossier des fichiers publiés du socle> requis" >&2; exit 2; }
ARCH="$(sed -n 's/^ARCH=//p' "$DSOCLE/socle.env" | tr -d '"')"; ARCH="${ARCH:-amd64}"
case "$ARCH" in amd64) SUFFIXE="" ;; arm64) SUFFIXE="-arm64" ;; *) echo "architecture du socle inconnue : $ARCH" >&2; exit 2 ;; esac
# les accès à l'administration sont scellés par le socle (socle.sceller) : fonction du socle 0.0.2
for d in "$DSOCLE" ${PREC:+"$PREC"}; do
  sv="$(sed -n 's/^VERSION=//p' "$d/socle.env" | tr -d '"' | head -1)"
  [ "$(printf '%s\n' 0.0.2 "$sv" | sort -V | head -1)" = 0.0.2 ] || { echo "socle $sv ($d) : socle 0.0.2 au moins requis" >&2; exit 2; }
done
[ -x "$SOCLE/construction/construire-couche.sh" ] || { echo "socle absent : $SOCLE" >&2; exit 1; }
[ -s "$CLE" ] || { echo "clé publique absente : appliance/socle/kstore-vcenter-publication.gpg (clé de publication à exporter, voir docs/systeme-immuable.md)" >&2; exit 1; }
[ -s "$CLE_SOCLE" ] || { echo "clé publique du socle absente : appliance/socle/socle-publication.gpg" >&2; exit 1; }
# clé protégée par une phrase de passe (demandée ici, jamais passée en argument ; revue de sécurité S2-01)
PHRASE=""
if [ -n "$PHRASE_FD" ]; then
  [[ "$PHRASE_FD" =~ ^[0-9]$ ]] || { echo "--phrase-fd : descripteur 0 à 9 attendu" >&2; exit 2; }
  IFS= read -r PHRASE <&"$PHRASE_FD" || true
  [ -n "$PHRASE" ] || { echo "--phrase-fd $PHRASE_FD : aucune phrase de passe lue" >&2; exit 2; }
  exec </dev/null
fi
gpg_signer() {   # $1 = fichier, $2 = signature ; phrase de passe au clavier, ou par un tube (--phrase-fd)
  if [ -n "$PHRASE" ]; then
    runuser -u "$SUDO_USER" -- gpg --homedir "$SIGN" --batch --yes --pinentry-mode loopback --passphrase-fd 3 \
      --detach-sign --output "$2" "$1" 3< <(printf '%s\n' "$PHRASE")
  else
    runuser -u "$SUDO_USER" -- gpg --homedir "$SIGN" --yes --pinentry-mode loopback --detach-sign --output "$2" "$1"
  fi
}
signer() {   # $1 = fichier, $2 = signature
  gpg_signer "$1" "$2"
  gpgv --keyring "$CLE" "$2" "$1"
}

if [ "$MODE" = livrables ]; then
  A="${DAPPLI:-$RACINE/dist/appli-$V}"
  OUT="${OUT:-$RACINE/dist/livrables-$V}"
  for f in "kstore-vcenter_$V.manifeste" "kstore-vcenter_$V.manifeste.sig" kstore-vcenter.paires kstore-vcenter.paires.sig; do
    [ -s "$A/$f" ] || { echo "$A/$f absent (image signée et paire validée requises)" >&2; exit 1; }
  done
  PAIRE="$(sed -n 's/^VERSION=//p' "$DSOCLE/socle.env" | head -1):$V"
  grep -qx "COURANTE=$PAIRE" "$A/kstore-vcenter.paires" || { echo "kstore-vcenter.paires : la paire courante n'est pas $PAIRE" >&2; exit 1; }
  install -d "$OUT"
  # clé X.509 de l'OVA : lue par ovf.py, que l'assemblage du socle appelle sans option propre au produit
  KVCP_OVA_SIGNATURE="${OVASIG:-$(getent passwd "$SUDO_USER" | cut -d: -f6)/.local/share/kstore-vcenter-signing}" \
    "$SOCLE/construction/construire.sh" assembler --socle "$DSOCLE" --cle-socle "$CLE_SOCLE" --appli "$A" --sortie "$OUT" --formats "$FORMATS" \
    --ovf "$ICI/ovf.py" --disque-go 8 --donnees-go 32 --usb-go 16
  mv "$OUT/kstore-vcenter-$V$SUFFIXE.SHA256SUMS" "$OUT/SHA256SUMS"
  # page qui prépare le fichier de setup : publiée avec l'ISO et l'OVA, sous les mêmes empreintes signées
  python3 -I "$RACINE/server/kvcp/_vendor/ksocle/page_setup/generer.py" "$ICI/setup/setup.json" --version "$V" --sortie "$OUT/kstore-vcenter-setup.html"
  (cd "$OUT" && sha256sum kstore-vcenter-setup.html >> SHA256SUMS)
  if [ -n "$ESSAI" ]; then
    printf '%s\n' "Construction d'essai : images signées par des clés jetables. Ne pas publier, ne pas garder en service :" \
      "aucune mise à jour publiée ne sera acceptée par cette appliance." > "$OUT/ESSAI.txt"
    for f in "$OUT/kstore-vcenter-"*; do mv "$f" "$OUT/kstore-vcenter-essai-${f##*/kstore-vcenter-}"; done
    sed -i 's/  kstore-vcenter-/  kstore-vcenter-essai-/' "$OUT/SHA256SUMS"
    (cd "$OUT" && sha256sum --quiet -c SHA256SUMS)
  fi
  chown -R "$SUDO_UID:$SUDO_GID" "$OUT"
  # livrables signés aussi : l'OVA porte les clés publiques des mises à jour, son origine se vérifie (S2-05)
  [ "$SANS" = 1 ] || signer "$OUT/SHA256SUMS" "$OUT/SHA256SUMS.gpg"
  chown -R "$SUDO_UID:$SUDO_GID" "$OUT"
  cat "$OUT/SHA256SUMS"
  exit 0
fi

for c in mksquashfs zstd gpg gpgv modinfo; do
  command -v "$c" >/dev/null || { echo "$c absent (voir les paquets hôtes en tête du script)" >&2; exit 1; }
done
grep -q "^## \[\?$V\b" "$RACINE/CHANGELOG.md" || { echo "CHANGELOG.md : section $V absente" >&2; exit 2; }
[ -n "$UI" ] || [ -x "${KVCP_NODE:-}/node" ] || { echo "--interface <dossier> ou KVCP_NODE (dossier de node) requis" >&2; exit 2; }
KSOCLE="$(sed -n '1s/^ksocle-\([0-9.]*\)-py3-none-any\.whl$/\1/p' "$RACINE/server/kvcp/_vendor/KSOCLE")"
[[ "$KSOCLE" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "version de ksocle illisible (server/kvcp/_vendor/KSOCLE)" >&2; exit 2; }
OUT="${OUT:-$RACINE/dist/appli-$V}"
BUILD="${KVCP_BUILD_DIR:-/var/tmp/kvcp-build}"
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(git -C "$RACINE" log -1 --format=%ct 2>/dev/null || date +%s)}"
# provenance : l'image signée contient exactement le commit annoncé (À propos, AGPL § 13) ; arbre de travail propre
# exigé, code extrait par git archive (jamais un fichier modifié ou non suivi ; revue de sécurité S2-04)
COMMIT="$(git -C "$RACINE" rev-parse --short=12 HEAD 2>/dev/null)" || { echo "dépôt git requis (provenance de l'image)" >&2; exit 2; }
SALE="$(git -C "$RACINE" status --porcelain --untracked-files=all -- server appliance ui tools/i18n_extraire.py LICENSE README.md CHANGELOG.md)"
[ -z "$SALE" ] || { printf 'modifications non commitées (commiter ou retirer avant de construire) :\n%s\n' "$SALE" >&2; exit 2; }

# dossier de travail root 0700, ni lien ni dossier créé d'avance par un autre compte (/var/tmp est partagé ; revue de
# sécurité S2-03)
[ ! -L "$BUILD" ] || { echo "$BUILD : lien symbolique refusé" >&2; exit 1; }
[ ! -e "$BUILD" ] || [ "$(stat -c %u "$BUILD")" = 0 ] || { echo "$BUILD : appartient à un autre compte, refusé" >&2; exit 1; }
install -d -m 0700 -o root -g root "$BUILD"
[ ! -L "$BUILD" ] && [ "$(stat -c %u:%a "$BUILD")" = "0:700" ] || { echo "$BUILD : dossier root 0700 attendu" >&2; exit 1; }
install -d "$OUT"
OUT="$(cd "$OUT" && pwd)"
W="$(mktemp -d "$BUILD/appli.XXXXXX")"
C="$W/couche"
R="$C/racine"
FINI=""
nettoyer() {
  set +e
  "$SOCLE/construction/construire-couche.sh" demonter --travail "$C"
  if [ -n "$FINI" ]; then rm -rf --one-file-system "$W"; else echo "échec : dossier de travail conservé pour diagnostic dans $W" >&2; fi
}
trap nettoyer EXIT
install -d "$C"

# moteur commun pris dans ksocle, jamais recopié ici ; crochets du socle tous déclarés
(cd "$RACINE/server/kvcp/_vendor" && python3 -B -P -s -c 'import sys; sys.path.insert(0, "."); from ksocle.appliance import controle; sys.exit(controle.main(sys.argv[1:]))' "$RACINE") || exit 1

echo "== kstore-vcenter $V, commit $COMMIT (code servi aussi par l'appliance : AGPL-3.0 § 13, page « À propos »)"
install -d "$W/stage"
git -c safe.directory="$RACINE" -C "$RACINE" archive --format=tar HEAD -- server/kvcp appliance/kstore_vcenter_socle LICENSE README.md CHANGELOG.md | tar -x --no-same-owner -C "$W/stage"
[ -z "$(find "$W/stage" ! -type f ! -type d -print -quit)" ] || { echo "sources : lien ou fichier spécial refusé" >&2; exit 1; }
if [ -z "$UI" ]; then
  echo "== interface (Angular / Clarity, sous $SUDO_USER, hors de l'image)"
  SUDO_HOME="$(getent passwd "$SUDO_USER" | cut -d: -f6)"
  # dépendances de package-lock.json (empreintes vérifiées par npm), installées une fois
  runuser -u "$SUDO_USER" -- env -i HOME="$SUDO_HOME" PATH="$KVCP_NODE:/usr/bin:/bin" \
    bash -euc 'cd "$1/ui"; [ -d node_modules ] || npm ci --no-audit --no-fund >/dev/null; npx --no-install ng build >/dev/null' _ "$RACINE"
  runuser -u "$SUDO_USER" -- python3 -I "$RACINE/tools/i18n_extraire.py" >/dev/null \
    || { echo "textes de l'interface sans traduction anglaise (tools/i18n_extraire.py)" >&2; exit 1; }
  UI="$RACINE/server/kvcp/static/ui"
fi
[ -s "$UI/main.js" ] || { echo "interface absente ($UI/main.js)" >&2; exit 1; }
[ -z "$(find "$UI" ! -type f ! -type d -print -quit)" ] || { echo "interface : lien ou fichier spécial refusé" >&2; exit 1; }
E="$W/stage/kstore-vcenter"
install -d "$E"
mv "$W/stage/server/kvcp" "$E/kvcp"
mv "$W/stage/LICENSE" "$W/stage/README.md" "$W/stage/CHANGELOG.md" "$E/"
rm -rf "$E/kvcp/static/ui"
cp -r "$UI" "$E/kvcp/static/ui"
echo "$V" > "$E/kvcp/VERSION"
echo "$COMMIT" > "$E/kvcp/COMMIT"
echo "$V" > "$E/VERSION"
echo "$COMMIT" > "$E/COMMIT"
# déclaration de l'appliance et sa table des travaux, celle que lit aussi le service
D="$W/stage/kstore-vcenter-socle"
install -d "$D"
mv "$W/stage/appliance/kstore_vcenter_socle" "$D/kstore_vcenter_socle"
cp "$E/kvcp/travaux.json" "$D/kstore_vcenter_socle/travaux.json"
find "$E" "$D" -name __pycache__ -prune -exec rm -rf {} +
chown -R root:root "$E" "$D"
chmod -R u=rwX,go=rX "$E" "$D"

echo "== paquets Debian de kstore-vcenter, sur l'image du socle"
"$SOCLE/construction/construire-couche.sh" monter --socle "$DSOCLE" --travail "$C" --cle-socle "$CLE_SOCLE"
# comptes à numéros fixes posés avant les paquets : leurs scripts d'installation les reprennent
install -m 0644 "$ICI/sysusers.d/kstore-vcenter.conf" "$R/usr/lib/sysusers.d/kstore-vcenter.conf"
chroot "$R" systemd-sysusers /usr/lib/sysusers.d/kstore-vcenter.conf
# seulement ce que le socle n'a pas (il fournit déjà fastapi, uvicorn, pydantic, cryptography, yaml, qrcode, sqlite3, zstd,
# nftables, open-vm-tools, rsyslog…) : vCenter et ESXi (pyvmomi), administration (jwt et httpx : OIDC et contrôle des CVE ; ldap3 : Active Directory), sauvegardes .kbak (smbclient, libnfs14, openssh-client et
# sshpass pour SFTP). Aucun module noyau. pyvmomi figé : la 9 n'applique plus l'empreinte épinglée du certificat de vCenter
# (tests/test_empreinte_vcenter.py)
PAQUETS="python3-pyvmomi=8.0.3.0.1-1 python3-jwt python3-ldap3 python3-httpx smbclient libnfs14 openssh-client sshpass"
chroot "$R" env DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 apt-get install -y --no-install-recommends $PAQUETS

echo "== kstore-vcenter dans l'image"
cp -a "$E" "$R/usr/lib/kstore-vcenter"
cp -a "$D" "$R/usr/lib/kstore-vcenter-socle"
install -m 0755 "$ICI/kstore-vcenter-ctl" "$R/usr/sbin/kstore-vcenter-ctl"
install -m 0644 "$ICI/nftables.conf" "$R/etc/nftables.conf"
# résolution de noms locale seulement : ni LLMNR ni mDNS (5355, 5353), absents du tableau des ports
install -d "$R/etc/systemd/resolved.conf.d"
printf '[Resolve]\nLLMNR=no\nMulticastDNS=no\n' > "$R/etc/systemd/resolved.conf.d/kstore-vcenter.conf"
# logo, nom et couleur de l'appli à l'écran de la machine (outils/ecran-appli.py du socle)
for i in demarrage accueil nom couleur; do install -D -m 0644 "$ICI/ecran/$i.png" "$R/usr/share/plymouth/themes/socle/$i.png"; done
sed "s/@VERSION@/$V/" "$ICI/socle/app.conf" > "$W/app.conf"
install -m 0644 "$W/app.conf" "$R/usr/lib/socle-immuable/app.conf"
# failles connues examinées une par une (page Sécurité, KSTORE_VCENTER_VEX)
install -D -m 0644 "$ICI/vex.cdx.json" "$R/usr/share/kstore-vcenter/vex.cdx.json"
install -m 0755 "$ICI/configurer-systeme.sh" "$R/tmp/configurer-systeme.sh"
chroot "$R" sh /tmp/configurer-systeme.sh "$V"
rm -f "$R/tmp/configurer-systeme.sh"

echo "== contrôles bloquants de l'image"
RESTE="$(chroot "$R" dpkg-query -W -f '${db:Status-Abbrev} ${Package}\n' | grep -E '^ii +((unattended-upgrades|gcc|g\+\+|cpp|binutils|make|dpkg-dev|libc6-dev|linux-libc-dev|dkms|build-essential|python3-pip|python3-dev|nodejs|npm|docker\.io|docker-ce|containerd|podman)(-[0-9.]+)?(-x86-64-linux-gnu)?|linux-headers(-.*)?)$' || true)"
[ -z "$RESTE" ] || { echo "paquets interdits dans l'image : $RESTE" >&2; exit 1; }
L=/usr/lib/kstore-vcenter
for f in /usr/bin/login /usr/bin/sudo /etc/pam.d/login /usr/sbin/kstore-vcenter-ctl "$L/kvcp/main.py" "$L/kvcp/ctl.py" "$L/kvcp/travaux.json" \
         "$L/kvcp/_vendor/ksocle/__init__.py" "$L/kvcp/_vendor/ksocle/appliance/moteur.py" "$L/kvcp/static/ui/main.js" \
         "$L/kvcp/static/admin/app.js" "$L/kvcp/VERSION" "$L/VERSION" "$L/LICENSE" /usr/lib/kstore-vcenter-socle/kstore_vcenter_socle/__init__.py /usr/lib/kstore-vcenter-socle/kstore_vcenter_socle/travaux.json \
         /usr/lib/socle-immuable/socle.py /usr/sbin/rsyslogd /usr/sbin/nft /usr/bin/ssh /usr/bin/sftp /usr/bin/smbclient \
         /usr/bin/sshpass /usr/bin/ssh-keyscan /usr/bin/openssl; do
  chroot "$R" test -e "$f" || { echo "image : $f absent" >&2; exit 1; }
done
[ "$(chroot "$R" id -u kstore-vcenter):$(chroot "$R" id -g kstore-vcenter)" = "950:950" ] || { echo "compte kstore-vcenter : 950 attendu" >&2; exit 1; }
# durcissement du service (jamais affaibli sans le voir ici)
for l in User=kstore-vcenter NoNewPrivileges=yes ProtectSystem=strict CapabilityBoundingSet= AmbientCapabilities= \
         "NoExecPaths=/ -/usr/lib/klibc" PrivateTmp=yes RestrictSUIDSGID=yes SystemCallFilter=@system-service MemoryDenyWriteExecute=yes \
         Requires=nftables.service; do
  grep -qx "$l" "$R/etc/systemd/system/kstore-vcenter.service" || { echo "kstore-vcenter.service : $l absent" >&2; exit 1; }
done
# aucun exécutable setuid ajouté au socle
SUID="$(find "$C/haut" -xdev -type f -perm /6000 2>/dev/null || true)"
[ -z "$SUID" ] || { echo "exécutable setuid ajouté : $SUID" >&2; exit 1; }
# code de l'appli importable avec les paquets de l'image, sous le compte du service
chroot "$R" /bin/sh -c 'd=$(mktemp -d) && chown kstore-vcenter "$d" && runuser -u kstore-vcenter -- env KSTORE_VCENTER_DONNEES="$d" \
  PYTHONPATH=/usr/lib/kstore-vcenter python3 -P -s -B -c "import ctypes, kvcp, kvcp.main, kvcp.ctl, jwt, ldap3, httpx; from kvcp import qr; \
  ctypes.CDLL(\"libnfs.so.14\"); assert qr.svg(qr.otpauth(\"A\" * 32, \"kstore-admin\")).startswith(\"<svg\"); print(kvcp.__version__)"; rm -rf "$d"' \
  | grep -qx "$V" || { echo "image : kstore-vcenter $V non importable" >&2; exit 1; }
# bibliothèque commune embarquée : chaque fichier identique à celui de la roue publiée (RECORD)
chroot "$R" python3 -B -P -c 'import sys; sys.path.insert(0, "/usr/lib/kstore-vcenter/kvcp/_vendor"); import ksocle; r = ksocle.integrite(); sys.exit(0 if r["ok"] else str(r["ecarts"])[:500])' \
  || { echo "image : ksocle différent de la roue publiée" >&2; exit 1; }
chroot "$R" /usr/sbin/kstore-vcenter-ctl version | grep -qxF "$V" || { echo "image : kstore-vcenter-ctl ne rend pas la version $V" >&2; exit 1; }
[ -z "$(ls -A "$R/etc/ssh" 2>/dev/null | grep ssh_host_ || true)" ] || { echo "clé d'hôte SSH dans l'image" >&2; exit 1; }
[ ! -s "$R/etc/machine-id" ] || { echo "machine-id non vide" >&2; exit 1; }
chroot "$R" systemctl is-enabled kstore-vcenter.service kstore-vcenter-premier.service \
  kstore-vcenter-socle.service kstore-vcenter-socle-config.service nftables.service \
  socle-sain.service socle-integrite.timer >/dev/null
for u in apt-daily.timer apt-daily-upgrade.timer; do
  [ "$(chroot "$R" systemctl is-enabled "$u" 2>/dev/null || true)" != enabled ] || { echo "$u activé" >&2; exit 1; }
done
chroot "$R" nft -c -f /etc/nftables.conf || { echo "nftables.conf refusé par nft" >&2; exit 1; }

echo "== image, empreinte, manifeste"
# aucun module noyau : l'image accepte les socles suivants de la même série x.y, tant que leur niveau de compatibilité
# (SYSEXT_LEVEL) et les fichiers repris ne changent pas. Un nouveau socle se publie donc sans reconstruire kstore-vcenter : la
# paire est essayée au banc, puis ajoutée à la liste signée.
SVER="$(sed -n 's/^VERSION=//p' "$DSOCLE/socle.env" | head -1)"
"$SOCLE/construction/construire-couche.sh" finir --travail "$C" --app kstore-vcenter --socle-max "${SVER%.*}.999" --label KVCP --version "$V" --ksocle "$KSOCLE" \
  --sortie "$OUT" --repris "$ICI/socle/repris" --cle-socle "$CLE_SOCLE" ${PREC:+--socle-precedent "$PREC"}
chown -R "$SUDO_UID:$SUDO_GID" "$OUT"
if [ "$SANS" = 1 ]; then echo "manifeste NON SIGNÉ (--sans-signature)"
else signer "$OUT/kstore-vcenter_$V.manifeste" "$OUT/kstore-vcenter_$V.manifeste.sig"; fi
FINI=1
ls -la "$OUT"
