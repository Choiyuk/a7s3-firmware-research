#!/bin/bash
# Stage B1: A7S3 app-loader probe. Boots the original A7S3 5.01 kernel and runs
# the original dynamic loader against /usr/bin/im.elf (with appFw.so + closure)
# to prove the full dependency graph resolves. Mirrors the FX3 template's
# --profile app-loader milestone.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
QEMU="$ROOT/qemu/build/qemu-system-aarch64"
# run-11 crash: INFRA2 -> libResourceBluetooth -> GPIO ioctl -> hw_gpio_set_mode_port
# DABT because the SoC GPIO bank table (0xffffff80086ab700) holds real-chip
# register VAs that are unmapped/NULL under QEMU. We now fix it in the guest lib
# (patch-libResourceBluetooth.py: bl ioctl@plt @0x1450 -> mov w0,#0; shipped by
# build-apploader-initrd.sh), NOT in the kernel: a .data patch to the bank table
# crashed sysctl_init at 3.1s (run-12). Boot the stock kernel.
KERNEL="$ROOT/firmware/a7s3/unpacked/firmware.tar_unpacked/0700_part_image/dev/nflasha3_unpacked/vmlinux.bin"
INITRD="$ROOT/qemu/apploader-initrd/initrd.cpio"
DTB="$ROOT/qemu/apploader-initrd/a7s3-apploader-fixed.dtb"
: "${RUN_ID:=run-$(date +%m%d-%H%M%S)}"
SERIAL="$ROOT/qemu/apploader-initrd/$RUN_ID.serial.log"

: "${CPU:=cortex-a35}"
: "${SECONDS_LIMIT:=240}"

rm -f "$SERIAL"

echo "== booting A7S3 app-loader probe ($CPU, ${SECONDS_LIMIT}s limit, log=$RUN_ID) =="

FX3_VM_HIGH_DDR=1 FX3_VM_ESRAM_RAM=1 "$QEMU" \
  -machine virt,gic-version=2,secure=off \
  -accel tcg -cpu "$CPU" -smp 1 -m 2048 \
  -display none -nodefaults -nic none -no-reboot -monitor none \
  -serial "file:$SERIAL" \
  -kernel "$KERNEL" \
  -initrd "$INITRD" \
  -device "loader,file=$DTB,addr=0x400002000,force-raw=on" \
  &
QPID=$!

for i in $(seq 1 "$SECONDS_LIMIT"); do
  if ! kill -0 "$QPID" 2>/dev/null; then break; fi
  if grep -q "A7S3_APPLOADER_PROBE_END" "$SERIAL" 2>/dev/null; then
    echo "== probe marker reached after ${i}s =="
    break
  fi
  sleep 1
done

if kill -0 "$QPID" 2>/dev/null; then
  kill "$QPID" 2>/dev/null || true
  sleep 1
  kill -9 "$QPID" 2>/dev/null || true
fi

echo "== serial output =="
cat "$SERIAL" 2>/dev/null || echo "(no serial output)"
