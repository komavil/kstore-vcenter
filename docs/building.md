# Build

On Debian 13, with `sudo`. Packages needed: `squashfs-tools zstd fdisk dosfstools e2fsprogs xorriso mtools qemu-utils xz-utils gnupg curl kmod git`.

1. Build or download the base system: [socle-immuable-debian](https://github.com/komavil/socle-immuable-debian).
2. Set `KVCP_NODE` to a Node.js folder (it compiles the interface), then build the kstore-vcenter image, signed with your own key:

   ```
   sudo KVCP_NODE=<node folder> appliance/build-appli.sh image <version> --socle <base folder> --signature <GnuPG home>
   ```

3. Make the installation files (ISO, OVA, USB image), in `dist/livrables-<version>/`:

   ```
   sudo appliance/build-appli.sh livrables <version> --socle <base folder> --signature <GnuPG home>
   ```

GitHub does the same with `.github/workflows/appliance.yml`.
