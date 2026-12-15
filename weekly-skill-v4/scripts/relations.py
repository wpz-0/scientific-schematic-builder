"""Conservative evidence checks. Recognize explicit clauses, leave complex prose to review."""
import re,unicodedata
from evidence import save

def norm(s):
    return re.sub(r'\s+',' ',unicodedata.normalize('NFKC',s).replace('\xad','')).strip()

RULES={
 'activate':('activates?|stimulates?|激活','activated|stimulated'),
 'inhibit':('inhibits?|suppresses?|抑制','inhibited|suppressed'),
 'increase':('increases?|升高|增加','increased'),
 'decrease':('decreases?|降低|减少','decreased'),
 'bind':('binds? to|结合','bound'),
 'associate':('is associated with|相关于','associated'),
 'process':('precedes?|先于','preceded'),
 'phosphorylate':('phosphorylates?|磷酸化','phosphorylated')}
MOD=r"(?P<mod>(?:(?:may|might|can|could|possibly|did|does|not|directly|indirectly|possibly|potentially|没有|未|不|可能|直接|间接)\s*)*)"
def clauses(a,b,quote):
    for sign,(verb,passive) in RULES.items():
        for x,y,rev in [(a,b,False),(b,a,True)]:
            for left,right in [(x,y),(y,x)]:
                if left==x:
                    op=MOD+r'(?:'+verb+r')'
                else:
                    op=r'(?:(?:is|was|were|are|be)\s+|被)'+MOD+r'(?:'+passive+r')\s+by'
                pat=r'(?<![a-zA-Z0-9_-])'+re.escape(left)+r'\s*'+op+r'\s*'+re.escape(right)+r'(?![a-zA-Z0-9_-])'
                for m in re.finditer(pat,quote,re.I):
                    prefix=quote[max(0,m.start()-36):m.start()]
                    mods=m['mod'].lower()
                    if re.search(r'not|未|没有|不',mods): state='negated'
                    elif re.search(r'may|might|could|can|possibl|potential|可能',mods): state='tentative'
                    elif re.search(r'\b(?:whether|unlikely|no evidence|hypothesi[sz]e|if|not)\b|尚无|假设|如果',prefix,re.I):state='review'
                    else:state='explicit'
                    yield dict(span=m.group(),direction='reverse' if rev else 'forward',kind=sign,state=state)

def compare(spec,refs,issues):
    report=[]
    for p in spec.get('panels') or [spec]:
        ns={n['id']:n for n in p.get('nodes',[])}
        for e in p.get('edges',[]):
            a,b=ns[e['from']],ns[e['to']]
            row={'edge':e['id'],'checks':[],'flags':[]}
            report.append(row)
            keys=e.get('refs',[])
            for k in ([keys] if isinstance(keys,str) else keys):
                source=refs.get(k,{})
                if not source.get('matched_pages'):continue
                q=norm(source['quote'])
                for x in [a['label'],*a.get('aliases',[])]:
                    for y in [b['label'],*b.get('aliases',[])]:
                        if not norm(x) or not norm(y) or norm(x).casefold()==norm(y).casefold():continue
                        for hit in clauses(norm(x),norm(y),q):
                            item=dict(hit,ref=k,pages=source['matched_pages'])
                            if item not in row['checks']:row['checks'].append(item)
            for hit in row['checks']:
                if hit['state'] in ('negated','review'):row['flags'].append('check scope or negation')
                if hit['state']=='tentative' and not e.get('uncertain'):row['flags'].append('show uncertainty')
                if hit['direction']=='reverse' and hit['kind'] not in ('bind','associate'):row['flags'].append('reverse direction')
                if hit['kind']!=e['type']:row['flags'].append('relation mismatch')
            row['flags']=sorted(set(row['flags']))
            row['assessment']='review conflict' if row['flags'] else 'explicit clause candidate' if row['checks'] else 'manual interpretation needed'
            if row['flags']:issues.append(e['id']+': '+', '.join(row['flags']))
            if spec.get('strict_clauses') and not row['checks'] and not e.get('interpretation'):
                issues.append('provide source reasoning for '+e['id'])
    return report

if __name__=='__main__':
    from evidence import read,verify
    from pathlib import Path
    import sys
    s=read(sys.argv[1]);problems=[]
    refs=verify(s,Path(sys.argv[2]),problems)
    report=compare(s,refs,problems)
    print(report,problems)
    assert not problems
    edge=s['panels'][0]['edges'][0]
    edge.update({'from':'y','to':'x'})
    assert 'reverse direction' in compare(s,refs,[])[0]['flags']
    assert next(clauses('X','Y','Y is inhibited by X'))['direction']=='forward'
    assert next(clauses('甲','乙','甲可能激活乙'))['state']=='tentative'
    assert next(clauses('X','Y','X does not activate Y'))['state']=='negated'
    assert not list(clauses('X','Y','AX activates Y'))
    print('PASS explicit, reverse, passive, Chinese, negated, boundary')
