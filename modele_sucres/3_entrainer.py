"""Compare ESM-2 à un vote CAZy, puis entraîne le modèle final."""

import json
from collections import Counter, defaultdict

import joblib
import numpy as np
from scipy.sparse.csgraph import connected_components
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, f1_score
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from commun import ICI, MODELE, REVISION, SEUIL, donnees_uniprot

SEUIL_COSINUS = 0.99


def famille_principale(texte):
    return next((f for f in texte.split(";") if f and not f.startswith("CBM")), "")


def classifieur():
    return make_pipeline(StandardScaler(), LogisticRegression(C=0.05, max_iter=2000))


def metriques(y, predictions):
    return {
        "exactitude": accuracy_score(y, predictions),
        "f1_macro": f1_score(y, predictions, average="macro", zero_division=0),
    }


def references_cazy(rows):
    return Counter(
        (famille, row["sucre"])
        for row in rows
        for famille in set(row["familles"].split(";"))
        if famille.startswith(("GH", "PL"))
    )


def evaluer(X, y, familles, groupes, rows):
    classes = np.unique(y)
    predictions = np.empty(len(y), dtype=object)
    score = np.zeros(len(y))
    vote = np.empty(len(y), dtype=object)
    majorites = np.empty(len(y), dtype=object)
    avec_reference = np.zeros(len(y), dtype=bool)
    sans_classe_en_train = 0
    plis = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=0)
    for train, test in plis.split(X, y, groupes):
        modele = classifieur().fit(X[train], y[train])
        p = modele.predict_proba(X[test])
        predictions[test] = modele.classes_[p.argmax(axis=1)]
        score[test] = p.max(axis=1)
        par_famille = defaultdict(Counter)
        for i in train:
            if familles[i]:
                par_famille[familles[i]][y[i]] += 1
        majorite = Counter(y[train]).most_common(1)[0][0]
        majorites[test] = majorite
        support = references_cazy(rows[i] for i in train)
        sans_classe_en_train += int((~np.isin(y[test], modele.classes_)).sum())
        for i in test:
            comptes = par_famille[familles[i]]
            vote[i] = comptes.most_common(1)[0][0] if comptes else majorite
            avec_reference[i] = any(
                support[(f, predictions[i])] for f in rows[i]["familles"].split(";")
            )
    garde = score >= SEUIL
    retenues = garde & avec_reference
    return {
        "esm2": metriques(y, predictions),
        "vote_cazy": metriques(y, vote),
        "majorite": metriques(y, majorites),
        "sans_classe_en_entrainement": sans_classe_en_train,
        "au_seuil_avec_reference_cazy": {
            "nombre": int(retenues.sum()),
            "couverture": float(retenues.mean()),
            "exactitude": accuracy_score(y[retenues], predictions[retenues]) if retenues.any() else None,
        },
        "au_seuil": {
            "seuil": SEUIL,
            "nombre": int(garde.sum()),
            "couverture": float(garde.mean()),
            "exactitude": accuracy_score(y[garde], predictions[garde]) if garde.any() else None,
        },
        "classes": classification_report(y, predictions, labels=classes, zero_division=0,
                                         output_dict=True),
    }


def evaluer_archees(X, y, rows):
    test = np.array([r["archee"].lower() == "true" for r in rows])
    if not test.any():
        return {"effectif": 0}
    modele = classifieur().fit(X[~test], y[~test])
    probabilites = modele.predict_proba(X[test])
    support = references_cazy(r for r, archee in zip(rows, test) if not archee)
    resultats = []
    for row, p in zip((r for r, archee in zip(rows, test) if archee), probabilites):
        candidat = modele.classes_[p.argmax()]
        score = float(p.max())
        garde = bool(score >= SEUIL and any(
            support[(f, candidat)] for f in row["familles"].split(";")
        ))
        resultats.append({"accession": row["accession"], "organisme": row["organisme"],
                          "etiquette": row["sucre"], "candidat": candidat, "score": score,
                          "proposition_retenue": garde})
    return {
        "effectif": int(test.sum()),
        "etiquettes": dict(Counter(y[test])),
        "propositions_retenues": sum(r["proposition_retenue"] for r in resultats),
        "propositions_retenues_correctes": sum(
            r["proposition_retenue"] and r["etiquette"] == r["candidat"] for r in resultats
        ),
        "details": resultats,
    }


def main():
    rows = donnees_uniprot()
    with np.load(ICI / "data" / "empreintes_uniprot.npz") as archive:
        if archive["revision"].item() != REVISION or archive["ids"].tolist() != [
            r["accession"] for r in rows
        ]:
            raise ValueError("Recalculer les empreintes UniProt pour ces références.")
        X = archive["X"]
    y = np.array([r["sucre"] for r in rows])
    familles = [famille_principale(r["familles"]) for r in rows]
    organismes = [r["organisme"] for r in rows]
    Z = X / np.linalg.norm(X, axis=1, keepdims=True)
    nombre, groupes = connected_components((Z @ Z.T) >= SEUIL_COSINUS, directed=False)
    with threadpool_limits(limits=4):
        rapport = {
            "encodeur": MODELE,
            "revision": REVISION,
            "exemples_par_classe": dict(Counter(y)),
            "groupes_cosinus": nombre,
            "seuil_cosinus": SEUIL_COSINUS,
            "par_groupes_cosinus": evaluer(X, y, familles, groupes, rows),
            "par_famille_cazy_principale": evaluer(X, y, familles, familles, rows),
            "par_organisme_uniprot": evaluer(X, y, familles, organismes, rows),
            "archees_tenues_a_ecart": evaluer_archees(X, y, rows),
        }
        modele = classifieur().fit(X, y)
    dossier = ICI / "resultats"
    dossier.mkdir(exist_ok=True)
    support = references_cazy(rows)
    joblib.dump({"classifieur": modele, "revision": REVISION, "support_cazy": dict(support)},
                dossier / "modele_sucres.joblib")
    (dossier / "evaluation.json").write_text(json.dumps(rapport, indent=2) + "\n", encoding="utf-8")
    for cle in ("par_groupes_cosinus", "par_famille_cazy_principale", "par_organisme_uniprot"):
        print(cle, rapport[cle]["esm2"], rapport[cle]["vote_cazy"], rapport[cle]["au_seuil"])


if __name__ == "__main__":
    main()
