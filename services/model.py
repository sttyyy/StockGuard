from fastapi import FastAPI,HTTPException
import joblib,json,numpy as np,hashlib
from pathlib import Path
app=FastAPI()
f=Path('data/model/iforest.joblib')
meta=json.loads(Path('data/model/model_meta.json').read_text(encoding='utf8'))
version=hashlib.sha256(f.read_bytes()).hexdigest()
model=joblib.load(f)
@app.get('/health')
def health():
 return dict(version=version,features=meta['features'],threshold=meta['threshold'])
@app.post('/score')
def score(rows:list[dict[str,float]]):
 if not 1<=len(rows)<=5000:raise HTTPException(422)
 try:x=np.array([[r[k] for k in meta['features']] for r in rows])
 except KeyError:raise HTTPException(422)
 if not np.isfinite(x).all():raise HTTPException(422)
 y=-model.score_samples(x)
 return dict(version=version,scores=y.tolist(),flags=(y>meta['threshold']).tolist())
