"""One case, one build. Run outside the read-only skill. Python >=3.10."""
import argparse,sys,shutil,re,os,math,traceback,subprocess
from pathlib import Path
import xml.etree.ElementTree as ET
from evidence import read,save,index,verify,patch,sha
from diagram import render,write,canvas,el,group,KEY
from chart import chart
from export import export

def graph(p,root,issues):
    if 'chart' in p:
        if p.get('nodes'):raise ValueError('split diagram and chart into panels')
        return chart(p,root,issues)
    if 'groups' in p:p['bands']=[g['label'] for g in p['groups']]
    if p.get('bands') and not p.get('groups'):issues.append('add groups with refs for bands')
    ids=[n['id'] for n in p['nodes']]
    seen={}
    for e in p.get('edges',[]):
        a,b,t=e['from'],e['to'],e['type']
        if a not in ids or b not in ids:raise ValueError('unknown endpoint '+e['id'])
        k=(a,b,e.get('condition',''))
        if {seen.get(k),t} in ({'activate','inhibit'},{'increase','decrease'}):
            issues.append('opposed signs in same context '+e['id'])
        seen[k]=t
        if e.get('condition') and not e.get('label') and not p.get('subtitle'):issues.append('show condition '+e['id'])
    return render(p,issues)

def assemble(s,root,issues):
    if not s.get('panels'):return graph(s,root,issues)
    panels=[]; y=92 if s.get('subtitle') else 56; W=0; maps=[]
    for p in s['panels']:
        p.setdefault('font',s.get('font','DejaVu Sans, sans-serif'))
        art,rec=graph(p,root,issues)
        w,h=map(int,[art.get('width'),art.get('height')])
        W=max(w,W)
        panels.append((art,y,w))
        for obs in rec.get('observations',[]):
            if obs.get('id'):obs['id']=f'p{len(panels)-1}-'+obs['id']
        maps.append({'offset_y':y,'map':rec})
        y+=h+12
    svg=canvas(W,y,s)
    for j,(part,y,w) in enumerate(panels):
        dx=(W-w)/2
        maps[j]['offset_x']=dx
        g=group(svg,f'panel-{j}',transform=f'translate({dx} {y})',font_family=part.get('font-family'))
        keep={x['id'] for x in s['panels'][j].get('nodes',[])+s['panels'][j].get('edges',[])}
        for n in part.iter():
            if n.get('id') and n.get('id') not in keep:n.set('id',f'p{j}-'+n.get('id'))
        g.extend(list(part))
    return svg,maps

def resize(svg,s,issues):
    w,h=map(float,[svg.get('width'),svg.get('height')])
    if 'width_mm' in s or 'width_px' in s or 'height_mm' in s or 'height_px' in s:
        W=float(s['width_mm'])*96/25.4 if 'width_mm' in s else float(s.get('width_px',w))
        H=float(s['height_mm'])*96/25.4 if 'height_mm' in s else float(s.get('height_px',W*h/w))
        if min(W,H)<=0:raise ValueError('invalid canvas')
        svg.set('width',str(round(W,4)));svg.set('height',str(round(H,4)))
        # preserveAspectRatio defaults to meet. Calculate actual physical text size.
        pts=min(float(n.get('font-size')) for n in svg.iter('text') if n.text)*min(W/w,H/h)*.75
        if pts<s.get('min_pt',6.5):issues.append(f'minimum text {pts:.2f} pt, simplify or split panels')
    return svg

def contract(c,d,path=''):
    missing=[]
    if isinstance(c,list):
        for key in c:
            if isinstance(key,dict):key=key.get('name',key.get('field'))
            if isinstance(key,str) and key not in d:missing.append(path+key)
    elif isinstance(c,dict):
        props=c.get('properties',c)
        required=c.get('required',c.get('required_fields',c.get('fields',list(props))))
        if isinstance(required,dict):required=list(required)
        if not isinstance(required,list):return missing
        for k in required:
            if isinstance(k,dict):k=k.get('name',k.get('field'))
            if not k:continue
            if k not in d or d[k] is None or d[k]=='':missing.append(path+k);continue
            t=props.get(k,{})
            if isinstance(t,dict):
                ty={'array':list,'object':dict,'string':str,'number':(float,int),'boolean':bool,'integer':int}.get(str(t.get('type')))
                if ty and not isinstance(d[k],ty):missing.append(path+k+' wrong type')
                if isinstance(d[k],dict) and ('properties' in t or 'required' in t):missing+=contract(t,d[k],path+k+'.')
    return missing

def inspect_svg(f):
    root=ET.parse(f).getroot()
    ids={}
    for node in root.iter():
        name=node.get('id')
        if name:
            if name in ids:raise ValueError('duplicate id '+name)
            ids[name]=node
    dangling=set()
    for node in root.iter():
        for k,v in node.attrib.items():
            for target in re.findall(r'url\(\s*#([^)]*)\)',v)+([v[1:]] if k.endswith('href') and v.startswith('#') else []):
                if target not in ids:dangling.add(target)
    return ids,sorted(dangling)

def build(root,out,spec):
    s=read(spec);case=read(root/'case.json')
    issues=[]; out.mkdir(exist_ok=True,parents=True)
    stem=s.get('stem','figure')
    if not re.fullmatch(r'[\w-]+',stem) or stem=='original':raise ValueError('use a simple stem')
    svg=out/(stem+'.svg')
    for ext in ['.svg','.pdf','.png']:
        f=svg.with_suffix(ext)
        if f.exists() and (root.resolve() in f.resolve().parents or f.is_symlink()):raise ValueError('use separate output')
    if out.resolve()==root.resolve() or (root.resolve() in out.resolve().parents):raise ValueError('use separate output')
    refs=verify(s,root,issues)
    from relations import compare
    checks=compare(s,refs,issues)
    save(out/'relations.json',checks)
    result={'case_id':case['case_id'],'status':'partial','sources':refs,'uncertainty':s.get('uncertainty',[]),
            'change_records':s.get('changes',[]),'human_confirmation':s.get('human_confirmation','pending'),
            'main_result':s.get('conclusion',''),'version':s.get('version',1)}
    result.update(s.get('result',{}))
    if result['case_id']!=case['case_id']:raise ValueError('case_id mismatch')
    final=s.get('status',result.get('status','partial'))
    result['status']='partial'
    save(out/'result.json',result)
    save(out/'recipe.json',read(spec))
    changes=s.get('changes',[])
    if 'edit' in s:
        src=root/s['edit']
        if not changes:raise ValueError('no changes specified')
        if sha(src)==s.get('expected_sha256',sha(src)):
            original=out/'original.svg'
            shutil.copyfile(src,original)
        else:raise ValueError('wrong edit source revision')
        before,_=inspect_svg(src)
        mapping=patch(src,changes,svg)
        after,_=inspect_svg(svg)
        stable=[k for k in before if k in after and ET.tostring(before[k])==ET.tostring(after[k])]
        mapping.update(unchanged_subtrees=stable,modified_or_removed=sorted(set(before)-set(stable)),added_ids=sorted(set(after)-set(before)))
        if s.get('protect') and set(s['protect'])-set(stable):issues.append('protected subtree changed or absent')
        if s.get('preview_original') or 'edit_regions' in s:mapping['original_report']=export(original,s.get('dpi',300),issues)
    elif 'custom' in s:
        src=spec.parent/s['custom']
        shutil.copyfile(src,svg)
        mapping=s.get('mapping',{})
        if not s.get('claims'):issues.append('map custom SVG ids to claims')
    else:
        art,mapping=assemble(s,root,issues)
        write(resize(art,s,issues),svg,issues)
    ids,dangling=inspect_svg(svg)
    for unit in mapping if isinstance(mapping,list) else [mapping]:
        for obs in unit.get('map',unit).get('observations',[]):
            if obs.get('id') and obs['id'] not in ids:issues.append('unmapped observation '+obs['id'])
    if dangling:issues.append('dangling references '+str(dangling))
    objects=[]
    for i,p in enumerate(s.get('panels') or [s]):
        for j,g in enumerate(p.get('groups',[])):
            objects.append(dict(g,id=('p%d-'%i if s.get('panels') else '')+'band-'+str(j)))
        objects+=p.get('nodes',[])+p.get('edges',[])
        if 'chart' in p:objects.append(dict(p['chart'],id=('p%d-'%i if s.get('panels') else '')+'axes'))
    objects+=s.get('claims',[])
    for item in objects:
        if item['id'] not in ids:issues.append('unmapped SVG id '+item['id'])
    record={'relationship_review':checks,'input_sha256':sha(root/'case.json'),'objects':objects,'refs':refs,'mapping':mapping,
            'changes':changes,'review':s.get('review',{}),'version':result['version']}
    save(out/'evidence.json',record)
    report=export(svg,int(s.get('dpi',300)),issues)
    if report.get('manual_review_required') and not (isinstance(s.get('review'),dict) and s['review'].get('fallback_check')):
        issues.append('inspect fallback dimensions, fonts and styling and document review.fallback_check')
    actual=[p.name for p in [svg.with_suffix('.png'),svg.with_suffix('.pdf')] if p.exists() and report.get(p.suffix[1:]+'_sha256')==sha(p)]
    if 'edit' in s and 'edit_regions' in s:
        from scoped import pixel_check
        if mapping['original_report'].get('png_sha256') and svg.with_suffix('.png').name in actual:
            mapping['pixel_diff']=pixel_check(original.with_suffix('.png'),svg.with_suffix('.png'),s['edit_regions'],issues)
            save(out/'evidence.json',record)
        else:issues.append('cannot compare two renders')
    if len(actual)!=2:issues.append('missing export')
    if not result['main_result']:issues.append('give the scientific conclusion')
    if not s.get('review'):issues.append('perform source and visual review')
    if not refs:issues.append('no evidence')
    if s.get('required_font'):
        key=re.sub('[^a-z0-9]','',s['required_font'].lower())
        if not key or not any(key in re.sub('[^a-z0-9]','',f.lower()) for f in report.get('pdf_fonts',[])):issues.append('required font not confirmed in PDF')
    if 'pixels' in report:
        for i,k in enumerate(['width','height']):
            size=report['pixels'][i]
            for suffix,factor in [('_px',96),('_mm',25.4)]:
                if k+suffix in s and abs(size-s[k+suffix]*s.get('dpi',300)/factor)>2:issues.append('check '+k+suffix)
    if s.get('target_pixels') and report.get('pixels')!=s['target_pixels']:issues.append('pixel dimensions do not match target')
    if not changes:issues.append('record creation or changes')
    for k,v in dict(editable_source=svg.name,exports=actual,evidence='evidence.json',export_checks='audit.json',data_mapping=mapping).items():
        result.setdefault(k,v)
    missing=contract(case.get('output_contract'),result)
    if missing:issues.append('review contract fields: '+str(missing))
    if not issues:result['status']=final
    if issues:result['limitations']=issues
    save(out/'audit.json',dict(export=report,issues=issues,review=s.get('review',{}),artifacts=actual+[svg.name],
                              contract_attention=missing,contract=case.get('output_contract')))
    save(out/'result.json',result)
    print(result['status'],out,report.get('engine'),report.get('pixels'),issues)

def audit(root,out):
    r=read(out/'result.json'); case=read(root/'case.json'); a=read(out/'audit.json')
    errs=a['issues'][:]
    if case['case_id']!=r.get('case_id'):errs.append('case_id mismatch')
    errs+=contract(case.get('output_contract'),r)
    ev=read(out/'evidence.json')
    if sha(root/'case.json')!=ev['input_sha256']:errs.append('case changed')
    for k,e in ev['refs'].items():
        if not (root/e['file']).is_file() or sha(root/e['file'])!=e.get('sha256'):errs.append('source changed '+k)
    for name in a['artifacts']:
        f=out/name
        if not f.is_file() or sha(f)!=a['export'].get(f.suffix[1:]+'_sha256'):errs.append('file changed '+name)
    for panel in ev['mapping'] if isinstance(ev['mapping'],list) else [ev['mapping']]:
        m=panel.get('map',panel)
        if 'observations' in m and sha(root/m['file'])!=m['sha256']:errs.append('data changed')
    if errs:raise ValueError(errs)
    print('Artifact hashes and checked fields match. Verify science, remaining contract and rendered appearance independently.')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['inspect','build','audit'])
    for name,path in [('input','/input'),('spec','/app/work/spec.json'),('out','/app/output'),('index','/app/work/index')]:
        parser.add_argument('--'+name,type=Path,default=Path(path))
    a=parser.parse_args()
    if a.action=='inspect':index(a.input,a.index)
    elif a.action=='audit':audit(a.input,a.out)
    else:
        try:build(a.input,a.out,a.spec)
        except Exception as e:
            a.out.mkdir(parents=True,exist_ok=True)
            try:cid=read(a.input/'case.json')['case_id']
            except Exception:cid=None
            reason='missing_material' if isinstance(e,FileNotFoundError) else 'execution_failure'
            save(a.out/'result.json',dict(case_id=cid,status='partial',reason=reason,uncertainty=[str(e)]))
            raise
