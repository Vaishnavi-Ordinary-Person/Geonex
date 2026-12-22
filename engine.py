import numpy as np
import cv2
import rasterio as rio
from rasterio.warp import reproject, Resampling
from rasterio.transform import array_bounds
from rasterio.features import shapes
from pyproj import CRS, Transformer
from shapely.geometry import shape, mapping
from shapely.ops import transform

LABELS=['Unchanged','Vegetation loss','Vegetation gain','Potential built-up gain','Water loss','Water gain','Unclassified change']
COLORS=np.array([[90,100,110],[235,65,75],[50,200,110],[255,155,50],[30,70,180],[40,220,235],[180,180,180]],np.uint8)

def read(path, bands):
    with rio.open(path) as d:
        if d.width*d.height>12_000_000: raise ValueError('Crop imagery to under 12 million pixels first.')
        a=d.read(bands,masked=True).astype('float32').filled(np.nan)
        return a, d.crs, d.transform, dict(width=d.width,height=d.height,bands=d.count,crs=str(d.crs),bounds=list(d.bounds),tags=d.tags())

def rgb(a):
    return np.moveaxis(np.nan_to_num(np.clip(a[:3],0,1))*255,0,-1).astype('uint8')

def index(a,b):
    return (a-b)/np.where(abs(a+b)>1e-8,a+b,np.nan)

def analyze(p,q,bands,scale,threshold,confirmed=False,resolution=0):
    a,crs,t,meta=read(p,bands); b,c2,t2,meta2=read(q,bands)
    a/=scale; b/=scale
    if crs and c2:
        aligned=np.full_like(a,np.nan)
        for i in range(len(bands)):
            reproject(b[i],aligned[i],src_transform=t2,src_crs=c2,dst_transform=t,dst_crs=crs,src_nodata=np.nan,dst_nodata=np.nan,resampling=Resampling.bilinear)
        b=aligned; alignment='CRS/grid reprojection; residual registration not measured'
    elif not crs and not c2 and confirmed:
        # Try ORB/RANSAC registration; if it fails, fall back to assuming the
        # images are already aligned so analysis can still complete.
        orb=cv2.ORB_create(5000)
        k1,d1=orb.detectAndCompute(cv2.cvtColor(rgb(a),cv2.COLOR_RGB2GRAY),None)
        k2,d2=orb.detectAndCompute(cv2.cvtColor(rgb(b),cv2.COLOR_RGB2GRAY),None)
        M=None
        if d1 is not None and d2 is not None:
            pairs=cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(d2,d1,k=2)
            good=[m for pair in pairs if len(pair)==2 for m,n in [pair] if m.distance<.75*n.distance]
            if len(good)>=12:
                src=np.float32([k2[m.queryIdx].pt for m in good]); dst=np.float32([k1[m.trainIdx].pt for m in good])
                M,inliers=cv2.estimateAffinePartial2D(src,dst,method=cv2.RANSAC,ransacReprojThreshold=3)
                if M is None or inliers.mean()<.5 or inliers.sum()<12 or not np.isfinite(M).all(): M=None
        if M is not None:
            b=np.stack([cv2.warpAffine(x,M,(a.shape[2],a.shape[1]),borderValue=float('nan')) for x in b]); alignment=f'ORB/RANSAC: {int(inliers.sum())} inliers; ratio {inliers.mean():.2f}'
        else:
            alignment='Automatic registration failed; images assumed already aligned. Residual misalignment not corrected.'
    else: raise ValueError('Both images need compatible georeferencing or explicit same-region confirmation.')
    valid=np.isfinite(a).all(0)&np.isfinite(b).all(0)
    if valid.mean()<.2: raise ValueError('Insufficient valid overlap')
    delta=np.mean(abs(a[:3]-b[:3]),axis=0); labels=np.zeros(valid.shape,np.uint8); labels[delta>threshold]=6
    indices={}
    if len(bands)==6:
        for name,i,j in [('NDVI',3,0),('NDWI',1,3),('NDBI',4,3),('MNDWI',1,4),('NBR',3,5)]:
            x,y=index(a[i],a[j]),index(b[i],b[j]); indices[name]=(x,y,y-x)
        for name,lo,hi in [('NDVI',1,2),('MNDWI',4,5)]:
            x,y,d=indices[name]; labels[(d < -threshold)&(x>.15)]=lo; labels[(d>threshold)&(y>.15)]=hi
        x,y,d=indices['NDBI']; labels[(d>threshold)&(y>0)&(labels==6)]=3
    for i in range(1,7):
        mask=(labels==i).astype('uint8'); clean=cv2.morphologyEx(mask,cv2.MORPH_OPEN,np.ones((3,3),np.uint8)); labels[(mask>0)&(clean==0)]=0
    labels[~valid]=255
    area=None
    if crs:
        # Equal-area projection of each pixel polygon, aggregated by category.
        project=Transformer.from_crs(crs,'EPSG:6933',always_xy=True).transform
        area={i:0. for i in range(7)}
        for geom,val in shapes(labels,mask=valid,transform=t): area[int(val)]+=transform(project,shape(geom)).area
    elif resolution>0: area={i:float((labels==i).sum())*resolution**2 for i in range(7)}
    stats=[dict(category=n,pixels=int((labels==i).sum()),percent=float((labels==i).sum()/valid.sum()*100),m2=None if area is None else area[i]) for i,n in enumerate(LABELS)]
    hotspots=[]
    for i in range(1,7):
        n,_,s,c=cv2.connectedComponentsWithStats((labels==i).astype('uint8'))
        for j in range(1,n):
            if s[j,4]<9: continue
            x,y,w,h,count=map(int,s[j]); hotspots.append(dict(category=LABELS[i],pixels=count,x=x,y=y,width=w,height=h))
    hotspots.sort(key=lambda h:-h['pixels'])
    return dict(a=rgb(a),b=rgb(b),labels=labels,stats=stats,hotspots=hotspots[:30],indices=indices,crs=crs,transform=t,metadata=[meta,meta2],alignment=alignment,valid_fraction=float(valid.mean()))
