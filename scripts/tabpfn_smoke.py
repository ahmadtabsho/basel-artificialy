import time, warnings; warnings.filterwarnings("ignore")
import numpy as np, importlib.metadata as md
from tabpfn import TabPFNClassifier
from tabpfn.constants import ModelVersion
print("tabpfn", md.version("tabpfn"))
rng = np.random.default_rng(0)
X = rng.normal(size=(400, 60)); y = (X[:, 0] + X[:, 1] > 0).astype(int)
t = time.time()
clf = TabPFNClassifier.create_default_for_version(ModelVersion.V2, device="cuda")
clf.fit(X[:300], y[:300]); p = clf.predict_proba(X[300:])
print("acc", ((p[:, 1] > .5) == y[300:]).mean(), "first run", round(time.time() - t, 1), "s")
t = time.time(); clf.fit(X[:300], y[:300]); clf.predict_proba(X[300:]); print("warm run", round(time.time() - t, 2), "s")
print("model_path", clf.model_path, "device", clf.device)
