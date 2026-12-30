# -*- coding: utf-8 -*-
"""Export the fitted IsolationForest into flattened arrays for a NumPy-only scorer.

The native model is trained on scikit-learn 1.10.0 (Python 3.14, Windows). Container
images available offline carry an older sklearn whose pickle cannot load that tree
format.  This exporter preserves the *exact* fitted trees; `services/model.py` then
falls back to NumPy traversal with identical path-length arithmetic.

Run:  python src/model/export_iforest_trees.py
Out:  data/model/iforest_trees.npz
"""
from pathlib import Path
import json
import joblib
import numpy as np
from sklearn.ensemble._iforest import _average_path_length

ROOT = Path(__file__).resolve().parents[2]
MD = ROOT / "data" / "model"
m = joblib.load(MD / "iforest.joblib")
offsets = [0]
left, right, feature, threshold, depth, avg = [], [], [], [], [], []
for est, dep, av in zip(m.estimators_, m._decision_path_lengths, m._average_path_length_per_tree):
    t = est.tree_
    n = t.node_count
    offsets.append(offsets[-1] + n)
    l = t.children_left.astype(np.int32).copy()
    r = t.children_right.astype(np.int32).copy()
    # local indices -> global indices within the flattened arrays
    l_abs = np.where(l >= 0, l + offsets[-2], -1).astype(np.int32)
    r_abs = np.where(r >= 0, r + offsets[-2], -1).astype(np.int32)
    left.append(l_abs); right.append(r_abs)
    feature.append(t.feature.astype(np.int32))
    threshold.append(t.threshold.astype(np.float64))
    depth.append(np.asarray(dep, dtype=np.float64))
    avg.append(np.asarray(av, dtype=np.float64))
arr = dict(
    offsets=np.asarray(offsets, dtype=np.int32),
    children_left=np.concatenate(left), children_right=np.concatenate(right),
    feature=np.concatenate(feature), threshold=np.concatenate(threshold),
    node_depth=np.concatenate(depth), avg_path=np.concatenate(avg),
    n_estimators=np.int32(m.n_estimators), max_samples=np.int32(m.max_samples_),
    max_features=np.int32(getattr(m, "_max_features", m.n_features_in_)),
    n_features=np.int32(m.n_features_in_),
)
np.savez_compressed(MD / "iforest_trees.npz", **arr)
meta = json.loads((MD / "model_meta.json").read_text(encoding="utf-8"))
report = {
    "source": "iforest.joblib", "sklearn_version": meta.get("sklearn_version"),
    "n_estimators": int(m.n_estimators), "max_samples": int(m.max_samples_),
    "total_nodes": int(offsets[-1]), "size_bytes": (MD / "iforest_trees.npz").stat().st_size,
    "threshold": meta["threshold"], "features": meta["features"],
}
(MD / "iforest_trees_meta.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(report, ensure_ascii=False))
