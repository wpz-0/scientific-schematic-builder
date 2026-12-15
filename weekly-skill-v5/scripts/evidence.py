"""Index actual files. Page numbers are physical, one based."""
import json, hashlib, subprocess, re, unicodedata, shutil, csv, io
from pathlib import Path

def sha(f):
    return hashlib.sha256(Path(f).read_bytes()).hexdigest()

def read(f):
    return json.loads(Path(f).read_text('utf-8-sig'))

def save(f,d):
    Path(f).write_text(json.dumps(d,ensure_ascii=False,indent=2,allow_nan=False)+'\n','utf8')

def pages(f):
    ext=f.suffix.lower()
    if ext=='.pdf':
        try:
            import fitz
            with fitz.open(f) as doc:
                return [p.get_text(sort=True) for p in doc]
        except Exception:
            if not shutil.which('pdftotext'): raise
            return subprocess.check_output(['pdftotext','-layout',str(f),'-']).decode('utf8').rstrip('\f').split('\f')
    if ext in ('.txt','.md','.tsv','.csv','.svg','.json','.jsonl','.xml','.yaml','.tex','.html'):
        return [f.read_text('utf-8-sig')]
    if ext=='.docx':
        import zipfile,xml.etree.ElementTree as ET
        with zipfile.ZipFile(f) as z:
            return [''.join(ET.fromstring(z.read('word/document.xml')).itertext())]
    return []

def index(root,out):
    out.mkdir(exist_ok=True,parents=True)
    index=[]
    for i,f in enumerate(sorted(root.rglob('*'))):
        if not f.is_file() or out.resolve() in f.resolve().parents: continue
        row={'file':f.relative_to(root).as_posix(),'sha256':sha(f),'bytes':f.stat().st_size}
        try:
            pp=pages(f)
            row.update(pages=len(pp),text_file=f'{i}.txt',inspect_visually=[n for n,p in enumerate(pp,1) if len(p.strip())<50])
            (out/f'{i}.txt').write_text('\n'.join(f'\n--- page {n} ---\n{p}' for n,p in enumerate(pp,1)),'utf8')
        except Exception as ex: row['read_error']=str(ex)
        index.append(row)
    save(out/'index.json',index)
    print(json.dumps(index,ensure_ascii=False))
    if (root/'case.json').exists():
        case=read(root/'case.json')
        print('case_id',case.get('case_id'),'output_contract',json.dumps(case.get('output_contract'),ensure_ascii=False))

def norm(s):
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',s).replace('\xad',''))

def verify(spec,root,issues):
    cache={}
    refs=spec.get('refs',{})
    items=spec.get('groups',[])+spec.get('nodes',[])+spec.get('edges',[])+spec.get('changes',[])+spec.get('claims',[])
    if spec.get('chart'): items=items+[spec['chart']]
    for panel in spec.get('panels',[]):
        items+=panel.get('nodes',[])+panel.get('edges',[])+panel.get('groups',[])
        if 'chart' in panel:items.append(panel['chart'])
    for obj in items:
        ids=obj.get('refs',[])
        if isinstance(ids,str): ids=[ids]
        if not ids or any(k not in refs for k in ids):
            issues.append('missing evidence for '+str(obj.get('id',obj.get('file','change'))))
    for key,r in refs.items():
        r.pop('matched_pages',None)
        try:
            f=(root/r['file']).resolve()
            if f not in cache: cache[f]=(sha(f),pages(f))
            r['sha256'],pp=cache[f]
            if not r.get('loc') and not r.get('page'): raise ValueError('give loc or page')
            if 'cell' in r:
                cell=r['cell']
                with f.open(encoding='utf-8-sig',newline='') as handle:
                    rows=list(csv.DictReader(handle,delimiter='\t' if f.suffix.lower()=='.tsv' else ','))
                record=int(cell['record'])
                if not 1<=record<=len(rows):raise ValueError('invalid record')
                value=rows[record-1][cell['column']]
                r['raw_value']=value
                node=next(n for n in items if n.get('id')==cell['node'])
                if key not in ([node['refs']] if isinstance(node['refs'],str) else node['refs']):
                    raise ValueError('cell reference missing on node')
                actual=None if value.strip() in ('','NA','N/A') else float(value)
                if 'value' in node and node['value']!=actual:raise ValueError('value contradicts source cell')
                node['value']=actual
                r['check']='mapped directly from source record'
                continue
            if 'page' in r and pp:
                n=int(r['page'])
                if not 1<=n<=len(pp): raise ValueError('invalid page')
                pp=[pp[n-1]]
            if r.get('visual'):
                r['check']='visual observation only, inspect panel'
                if not r.get('observation'): raise ValueError('describe visible feature')
            elif r.get('quote') and norm(r['quote']):
                hits=[i for i,p in enumerate(pp,1) if norm(r['quote']) in norm(p)]
                if not hits: raise ValueError('quote not found in extracted text')
                r['check']='text matched (meaning requires review)'
                r['matched_pages']=[r['page']] if 'page' in r else hits
            elif r.get('data') and pp:
                r['check']='file hash only, see data table'
            else: raise ValueError('missing quote or observation')
        except Exception as ex:
            r['check']=str(ex)
            issues.append(f'evidence {key}: {ex}')
    return refs

def patch(src,changes,output):
    """Exact substitutions, original bytes preserved outside spans."""
    import xml.etree.ElementTree as ET
    raw=src.read_bytes()
    ET.fromstring(raw)
    from scoped import bounds
    regions=bounds(raw)
    spans=[]
    for c in changes:
        a,b=c['old'].encode(),c['new'].encode()
        scope=c.get('scope')
        if scope and scope not in regions:raise ValueError('no such SVG id '+scope)
        lo,hi=regions[scope] if scope else (0,len(raw))
        if not a or raw.count(a,lo,hi)!=1 or a==b: raise ValueError('need one unique changed fragment: '+c['id'])
        start=raw.index(a,lo,hi)
        spans.append((start,start+len(a),b,c))
    buf=bytearray()
    end=0
    for start,stop,b,c in sorted(spans,key=lambda x:x[0]):
        if start<end: raise ValueError('overlapping patches')
        c['byte_range']=[start,stop]
        buf+=raw[end:start]+b
        end=stop
    buf+=raw[end:]
    ET.fromstring(bytes(buf))
    output.write_bytes(buf)
    return {'original_sha256':sha(src),'edited_sha256':sha(output),'retained_bytes':len(raw)-sum(b-a for a,b,_,_ in spans),'patches':changes}
