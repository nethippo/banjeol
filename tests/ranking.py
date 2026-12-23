"""Freeze labels before testing. Never use analyzed text for relevance judgments."""
from collections import defaultdict
import csv
import struct
import json
from server import *
from preprocess import canonical
from statistics import mean

if not (ROOT/'tests/wiki.tsv').is_file():
    raise SystemExit('Optional tests/wiki.tsv is required for the Wikipedia comparison. See data/README.md.')
wiki=[row.split('\t') for row in (ROOT/'tests/wiki.tsv').read_text().splitlines()]
groups=defaultdict(set)
for i,(_,_,word,q) in enumerate(wiki):
    groups[q].add('w:'+str(i))
pairs=(ROOT/'data/pairs.txt').read_text().splitlines()
train=defaultdict(set)
for p in sorted((ROOT/'tests').glob('*-inputs.tsv')):
    for row in csv.DictReader(p.open(),delimiter='\t'):
        if row.get('target_family'):
            train[row['target_family']].add(row['word'])
assert all(w not in set.union(*train.values()) for _,_,w,_ in wiki)
# 12 positive documents per topic, with different contexts, plus near-miss nouns.
decoys='공부방 검색창 개발자 연구가 사용자 운동장 사랑방 신청서 할인율 주문서 결제일 가입자 취소선 배송비 확인서 등록금 반품비 교환권 예약금'.split()
tails='하다 하였다 합니다 하면서 했는데 하려고 하세요 했다 했어요 하고 하겠어요 했습니다'.split()
queries=['','하다','한','합니다','해요','했는데','하겠습니다','하고','했어요','했습니다','했던','할게요','하니','해서','해봤다','했네요','하셨나요','하려고']
contexts='오늘 어제 내일 서울 부산 대구 고객 담당자 회원 다시 직접 지금'.split()

def all_forms():
    # Read keys only, ask the same API for their canonical class. Use every
    # form of any class present in a document, independent of the queries.
    image=(ROOT/'build/ko.bin').read_bytes()
    if image[:4] == b'KOA2':
        legacy = os.environ.get('KO_LEGACY_DICT')
        if not legacy:
            names = {int.from_bytes(p.read_bytes()[12:16], 'little'): p
                     for p in (ROOT/'build').glob('ko-*-koa1.bin')}
            legacy = names.get(int.from_bytes(image[16:20], 'little'))
        if not legacy:
            raise SystemExit('Build the matching KOA1 dictionary (make legacy) or set KO_LEGACY_DICT')
        baseline = Path(legacy).read_bytes()
        assert baseline[12:16] == image[16:20]
        image = baseline
    assert image[:4] == b'KOA1'
    n=struct.unpack_from('<I',image,4)[0]
    for i in range(n):
        off=16+4*n+struct.unpack_from('<I',image,16+4*i)[0]
        yield image[off+9:off+9+image[off+8]].decode()

def run(mode):
    with server('direct' if mode=='direct' else 'baseline',configured=mode=='direct') as c:
        app=mode=='app'
        def index(name):
            c.execute_command('FT.CREATE',name,'PREFIX',1,name+':','LANGUAGE',
                              'ko' if mode=='direct' else 'english','STOPWORDS',0,'SCHEMA',
                              'normalized' if app else 'body','TEXT')
            if mode in ('syn3','syn273','syn_auto','syn_full'):
                syn=defaultdict(set)
                if mode in ('syn_auto','syn_full'):
                    # Matched analyzer budget, prune generated synonyms to document
                    # vocabulary. No relevance labels or held-out queries used.
                    terms=[w for _,_,w,_ in wiki] if name=='w' else [w+t for w in pairs for t in tails]+decoys
                    for w in terms:
                        key=canonical(w)
                        syn[key].update([key,w])
                    if mode=='syn_full':
                        for w in all_forms():
                            key=canonical(w)
                            if key in syn:
                                syn[key].add(w)
                else:
                    for w in pairs:
                        syn[w]=[w,w+'하다',w+'했다'] if mode=='syn3' else train[w]
                for i,terms in enumerate(syn.values()):
                    if len(terms)>1:
                        c.execute_command('FT.SYNUPDATE',name,'g'+str(i),*sorted(terms))
        def write(k,s):
            c.hset(k,mapping={'body':s,**({'normalized':canonical(s)} if app else {})})
        def search(name,q):
            if app:
                q=canonical(q)
            res=c.execute_command('FT.SEARCH',name,q,'NOCONTENT','LIMIT',0,20,'DIALECT',2)
            assert res[0]==count(c,name,q)
            return res[1:]
        index('w')
        for i,(_,_,word,_) in enumerate(wiki):
            write('w:'+str(i),word)
        measures=[]
        for q,truth in groups.items():
            found=set(search('w',q))
            measures.append((q,len(truth),len(found & truth),len(found-truth)))
        index('r')
        cases=[]
        for i,word in enumerate(pairs):
            truth=set()
            for j,(ctx,tail) in enumerate(zip(contexts,tails)):
                key=f'r:{i}:{j}'
                truth.add(key)
                write(key,ctx+' '+word+tail)
                write(f'r:{i}:x{j}',ctx+' '+decoys[i])
            for tail in queries:
                cases.append((word+tail,truth))
        scores=[]
        for q,truth in cases:
            results=search('r',q)
            scores.append((q,len(set(results[:10]) & truth)/10,
                           len(set(results) & truth)/len(truth),len(set(results)-truth)))
        # Multiword, particle and negative controls are separate from ranking scores.
        controls=[]
        for i,word in enumerate(pairs):
            for j,ctx in enumerate(contexts):
                got=search('r',ctx+' '+word)
                controls.append(int(got==[f'r:{i}:{j}']))
        result=dict(mode=mode,wiki_queries=len(measures),wiki_targets=len(wiki),
                    wiki_tp=sum(a[2] for a in measures),wiki_fp=sum(a[3] for a in measures),
                    wiki_recall20=mean(a[2]/a[1] for a in measures),rank_queries=len(scores),
                    precision10=mean(a[1] for a in scores),recall20=mean(a[2] for a in scores),
                    rank_fp=sum(a[3] for a in scores),context_hits=sum(controls),context_total=len(controls))
        print(json.dumps(result),flush=True)
        for kind,rows in [('wiki',measures),('rank',scores)]:
            with (ROOT/'build'/f'{mode}-{kind}.tsv').open('w') as f:
                for row in rows:
                    print(*row,sep='\t',file=f)
        return result

results=[run(m) for m in ('baseline','syn3','syn273','syn_auto','syn_full','app','direct')]
(ROOT/'build/ranking.json').write_text(json.dumps(results,indent=2)+'\n')
