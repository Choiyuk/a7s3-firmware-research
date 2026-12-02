#!/usr/bin/env python3
"""Bake an A7S3 DTB for a QEMU run, with no libfdt/dtc dependency.

Two edits, done in one flat-DTB rebuild:
  1. /chosen/bootargs  <- append extra cmdline tokens (e.g. ramdisk_size=<kib>).
     This mirrors the FX3 template (qemu-kernel-probe.sh: ramdisk_size=$image_kib),
     which overrides the Sony kernel's rd_size cap on initramfs size.
  2. initrd-end        <- 0x408000000 + <cpio size> (BE u64 property value; the
     value's file offset MOVES on rebuild, so it is located structurally, not by
     the old fixed offset 0x1d68).

Usage: bake-dtb.py <initrd.cpio> <in.dtb> <out.dtb> [extra_cmdline_token ...]
"""
import struct, sys

def sname(strings, off):
    return strings[off:].split(b'\0')[0].decode()

def rebuild(data, cpio_size, extra_tokens):
    (magic, totalsize, off_struct, off_strings, off_rsv, ver, lc,
     boot_cpuid, size_strings, size_struct) = struct.unpack('>10I', data[:40])
    assert magic == 0xd00dfeed, 'not a DTB'
    strings = data[off_strings:off_strings + size_strings]
    o = off_struct
    out = bytearray()
    patched_bootargs = False
    stack = []
    while o < off_strings:
        tag = struct.unpack('>I', data[o:o+4])[0]
        o += 4
        if tag == 1:  # BEGIN_NODE
            e = data.index(b'\0', o)
            name = data[o:e].decode()
            o = (e + 4) & ~3
            stack.append(name)
            nb = name.encode() + b'\0'
            out += struct.pack('>I', 1) + nb + b'\0' * ((4 - len(nb) % 4) % 4)
        elif tag == 2:  # END_NODE
            stack.pop()
            out += struct.pack('>I', 2)
        elif tag == 3:  # PROP
            ln, no = struct.unpack('>II', data[o:o+8])
            o += 8
            val = data[o:o+ln]
            o = (o + ln + 3) & ~3
            pn = sname(strings, no)
            if pn == 'bootargs' and 'chosen' in stack and extra_tokens:
                s = val.split(b'\0')[0].decode(errors='replace')
                tok = ' '.join(extra_tokens)
                if tok not in s:
                    s = s + ' ' + tok
                val = s.encode() + b'\0'
                patched_bootargs = True
            if pn == 'initrd-end':
                val = struct.pack('>Q', 0x408000000 + cpio_size)
            # FDT_PROP = tag(3) + len + nameoff + data + pad
            out += struct.pack('>I', 3) + struct.pack('>II', len(val), no) + val
            out += b'\0' * ((4 - len(val) % 4) % 4)
        elif tag == 9:  # END
            out += struct.pack('>I', 9)
            break
        elif tag == 4:  # NOP
            out += struct.pack('>I', 4)
        else:
            raise SystemExit(f'unknown FDT tag {tag} @ {o-4:#x}')
    if extra_tokens and not patched_bootargs:
        raise SystemExit('bootargs property not found in /chosen')
    rsv = data[40:off_struct]
    new_struct = bytes(out)
    new_off_struct = 40 + len(rsv)
    new_off_strings = new_off_struct + len(new_struct)
    new_totalsize = new_off_strings + size_strings
    hdr = struct.pack('>10I', magic, new_totalsize, new_off_struct,
                      new_off_strings, off_rsv, ver, lc, boot_cpuid,
                      size_strings, len(new_struct))
    return hdr + rsv + new_struct + strings

def main():
    cpio, in_dtb, out_dtb = sys.argv[1], sys.argv[2], sys.argv[3]
    extra = sys.argv[4:]
    cpio_size = open(cpio, 'rb').seek(0, 2)
    data = open(in_dtb, 'rb').read()
    baked = rebuild(data, cpio_size, extra)
    open(out_dtb, 'wb').write(baked)
    end = 0x408000000 + cpio_size
    print(f'bake-dtb: initrd-end=0x{end:016x} (initrd {cpio_size} bytes), '
          f'dtb {len(data)} -> {len(baked)} bytes, cmdline extra={extra or "(none)"}')

if __name__ == '__main__':
    main()
