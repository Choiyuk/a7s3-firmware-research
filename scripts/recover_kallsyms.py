#!/usr/bin/env python3
"""Recover A7S3 (ILCE-7SM3 5.01) kallsyms from its original kernel Image.

Adapted from the FX3/FX6 lab's kernel_symbols.py. Locates the
kallsyms_expand_symbol LDR literals and decompresses the full symbol table.
"""
from pathlib import Path
from hashlib import sha256
import struct, json, sys

ROOT = Path(__file__).resolve().parent.parent
IMAGE = ROOT/'firmware'/'a7s3'/'unpacked'/'firmware.tar_unpacked'/'0700_part_image'/'dev'/'nflasha3_unpacked'/'vmlinux.bin'
PIN = '112193304238aa01203dfe0529ebefbd3478070f9d34fd48be60ed61622dbbc5'
LOOKUP_SIGNATURE = bytes.fromhex('82040058040400114340208b42486038')
TOKEN_INDEX_SIGNATURE = bytes.fromhex('0000050009000c000f00150019001c00')


def unique_find(data, pattern):
    first = data.find(pattern)
    if first < 0 or data.find(pattern, first + 1) >= 0:
        raise ValueError('absent/ambiguous pattern')
    return first


def recover():
    raw = IMAGE.read_bytes()
    if sha256(raw).hexdigest() != PIN:
        raise ValueError('kernel SHA mismatch')
    lookup_start = unique_find(raw, LOOKUP_SIGNATURE)
    token_index_offset = unique_find(raw, TOKEN_INDEX_SIGNATURE)
    instruction_delta = {'names': 0, 'token_index': 0x20, 'token_table': 0x28,
                         'count': 0x188, 'offsets': 0x1dc, 'relative_base': 0x1e0}
    literal_values = {}
    def u32(off): return struct.unpack_from('<I', raw, off)[0]
    def u64(off): return struct.unpack_from('<Q', raw, off)[0]
    def u16(off): return struct.unpack_from('<H', raw, off)[0]
    for name, delta in instruction_delta.items():
        pc = lookup_start + delta
        word = u32(pc)
        if word & 0xff000000 != 0x58000000:
            raise ValueError('not LDR literal ' + name + ' ' + hex(pc))
        imm = (word >> 5) & 0x7ffff
        if imm & 0x40000:
            imm -= 0x80000
        literal = pc + 4 * imm
        if literal < 0 or literal + 8 > len(raw):
            raise ValueError('literal out of file ' + name)
        literal_values[name] = {'instruction_offset': pc,
                                'literal_offset': literal,
                                'absolute_value': u64(literal)}
    base = literal_values['token_index']['absolute_value'] - token_index_offset
    if base & 0xfff or base >> 48 != 0xffff:
        raise ValueError('derived VA base implausible ' + hex(base))
    tables = {}
    for name, row in literal_values.items():
        off = row['absolute_value'] - base
        if not 0 <= off < len(raw):
            raise ValueError('table outside image ' + name)
        tables[name] = {**row, 'file_offset': off}
    if tables['token_index']['file_offset'] != token_index_offset:
        raise ValueError('token-index locator mismatch')
    count = u64(tables['count']['file_offset'])
    relative_base = u64(tables['relative_base']['file_offset'])
    if not 1 <= count <= 100000 or relative_base != base:
        raise ValueError('count/relative-base self-check failed')
    offsets = tables['offsets']['file_offset']
    names = tables['names']['file_offset']
    token_table = tables['token_table']['file_offset']
    token_index = tables['token_index']['file_offset']
    tokens = []
    for n in range(256):
        at = token_table + u16(token_index + 2 * n)
        if not token_table <= at < token_index:
            raise ValueError('bad token pointer')
        end = raw.find(b'\0', at, token_index)
        tokens.append(raw[at:end])
    cursor = names
    rows = []
    previous = 0
    for n in range(count):
        size = raw[cursor]
        cursor += 1
        expanded = b''.join(tokens[x] for x in raw[cursor:cursor + size])
        cursor += size
        address = relative_base + u32(offsets + 4 * n)
        previous = address
        rows.append({'index': n, 'type': chr(expanded[0]),
                     'name': expanded[1:].decode('ascii'),
                     'address': address, 'file_offset': address - base})
    by_name = {}
    for r in rows:
        by_name.setdefault(r['name'], []).append(r)
    return {'base': base, 'count': count, 'rows': rows, 'by_name': by_name,
            'lookup_start': lookup_start}


def main():
    out = recover()
    print(f"base=0x{out['base']:x} count={out['count']} lookup_start=0x{out['lookup_start']:x}")
    # dump full catalog to a file
    catalog = ROOT/'analysis'/'a7s3-kallsyms.json'
    catalog.parent.mkdir(parents=True, exist_ok=True)
    catalog.write_text(json.dumps(out['rows'], separators=(',', ':')) + '\n')
    print('catalog written:', catalog)

    if len(sys.argv) > 1:
        # print addresses for requested symbols
        for name in sys.argv[1:]:
            rows = out['by_name'].get(name, [])
            for r in rows:
                print(f"  {name}: {r['type']} 0x{r['address']:x} (file 0x{r['file_offset']:x})")
            if not rows:
                print(f"  {name}: (not found)")


if __name__ == '__main__':
    main()
