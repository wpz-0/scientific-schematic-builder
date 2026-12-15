"""Small deterministic orthogonal pathway renderer. All coordinates in CSS px."""
import math, re, unicodedata as ud, xml.etree.ElementTree as X
from itertools import pairwise
from collections import Counter

INK='#19334a'
BLUE='#22659a'
TEAL='#117869'
RED='#b43b33'
VIOLET='#754b99'
MUTED='#546678'
# Meaning, end, stroke, dash, glyph
KEY={
'increase':('Measured increase','arrow',BLUE,'','↑'),
'decrease':('Measured decrease','arrow',BLUE,'','↓'),
'process':('Next step','arrow',INK,'',''),
'cause':('Causal effect','arrow',VIOLET,'',''),
'activate':('Activation','arrow',TEAL,'',''),
'inhibit':('Inhibition','bar',RED,'',''),
'bind':('Binding','none',BLUE,'',''),
'associate':('Association','none',MUTED,'3 4',''),
'unknown':('Direction unresolved','none',MUTED,'6 5','?'),
'regulate':('Regulation (sign unknown)','open',INK,'','±'),
'recruit':('Recruitment','open',BLUE,'7 4','R'),
'phosphorylate':('Phosphorylation','arrow',VIOLET,'','P'),
'ubiquitinate':('Ubiquitination','arrow',VIOLET,'','Ub'),
'modify':('Modification','open',VIOLET,'','M'),
'transport':('Translocation','open',BLUE,'','T'),
'express':('Expression','arrow',INK,'3 4','Tx'),
'convert':('Conversion','arrow',BLUE,'','C'),
'flow':('Directed step','open',INK,'',''),
'reversible':('Reversible','both',BLUE,'','')}
KINDS={'step':'#dceef2','sample':'#f7ebcc','readout':'#eee5f5','condition':'#fbe4db','gene':'#fff1ce','protein':'#deeffb','complex':'#e8e1f7','receptor':'#ccefe9','cell':'#ffe6dd','rna':'#edf5d8','other':'#edf1f5','family':'#e6e5f4','metabolite':'#d6f2dd'}
def el(g,tag,**attrs):
    return X.SubElement(g,tag,{k.replace('_','-'):str(v) for k,v in attrs.items() if v!=''})
def group(g,id,**kw):
    return el(g,'g',id=id,**kw)
def box(g,x,y,w,h,fill='white',radius=0,**kw):
    return el(g,'rect',x=x,y=y,width=w,height=h,rx=radius,fill=fill,**kw)
def width(s):
    return sum(1 if ud.east_asian_width(c) in 'WF' else .38 if c in " il.:,|'" else .87 if c in 'MW@%' else .65 for c in s)
def text(g,x,y,s,size=16,anchor='middle',color=INK,bold=400,limit=0,**kw):
    s=str(s)
    if limit: size=min(size,round(limit/max(1,width(s)),1))
    t=el(g,'text',x=x,y=y+size*.34,fill=color,font_size=size,text_anchor=anchor,font_weight=bold,**kw)
    t.text=s
    return t
def line(g,a,b,c=INK,sw=2,dash=''):
    el(g,'line',x1=a[0],y1=a[1],x2=b[0],y2=b[1],stroke=c,stroke_width=sw,stroke_dasharray=dash)
def canvas(w,h,s):
    root=X.Element('svg',xmlns='http://www.w3.org/2000/svg',width=str(w),height=str(h),viewBox=f'0 0 {w} {h}')
    root.set('font-family',s.get('font','Arial, Liberation Sans, Noto Sans CJK SC, DejaVu Sans, sans-serif'))
    el(root,'title').text=s['title']
    el(root,'desc').text=s.get('caption','')
    box(root,0,0,w,h)
    text(root,32,35,s['title'],25,'start',bold=700,limit=w-66)
    text(root,33,68,s.get('subtitle',''),15,'start',MUTED,limit=w-66)
    return root

def symbol(g,pts,kind,label='',uncertain=False):
    _,head,c,dash,mark=KEY[kind]
    if uncertain:dash='8 5'
    sw=3.3 if kind=='transport' else 2.6
    el(g,'polyline',points=' '.join(f'{x},{y}' for x,y in pts),stroke=c,stroke_width=sw,stroke_dasharray=dash,fill='none',stroke_linejoin='round')
    def end(a,b,style):
        x,y=b
        l=math.dist(a,b)
        dx,dy=(x-a[0])/l,(y-a[1])/l
        def off(d,v):return (x-d*dx-dy*v,y-d*dy+dx*v)
        if style=='bar': line(g,off(1,-9),off(1,9),c,4)
        elif style=='open':
            for v in [-7,7]:line(g,off(10,v),b,c,2.7)
        elif style in ('arrow','both'):
            el(g,'polygon',points=' '.join(f'{i},{j}' for i,j in [off(13,-7),b,off(13,7)]),fill=c)
    end(pts[-2],pts[-1],head)
    if head=='both':end(pts[1],pts[0],head)
    tag=' '.join(x for x in [mark,label,'?' if uncertain else ''] if x)
    if tag:
        a,b=max(pairwise(pts),key=lambda p:math.dist(*p)+(24 if p[0][1]==p[1][1] else 0))
        x,y=(a[0]+b[0])/2,(a[1]+b[1])/2
        w=min(100,14+width(tag)*14,math.dist(a,b)-30 if a[1]==b[1] else 82)
        w=max(21,w)
        box(g,x-w/2,y-11,w,22,'white',6,stroke=c)
        text(g,x,y,tag,14,color=c,bold=700,limit=w-6)

def segment_hit(a,b,x,y,pad=8):
    return min(a[0],b[0])<x+94+pad and max(a[0],b[0])>x-94-pad and min(a[1],b[1])<y+36+pad and max(a[1],b[1])>y-36-pad
def relation(a,b,c,d):
    if a[0]==b[0] and c[0]==d[0] or a[1]==b[1] and c[1]==d[1]:
        i=int(a[0]==b[0])
        if abs(a[1-i]-c[1-i])>7:return 0
        return 90 if min(max(a[i],b[i]),max(c[i],d[i]))>max(min(a[i],b[i]),min(c[i],d[i])) else 0
    if a[1]!=b[1]: a,b,c,d=c,d,a,b
    return int(min(c[1],d[1])<=a[1]<=max(c[1],d[1]) and min(a[0],b[0])<=c[0]<=max(a[0],b[0]))
def route(u,v,xy,used,ix):
    x,y=xy[u]; X1,Y=xy[v]
    if u==v:
        return [(x+94,y),(x+132,y),(x+132,y-62),(x+38,y-62),(x+38,y-40)]
    candidates=[]
    if x==X1 or y==Y:candidates.append([(x,y),(X1,Y)])
    else:
        candidates.extend([[(x,y),(X1,y),(X1,Y)],[(x,y),(x,Y),(X1,Y)]])
    for sign in [-1,1]:
        for offset in [0,16,-16,28]:
            for mid in {y+sign*(83+offset),Y+sign*(83+offset)}:
                if x!=X1:candidates.append([(x,y),(x,mid),(X1,mid),(X1,Y)])
            for mid in {x+sign*(146+offset),X1+sign*(146+offset)}:
                if y!=Y:candidates.append([(x,y),(mid,y),(mid,Y),(X1,Y)])
    # Long returns can escape via a shared outer rail.
    for rail in (min(p[1] for p in xy.values())-102,max(p[1] for p in xy.values())+102):
        for d in [-1,1]:
            for e in [-1,1]:
                m,n=x+d*138,X1+e*138
                if m!=n:candidates.append([(x,y),(m,y),(m,rail),(n,rail),(n,Y),(X1,Y)])
    def score(p):
        seg=list(pairwise(p))
        hit=sum(segment_hit(a,b,*pt) for a,b in seg for k,pt in xy.items() if k not in (u,v))
        turns=len(seg)-1
        cost=sum(math.dist(a,b) for a,b in seg)
        if any(segment_hit(a,b,x,y) for a,b in seg[1:]) or any(segment_hit(a,b,X1,Y) for a,b in seg[:-1]):hit+=1
        return hit*1000000+cost+turns*68+sum(relation(a,b,c,d)*110 for a,b in seg for c,d in used)
    pts=min(candidates,key=score)
    for i,j in [(0,1),(-1,-2)]:
        a,b=pts[i],pts[j]
        dx,dy=b[0]-a[0],b[1]-a[1]
        pts[i]=(a[0]+int(math.copysign(98,dx)) if dx else a[0],a[1]+int(math.copysign(40,dy)) if dy else a[1])
    return pts

def render(s,issues):
    nodes,edges=s['nodes'],s.get('edges',[])
    pos={}; bands=s.get('bands',[])
    track=Counter()
    for n in nodes:
        r=int(n['row']) if 'row' in n else bands.index(n['band']) if bands else 0
        col=int(n.get('col',track[r]))
        track[r]=max(track[r],col+1)
        if min(r,col)<0 or max(r,col)>60 or bands and r>=len(bands):raise ValueError('invalid row/col')
        if bands and n.get('band',bands[r])!=bands[r]:issues.append('check compartment '+n['id'])
        pos[n['id']]=(col,r)
    if len(set(pos.values()))!=len(nodes):raise ValueError('duplicate row/col or node ID')
    ox=332 if bands else 200
    xy={k:(ox+308*c,214+206*r) for k,(c,r) in pos.items()}
    w=max(890,max(x for x,y in xy.values())+201)
    base=214+206*max(len(bands)-1,max(r for c,r in pos.values()))+134
    kinds=list(dict.fromkeys(e['type'] for e in edges))
    for n in nodes:n.setdefault('kind','other')
    types=list(dict.fromkeys(n['kind'] for n in nodes))
    scale=s.get('scale')
    cols=(w-44)//300
    if scale:
        lo,hi=scale['domain']
        if not lo<hi:raise ValueError('check scale domain')
    keys=kinds+types+(['uncertain'] if any(e.get('uncertain') for e in edges) else [])
    h=base+66+40*math.ceil(len(keys)/cols)+(52 if scale else 0)
    root=canvas(w,h,s)
    bg=group(root,'compartments')
    for i,name in enumerate(bands):
        bg=group(root.find("./g[@id='compartments']"),'band-'+str(i))
        y=214+i*206
        box(bg,18,y-101,w-36,202,['#f1f6fa','#f5f9f6'][i%2],10)
        if i in s.get('membranes',[]):
            box(bg,18,y-19,w-36,38,'#d5e8ea')
            for d in [-19,19]:line(bg,(18,y+d),(w-18,y+d),'#8cb9c0')
        text(bg,34,y-72,name,15,'start',MUTED,700,limit=190)
    links=group(root,'relations')
    used=[]; routes={}; cross=[]
    for j,e in enumerate(sorted(edges,key=lambda e:math.dist(xy[e['from']],xy[e['to']]))):
        u,v=e['from'],e['to']
        kind=e['type']
        if kind in ('unknown','associate','bind') and e.get('directed'):issues.append('undirected relation '+e['id'])
        pts=e.get('points') or route(u,v,xy,used,j)
        for endpoint,k in [(pts[0],u),(pts[-1],v)]:
            dx,dy=[abs(a-b) for a,b in zip(endpoint,xy[k])]
            if not (94<=dx<=104 and dy<=36 or 36<=dy<=46 and dx<=94):issues.append('detached endpoint '+e['id'])
        if any(not (4<x<w-4 and 84<y<base-4) for x,y in pts):issues.append('route outside graph '+e['id'])
        if any((a[0]!=b[0] and a[1]!=b[1]) or a==b for a,b in pairwise(pts)):raise ValueError('need distinct orthogonal points')
        hits={k for a,b in pairwise(pts) for k,p in xy.items() if k not in (u,v) and segment_hit(a,b,*p,0)}
        if hits: issues.append(e['id']+' intersects '+str(sorted(hits)))
        if any(relation(a,b,c,d)>1 for a,b in pairwise(pts) for c,d in used):issues.append('shared line: '+e['id'])
        if any(relation(a,b,c,d)==1 for a,b in pairwise(pts) for c,d in used):cross.append(e['id'])
        used.extend(pairwise(pts))
        routes[e['id']]=pts
        g=group(links,e['id'],data_from=u,data_to=v,data_relation=kind,data_refs=e.get('refs'))
        el(g,'title').text=e.get('note',kind)
        symbol(g,pts,kind,e.get('label',''),e.get('uncertain'))
    def swatch(t):
        return '#%02x%02x%02x'%tuple(round(a+(b-a)*t) for a,b in zip((234,242,250),(15,87,150)))
    objects=group(root,'entities')
    for n in nodes:
        k=n['kind']; x,y=xy[n['id']]
        g=group(objects,n['id'],data_kind=k,data_refs=n.get('refs'))
        el(g,'title').text=n.get('note',n['label'])
        box(g,x-94,y-36,188,72,KINDS[k],6 if k=='gene' else 21,stroke=INK,stroke_width=1.6)
        if k=='complex':box(g,x-89,y-31,178,62,'none',18,stroke=VIOLET)
        label=n['label']; sub=n.get('sub','')
        if 'value' in n:
            if not scale: raise ValueError('value requires scale')
            v=n['value']
            if v is not None and not lo<=v<=hi:raise ValueError('value outside domain '+n['id'])
            fill='#999999' if v is None else swatch((v-lo)/(hi-lo))
            box(g,x-69,y+24,138,6,fill,3)
            sub=(sub+'  '+('NA' if v is None else str(v))).strip()
        text(g,x,y-10 if sub else y,label,19,bold=700,limit=163,font_style='italic' if k=='gene' else 'normal')
        if sub:text(g,x,y+11,sub,14,limit=160)
    legend=group(root,'legend')
    line(legend,(32,base),(w-32,base),'#c0ced8',1)
    text(legend,34,base+23,s.get('legend_title','Reading key'),16,'start',bold=700)
    for i,k in enumerate(keys):
        x=34+i%cols*((w-44)//cols); y=base+59+i//cols*40
        if k in KEY:
            symbol(legend,[(x,y),(x+78,y)],k)
            label=KEY[k][0]
        elif k=='uncertain':
            line(legend,(x,y),(x+78,y),INK,2.5,'8 5');box(legend,x+28,y-10,22,20,'white');text(legend,x+39,y,'?',16,bold=700);label='Tentative claim'
        else:
            box(legend,x+13,y-11,50,22,KINDS[k],3 if k=='gene' else 10,stroke=INK)
            if k=='complex':box(legend,x+17,y-7,42,14,'none',7,stroke=VIOLET)
            label=k.capitalize()
        text(legend,x+92,y,s.get('names',{}).get(k,label),15,'start',limit=197,font_style='italic' if k=='gene' else 'normal')
    if scale:
        for i in range(80):box(legend,36+i*3,h-40,3.1,9,swatch(i/79))
        text(legend,36,h-17,lo,13,'start')
        text(legend,276,h-17,hi,13,'end')
        text(legend,298,h-34,scale['label']+'  /  gray = NA',15,'start',limit=w-330)
    return root,dict(centers=xy,routes=routes,inspect_crossings=cross,legend=keys,scale=scale)

def write(root,f,issues):
    ids=[g.get('id') for g in root.iter() if g.get('id')]
    if len(ids)!=len(set(ids)):raise ValueError('duplicate SVG IDs')
    tiny=[t.text for t in root.iter('text') if float(t.get('font-size'))<12]
    if tiny:issues.append('shorten labels below 12 px: '+str(tiny))
    X.ElementTree(root).write(f,encoding='utf-8',xml_declaration=True)
