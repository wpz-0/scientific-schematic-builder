"""Direct CSV/TSV observations, no implicit aggregation."""
from diagram import *
from evidence import sha
import csv

def chart(s,root,issues):
    c=s['chart']; path=root/c['file']; kind=c['kind']
    if kind not in ('bar','line','scatter'):raise ValueError('choose bar, line, scatter or build custom SVG')
    with path.open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f,delimiter=c.get('delimiter','\t' if path.suffix.lower()=='.tsv' else ','))
        fields=reader.fieldnames or []
        if len(fields)!=len(set(fields)):raise ValueError('duplicate header')
        rows=list(reader)
        if not rows or any(None in r or None in r.values() for r in rows):raise ValueError('empty or ragged table')
    xs=[r[c['x']] for r in rows]; ys=c['y']
    if isinstance(ys,str):ys=[ys]
    if len(set(ys))!=len(ys) or c['x'] in ys or any(not x.strip() for x in xs):raise ValueError('duplicate series, axis or missing x')
    if c.get('legend',ys)!=ys:raise ValueError('legend must match selected columns in order')
    vals=[[float(r[k]) if r[k].strip() not in ('','NA','N/A') else None for r in rows] for k in ys]
    numbers=[v for series in vals for v in series if v is not None]
    if not numbers or not all(map(math.isfinite,numbers)):raise ValueError('check finite data')
    lo,hi=min(numbers),max(numbers)
    if kind=='bar':lo,hi=min(0,lo),max(0,hi)
    step0=(hi-lo or 1)/5
    unit=10**math.floor(math.log10(step0))
    tick=next(z*unit for z in (1,2,2.5,5,10) if z*unit>=step0)
    if lo==hi:lo,hi=lo-tick,hi+tick
    lo,hi=math.floor(lo/tick)*tick,math.ceil(hi/tick)*tick
    if kind=='bar':
        if min(numbers)>=0:lo=0
        elif max(numbers)<=0:hi=0
        if hi==0 and any(None in col or 0 in col for col in vals):hi=tick
    colors=c.get('colors') or ['#156896','#cb582b','#167568','#7a53a0','#ac3975','#81611a']
    if len(set(v.lower() for v in colors[:len(ys)]))<len(ys) or not all(re.fullmatch('#[0-9a-fA-F]{6}',v) for v in colors):raise ValueError('need distinct hex colors')
    if len(ys)>len(colors):raise ValueError('split series across panels')
    w=max(940,len(ys)*210+150,150+len(rows)*max(86,len(ys)*30) if kind=='bar' else 0)
    svg=canvas(w,645,s)
    x0,x1,y0,y1=119,w-46,140,530
    step=(x1-x0)/len(xs)
    def Y(v):return y1-(v-lo)/(hi-lo)*(y1-y0)
    if kind=='bar':
        xx=[x0+step*(i+.5) for i in range(len(xs))]
        if len(set(xs))!=len(xs):issues.append('duplicate categories, confirm grouping')
    else:
        nums=list(map(float,xs))
        if not all(map(math.isfinite,nums)):raise ValueError('check x')
        if kind=='line' and nums!=sorted(nums):issues.append('confirm nonmonotone line order')
        xx=[x0+(x-min(nums))/(max(nums)-min(nums) or 1)*(x1-x0) for x in nums]
    axes=group(svg,'axes')
    text(axes,36,105,c['ylabel'],16,'start',bold=700,limit=w-80)
    for j in range(round((hi-lo)/tick)+1):
        v=lo+tick*j
        if abs(v)<1e-8*tick:v=0
        line(axes,(x0,Y(v)),(x1,Y(v)),'#dce4ea',1)
        text(axes,x0-13,Y(v),f'{v:.5g}',14,'end',limit=94)
    if lo<=0<=hi:line(axes,(x0,Y(0)),(x1,Y(0)),INK,1.5)
    if kind=='bar':
        for x,t in zip(xx,xs): text(axes,x,y1+23,t,15,limit=step-10)
    else:
        ticks=sorted(set(zip(xx,nums)))
        if any(b[0]-a[0]<86 for a,b in zip(ticks,ticks[1:])):
            ticks=[(x0+j*(x1-x0)/5,min(nums)+j*(max(nums)-min(nums))/5) for j in range(6)]
        for x,v in ticks:
            line(axes,(x,y1),(x,y1+6),INK,1)
            text(axes,x,y1+23,f'{v:.7g}',14,limit=78)
    text(axes,w/2,586,c['xlabel'],16,bold=700)
    legend=group(svg,'legend')
    mapping=[]
    def marker(g,x,y,j,col):
        if j%3==0:el(g,'circle',cx=x,cy=y,r=5,fill=col)
        elif j%3==1:box(g,x-5,y-5,10,10,col)
        else:el(g,'polygon',points=f'{x-6},{y+4} {x+6},{y+4} {x},{y-6}',fill=col)
    for j,k in enumerate(ys):
        g=group(svg,'series-'+str(j));col=colors[j];last=None
        if kind=='bar':box(legend,120+j*210,610,18,14,col)
        else:marker(legend,129+j*210,617,j,col)
        text(legend,146+j*210,617,k,15,'start',limit=174)
        for i,(x,v) in enumerate(zip(xx,vals[j])):
            ident=f'obs-{j}-{i}'
            row=dict(id=ident,record=i+1,x=xs[i],column=k,raw=rows[i][k],value=v,color=col)
            mapping.append(row)
            if kind=='bar':
                bw=.78*step/len(ys)
                x+=bw*(j-(len(ys)-1)/2)
            if v is None:
                if kind=='bar':text(g,x,Y(0)-12,'NA',13,color=MUTED,limit=bw-2)
                row.update(id=None,reason='missing, leave gap'); last=None; continue
            y=Y(v);item=group(g,ident)
            if kind=='bar':
                if v==0:text(item,x,Y(0)-12,'0',13,color=col)
                box(item,x-bw*.46,min(y,Y(0)),bw*.92,abs(y-Y(0)),col)
            else:
                if kind=='line' and last:line(item,last,(x,y),col,2.5)
                marker(item,x,y,j,col)
                last=(x,y)
            row['xy']=[x,y]
    return svg,dict(file=c['file'],sha256=sha(path),x_field=c['x'],labels=[c['xlabel'],c['ylabel']],y_domain=[lo,hi],legend=dict(zip(ys,colors)),observations=mapping)
