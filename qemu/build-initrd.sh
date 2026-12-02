#!/bin/bash
# Build a minimal cpio initrd for the A7S3 research VM.
# Pulls the ORIGINAL BusyBox + glibc from the unpacked A7S3 initrd.img.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/firmware/a7s3/unpacked/firmware.tar_unpacked/0700_part_image/dev/nflasha3_unpacked/initrd.img_unpacked"
OUT="$ROOT/qemu/minimal-initrd"
STAGE="$(mktemp -d)"

cleanup() { rm -rf "$STAGE"; }
trap cleanup EXIT

# directories
mkdir -p "$STAGE"/{bin,sbin,lib,proc,sys,dev,tmp,etc,usr/bin,usr/sbin}

# original BusyBox
cp "$SRC/bin/busybox" "$STAGE/bin/busybox"
chmod +x "$STAGE/bin/busybox"

# original glibc + dynamic linker
cp "$SRC/lib/ld-2.25.so"       "$STAGE/lib/"
cp "$SRC/lib/libc-2.25.so"     "$STAGE/lib/"
cp "$SRC/lib/libm-2.25.so"     "$STAGE/lib/"
cp "$SRC/lib/libpthread-2.25.so" "$STAGE/lib/"
cp "$SRC/lib/libcrypt-2.25.so" "$STAGE/lib/"
# The dynamic linker (ld.so) is opened via open_exec() by the kernel when it
# runs the dynamically-linked BusyBox, so it MUST carry the execute bit. The
# original firmware ships it 0644; give it +x (harmless for the mapped .so
# libraries too).
chmod +x "$STAGE/lib/ld-2.25.so"
chmod +x "$STAGE/lib/"*.so

# soname symlinks
ln -sf ld-2.25.so        "$STAGE/lib/ld-linux-aarch64.so.1"
ln -sf libc-2.25.so      "$STAGE/lib/libc.so.6"
ln -sf libm-2.25.so      "$STAGE/lib/libm.so.6"
ln -sf libpthread-2.25.so "$STAGE/lib/libpthread.so.0"
ln -sf libcrypt-2.25.so  "$STAGE/lib/libcrypt.so.1"

# busybox applet symlinks used by init
for a in sh ash uname echo sleep mount cat ls mkdir; do
  ln -sf busybox "$STAGE/bin/$a"
done

# our init script
cp "$OUT/init" "$STAGE/init"
chmod +x "$STAGE/init"

# build cpio (newc)
( cd "$STAGE" && find . -print | cpio -o -H newc ) > "$OUT/initrd.cpio" 2>/dev/null

ls -la "$OUT/initrd.cpio"
echo "OK: $OUT/initrd.cpio"
