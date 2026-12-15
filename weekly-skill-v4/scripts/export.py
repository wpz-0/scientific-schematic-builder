import os,json,shutil,subprocess,sys,struct,zlib,re,math
from pathlib import Path
from xml.etree import ElementTree as ET
from evidence import sha

CHECK=r"""async () => {
 const svg=document.querySelector('svg');
 document.body.style.margin='0';
 svg.style.display='block';
 const w=svg.width.baseVal.value, h=svg.height.baseVal.value;
 if(!w || !h) throw Error('need dimensions');
 document.head.insertAdjacentHTML('beforeend','<style>@page{size:'+w+'px '+h+'px;margin:0}body{margin:0}svg{display:block}</style>');
 await document.fonts.ready;
 const boxes=[],warnings=[],fonts=new Set();
 for (const e of svg.querySelectorAll('text')){
   if(e.closest('defs')||!e.textContent.trim())continue;
   const r=e.getBoundingClientRect(), t=e.textContent;
   if(!r.width||!r.height)continue;
   const a=[r.left,r.top,r.right,r.bottom];
   if(a[0]<-1||a[1]<-1||a[2]>w+1||a[3]>h+1)warnings.push('clipped: '+t);
   for(const [q,b] of boxes) if(Math.min(a[2],b[2])-Math.max(a[0],b[0])>2&&Math.min(a[3],b[3])-Math.max(a[1],b[1])>3)warnings.push('text overlap: '+t+' / '+q);
   boxes.push([t,a]);fonts.add(getComputedStyle(e).fontFamily);
 }
 return {w,h,boxes,warnings,font_stack:[...fonts]};
}"""
NODE=r"""
const fs=require('fs'),{chromium}=require('playwright');
(async()=>{
 const [f,scale]=process.argv.slice(1);
 let b;
 for(const channel of [undefined,'chrome','msedge']){
 try{b=await chromium.launch({headless:true,channel,executablePath:process.env.CHROME_BIN});break}catch(e){if(channel==='msedge')throw e}
 }
 try{
 let page=await b.newPage({deviceScaleFactor:Number(scale),offline:true,javaScriptEnabled:false});
 await page.setContent('<!doctype html><html><body>'+fs.readFileSync(f+'.svg','utf8')+'</body></html>');
 let report=await page.evaluate("""+CHECK+r""");
 await page.setViewportSize({width:Math.ceil(report.w),height:Math.ceil(report.h)});
 await page.screenshot({path:f+'.png'});
 await page.pdf({path:f+'.pdf',preferCSSPageSize:true,printBackground:true});
 console.log(JSON.stringify(report));
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
"""
def browser(base,raw,scale):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b=pw.chromium.launch(headless=True,executable_path=os.getenv('CHROME_BIN') or shutil.which('chromium') or shutil.which('google-chrome'))
        page=b.new_page(device_scale_factor=scale,offline=True,java_script_enabled=False)
        page.set_content('<!doctype html><html><body>'+raw+'</body></html>')
        report=page.evaluate(CHECK)
        page.set_viewport_size(dict(width=math.ceil(report['w']),height=math.ceil(report['h'])))
        page.screenshot(path=base+'.png')
        page.pdf(path=base+'.pdf',prefer_css_page_size=True,print_background=True)
        b.close()
        return report

def density(f,dpi):
    data=f.read_bytes()
    if not data.startswith(b'\x89PNG\r\n\x1a\n'):raise ValueError('invalid PNG')
    m=round(dpi/.0254)
    body=b'pHYs'+struct.pack('>IIB',m,m,1)
    idx=8; out=data[:8]
    while idx<len(data):
        length=12+int.from_bytes(data[idx:idx+4],'big')
        key=data[idx+4:idx+8]
        if key!=b'pHYs':out+=data[idx:idx+length]
        if key==b'IHDR':out+=struct.pack('>I',9)+body+struct.pack('>I',zlib.crc32(body))
        idx+=length
    f.write_bytes(out)
    return list(struct.unpack('>II',data[16:24]))

def export(svg,dpi,issues):
    base=str(svg.with_suffix('')); raw=svg.read_text('utf-8-sig')
    if not 36<=dpi<=2400:raise ValueError('check dpi')
    root=ET.fromstring(raw)
    if not root.tag.endswith('svg'):raise ValueError('expected SVG')
    if any(k.split('}')[-1].lower().startswith('on') or (k.split('}')[-1]=='href' and not v.startswith(('#','data:image/png;base64,','data:image/jpeg;base64,'))) for node in root.iter() for k,v in node.attrib.items()):raise ValueError('inspect active/external SVG')
    if re.search(r'<!DOCTYPE|<\s*(?:\w+:)?(?:script|foreignObject|iframe|object|embed)\b|\bon\w+\s*=|@import|javascript:|(?:href\s*=\s*["\x27]|url\(\s*["\x27]?)(?!#|data:image/(?:png|jpeg);base64,)',raw,re.I):
        raise ValueError('inspect active content or external assets before rendering')
    report={'svg_sha256':sha(svg),'dpi':dpi,'attempts':[],'text_elements':sum(t.tag.split('}')[-1]=='text' for t in root.iter())}
    if os.getenv('FIG_ENGINE'):engines=[os.environ['FIG_ENGINE']]
    else:engines=['playwright','node','inkscape','cairosvg','pymupdf']
    if not report['text_elements']:issues.append('no editable text')
    png=svg.with_suffix('.png'); pdf=svg.with_suffix('.pdf')
    for engine in engines:
        try:
            if engine=='playwright':report.update(browser(base,raw,dpi/96))
            elif engine=='node':
                if not shutil.which('node'):continue
                proc=subprocess.run(['node','-e',NODE,base,str(dpi/96)],capture_output=True,encoding='utf8',timeout=32)
                if proc.returncode:raise RuntimeError(proc.stderr[:350])
                report.update(json.loads(proc.stdout))
            elif engine=='cairosvg':
                import cairosvg
                cairosvg.svg2pdf(bytestring=raw.encode(),write_to=str(pdf))
                cairosvg.svg2png(bytestring=raw.encode(),scale=dpi/96,write_to=str(png))
            elif engine=='inkscape':
                if not shutil.which('inkscape'):continue
                for f in [pdf,png]: subprocess.run(['inkscape',str(svg),'--export-filename='+str(f),'--export-dpi='+str(dpi)],check=True,timeout=60)
            elif engine=='pymupdf':
                import fitz
                with fitz.open(svg) as doc:
                    with fitz.open('pdf',doc.convert_to_pdf()) as temp,fitz.open() as scaled:
                        page=scaled.new_page(width=doc[0].rect.width*.75,height=doc[0].rect.height*.75)
                        page.show_pdf_page(page.rect,temp,0)
                        pdf.write_bytes(scaled.tobytes())
                    doc[0].get_pixmap(matrix=fitz.Matrix(dpi/96,dpi/96)).save(png)
                report['manual_review_required']='MuPDF fallback: check physical page size, fonts, labels and SVG styling'
            else:raise ValueError('unknown engine')
            report['engine']=engine
            break
        except Exception as ex:report['attempts'].append([engine,str(ex)[:380]])
    else:
        issues.append('no export engine succeeded')
        return report
    issues.extend(report.get('warnings',[]))
    report['pixels']=density(png,dpi)
    if not pdf.read_bytes().startswith(b'%PDF'):raise ValueError('invalid PDF')
    try:
        from PIL import Image,ImageChops
        with Image.open(png) as im:
            im.load()
            report['mode']=im.mode
            if len(set(im.resize((64,64)).getdata()))<3:issues.append('check blank PNG')
            small=im.convert('RGB')
            small.thumbnail((1000,1000))
        import fitz
        with fitz.open(pdf) as doc:
            p=doc[0]
            report.update(pdf_pages=len(doc),pdf_pt=list(p.rect),pdf_fonts=[f[3] for f in p.get_fonts()],pdf_paths=len(p.get_drawings()))
            report['embedded_fonts']={f[3]:bool(doc.extract_font(f[0])[-1]) for f in p.get_fonts() if f[0]}
            report['pdf_text_chars']=len(p.get_text().strip())
            if not report['pdf_text_chars']:issues.append('check PDF text conversion')
            if not all(report['embedded_fonts'].values()):issues.append('PDF has unembedded font')
            if len(doc)!=1:issues.append('PDF pagination')
            if any(abs(dim*72/dpi-pt)>2 for dim,pt in zip(report['pixels'],[p.rect.width,p.rect.height])):issues.append('physical dimensions disagree')
            if '\ufffd' in p.get_text():issues.append('replacement glyph in PDF')
            img=p.get_pixmap(matrix=fitz.Matrix(1,1))
            thumb=Image.frombytes('RGB',(img.width,img.height),img.samples).resize(small.size)
            from PIL import ImageStat
            diff=ImageStat.Stat(ImageChops.difference(small,thumb)).mean
            report['rgb_mean_abs_error_255']=diff
            if max(diff)>12:issues.append('inspect PDF vs PNG discrepancy')
    except Exception as ex:report['additional_checks_unavailable']=str(ex)
    report.update(png_sha256=sha(png),pdf_sha256=sha(pdf))
    return report
