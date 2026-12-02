#!/usr/bin/env python3
# patch-backup-ko.py (v2)
# Stage B2 run-9 blocker: backup.ko's backupfile_init (0x6540) requires the
# Backup.bin's word[0] to be a 32-bit PHYS address that arch_p32_to_p64 +
# arch_phys_to_cache map to a kernel VA. On the real A7S3 that phys (<4GB)
# points at the backup NOR window; under QEMU (RAM at 0x400000000+) no such
# mapping exists, so the handle comes back NULL -> backupfile_init fails ->
# backup_init RC=5 -> osal_ulogio.ko can't insert (unresolved Backup_read/
# Backup_get_datasize) -> queue 0x8f013a never served -> im.elf task-
# registration sync loops -1020 -> INFRA0 NULL-deref abort.
#
# Patch (keep original checks: file must load [0x6574], cookie must equal
# 0xAAAAAAAA [0x657c-0x6588]):
#  0x658c ldr w0,[x20]          -> mov x19,x20   (handle = loaded header buffer)
#  0x6590 bl arch_p32_to_p64    -> b 0x65a8      (skip phys conversion + vfree)
#  0x6594 bl arch_phys_to_cache -> nop           (skipped)
#  0x65a0 bl vfree              -> nop           (skipped: buffer must stay alive)
#  0x65b8 cbnz (Data_init)      -> nop           (tolerate Data_init result)
#  0x65cc b.ne (cookie recheck) -> nop           (tolerate recheck)
# The returned handle is the vmalloc'd 256-byte header buffer (kept alive),
# which Data_init()/Data_GetCookie() accept (OT-bin cookie 0xAAAAAAAA @+4,
# 'B' @+0xc). Backup_get_datasize/Backup_read take 32-bit IDs, not the handle,
# so header contents only matter for Data_init's table setup.
#
# Relocations at 0x6590/0x6594/0x65a0 (R_AARCH64_CALL26 -> arch_p32_to_p64,
# arch_phys_to_cache, vfree) are OVERWRITTEN IN PLACE to R_AARCH64_NONE (type 0)
# so the module loader no-ops them instead of clobbering our patched
# instructions (and the undefined-symbol dependency on arch_* is dropped).
# File size is unchanged (no slicing) - section headers stay valid.
#
# v3 (run-10): also make the FIRST backupfile_load_file pass size=0 so the load
# helper (backupfile_load_file) takes its "size==0 -> use vfs_stat file size"
# branch (0x62c0 -> 0x6360) and vmallocs/reads the WHOLE /setting/Backup.bin
# (the 2.2MB OT bin CX85000_J1.bin), not just the 256-byte header.
#  0x6544 mov x4,#0x100 (256) -> mov x4,#0x0
# Without this, Data_init() sets g_table entry base = handle+0x100+819*6, which
# for a 256-byte handle points PAST the mapped vmalloc page; Data_SearchId's
# `ldur w1,[x0,#0x2]` at 0x4f40 then DABTs (run-9 crash: kernel backup.ko
# fault reached from osal_uipc -> Backup_read -> Data_SearchId, killing
# bootin.elf pid 133 before im.elf fork / dlopen(appFw.so)).
#
# Fail-closed: every patched instruction's original bytes are verified.
import struct, sys, os

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'firmware', 'a7s3', 'unpacked', 'firmware.tar_unpacked', '0700_part_image', 'dev', 'nflasha15_unpacked', 'kmod', 'backup.ko')
DST = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'backup-patched.ko')

d = bytearray(open(SRC, "rb").read())
ORIG_LEN = len(d)

def u(off, fmt):
    return struct.unpack_from(fmt, bytes(d), off)[0]

e_shoff = u(0x28, "Q"); e_shentsize = u(0x3a, "H"); e_shnum = u(0x3c, "H"); e_shstrndx = u(0x3e, "H")
sh = [struct.unpack_from("<IIQQQQIIQQ", bytes(d), e_shoff + i * e_shentsize) for i in range(e_shnum)]
shstr = sh[e_shstrndx]; shstr_data = bytes(d)[shstr[4]:shstr[4] + shstr[5]]

def sname(i):
    off = sh[i][0]; j = shstr_data.find(b"\0", off)
    return shstr_data[off:j].decode(errors="replace")

text = next(s for s in sh if sname(sh.index(s)) == ".text")
TXT_OFF, TXT_ADDR = text[4], text[3]

def patch(addr, newbytes, expect):
    off = TXT_OFF + (addr - TXT_ADDR)
    got = bytes(d[off:off + len(newbytes)])
    if got != expect:
        sys.exit(f"byte mismatch @ {addr:#x}: want {expect.hex()} got {got.hex()} -- aborting")
    d[off:off + len(newbytes)] = newbytes

NOP = bytes.fromhex("1f2003d5")
patch(0x6544, bytes.fromhex("040080d2"), bytes.fromhex("042080d2"))  # v3: mov x4,#0x100 -> mov x4,#0x0 (full-file load)
patch(0x658c, bytes.fromhex("f30314aa"), bytes.fromhex("800240b9"))  # mov x19,x20
patch(0x6590, bytes.fromhex("06000014"), bytes.fromhex("00000094"))  # b +6 -> 0x65a8
patch(0x6594, NOP, bytes.fromhex("00000094"))
patch(0x65a0, NOP, bytes.fromhex("00000094"))
patch(0x65b8, NOP, bytes.fromhex("20020035"))
patch(0x65cc, NOP, bytes.fromhex("81010054"))

# ---- neutralize relocs at 0x6590/0x6594/0x65a0 in place (R_AARCH64_NONE) ----
rela = next(s for s in sh if sname(sh.index(s)) == ".rela.text")
rbase, rsize, rsz = rela[4], rela[5], rela[9]
neut = {0x6590: "arch_p32_to_p64", 0x6594: "arch_phys_to_cache", 0x65a0: "vfree"}
seen = set()
for k in range(rsize // rsz):
    off = rbase + k * rsz
    r_off = struct.unpack_from("<Q", bytes(d), off)[0]
    if r_off in neut:
        # keep r_offset; zero type (NONE) + symbol + addend
        struct.pack_into("<QQq", d, off, r_off, 0, 0)
        seen.add(r_off)
missing = neut.keys() - seen
if missing:
    sys.exit(f"relocs not found: {[hex(m) for m in missing]} -- aborting")

if len(d) != ORIG_LEN:
    sys.exit("BUG: file length changed -- aborting")

open(DST, "wb").write(bytes(d))
print(f"OK: wrote {DST} ({len(d)} bytes, unchanged; neutralized relocs @ "
      f"{','.join(hex(x) for x in sorted(seen))})")
