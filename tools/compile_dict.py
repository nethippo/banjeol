"""Compile a deterministic, byte-sorted Korean form index. No runtime Python dependency."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import struct

if __package__:
    from . import koa2
else:
    import koa2

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
PROTECT = set('걸었다 들었다 나는 내가 네가 제가 누가 나가 너가 저가 보고 작고 역사가 고양이 만화가 종이 경제가 물이 연구가 에게 까지'.split())
HADA = '했다 했습니다 했어요 했고 했지만 했다고 했으면 한다 합니다 하고 하면 해서 해요 해도 하는 한 하였다 하였습니다 했는데 해봤다 하겠어요 해봐요 하세요 하겠습니다 하시다 했네요 하면서 하니'.split()

def final(w):
    return (ord(w[-1]) - 0xac00) % 28

def inflect(word, tags, forms):
    """Only use observed dictionary variants for vowel alternations."""
    if tags.intersection({'명사','대명사'}):
        for particle in ('이을' if final(word) else '가를'):
            yield word + particle
    if not (word.endswith('다') and len(word) > 1 and tags.intersection({'동사','형용사'})):
        return
    stem = word[:-1]
    closed = final(stem)
    bare = stem[:-1] + chr(ord(stem[-1])-8) if closed == 8 else stem
    for tail in ('고','게','지','지만','거나'):
        yield stem + tail
    if closed in (0,8):
        yield bare[:-1] + chr(ord(bare[-1])+17) + '니다'
        if '동사' in tags:
            yield bare[:-1] + chr(ord(bare[-1])+4) + '다'
    else:
        yield stem + '습니다'
        if '동사' in tags:
            yield stem + '는다'
    if '동사' in tags:
        yield bare + '는'
    for form in forms:
        if not form:
            continue
        if form.endswith('니') and len(form)>1:
            base = stem if closed == 8 else form[:-1]
            yield base + '면'
            yield base + '니까'
            if '형용사' in tags and not stem.endswith(('있','없')):
                if base == stem+'으':
                    yield stem+'은'
                elif len(base)>1 and not final(base) and not base.endswith('지'):
                    yield base[:-1]+chr(ord(base[-1])+4)
        elif not final(form) and (ord(form[-1])-0xac00)//28%21 in (0,1,3,4,5,6,9,10,14):
            for tail in ('요','서','도'):
                yield form+tail
            past = form[:-1]+chr(ord(form[-1])+20)
            for tail in ('다','고','지','지만','어요','습니다','다고','으면','는데'):
                yield past+tail

def candidates(source):
    forms = defaultdict(set)
    heads = set()
    for row in source.read_text(encoding='utf8').splitlines():
        word, tags, *rest = row.split('\t')
        variants = rest[0] if rest else ''
        if len(rest) > 1:
            raise ValueError('invalid entry '+word)
        if not re.fullmatch('[가-힣]+', word) or word in heads:
            raise ValueError('invalid or duplicated headword '+word)
        heads.add(word)
        for surface in inflect(word, set(tags.split(',')), variants.split(',')):
            forms[surface].add(word)
    for line in (DATA/'rules.txt').read_text(encoding='utf-8').splitlines():
        if not line or line.startswith('#'):
            continue
        out, tails, bases = (s.strip() for s in line.split('|'))
        for base in ([''] if bases=='-' else bases.split()):
            lemma = base + ('' if out=='-' else out)
            heads.add(lemma)
            for tail in tails.split():
                forms[base+tail].add(lemma)
    pairs = {}
    for word in (DATA/'pairs.txt').read_text(encoding='utf-8').splitlines():
        other = word+'하다'
        if not {word,other} <= heads or word in pairs or other in pairs:
            raise ValueError('invalid pair '+word)
        pairs[word] = other
        pairs[other] = word
        for tail in HADA:
            forms[word+tail].add(other)
    return forms, heads, pairs

def dictionary(source, guards):
    forms, heads, pairs = candidates(source)
    protected = PROTECT | set(guards.read_text(encoding='utf-8').splitlines()) | heads
    mapping = {w:w for w in heads}
    for word, choices in forms.items():
        if word not in protected and len(choices)==1:
            mapping[word] = next(iter(choices))
    return mapping, heads, pairs


def bundled_dictionary():
    """Build the release from the private inputs, preserving the lite contract."""
    mapping, heads, pairs = dictionary(DATA/'lexicon.tsv', DATA/'guards.txt')
    lite, core, core_pairs = dictionary(DATA/'seed.tsv', DATA/'seed-guards.txt')
    # Keep the 12,000-head budget. These adverbs have no inflections or
    # aliases and remain searchable as literal tokens.
    for word in ('발라당', '어버버'):
        if (word in lite or word in pairs or mapping.get(word) != word
                or sum(h == word for h in mapping.values()) != 1):
            raise ValueError(f'Cannot safely retire {word}')
        heads.remove(word)
        del mapping[word]
    if pairs != core_pairs or core - heads != {'빨리', '연구가'}:
        raise ValueError('Unexpected headwords or derivation pairs in local sources')
    for key, lemma in lite.items():
        if key in mapping and mapping[key] != lemma:
            raise ValueError(f'Conflicting lite mapping for {key}')
        mapping[key] = lemma
    heads.update(core)
    if len(heads) != 12000:
        raise ValueError('The bundled profile must have exactly 12,000 heads')
    return mapping, heads, pairs


def write_image(mapping, heads, pairs, output, layout):
    keys = sorted(mapping)
    ids = {w:i for i,w in enumerate(keys)}
    offsets, records = bytearray(), bytearray()
    for word in keys:
        lemma = mapping[word]
        raw = word.encode()
        if len(raw)>240 or not re.fullmatch('[가-힣]+', word):
            raise ValueError('invalid key '+word)
        offsets.extend(struct.pack('<I',len(records)))
        records.extend(struct.pack('<IIB',ids[lemma],ids.get(pairs.get(lemma),0xffffffff),len(raw)))
        records.extend(raw)
    if len(offsets) + len(records) > 256 * 1024 * 1024:
        raise ValueError("canonical dictionary exceeds 256 MiB")
    payload = offsets + records
    checksum = koa2.checksum(payload)
    if layout == 'koa1':
        image = struct.pack('<4sIII', b'KOA1', len(keys), len(payload), checksum) + payload
    else:
        image = koa2.compact(layout, mapping, heads, pairs, checksum)
    output.write_bytes(image)
    print('heads',len(heads),'keys',len(keys),'pairs',len(pairs)//2,'bytes',len(image),
          'sha256',hashlib.sha256(image).hexdigest())

def compile_dict(source, guards, output, layout='koa1'):
    write_image(*dictionary(source, guards), output, layout)


def from_bundle(output, layout):
    # The shipped KOA2 is sufficient to build alternate layouts in a clean
    # checkout. Only decode the verified release image, never arbitrary data.
    spec = json.loads((ROOT/'profile.json').read_text(encoding='utf-8'))['profiles']['bundled']
    image = (DATA/'ko-bundled.koa2').read_bytes()
    if hashlib.sha256(image).hexdigest() != spec['sha256']:
        raise ValueError('Bundled KOA2 does not match profile.json')
    if layout == 'shared':
        output.write_bytes(image)
        return
    write_image(*koa2.read_shared(image), output, layout)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('output', type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--source', type=Path)
    mode.add_argument('--profile', choices=('bundled', 'lite', 'local'), default='bundled')
    mode.add_argument('--rebuild-bundled', action='store_true',
                      help='regenerate the 12,000-head release from the private source files')
    p.add_argument('--guards', type=Path)
    p.add_argument('--format', choices=koa2.FORMATS, default='koa1')
    a = p.parse_args()
    if a.guards and not a.source:
        p.error('--guards requires --source')
    if a.source:
        compile_dict(a.source, a.guards or DATA/'seed-guards.txt', a.output, a.format)
    elif a.rebuild_bundled:
        write_image(*bundled_dictionary(), a.output, a.format)
    elif a.profile == 'bundled':
        from_bundle(a.output, a.format)
    elif a.profile == 'lite':
        compile_dict(DATA/'seed.tsv', DATA/'seed-guards.txt', a.output, a.format)
    else:
        compile_dict(DATA/'lexicon.tsv', DATA/'guards.txt', a.output, a.format)
