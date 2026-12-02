#!/bin/bash
# First-boot harness for the A7S3 research VM.
# Boots the original A7S3 5.01 kernel under patched QEMU (High DDR + ESRAM).
#
# The Sony BIONZ XR kernel reads its DTB from the hardcoded physical address
# 0x400002000 (it ignores the bootloader's x0 DTB pointer). We therefore load
# our minimal DTB there with -device loader, and pass bootargs/initrd/stdout
# via the DTB /chosen node rather than -append.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
QEMU="$ROOT/qemu/build/qemu-system-aarch64"
KERNEL="$ROOT/firmware/a7s3/unpacked/firmware.tar_unpacked/0700_part_image/dev/nflasha3_unpacked/vmlinux.bin"
INITRD="$ROOT/qemu/minimal-initrd/initrd.cpio"
DTB="$ROOT/qemu/minimal-initrd/a7s3-minimal.dtb"
SERIAL="$ROOT/qemu/minimal-initrd/serial.log"

: "${CPU:=cortex-a35}"
: "${SECONDS_LIMIT:=90}"

# (re)build the minimal DTB if missing
if [ ! -f "$DTB" ]; then
  echo "== generating minimal DTB =="
  python3 "$ROOT/scripts/prepare_a7s3_dtb.py" /tmp/a7s3-auto.dtb "$DTB" "$INITRD"
fi

rm -f "$SERIAL"

echo "== booting A7S3 kernel ($CPU, ${SECONDS_LIMIT}s limit) =="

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

# bounded wait
for i in $(seq 1 "$SECONDS_LIMIT"); do
  if ! kill -0 "$QPID" 2>/dev/null; then break; fi
  if grep -q "A7S3_VM_PROBE_END" "$SERIAL" 2>/dev/null; then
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
