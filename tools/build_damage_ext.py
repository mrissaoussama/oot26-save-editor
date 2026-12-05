"""Map each DamageCalculatorExtensionType to its C++ class in the game executable -> damage_ext.json.

Life/DamageParameters only hold the per-damage-type multipliers (DamageRates). An actor whose
DamageCalculatorExtensionType is not None also runs a class in exefs/main, which can change or cancel the
damage after those multipliers (Bongo Bongo cancels bombs that go off far from its eye, for example).
The class code can't be turned into readable rules automatically, so this script records:
  - which enum value / class each name maps to and which virtual methods it overrides
  - the strings (bone names, blackboard keys, actor names) and parameter fields those methods read
damage_ext_notes.NOTES holds the rules worked out by hand from the disassembly.

Built for game version 1.0 (addresses below). Each one is checked before use, and the script stops with a
message if they don't match.
Usage: python tools/build_damage_ext.py <path to exefs/main>  (needs capstone; build actor_stats.json first)
"""
import json, os, re, struct, sys

from common import HERE   # repo root; also puts it on sys.path for ootcore
from collections import Counter

import capstone
import lz4.block
try:
    import mmh3
    def murmur3(b): return mmh3.hash(b, 0, signed=False)
except ImportError:
    from ootcore import murmur3

MAIN = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('OOT_EXEFS_MAIN')
if not MAIN or not os.path.isfile(MAIN):
    sys.exit('usage: python tools/build_damage_ext.py <exefs/main>   (or set OOT_EXEFS_MAIN)')

ENUM_HASHES = 0x3efefd0   # u32 murmur3 per enum value, declaration order, value 0 = None
SWITCH_ADR = 0x2e45c74    # factory switch: case target = SWITCH_ADR + table[value-1] * 4
SWITCH_TAB = 0x3ef9f02
FILTER_SLOT = 9           # vtable slot of the method that edits incoming damage

from damage_ext_notes import NOTES   # rules read by hand from the disassembly

# Names the executable only holds as hashes (found by trying word combinations).
EXTRA_NAMES = ['HammerPillar', 'JabuTentacle']


def load_nso(path):
    d = open(path, 'rb').read()
    if d[:4] != b'NSO0': raise SystemExit('%s is not an NSO executable' % path)
    flags, = struct.unpack_from('<I', d, 0xC)
    segs = []
    for i in range(3):
        foff, moff, size = struct.unpack_from('<III', d, 0x10 + 0x10 * i)
        csize, = struct.unpack_from('<I', d, 0x60 + 4 * i)
        s = d[foff:foff + csize]
        if flags & (1 << i): s = lz4.block.decompress(s, uncompressed_size=size)
        segs.append((moff, s))
    img = bytearray(max(m + len(s) for m, s in segs))
    for m, s in segs: img[m:m + len(s)] = s
    return bytes(img), segs[0][0] + len(segs[0][1])


class Exe:
    def __init__(self, path):
        self.img, self.text_end = load_nso(path)
        self.md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)

    def u32(self, a): return struct.unpack_from('<I', self.img, a)[0]
    def u64(self, a): return struct.unpack_from('<Q', self.img, a)[0]

    def cstr(self, a):
        if not 0 < a < len(self.img): return None
        e = self.img.find(b'\0', a, a + 128)
        s = self.img[a:e] if e > a else b''
        return s.decode() if len(s) >= 3 and all(32 <= c < 127 for c in s) else None

    def dis(self, a, n=400):
        return list(self.md.disasm(self.img[a:a + 4 * n], a))

    def function(self, a):
        """Instructions from a to the end of the function (next padding or next prologue)."""
        out, reach = [], a
        for i in self.dis(a, 3000):
            if out and i.address > reach and (i.mnemonic == 'udf' or (
                    i.mnemonic == 'pacibsp' and out[-1].mnemonic in ('ret', 'retab', 'b', 'br'))):
                break
            out.append(i)
            if i.mnemonic.startswith(('b.', 'cbz', 'cbnz', 'tbz', 'tbnz')) or i.mnemonic == 'b':
                t = int(i.op_str.split('#')[-1], 16)
                if a < t < a + 0x1000: reach = max(reach, t)
        return out


def enum_names(exe, names):
    vals, a = [], ENUM_HASHES
    while exe.u32(a) > 0xFFFF:
        vals.append(exe.u32(a)); a += 4
    if not vals or vals[0] != murmur3(b'None') or murmur3(b'BongoBongo') not in vals:
        raise SystemExit('enum table not at expected address: wrong game version?')
    return [names.get(h, '#%d' % h) for h in vals]


def vtable_for_case(exe, target):
    """Follow a factory case until it loads the class vtable from the GOT (adrp x9 / ldr x9)."""
    todo, seen = [target], set()
    while todo:
        a = todo.pop(0)
        if a in seen: continue
        seen.add(a)
        page = None
        for i in exe.dis(a, 60):
            ops = i.op_str.split(', ')
            if i.mnemonic == 'adrp' and ops[0] == 'x9': page = int(ops[1].lstrip('#'), 16)
            elif i.mnemonic == 'ldr' and ops[0] == 'x9' and page is not None and '[x9, #' in i.op_str:
                got = page + int(i.op_str.split('#')[1].rstrip(']'), 16)
                return exe.u64(got)
            elif i.mnemonic in ('cbz', 'cbnz'):
                todo.append(int(ops[-1].lstrip('#'), 16))
            elif i.mnemonic == 'b':
                todo.insert(0, int(ops[0].lstrip('#'), 16)); break
            elif i.mnemonic in ('ret', 'retab', 'br'):
                break
    return None


_PARAM_CACHE = {}


def param_type(exe, getter):
    """Actor param getter (ldr [x0,#0x270]; ldr [x8,#slot]; ... bl TypeName) -> (type name, TypeName address)."""
    head = exe.dis(getter, 12)
    if len(head) < 2 or head[0].op_str != 'x8, [x0, #0x270]' or not head[1].op_str.startswith('x8, [x8, #'):
        return None
    for i in head:
        if i.mnemonic == 'bl':
            t = int(i.op_str.lstrip('#'), 16)
            h = exe.dis(t, 2)
            if len(h) == 2 and h[0].mnemonic == 'adrp' and h[1].mnemonic == 'add':
                s = exe.cstr(int(h[0].op_str.split('#')[1], 16) + int(h[1].op_str.split('#')[1], 16))
                if s and s.startswith('game__'): return s, t
    return None


def param_fields(exe, type_name, start):
    """{field offset: name} from the param's field registration code, which follows its TypeName function.
    Each field is registered as: add <field ptr(s)> from the struct register, add <is-set flag> from it, then
    the field name string."""
    if type_name in _PARAM_CACHE: return _PARAM_CACHE[type_name]
    out, regs, adds = {}, {}, []
    for i in exe.dis(start, 0x1800):
        ops = i.op_str.split(', ')
        if i.mnemonic == 'adrp': regs[ops[0]] = int(ops[1].lstrip('#'), 16); continue
        if i.mnemonic == 'add' and len(ops) == 3 and ops[2].startswith('#'):
            if ops[1] in regs:
                s = exe.cstr(regs[ops[1]] + int(ops[2].lstrip('#'), 16))
                if s and s.startswith('game__') and s != type_name and out: break
                if s and adds and re.match(r'^[A-Z][A-Za-z0-9_]*$', s):
                    base = adds[-1][0]
                    for b, off in adds[:-1]:
                        if b == base: out.setdefault(off, s)
                    adds = []
            elif ops[1] not in ('sp', 'x29') and int(ops[2].lstrip('#'), 16) < 0x1000:
                adds.append((ops[1], int(ops[2].lstrip('#'), 16)))
    _PARAM_CACHE[type_name] = out
    return out


def method_info(exe, a, depth=1):
    """Strings and param fields (getter call, then accessor ldrb [x0,#flag]; add x0,x0,#field) used by a method."""
    strs, fields, regs, ptype = [], [], {}, None
    fn = exe.function(a)
    for i in fn:
        ops = i.op_str.split(', ')
        if i.mnemonic == 'adrp':
            regs[ops[0]] = int(ops[1].lstrip('#'), 16)
        elif i.mnemonic == 'add' and len(ops) == 3 and ops[1] in regs and ops[2].startswith('#'):
            t = regs[ops[1]] + int(ops[2].lstrip('#'), 16)
            s = exe.cstr(t)
            if s is None and t < len(exe.img) - 8: s = exe.cstr(exe.u64(t))   # pointer to a key string
            if s and s not in strs: strs.append(s)
        elif i.mnemonic == 'bl' and depth:
            t = int(ops[0].lstrip('#'), 16)
            pt = param_type(exe, t)
            if pt: ptype = pt; continue
            if abs(t - a) < 0x3000:   # helper in the same source file
                head = exe.dis(t, 3)
                if (len(head) == 3 and head[0].mnemonic == 'ldrb' and head[2].mnemonic == 'add'
                        and head[2].op_str.startswith('x0, x0, #')):
                    off = int(head[2].op_str.split('#')[1], 16)
                    if ptype:
                        nm = param_fields(exe, ptype[0], ptype[1]).get(off)
                        short = ptype[0].split('__')[-1]
                        fields.append('%s.%s' % (short, nm) if nm else '%s+0x%x' % (short, off))
                    else:
                        fields.append('+0x%x' % off)
                else:
                    s2, f2 = method_info(exe, t, depth - 1)
                    strs += [s for s in s2 if s not in strs]; fields += [f for f in f2 if f not in fields]
    return strs, fields


def main():
    exe = Exe(MAIN)
    names = {}
    for m in re.finditer(rb'[A-Za-z_][A-Za-z0-9_]{1,63}', exe.img):
        names[murmur3(m.group())] = m.group().decode()
    for s in EXTRA_NAMES: names[murmur3(s.encode())] = s
    used_by = {}   # hash -> actors, from actor_stats.json (names there are already decoded where known)
    try:
        stats = json.load(open(os.path.join(HERE, 'actor_stats.json'), encoding='utf8'))
    except (OSError, ValueError):
        stats = {}
    for actor, a in stats.items():
        for f in a['files'].values():
            v = f.get('DamageCalculatorExtensionType')
            if v is None: continue
            if isinstance(v, str) and v.startswith('#'): v = int(v[1:])
            if isinstance(v, str): names[murmur3(v.encode())] = v; h = murmur3(v.encode())
            else: h = v
            used_by.setdefault(h, []).append(actor)
    enum = enum_names(exe, names)
    vts = {}
    for v in range(1, len(enum)):
        off, = struct.unpack_from('<H', exe.img, SWITCH_TAB + 2 * (v - 1))
        vts[v] = vtable_for_case(exe, SWITCH_ADR + off * 4)
    found = [vt for vt in vts.values() if vt]
    if len(found) < len(enum) // 2:
        raise SystemExit('factory switch not at expected address: wrong game version?')
    nslots = 35
    base = [Counter(exe.u64(vt + 8 * k) for vt in found).most_common(1)[0][0] for k in range(nslots)]
    out = {}
    for v, name in enumerate(enum):
        h = murmur3(name.encode()) if not name.startswith('#') else int(name[1:])
        e = {'value': v, 'used_by': sorted(set(used_by.get(h, [])))}
        vt = vts.get(v)
        if vt:
            over = [k for k in range(2, nslots) if exe.u64(vt + 8 * k) != base[k] and exe.u64(vt + 8 * k)]
            e['vtable'] = '0x%x' % vt
            e['filter'] = '0x%x' % exe.u64(vt + 8 * FILTER_SLOT) if FILTER_SLOT in over else None
            if FILTER_SLOT in over:
                strs, fields = method_info(exe, exe.u64(vt + 8 * FILTER_SLOT))
                e['reads'] = strs
                e['param_fields'] = fields
        if name in NOTES: e['notes'] = NOTES[name]
        out[name] = e
    json.dump(out, open(os.path.join(HERE, 'damage_ext.json'), 'w', encoding='utf8'), indent=1)
    print(len(out), 'extension types,', sum(1 for e in out.values() if e.get('filter')), 'change damage')
    for n, e in out.items():
        if e.get('filter'): print(' %-22s %s reads %s %s' % (n, e['filter'], e.get('reads'), e.get('param_fields')))


if __name__ == '__main__':
    main()
