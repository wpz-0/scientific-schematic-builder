"""Synthetic checks. Never run with official inputs."""
import tempfile,shutil,copy,time
from figure import *
from evidence import pages
from diagram import X
def rejects(f):
    try:f()
    except (ValueError,KeyError,FileNotFoundError):return
    raise AssertionError('expected rejection')

def run(tmp):
    d=tmp/'input'
    shutil.copytree(Path(__file__).resolve().parents[1]/'examples',d)
    s=read(d/'spec.json')
    issues=[]
    verify(s,d,issues)
    assert not issues
    graph_svg,m=assemble(s,d,issues)
    assert not issues and not m[0]['map']['inspect_crossings']
    assert graph_svg.find(".//g[@id='xy']/polygon") is not None
    assert graph_svg.find(".//g[@id='zy']/line") is not None
    assert graph_svg.find(".//g[@id='yx']/polyline").get('stroke-dasharray')
    assert graph_svg.find(".//g[@id='p1-obs-0-3']/line") is None
    c=s['panels'][1]['chart']
    assert m[1]['map']['observations'][2]['id'] is None
    def redraw(**kw):return chart(dict(title='Synthetic',chart=dict(c,**kw)),d,[])
    rejects(lambda:redraw(legend=['Probe B','Probe A']))
    rejects(lambda:redraw(colors=['#333333','#333333']))
    rejects(lambda:redraw(file='absent.tsv'))
    empty=copy.deepcopy(s)
    empty['refs']['a']['quote']='invented'
    problems=[]
    verify(empty,d,problems)
    assert problems
    assert contract({'required':['x'],'properties':{'x':{'type':'array'}}},{'x':1})
    fails=copy.deepcopy(s)
    fails['panels'][0]['edges'][0]['to']='bad'
    rejects(lambda:assemble(fails,d,[]))
    group_example={'title':'Two levels','groups':[{'label':'Compartment A'},{'label':'Compartment B'}],
        'nodes':[dict(id='i',label='Start',row=0),dict(id='j',label='End',row=1)],
        'edges':[{'id':'step','from':'i','to':'j','type':'process'}]}
    assert graph(group_example,d,[])[1]['routes']['step']==[(332,254),(332,380)]
    out=tmp/'result'
    build(d,out,d/'spec.json')
    audit(d,out)
    raw=(d/'values.csv').read_text()
    (d/'values.csv').write_text(raw.replace('1,2,3','1,1,3'),encoding='utf8')
    rejects(lambda:audit(d,out))
    new=redraw()[1]
    old=m[1]['map']
    assert new['sha256']!=old['sha256'] and new['legend']==old['legend']
    changed=[a['id'] for a,b in zip(old['observations'],new['observations']) if a.get('xy')!=b.get('xy')]
    assert changed==['p1-obs-0-1']
    assert graph_svg.find(".//g[@id='p1-obs-0-1']") is not None
    assert redraw(kind='bar')[1]['y_domain'][0]<0
    assert redraw(kind='scatter')[1]['observations'][1]['value']==1
    spec=read(d/'edit.json')
    rejects(lambda:patch(d/'draft.svg',[dict(id='bad',old='text',new='a')],tmp/'bad.svg'))
    build(d,tmp/'edited',d/'edit.json')
    audit(d,tmp/'edited')
    ev=read(tmp/'edited/evidence.json')
    assert ev['mapping']['modified_or_removed']==['heading']
    assert (tmp/'edited/figure.svg').read_bytes()==(d/'draft.svg').read_bytes().replace(b'Draft',b'Revised')
    assert (tmp/'edited/original.svg').read_bytes()==(d/'draft.svg').read_bytes()
    print('PASS | single cell update moved',changed,'| preserved key | SVG, PNG and PDF produced for both builds')
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as t:run(Path(t))
