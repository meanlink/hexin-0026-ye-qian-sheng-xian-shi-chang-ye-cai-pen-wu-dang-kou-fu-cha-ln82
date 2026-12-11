import threading

from sklearn.ensemble import IsolationForest

from domain.mist_features import encode

FOREST_SEED = 71
_CACHE_LIMIT = 8

# A fitted forest is deterministic for a frozen set of reference ids and a
# target pressure.  Consecutive shifts of the same spray rack normally freeze
# the same baseline, so caching the fitted model lets those shifts skip the
# 160-tree fit while keeping every score bit-identical to a fresh fit.
_model_cache = {}
_cache_lock = threading.Lock()


def _fit_forest(references, target_pressure):
    key = (tuple(sorted(row["id"] for row in references)), target_pressure)
    with _cache_lock:
        cached = _model_cache.get(key)
    if cached is not None:
        return cached
    model = IsolationForest(
        n_estimators=160, contamination=0.08, random_state=FOREST_SEED, n_jobs=1,
    )
    model.fit([encode(row, target_pressure) for row in references])
    with _cache_lock:
        _model_cache[key] = model
        if len(_model_cache) > _CACHE_LIMIT:
            _model_cache.pop(next(iter(_model_cache)), None)
    return model


def margins(references, patrol, target_pressure):
    model = _fit_forest(references, target_pressure)
    scores = model.decision_function([encode(row, target_pressure) for row in patrol])
    return {row["id"]: float(score) for row, score in zip(patrol, scores, strict=True)}
