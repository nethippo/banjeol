"""Select terms from a local Standard Korean Dictionary export (id, spelling, POS, forms)."""
from collections import defaultdict
from pathlib import Path
import argparse

def select(source, output, full=False):
    data = Path(__file__).resolve().parents[1] / 'data'
    names = set()
    for name in (() if full else ('conversation-core.txt', 'conversation-extension.txt')):
        names.update((data / name).read_text(encoding='utf-8').splitlines())
    pairs = (data / 'pairs.txt').read_text(encoding='utf-8').splitlines()
    names.update(pairs)
    names.update(w + '하다' for w in pairs)
    entries = defaultdict(set)
    variants = defaultdict(set)
    with source.open(encoding='utf8') as f:
        for row in f:
            _, word, pos, forms = row.rstrip('\n').split('\t')
            entries[word].update(pos.split(','))
            if full or word in names:
                variants[word].update(filter(None, forms.split(',')))
    with output.open('w', encoding='utf8') as f:
        for word in sorted(entries if full else names):
            print(word, ','.join(sorted(entries[word])), ','.join(sorted(variants[word])),
                  sep='\t', file=f)
    return set(entries)

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--full', action='store_true')
    p.add_argument('--guards', type=Path)
    args = p.parse_args()
    heads = select(args.source, args.output, args.full)
    if args.guards:
        from compile_dict import candidates
        forms, selected, _ = candidates(args.output)
        args.guards.write_text(''.join(w+'\n' for w in sorted((heads & forms.keys()) - selected)), encoding='utf-8')
