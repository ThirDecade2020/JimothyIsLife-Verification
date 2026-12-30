#!/usr/bin/env python3
"""Independent Python stdlib replay of the supplied public activity snapshot."""
import argparse
import collections
import csv
import hashlib
import json
from pathlib import Path


def check(condition, context):
    if not condition:
        raise ValueError(context)


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def commitment(match_id, number, placements, nonce):
    obj = dict(match_id=match_id, round=number,
               placements=sorted(placements, key=lambda p: (p[1], p[0])), nonce=nonce)
    return digest(json.dumps(obj, separators=(',', ':'), ensure_ascii=False).encode('utf-8'))


def tick(board, w, h):
    result = []
    for y in range(h):
        for x in range(w):
            living = [board[((y+dy) % h)*w+(x+dx) % w]
                      for dy in (-1,0,1) for dx in (-1,0,1) if (dx,dy) != (0,0)]
            living = [v for v in living if v]
            old = board[y*w+x]
            if old:
                new = old if len(living) in (2,3) else 0
            elif len(living) == 3:
                red, blue = living.count(1), living.count(2)
                new = 1 if red > blue else 2 if blue > red else 3
            else:
                new = 0
            result.append(new)
    return result


def scores(board):
    return dict(red=board.count(1), blue=board.count(2), neutral=board.count(3))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('snapshot', nargs='?', type=Path, default=Path(__file__).with_name('activity.json'))
    p.add_argument('--output', type=Path, default=Path('.'))
    a = p.parse_args()
    data = json.loads(a.snapshot.read_bytes())
    matches = data['matches']; total = collections.Counter(); rows = []; inventories = []
    check(len({m['id'] for m in matches}) == len(matches), 'duplicate match ID')
    for m in matches:
        mid = m['id']; prev = None
        check(m['status'] == 'complete', f'{mid}: expected completed match')
        check(m['player_count'] == 2 and {x['state'] for x in m['players']} == {1,2}, f'{mid}: unsupported player layout')
        inventories.append(dict(match_id=mid, preset=m['preset'], status=m['status'], completion_reason=m['completion_reason'], rounds=len(m['history'])))
        for i, r in enumerate(m['history'],1):
            label=f'{mid} round {i}'
            w,h=r['width'],r['height']; before=r['board_before']; seeded=r['board_seeded']; after=r['board_after']
            check(i==r['round'] and w==m['width'] and h==m['height'], label+' round or dimension mismatch')
            for board in (before,seeded,after):
                check(len(board)==w*h and set(board)<= {0,1,2,3}, label+' invalid board')
            check(before==(prev if prev is not None else [0]*(w*h)),label+' continuity mismatch')
            sets={}
            hashes={}
            for color in ('red','blue'):
                placements=r[color+'_placements']; nonce=r['reveal_nonces'][color]; expected=r['commitments'][color]
                check(isinstance(nonce,str) and bool(nonce) and isinstance(expected,str) and len(expected)==64,label+' missing commitment or nonce')
                pts=set(map(tuple,placements)); sets[color]=pts
                check(len(pts)==len(placements)<=r['seed_budget'],label+' duplicate or excess placements')
                check(all(0<=x<w and 0<=y<h and before[y*w+x]==0 for x,y in pts),label+' invalid placement')
                computed=commitment(mid,i,placements,nonce)
                check(computed==expected,label+' '+color+' commitment mismatch'); hashes[color]=computed
                total['commitments']+=1
            b=before[:]
            for x,y in sets['red']|sets['blue']:
                b[y*w+x]=3 if (x,y) in sets['red']&sets['blue'] else 1 if (x,y) in sets['red'] else 2
            check(b==seeded,label+' seeded board mismatch'); total['seeded_boards']+=1
            check(len(r['trajectory'])==r['generations'],label+' trajectory length mismatch')
            for t,expected in enumerate(r['trajectory'],1):
                b=tick(b,w,h)
                check(expected==dict(tick=t,**scores(b)),label+f' tick {t} mismatch')
                total['generations']+=1
            check(b==after and scores(b)==r['board_score'],label+' final board or population mismatch')
            total['rounds']+=1; prev=b
            rows.append(dict(match_id=mid,round=i,preset=m['preset'],generations=r['generations'],red_commitment=hashes['red'],blue_commitment=hashes['blue'],seeded_board='PASS',trajectory='PASS',final_board='PASS',commitments='PASS'))
        if prev is not None:
            check(m['board']==prev,f'{mid}: terminal board mismatch')
            total['terminal_boards']+=1
    a.output.mkdir(parents=True,exist_ok=True)
    for name,records in [('rounds.csv',rows),('matches.csv',inventories)]:
        with (a.output/name).open('w',encoding='utf-8',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(records[0])); writer.writeheader(); writer.writerows(records)
    result=dict(snapshot_sha256=digest(a.snapshot.read_bytes()),reported_external=data['external'],matches=len(matches),completion_reasons=dict(sorted(collections.Counter(m['completion_reason'] for m in matches).items())),**total,status='PASS')
    rendered=json.dumps(result,indent=2)+'\n'; (a.output/'results.json').write_text(rendered); print(rendered,end='')

if __name__=='__main__':
    main()
