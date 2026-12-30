# SPDX-License-Identifier: AGPL-3.0-or-later
# kstore-vcenter (plugin kstore du vSphere Client) — image Docker : serveur du plugin + interface Angular + page
# d'administration, HTTPS sur 8443. Non root (compte kvcp, uid 950 comme l'appliance), données dans /data (volume),
# code dans l'image. Ce qui marche en conteneur : README.md, « Docker and Kubernetes ».
# Construction (GitHub Actions au tag, .github/workflows/image.yml) :
#   docker buildx build --platform linux/amd64,linux/arm64 --build-arg VERSION=<x.y.z> -t kstore-vcenter .

# ---------------------------------------------------------------- interface du plugin (Angular)
# images de base épinglées par empreinte (tag@sha256) ; Dependabot (.github/dependabot.yml) propose les mises à jour
FROM node:20-bookworm-slim@sha256:2cf067cfed83d5ea958367df9f966191a942351a2df77d6f0193e162b5febfc0 AS ui
WORKDIR /src/ui
COPY ui/package.json ui/package-lock.json /src/ui/
RUN npm ci --no-audit --no-fund
COPY ui/ /src/ui/
RUN mkdir -p /src/server/kvcp/static && node node_modules/@angular/cli/bin/ng.js build \
 && test -s /src/server/kvcp/static/ui/main.js

# ---------------------------------------------------------------- image finale
FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979
ARG VERSION
LABEL org.opencontainers.image.title="kstore-vcenter" \
      org.opencontainers.image.description="kstore plugin for the vSphere Client: plugin server and administration page" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.licenses="AGPL-3.0-or-later" \
      org.opencontainers.image.source="https://github.com/komavil/kstore-vcenter" \
      org.opencontainers.image.vendor="Gregory Roche"
# Paquets Debian : mêmes dépendances que l'appliance (build-appli.sh), sans le système : service (fastapi,
# uvicorn, pyvmomi, cryptography, yaml, qrcode), administration (jwt, httpx, ldap3), sauvegarde .kbak (smbclient, libnfs14, sshpass + openssh-client
# pour SFTP, zstd). pyvmomi figé : la 9 n'applique plus l'empreinte épinglée du certificat de vCenter.
# hadolint ignore=DL3008
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-fastapi python3-uvicorn python3-pyvmomi=8.0.3.0.1-1 python3-cryptography python3-yaml python3-qrcode \
      python3-jwt python3-ldap3 python3-httpx \
      ca-certificates openssh-client sshpass smbclient libnfs14 zstd tzdata \
 && rm -rf /var/lib/apt/lists/*
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/opt/kstore-vcenter TZ=Europe/Paris \
    KVCP_CONTENEUR=1 KVCP_ETC=/data/etc KVCP_VAR=/data/var KVCP_APP=/opt/kstore-vcenter HOME=/data/var
COPY server/kvcp/ /opt/kstore-vcenter/kvcp/
COPY --from=ui /src/server/kvcp/static/ui/ /opt/kstore-vcenter/kvcp/static/ui/
COPY LICENSE README.md CHANGELOG.md /opt/kstore-vcenter/
COPY conteneur/entrypoint.sh /usr/local/bin/kstore-vcenter-entrypoint
RUN test -n "${VERSION}" && echo "${VERSION}" > /opt/kstore-vcenter/kvcp/VERSION \
 && find /opt/kstore-vcenter -name __pycache__ -prune -exec rm -rf {} + \
 && rm -rf /opt/kstore-vcenter/kvcp/_vendor/qrcode /opt/kstore-vcenter/kvcp/_vendor/qrcode.LICENSE \
 && printf '#!/bin/sh\nexec python3 -P -s -m kvcp.cli "$@"\n' > /usr/local/bin/kstore-vcenter-ctl \
 && chmod 755 /usr/local/bin/kstore-vcenter-ctl /usr/local/bin/kstore-vcenter-entrypoint \
 && groupadd -g 950 kvcp && useradd -u 950 -g 950 -M -d /data/var -s /usr/sbin/nologin kvcp \
 && mkdir -p /data && chown 950:950 /data
USER 950:950

# 8443 = serveur du plugin et page d'administration (HTTPS de bout en bout : vCenter épingle ce certificat)
EXPOSE 8443
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD ["python3", "-c", "import ssl,urllib.request; urllib.request.urlopen('https://127.0.0.1:8443/health', context=ssl._create_unverified_context(), timeout=4)"]
ENTRYPOINT ["/usr/local/bin/kstore-vcenter-entrypoint"]
