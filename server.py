import os, tempfile, uuid, io, base64, csv, json
from pathlib import Path
import numpy as np, cv2, rasterio
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import HTMLResponse, Response
from sklearn.cluster import MiniBatchKMeans
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support
from rasterio.features import shapes
from rasterio.warp import transform_bounds, transform_geom
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table
from reportlab.lib.styles import getSampleStyleSheet
from engine import analyze, LABELS, COLORS
app=FastAPI(title='GeoNex')
results={}
def png(a):
    if a.ndim==3: a=cv2.cvtColor(a,cv2.COLOR_RGB2BGR)
    return cv2.imencode('.png',a)[1].tobytes()
def uri(a): return 'data:image/png;base64,'+base64.b64encode(png(a)).decode()
@app.get('/',response_class=HTMLResponse)
def home(): return Path(__file__).with_name('index.html').read_text()
async def save(f,p):
    if Path(f.filename or '').suffix.lower() not in ('.tif','.tiff','.png','.jpg','.jpeg'): raise ValueError('Unsupported file type')
    size=0
    with open(p,'wb') as out:
        while chunk:=await f.read(1024*1024):
            size+=len(chunk)
            if size>150*1024*1024: raise ValueError('File exceeds 150 MB')
            out.write(chunk)
@app.post('/analyze')
async def run(before:UploadFile=File(...),after:UploadFile=File(...),bands:str=Form('1,2,3'),scale:float=Form(255),threshold:float=Form(.15),confirmed:bool=Form(False),resolution:float=Form(0),date1:str=Form(''),date2:str=Form('')):
    try:
        if scale<=0 or not 0<threshold<1 or resolution<0: raise ValueError('Invalid scale, sensitivity or resolution')
        bs=[int(x) for x in bands.split(',')]
        if len(bs) not in (3,6) or min(bs)<1 or len(set(bs))!=len(bs): raise ValueError('Supply 3 RGB or 6 distinct band numbers')
        if date1 and date2 and date1>=date2: raise ValueError('After date must be later')
        with tempfile.TemporaryDirectory() as d:
            p,q=[str(Path(d)/f'{i}{Path(f.filename).suffix}') for i,f in enumerate((before,after))]
            await save(before,p); await save(after,q)
            r=analyze(p,q,bs,scale,threshold,confirmed,resolution)
        valid=r['labels']!=255
        # Shared clustering across both dates; cluster IDs are not semantic classes.
        a,b=[x.astype('float32')/255 for x in (r['a'],r['b'])]
        def features(x):
            return np.concatenate([x,(x[:,:,1]-x[:,:,0])[:,:,None]],axis=2)
        fa,fb=features(a),features(b)
        rng=np.random.default_rng(42); train=np.concatenate([fa[valid],fb[valid]])
        sample=train[rng.choice(len(train),min(30000,len(train)),replace=False)]
        k=min(5,len(np.unique(sample,axis=0)))
        model=MiniBatchKMeans(n_clusters=k,random_state=42,n_init=3,batch_size=1024).fit(sample)
        ca,cb=model.predict(fa[valid]),model.predict(fb[valid]); matrix=confusion_matrix(ca,cb,labels=list(range(k)))
        palette=np.array([[64,185,140],[235,175,70],[90,140,235],[170,100,210],[210,110,90]],np.uint8)
        cluster=np.zeros_like(a,dtype=np.uint8); cluster[valid]=palette[cb]
        overlay=r['b'].copy(); changed=valid&(r['labels']>0); overlay[changed]=(overlay[changed]*.35+COLORS[r['labels'][changed]]*.65).astype('uint8')
        stats=r['stats']; score=min(100,round(sum(stats[i]['percent']*w for i,w in [(1,3),(3,2),(4,4),(6,.5)])))
        bounds=None
        if r['crs']:
            bounds=list(transform_bounds(r['crs'],'EPSG:4326',*rasterio.transform.array_bounds(*valid.shape,r['transform'])))
        indices={n:[float(np.nanmean(x[valid])) if np.isfinite(x[valid]).any() else None for x in arr] for n,arr in r['indices'].items()}
        for h in r['hotspots']:
            if r['crs']:
                x,y=r['transform']*(h['x']+h['width']/2,h['y']+h['height']/2)
                from pyproj import Transformer
                h['lon'],h['lat']=Transformer.from_crs(r['crs'],4326,always_xy=True).transform(x,y)
        key=uuid.uuid4().hex
        data=dict(id=key,stats=stats,hotspots=r['hotspots'],alignment=r['alignment'],valid_fraction=r['valid_fraction'],metadata=r['metadata'],before=uri(r['a']),after=uri(r['b']),overlay=uri(overlay),clusters=uri(cluster),matrix=matrix.tolist(),cluster_change=float(np.mean(ca!=cb)*100),indices=indices,score=score,bounds=bounds,dates=[date1,date2],threshold=threshold,limitations=['Clouds and shadows are not automatically masked.','Spectral rules are heuristic, not confirmed land use.','ML clusters use RGB appearance, not semantic labels.','CRS alignment does not measure residual registration error.','Impact score is a custom prioritization metric, not calibrated risk.'])
        if r['alignment'].startswith('Automatic registration failed'): data['limitations'].insert(0,'Automatic image registration failed; dates assumed already aligned — apparent change may reflect residual misalignment, not real land change.')
        if not indices: data['limitations'].append('RGB mode: no genuine spectral indices or semantic change categories.')
        if len(results)>=3: results.pop(next(iter(results)))
        results[key]=(r,data,overlay)
        return data
    except Exception as e: raise HTTPException(400,str(e))
def get(key):
    if key not in results: raise HTTPException(404,'Analysis expired; rerun')
    return results[key]
@app.post('/validate/{key}')
async def validate(key:str,reference:UploadFile=File(...)):
    r,_,_=get(key)
    with tempfile.TemporaryDirectory() as d:
        p=str(Path(d)/'ref.tif'); await save(reference,p)
        with rasterio.open(p) as src:
            ref=src.read(1); pred=r['labels']
            if ref.shape!=pred.shape or (r['crs'] and (src.crs!=r['crs'] or not src.transform.almost_equals(r['transform']))): raise HTTPException(400,'Reference must match output grid and CRS')
    valid=(ref<len(LABELS))&(pred!=255)
    if not valid.any(): raise HTTPException(400,'No valid reference pixels')
    a,b=ref[valid],pred[valid]; cm=confusion_matrix(a,b,labels=list(range(len(LABELS)))); p,rec,f,s=precision_recall_fscore_support(a,b,labels=list(range(len(LABELS))),zero_division=0)
    return dict(accuracy=float(np.mean(a==b)),samples=int(valid.sum()),coverage=float(valid.sum()/np.sum(pred!=255)),matrix=cm.tolist(),metrics=[dict(category=n,precision=float(p[i]),recall=float(rec[i]),f1=float(f[i]),iou=float(cm[i,i]/max(1,cm[i,:].sum()+cm[:,i].sum()-cm[i,i])),support=int(s[i])) for i,n in enumerate(LABELS)])
@app.get('/export/{key}/{kind}')
def export(key:str,kind:str):
    r,d,overlay=get(key); buf=io.BytesIO()
    if kind=='png': content=png(overlay); mime='image/png'
    elif kind=='csv':
        s=io.StringIO(); w=csv.DictWriter(s,fieldnames=['category','pixels','percent','m2']); w.writeheader(); w.writerows(d['stats']); content=s.getvalue().encode(); mime='text/csv'
    elif kind=='tif':
        with rasterio.io.MemoryFile() as mem:
            with mem.open(driver='GTiff',height=r['labels'].shape[0],width=r['labels'].shape[1],count=1,dtype='uint8',crs=r['crs'],transform=r['transform'],nodata=255) as dst: dst.write(r['labels'],1)
            content=mem.read(); mime='image/tiff'
    elif kind=='geojson':
        if not r['crs']: raise HTTPException(400,'Georeferencing required')
        features=[dict(type='Feature',geometry=transform_geom(r['crs'],'EPSG:4326',g),properties={'category':LABELS[int(v)]}) for g,v in shapes(r['labels'],mask=(r['labels']>0)&(r['labels']<255),transform=r['transform'])]; content=json.dumps(dict(type='FeatureCollection',features=features)).encode(); mime='application/geo+json'
    elif kind=='pdf':
        st=getSampleStyleSheet(); story=[Paragraph('GeoNex | Environmental assessment',st['Title']),Paragraph(str(d['dates']),st['Normal']),Paragraph(d['alignment'],st['Normal']),Paragraph(f'Custom impact score: {d["score"]}/100',st['Normal']),Spacer(1,12),Table([['Category','Pixels','Percent','Area m²']]+[[x['category'],x['pixels'],round(x['percent'],2),round(x['m2'],2) if x['m2'] is not None else 'Unknown'] for x in d['stats']]),Spacer(1,12)]+[Paragraph(x,st['Normal']) for x in d['limitations']]; SimpleDocTemplate(buf).build(story); content=buf.getvalue(); mime='application/pdf'
    else: raise HTTPException(404,'Unknown export')
    return Response(content,media_type=mime,headers={'Content-Disposition':f'attachment; filename="geonex.{kind}"'})
