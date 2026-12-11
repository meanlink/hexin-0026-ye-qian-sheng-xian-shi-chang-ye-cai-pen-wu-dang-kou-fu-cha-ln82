from sklearn.ensemble import IsolationForest

from domain.mist_features import encode

FOREST_SEED = 71


def margins(references, patrol, target_pressure):
    model = IsolationForest(
        n_estimators=160, contamination=0.08, random_state=FOREST_SEED, n_jobs=1,
    )
    model.fit([encode(row, target_pressure) for row in references])
    scores = model.decision_function([encode(row, target_pressure) for row in patrol])
    return {row["id"]: float(score) for row, score in zip(patrol, scores, strict=True)}
