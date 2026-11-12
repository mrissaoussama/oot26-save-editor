"""Dialogue read live from the romfs: message archives (Mals/<lang>) and event flows, loaded on first use.

Each talk is shown inside its event flow, with the checks that lead to it and the flags it changes.
"""
import glob, json, os, re, struct

import evfl

HERE = os.path.dirname(os.path.abspath(__file__))
INFO = os.path.join(HERE, 'data_info.json')
KINDS = ('Characters', 'Flows')
LANG_NAMES = {'USen': 'English (US)', 'EUen': 'English (EU)', 'USes': 'Spanish (Latin America)', 'EUes': 'Spanish (Spain)',
              'USfr': 'French (Canada)', 'EUfr': 'French (France)', 'EUde': 'German', 'EUit': 'Italian', 'EUnl': 'Dutch',
              'EUpl': 'Polish', 'EUru': 'Russian', 'USpt': 'Portuguese (Brazil)', 'JPja': 'Japanese',
              'KRko': 'Korean', 'CNzh': 'Chinese (Simplified)', 'TWzh': 'Chinese (Traditional)'}
RACES = ('Kokiri', 'Hylia', 'Goron', 'Gerudo', 'Zora', 'Fairy', 'Sheikah')
NOT_NAMES = ('Child', 'Adult', 'Shop', 'Voice', 'EventStarter', 'Dream', 'Common', 'Dummy', 'MN')
_c = {'arch': {}, 'msbt': {}, 'flow': {}}


def romfs():
    p = os.environ.get('OOT_ROMFS')
    if not p and os.path.exists(INFO):
        try: p = json.load(open(INFO, encoding='utf8')).get('romfs')
        except ValueError: p = None
    return p if p and os.path.isdir(os.path.join(p, 'Mals')) else None


def set_romfs(path):
    info = {}
    if os.path.exists(INFO):
        try: info = json.load(open(INFO, encoding='utf8'))
        except ValueError: pass
    info['romfs'] = os.path.abspath(path)
    json.dump(info, open(INFO, 'w', encoding='utf8'), indent=1)
    reset()


def reset():
    """Forget everything loaded from the romfs (after the folder changes)."""
    _c.clear(); _c.update(arch={}, msbt={}, flow={})


def available():
    return romfs() is not None


def _sarc(d):
    hl, = struct.unpack_from('<H', d, 4)
    dstart, = struct.unpack_from('<I', d, 0xC)
    n, = struct.unpack_from('<H', d, hl + 6)
    names = hl + 0xC + 16 * n + 8
    out = {}
    for i in range(n):
        _, attr, s, e = struct.unpack_from('<IIII', d, hl + 0xC + 16 * i)
        no = names + (attr & 0xFFFF) * 4
        out[d[no:d.index(b'\0', no)].decode()] = d[dstart + s:dstart + e]
    return out


def _unzstd(raw):
    import zstandard
    if raw[:4] != b'\x28\xb5\x2f\xfd': return raw
    if 'dicts' not in _c:
        pack = os.path.join(romfs(), 'Pack', 'ZsDic.pack.zs')
        d = zstandard.ZstdDecompressor().decompress(open(pack, 'rb').read(), max_output_size=1 << 26)
        _c['dicts'] = [zstandard.ZstdCompressionDict(v) for k, v in sorted(_sarc(d).items()) if k.endswith('.zsdic')]
    for dd in [None] + _c['dicts']:
        try: return zstandard.ZstdDecompressor(dict_data=dd).decompress(raw, max_output_size=1 << 28)
        except zstandard.ZstdError: pass
    raise ValueError('cannot decompress')


def _newest(pattern, key):
    """stem -> path, keeping the file with the highest version tag (Name.110.x beats Name.x)."""
    best = {}
    for p in glob.glob(pattern):
        k, ver = key(os.path.basename(p))
        if k not in best or ver > best[k][0]: best[k] = (ver, p)
    return {k: v[1] for k, v in best.items()}


def langs():
    if 'langs' not in _c:
        _c['langs'] = _newest(os.path.join(romfs(), 'Mals', '*.sarc.zs'),
                              lambda b: (b.split('.')[0], int((re.findall(r'\.(\d{3})\.', b) or [0])[0])))
    return sorted(_c['langs'])


def archive(lang):
    if lang not in _c['arch']:
        langs()
        _c['arch'][lang] = _sarc(_unzstd(open(_c['langs'][lang], 'rb').read()))
    return _c['arch'][lang]


def msbt(lang, name):
    """label -> raw UTF-8 text with control tags (all languages are UTF-8), for e.g. 'EventFlowMsg/Npc_Kokiri_Saria_Child'."""
    key = (lang, name)
    if key in _c['msbt']: return _c['msbt'][key]
    d = archive(lang).get(name + '.msbt')
    out = {}
    if d:
        nsec, = struct.unpack_from('<H', d, 0xE)
        o, secs = 0x20, {}
        for _ in range(nsec):
            sz, = struct.unpack_from('<I', d, o + 4)
            secs[d[o:o + 4]] = d[o + 16:o + 16 + sz]
            o = (o + 16 + sz + 15) & ~15
        L, T = secs[b'LBL1'], secs[b'TXT2']
        labels = {}
        for i in range(struct.unpack_from('<I', L, 0)[0]):
            cnt, p = struct.unpack_from('<II', L, 4 + 8 * i)
            for _ in range(cnt):
                ln = L[p]
                labels[struct.unpack_from('<I', L, p + 1 + ln)[0]] = L[p + 1:p + 1 + ln].decode()
                p += 5 + ln
        n, = struct.unpack_from('<I', T, 0)
        offs = list(struct.unpack_from('<%dI' % n, T, 4)) + [len(T)]
        for i in range(n):
            out[labels.get(i, str(i))] = T[offs[i]:offs[i + 1]]
    _c['msbt'][key] = out
    return out


def clean(b):
    """Readable text on one line: page breaks become //, variables [Name], plural forms {one/many}, styling dropped."""
    out, i, run = [], 0, bytearray()

    def flush():
        out.append(run.decode('utf8', 'replace')); run.clear()

    while i < len(b):
        c = b[i]
        if c == 0x0E and i + 7 <= len(b):
            g, t, s = struct.unpack_from('<HHH', b, i + 1)
            data = b[i + 7:i + 7 + s]
            flush()
            out.append(_tag(g, t, data))
            i += 7 + s
        elif c == 0x0F and i + 5 <= len(b):
            flush(); i += 5
        elif c == 0:
            i += 1
        else:
            run.append(c); i += 1
    flush()
    return re.sub(r'\s+', ' ', ''.join(out)).strip()


def _tag(g, t, data):
    if g == 0 and t == 4: return ' // '
    if g == 2 and len(data) >= 2:
        n, = struct.unpack_from('<H', data, 0)
        return '[%s]' % data[2:2 + n].decode('utf8', 'replace')
    if g == 2: return '[value]'
    if g == 201 and t == 6:
        forms, p = [], 0
        while p + 2 <= len(data):
            n, = struct.unpack_from('<H', data, p)
            if not n: break
            forms.append(data[p + 2:p + 2 + n].decode('utf8', 'replace').strip()); p += 2 + n
        return '{%s}' % '/'.join(forms) if forms else ''
    return ''


def text(lang, msgid):
    """'EventFlowMsg/File:Label' -> clean text, or None."""
    f, _, lab = msgid.partition(':')
    r = msbt(lang, f).get(lab)
    return clean(r) if r else None


def flow_files():
    if 'files' not in _c:
        _c['files'] = _newest(os.path.join(romfs(), 'Event', 'EventFlow', '*.bfevfl.zs'),
                              lambda b: (b.split('.')[0], int((re.findall(r'\.(\d{3})\.', b) or [0])[0])))
    return _c['files']


def flow(name):
    if name not in _c['flow']:
        p = flow_files().get(name)
        charts = evfl.Flow(_unzstd(open(p, 'rb').read())).charts if p else []
        _c['flow'][name] = charts[0] if charts else None
    return _c['flow'][name]


def character(actor):
    """Character name from an actor or file name: Npc_Kokiri_Saria_Child -> Saria; None for unnamed NPCs."""
    m = re.match(r'(?:Dm_)?(?:Npc|NPC)_(?:(?:%s)_)?([A-Z][A-Za-z]+)(?![A-Za-z])' % '|'.join(RACES), actor)
    if m and m.group(1) not in NOT_NAMES + RACES: return m.group(1)
    return None


def stems():
    """Message file stems in EventFlowMsg (same names as their event flows)."""
    if 'stems' not in _c:
        _c['stems'] = sorted(k[13:-5] for k in archive('USen' if 'USen' in langs() else langs()[0])
                             if k.startswith('EventFlowMsg/') and k.endswith('.msbt'))
    return _c['stems']


def characters():
    return sorted({c for c in (character(s) for s in set(stems()) | set(flow_files())) if c})


def search(q, kind='Characters'):
    words = q.lower().split()
    pool = characters() if kind == 'Characters' else sorted(set(stems()) | set(flow_files()))
    return [n for n in pool if all(w in n.lower() for w in words)]


def speaker(actor, flow_name):
    if actor in ('Npc_EventStarter',): actor = flow_name
    if actor == 'SystemTextNPC': return 'System text'
    if actor == 'GameSystemActor': return 'System'
    c = character(actor)
    if c: return c
    m = re.match(r'(?:Dm_)?(?:Npc|NPC)_(.+)', actor)
    return m.group(1).replace('_', ' ') if m else actor


def entry_trigger(name, callers, flow_name):
    """Plain-English guess of when an entry point runs, from its name and callers."""
    inner = [c for c in callers if c.startswith(flow_name + '<')]
    outer = [c for c in callers if not c.startswith(flow_name + '<')]
    out = []
    if inner: out.append('part of ' + ', '.join(c[len(flow_name) + 1:-1] for c in inner))
    if outer: out.append('run by ' + ', '.join(outer))
    m = re.match(r'(.*?)_?(Talk|Near)$', name)
    if m and not callers:
        cond, kind = m.groups()
        what = 'talk to them' if kind == 'Talk' else 'Link walks near them'
        out.append(what + (' while %s is true' % cond if cond else ' (when no other entry applies)'))
    elif name.startswith('Mask') and not callers:
        out.append('talk while wearing a mask')
    elif flow_name.startswith('Dm_') and not callers:
        cut = _cutscene_callers(flow_name)
        out.append('cutscene%s' % (', played by ' + ', '.join(cut[:8]) if cut else ''))
    elif not out:
        out.append('entry %s (started by the game or a scene trigger)' % name)
    return '; '.join(out)


def _choices(lang, msgid, params):
    f = msgid.partition(':')[0]
    out = []
    try: n = int(params.get('ChoiceNumber') or 0)
    except ValueError: n = 0
    for k in range(1, n + 1):
        lab = params.get('ChoiceLabel%d' % k)
        t = text(lang, '%s:%04d' % (f, int(lab))) if str(lab).isdigit() else None
        out.append(t or '#%s' % lab)
    return out


SLOTS = {0: 'a sword', 4: 'a shield'}
MSG_KEYS = ('MessageId', 'MessageID')


def say_query(e):
    c, p = e['call'], e['params']
    if c == 'EventQueryCheckIsEquippedDynamicEquipment':
        what = SLOTS.get(p.get('DynamicEquipmentSlot'), 'equipment slot %s' % p.get('DynamicEquipmentSlot'))
        return 'Link has %s equipped' % what, 'Link has no %s equipped' % what.split(' ', 1)[-1]
    if c == 'EventQueryIsOnRecentTalkFlag': return 'Link just talked to them', 'Link did not talk to them just before'
    if c == 'EventQueryPlayerIsEquipMask': return 'Link wears a mask', 'Link wears no mask'
    return evfl.say_query(e)


def say_action(e):
    """Flag, story, item and area changes only; presentation actions are dropped."""
    s = evfl.say_action(e)
    if not s or s == 'dialogue' or s.startswith(e['actor'] + ' '): return None
    return s


def render_entry(ch, start, lang, said, parts=(), inline=(), skip=(), ids=False):
    """Dialogue tree for one entry: talks with text, checks, flag changes.
    parts: same-flow entries listed on their own; inline: entries walked in place; skip: entries with no dialogue."""
    ev = ch['events']
    budget = [1500]

    def walk(i, stop, path, last_choices, depth):
        lines = []
        while i != evfl.NONE and i != stop:
            budget[0] -= 1
            if i in path or budget[0] < 0:
                lines.append('(loops back)' if i in path else '…'); break
            path = path | {i}
            e = ev[i]; t = e['type']
            if t == evfl.ACTION:
                mid = next((e['params'][k] for k in MSG_KEYS if e['params'].get(k)), None)
                if mid and ('Talk' in e['call'] or 'Message' in e['call']):
                    said.add(mid)
                    who = speaker(e['actor'], ch['name'])
                    if 'Balloon' in e['call']: who += ' (speech bubble)'
                    if ids: who += ' [%s]' % mid.partition(':')[2]
                    body = text(lang, mid)
                    lines.append('%s: "%s"' % (who, body if body is not None else '(missing %s)' % mid))
                    last_choices = _choices(lang, mid, e['params'])
                    if last_choices:
                        lines.append('   answers: ' + '  |  '.join('%d) %s' % (k + 1, c) for k, c in enumerate(last_choices)))
                else:
                    s = say_action(e)
                    if s: lines.append('> ' + s)
                i = e['next']
            elif t == evfl.SUBFLOW:
                same = not e['flow'] or e['flow'] == ch['name']
                if same and e['entry'] in skip:
                    pass
                elif same and e['entry'] in inline and depth < 8:
                    lines += walk(ch['entries'][e['entry']], None, path, last_choices, depth + 1)
                elif same and e['entry'] in parts:
                    lines.append('> goes to part %s' % e['entry'])
                elif not same:
                    tgt = '%s<%s>' % (e['flow'], e['entry'])
                    if not any(n in tgt for n in evfl.NOISE_FLOWS): lines.append('> runs %s' % tgt)
                i = e['next']
            elif t == evfl.SWITCH:
                choice = 'TalkChoice' in e['call']
                yn = not choice and 'Random' not in e['call'] and {v for v, _ in e['cases']} <= {0, 1}
                q = say_query(e)
                q, neg = q if isinstance(q, tuple) else (q, 'NOT ' + q)
                merge = _merge(ev, [tg for _, tg in e['cases']])
                branches = [(v, walk(tg, stop if merge is None else merge, path, last_choices, depth)) for v, tg in e['cases']]
                if not any(b for _, b in branches):
                    if merge is None: break
                    i = merge; continue
                shown = 0
                for v, b in branches:
                    if yn and not b and len(branches) == 2: continue
                    if choice:
                        head = 'if Link answers "%s":' % (last_choices[v] if v < len(last_choices) else '#%d' % (v + 1))
                    elif yn:
                        head = 'otherwise:' if shown else 'if %s:' % (q if v == 0 else neg)
                    elif 'Random' in e['call']:
                        head = 'random pick %d:' % (v + 1)
                    else:
                        head = 'if %s = %d:' % (q, v)
                    shown += 1
                    lines.append(head)
                    lines += ['   ' + x for x in (b or ['(nothing)'])]
                if merge is None: break
                i = merge
            elif t == evfl.CALLSWITCH:
                merge = _merge(ev, [tg for _, tg in e['cases']])
                branches = [walk(tg, stop if merge is None else merge, path, last_choices, depth) for _, tg in e['cases']]
                if any(branches):
                    lines.append('> runs check %s<%s>, then depending on its result:' % (e['flow'] or ch['name'], e['entry']))
                    for k, b in enumerate(branches):
                        lines.append('   result %d:' % (k + 1)); lines += ['      ' + x for x in (b or ['(nothing)'])]
                if merge is None: break
                i = merge
            elif t == evfl.RETURN:
                break
            elif t == evfl.FORK:
                for f in e['forks']: lines += walk(f, e['join'], path, last_choices, depth)
                i = e['join']
            elif t == evfl.JOIN:
                i = e['next']
        return lines

    return walk(start, None, frozenset(), [], 0)


def _order(ev, start):
    """Events reachable from start, breadth first."""
    seen, out, todo = set(), [], [start]
    while todo:
        nxt = []
        for i in todo:
            if i == evfl.NONE or i in seen: continue
            seen.add(i); out.append(i)
            e = ev[i]
            if e['type'] in (evfl.ACTION, evfl.SUBFLOW, evfl.JOIN): nxt.append(e['next'])
            elif e['type'] in (evfl.SWITCH, evfl.CALLSWITCH): nxt += [t for _, t in e['cases']]
            elif e['type'] == evfl.FORK: nxt.append(e['join'])
        todo = nxt
    return out


def _merge(ev, targets):
    """First event every branch reaches (where the branches join again), or None."""
    orders = [_order(ev, t) for t in targets]
    if len(orders) < 2: return None
    rest = [set(o) for o in orders[1:]]
    return next((i for i in orders[0] if all(i in r for r in rest)), None)


def _callers(ch):
    """entry -> ['Flow<Entry>'] for subflow calls inside this flow, plus callers from the built event index."""
    out = {}
    for e in ch['events']:
        if e['type'] in (evfl.SUBFLOW, evfl.CALLSWITCH) and (not e['flow'] or e['flow'] == ch['name']):
            src = next((n for n, s in ch['entries'].items() if _reaches(ch, s, e)), '?')
            out.setdefault(e['entry'], set()).add('%s<%s>' % (ch['name'], src))
    try:
        import ootrefs
        if ootrefs.available():
            for k, v in ootrefs.data()['ev']['subflow_callers'].items():
                f, _, en = k.partition('<')
                if f == ch['name']: out.setdefault(en[:-1], set()).update(v)
    except Exception:
        pass
    return {k: sorted(v) for k, v in out.items()}


def _reaches(ch, start, target):
    ev, seen, todo = ch['events'], set(), [start]
    while todo:
        i = todo.pop()
        if i == evfl.NONE or i in seen: continue
        seen.add(i)
        e = ev[i]
        if e is target: return True
        if e['type'] in (evfl.ACTION, evfl.SUBFLOW, evfl.JOIN): todo.append(e['next'])
        elif e['type'] in (evfl.SWITCH, evfl.CALLSWITCH): todo += [t for _, t in e['cases']]
        elif e['type'] == evfl.FORK: todo += e['forks'] + [e['join']]
    return False


def _cutscene_callers(name):
    try:
        import ootrefs
        if ootrefs.available(): return ootrefs.data()['ev']['cutscenes'].get(name, [])
    except Exception:
        pass
    return []


def flow_report(name, lang, who=None, ids=False):
    """Dialogue of one flow. who: only entries where that character speaks (all entries when the flow is theirs)."""
    ch = flow(name)
    out, said = [], set()
    if ch:
        own = who is None or character(name) == who
        callers = _callers(ch)
        inline = {en for en, c in callers.items() if len(c) == 1 and c[0].startswith(name + '<')}
        parts = set(ch['entries']) - inline
        skip = set()
        for _ in range(2):  # second pass leaves out calls to parts that turned out to have no dialogue
            rendered = {}
            for en in parts:
                s = set()
                rendered[en] = (render_entry(ch, ch['entries'][en], lang, s, parts, inline, skip, ids), s)
            useful = {en for en, (b, s) in rendered.items() if any(text(lang, m) is not None for m in s)}
            skip = parts - useful
        order = sorted(useful, key=lambda en: (bool(callers.get(en)), list(ch['entries']).index(en)))
        for en in order:
            body, s = rendered[en]
            if not own and not any(re.match(r'\s*%s( \[[^]]*\])?: "' % re.escape(who), l) for l in body): continue
            trig = entry_trigger(en, callers.get(en, []), name)
            said |= s
            out.append('  ENTRY %s' % en)
            out.append('     when: %s' % trig)
            out += ['     ' + l for l in body]
            out.append('')
    return out, said


def other_lines(name, lang, said, owner):
    """Lines in the message file that no flow entry above shows (said by game code, AI or a cutscene timeline)."""
    labs = msbt(lang, 'EventFlowMsg/' + name)
    used = {m.partition(':')[2] for m in said if m.startswith('EventFlowMsg/%s:' % name)}
    groups = {}
    for lab, raw in labs.items():
        if lab in used or re.fullmatch(r'\d{4}', lab): continue
        groups.setdefault(_line_kind(lab), []).append((lab, clean(raw)))
    out = []
    for kind in sorted(groups):
        out.append('  %s:' % kind)
        for lab, t in sorted(groups[kind]):
            out.append('     %s: "%s"' % (lab, t))
    if out and not owner:
        out.insert(0, '  (speaker not given in the data)')
    return out


def _line_kind(lab):
    m = re.match(r'OcarinaMelody([A-Za-z]+)_\d+', lab)
    if m: return 'when Link plays %s near them' % re.sub(r'([a-z])([A-Z])', r'\1 \2', m.group(1))
    m = re.match(r'Terror([A-Za-z]+)_\d+', lab)
    if m: return 'when Link threatens them (%s)' % m.group(1).lower()
    if lab.startswith('Near'): return 'when Link walks near'
    if lab.startswith('Mask'): return 'reaction to a mask'
    return 'other lines (picked by game code)'


def report(q, lang='USen', ids=False):
    if not available(): return 'Romfs folder not set. Use "Set romfs folder…".'
    q = q.strip()
    if q in flow_files() or q in stems():
        out, said = flow_report(q, lang, ids=ids)
        rest = other_lines(q, lang, said, character(q) is not None)
        return '\n'.join(_section('FLOW ' + q, out) + _section('LINES NOT IN THE FLOW', rest)) or 'No dialogue found.'
    who = q
    tok = who.encode()
    files = flow_files()
    owned = [n for n in sorted(set(files) | set(stems())) if character(n) == who]
    hits = [n for n, p in sorted(files.items()) if n not in owned and tok in _raw(p)]
    out = []
    for n in owned + hits:
        body, said = flow_report(n, lang, who, ids) if n in files else ([], set())
        rest = other_lines(n, lang, said, n in owned) if n in owned else []
        if body or rest:
            out += _section('%s  (%s)' % (n, 'their own flow' if n in owned else 'they speak here'), body + (
                ['  LINES NOT IN THE FLOW:'] + ['  ' + l for l in rest] if rest else []))
    if not out: return 'No dialogue found for %s.' % who
    head = ['%s: every dialogue line found in event flows and message files (%s).' % (who, LANG_NAMES.get(lang, lang)),
            '"when" = what starts the entry; indented "if" lines = the checks before a line; "> sets ..." = flags it changes.',
            'Double-click a flag name to open it in Triggers & events.', '']
    return '\n'.join(head + out)


def _section(title, lines):
    return ['== ' + title] + lines + [''] if lines else []


def _raw(path):
    return _unzstd(open(path, 'rb').read())
