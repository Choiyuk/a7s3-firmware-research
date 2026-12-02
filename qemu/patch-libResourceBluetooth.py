#!/usr/bin/env python3
"""patch-libResourceBluetooth.py - stop INFRA2's GPIO ioctl from reaching QEMU's
kernel GPIO driver.

Run-11 crash: im.elf THREAD_INFRA2 -> libResourceBluetooth -> ioctl(fd,
0xc0104702, &x) -> sys_ioctl -> UDIF cdev_ioctl -> hw_gpio_set_mode_port
DABT: the SoC GPIO bank table (0xffffff80086ab700) holds real-chip register
VAs (entry 0 = 0xffff8000, rest NULL) that are unmapped/NULL under QEMU.

This is the only ioctl request the Bluetooth resource lib builds (mov x1,#0x4702;
movk x1,#0xc010,lsl#16 at 0x1444/0x144c). Rather than rebuild the LD_PRELOAD
shim (no aarch64 ELF linker on this host), patch the call site: replace the
`bl ioctl@plt` at 0x1450 with `mov w0,#0` so the caller sees a successful
GPIO write and the kernel GPIO driver is never invoked.

Fail-closed: refuses to patch unless the 4 bytes at 0x1450 are `bl ioctl@plt`
(94 fe ff 97). The result is libResourceBluetooth-patched.so, shipped by
build-apploader-initrd.sh in place of the stock lib.
"""

import sys

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'firmware', 'a7s3', 'unpacked', 'firmware.tar_unpacked', '0700_part_image', 'dev', 'nflasha15_unpacked', 'lib', 'libResourceBluetooth.so')
DST = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'libResourceBluetooth-patched.so')
OFF = 0x1450
EXPECT = bytes([0x94, 0xfe, 0xff, 0x97])   # bl 0xea0 <ioctl@plt>
REPL = bytes([0x00, 0x00, 0x80, 0x52])     # mov w0, #0

data = bytearray(open(SRC, "rb").read())
got = bytes(data[OFF:OFF + 4])
if got != EXPECT:
    sys.exit(f"FAIL: @0x{OFF:x} = {got.hex()} != {EXPECT.hex()} (refusing to patch)")
data[OFF:OFF + 4] = REPL
open(DST, "wb").write(data)
print(f"OK: 0x{OFF:x} {EXPECT.hex()} -> {REPL.hex()} (mov w0,#0) -> {DST}")
