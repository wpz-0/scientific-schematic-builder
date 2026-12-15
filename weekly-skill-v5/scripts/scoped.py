"""ID-scoped UTF-8 patches plus changed-pixel bounds for source-preserving edits."""
import xml.parsers.expat as expat
from pathlib import Path

def bounds(raw):
    parser=expat.ParserCreate()
    stack=[]; spans={}
    def reject(*args):
        raise ValueError('DTD not supported for local edits')
    parser.StartDoctypeDeclHandler=reject
    def start(tag,attrs):
        i=parser.CurrentByteIndex
        quote=None
        for j in range(i,len(raw)):
            c=raw[j]
            if quote:
                if c==quote:quote=None
            elif c in (34,39):quote=c
            elif c==62:break
        stack.append((attrs.get('id'),i,j+1 if raw[j-1]==47 else None))
    def end(tag):
        key,i,j=stack.pop()
        if not key:return
        if key in spans:raise ValueError('duplicate id '+key)
        spans[key]=(i,j or raw.index(b'>',parser.CurrentByteIndex)+1)
    parser.StartElementHandler=start;parser.EndElementHandler=end
    parser.Parse(raw,True)
    return spans

def pixel_check(old,new,regions,issues):
    try:
        from PIL import Image,ImageChops
    except ImportError:
        issues.append('install Pillow or review both renders manually')
        return {'status':'Pillow missing'}
    with Image.open(old) as a,Image.open(new) as b:
        if a.size!=b.size:
            issues.append('canvas size changed; compare renders manually')
            return {'status':'different sizes'}
        if a.width*a.height>25000000:
            issues.append('pixel comparison limited to 25 MP')
            return {'status':'size limit'}
        def white(im):
            out=Image.new('RGB',im.size,'white')
            layer=im.convert('RGBA')
            out.paste(layer,mask=layer.getchannel('A'))
            return out
        r,g,b=ImageChops.difference(white(a),white(b)).split()
        mask=ImageChops.lighter(ImageChops.lighter(r,g),b)
        def count():return a.width*a.height-mask.histogram()[0]
        changed=count();box=mask.getbbox()
        if not changed:issues.append('no visible pixel change; verify edit')
        for x,y,u,v in regions:
            if not (0<=x<u<=1 and 0<=y<v<=1):raise ValueError('invalid normalized edit region')
            mask.paste(0,(round(x*a.width),round(y*a.height),round(u*a.width),round(v*a.height)))
        outside=count() if regions else None
        if outside:issues.append('visible differences outside edit area')
        return dict(size=a.size,bounds_px=box,changed_pixels=changed,outside_pixels=outside,regions=regions)

if __name__=='__main__':
    from evidence import patch
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        f=Path(t)/'draft.svg';out=Path(t)/'result.svg'
        raw='<svg><g id="甲"><text>Label</text></g><g id="b"><text>Label</text></g><path id="c" d="M0 0"/></svg>'.encode()
        f.write_bytes(raw)
        op=dict(id='rename',old='Label',new='New',scope='b')
        patch(f,[op],out)
        assert out.read_bytes()==raw.replace(b'id="b"><text>Label',b'id="b"><text>New')
        assert raw[slice(*bounds(raw)['c'])]==b'<path id="c" d="M0 0"/>'
        for key in ['absent','c',None]:
            try:patch(f,[dict(op,scope=key)],out)
            except ValueError:continue
            raise AssertionError(key)
        from PIL import Image
        a=Path(t)/'a.png';b=Path(t)/'b.png'
        im=Image.new('RGB',(100,100),'white');im.save(a);im.putpixel((10,70),(0,0,0));im.save(b)
        errs=[]
        assert pixel_check(a,b,[[0,0,1,.5]],errs)['outside_pixels']==1 and errs
        assert pixel_check(a,b,[[0,.5,1,1]],[])['outside_pixels']==0
        print('PASS scoped patch, non-ASCII id, empty element, invalid/ambiguous target, out-of-region pixel')
