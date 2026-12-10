"""Bake EE byte/word patches into a PS2 ISO's main ELF, keeping the ELF CRC unchanged.
usage: ps2_bake.py ISO ELFNAME addr:size:value [...]   (size = 1 or 4, hex addr/value)"""
import struct, sys

iso, name, *pats = sys.argv[1:]
f = open(iso, 'r+b')

def sector(n):
    f.seek(n * 2048); return f.read(2048)

# find ELF in ISO9660 root dir
pvd = sector(16)
root_lba, root_len = struct.unpack_from('<I', pvd, 156 + 2)[0], struct.unpack_from('<I', pvd, 156 + 10)[0]
data = b''.join(sector(root_lba + i) for i in range((root_len + 2047) // 2048))
i, elf_lba, elf_size = 0, None, None
while i < len(data):
    l = data[i]
    if l == 0:
        i = (i // 2048 + 1) * 2048; continue
    nl = data[i + 32]; fn = data[i + 33:i + 33 + nl].decode('ascii', 'replace').split(';')[0]
    if fn.upper() == name.upper():
        elf_lba, elf_size = struct.unpack_from('<I', data, i + 2)[0], struct.unpack_from('<I', data, i + 10)[0]
    i += l
assert elf_lba, 'ELF not found'
base = elf_lba * 2048
f.seek(base); elf = bytearray(f.read(elf_size))

def crc(b):
    c = 0
    for (w,) in struct.iter_unpack('<I', b[:len(b) // 4 * 4]): c ^= w
    return c

orig = crc(elf)
phoff, = struct.unpack_from('<I', elf, 28); phnum, = struct.unpack_from('<H', elf, 44)
segs = [struct.unpack_from('<IIIIII', elf, phoff + 32 * k) for k in range(phnum)]

def off_of(addr):
    for typ, off, va, pa, fsz, msz in segs:
        if typ == 1 and va <= addr < va + fsz: return off + addr - va
    raise SystemExit(f'addr {addr:x} not in file')

for p in pats:
    a, s, v = p.split(':'); a, s, v = int(a, 16), int(s), int(v, 16)
    o = off_of(a)
    old = elf[o:o + s].hex()
    elf[o:o + s] = v.to_bytes(s, 'little')
    print(f'{a:08x} @ {o:x}: {old} -> {elf[o:o+s].hex()}')

# compensate CRC in zero padding between program headers and first segment
first = min(s[1] for s in segs if s[0] == 1)
pad = next(o for o in range(phoff + 32 * phnum, first - 3, 4) if o % 4 == 0 and elf[o:o + 4] == b'\0\0\0\0' and all(not (s[1] <= o < s[1] + s[4]) for s in segs))
fix = crc(elf) ^ orig
elf[pad:pad + 4] = struct.pack('<I', fix)
assert crc(elf) == orig
print(f'CRC {orig:08x} kept (fix word {fix:08x} at {pad:x})')
f.seek(base); f.write(elf); f.close()
