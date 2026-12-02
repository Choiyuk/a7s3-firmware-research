#!/usr/bin/env python3
"""patch-vmlinux-gpio.py - make A7S3 5.01 kernel GPIO bank table QEMU-safe.

Run-11 crash: im.elf THREAD_INFRA2 -> libResourceBluetooth ioctl(0xc0104702)
-> cdev_ioctl -> hw_gpio_set_mode_port (kallsyms 0xffffff80082f7440,
file_off 0x277440). Every GPIO-mode path does:

    adrp xN, 0xffffff80086ab000 ; add xN, xN, #0x700     ; xN = bank table
    add  x0, x0, x0, lsl #1     ; lsl x0, x0, #5          ; idx = gpio*96
    ldr  xL, [xN, x0]           ; xL = bank base ptr
    add  xL, xL, #<0x24..0x48>  ; register offset
    str  w1, [xL]               ; <- DABT when bank ptr invalid

The table (link VA 0xffffff80086ab700, file_off 0x62b700) holds real-SoC
GPIO register VAs: entry 0 = 0xffff8000 (unmapped in QEMU) and the rest are
0 (NULL). Any GPIO != 0 dereferences NULL -> translation-fault DABT.

QEMU has no real SoC GPIO, so no value we write is "wrong" hardware-wise.
Patch: overwrite every 96-byte slot's 8-byte base pointer with a linear-map
scratch VA for phys 0x20000000 (512 MiB, inside the 2 GiB RAM, clear of the
kernel image ~0x800000..0x1500000 and the initrd at ~0x41000000). All stores
then land in free RAM and every hw_gpio_* path stops faulting.

Fail-closed: refuses to patch unless the stock bytes at 0x62b700 match
entry 0 == 0x00000000ffff8000 (LE 00 80 ff ff 00 00 00 00).
"""

import struct
import sys

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'firmware', 'a7s3', 'unpacked', 'firmware.tar_unpacked', '0700_part_image', 'dev', 'nflasha3_unpacked', 'vmlinux.bin')
DST = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vmlinux-gpio-patched.bin')

TABLE_FILE_OFF = 0x62b700   # link VA 0xffffff80086ab700 - 0xffffff8008080000
SLOT_STRIDE = 96            # gpio*96 indexing seen in hw_gpio_set_mode_port
SLOTS = 64                  # covers gpio 0..63 (set_data_bit clamps at 0x12)
SCRATCH_VA = 0xffffff8002000000  # linear map of phys 0x20000000 (512 MiB)

EXPECT_ENTRY0 = bytes([0x00, 0x80, 0xff, 0xff, 0x00, 0x00, 0x00, 0x00])

data = bytearray(open(SRC, "rb").read())

got = bytes(data[TABLE_FILE_OFF:TABLE_FILE_OFF + 8])
if got != EXPECT_ENTRY0:
    sys.exit(f"FAIL: entry0 @0x{TABLE_FILE_OFF:x} = {got.hex()} != {EXPECT_ENTRY0.hex()} (refusing to patch)")

n = 0
for i in range(SLOTS):
    off = TABLE_FILE_OFF + i * SLOT_STRIDE
    if off + 8 > len(data):
        sys.exit(f"FAIL: slot {i} off 0x{off:x} past EOF")
    data[off:off + 8] = struct.pack("<Q", SCRATCH_VA)
    n += 1

open(DST, "wb").write(data)
print(f"OK: patched {n} slots -> {DST} (scratch VA {SCRATCH_VA:#x})")
