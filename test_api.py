import asyncio, io
import numpy as np, rasterio, httpx
from rasterio.transform import from_origin
from server import app

def tif(a):
    with rasterio.io.MemoryFile() as m:
        with m.open(driver='GTiff',height=a.shape[1],width=a.shape[2],count=a.shape[0],dtype=a.dtype,crs='EPSG:32644',transform=from_origin(500000,1900000,10,10)) as d:d.write(a)
        return m.read()
async def test():
    rng=np.random.default_rng(4); a=rng.integers(1000,3000,(6,64,64),dtype=np.uint16); a[3]=6500; b=a.copy(); b[3,10:40,10:40]=1500
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as c:
        assert (await c.get('/')).status_code==200
        r=await c.post('/analyze',files={'before':('a.tif',tif(a)),'after':('b.tif',tif(b))},data={'bands':'1,2,3,4,5,6','scale':'10000'}); assert r.status_code==200,r.text[:500]; d=r.json(); assert d['stats'][1]['pixels']>0; assert len(d['matrix'])==5; assert d['bounds']; key=d['id']
        for kind in ['pdf','csv','png','tif','geojson']:
            x=await c.get(f'/export/{key}/{kind}'); assert x.status_code==200,(kind,x.text[:100])
        ref=np.zeros((1,64,64),np.uint8); ref[:,10:40,10:40]=1
        v=await c.post('/validate/'+key,files={'reference':('ref.tif',tif(ref))}); assert v.status_code==200,v.text; print('PASS: synthetic multispectral API, ML, five exports, validation')
asyncio.run(test())
