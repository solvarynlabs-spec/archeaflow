"""Version 2 du modèle : réponse « autre sucre », couches ESM-2 multiples,
fusion avec la règle des familles CAZy et scores calibrés.

Étapes :
    python 8_ameliorer.py empreintes    # calcule les empreintes de toutes les références (GPU conseillé)
    python 8_ameliorer.py comparer      # compare l'ancien et le nouveau modèle sur les mêmes découpages
    python 8_ameliorer.py entrainer     # entraîne le modèle final v2 et écrit resultats/v2/
"""

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from importlib import import_module

import joblib
import numpy as np
import torch
from scipy.optimize import minimize_scalar
from scipy.sparse.csgraph import connected_components
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from commun import EC_SUBSTRAT, ICI, MAX, MODELE, REVISION, SEUIL, lire_tsv

SUCRES = ("cellulose", "xylan", "starch", "pectin", "mannan")
AUTRE = "other"
# Étiquettes du TSV proches des cinq sucres : ni sûres pour un des cinq, ni sûres pour « autre ».
DOUTEUX = {"starch/glycogen", "cellulose", "xylan", "pectin", "mannan"}
# v2 : EC qui agissent clairement sur l'amidon ou le xylane mais absents de la liste v1
# (isoamylase GH13_11, amylomaltase GH77, CGTase, débranchante ; β-xylosidase, α-glucuronidase GH67).
EC_V2 = {s: set(v) for s, v in EC_SUBSTRAT.items()}
EC_V2["starch"] |= {"3.2.1.68", "2.4.1.25", "2.4.1.19", "3.2.1.33", "3.2.1.133", "3.2.1.98", "3.2.1.135"}
EC_V2["xylan"] |= {"3.2.1.37", "3.2.1.139", "3.2.1.131"}
# Encodeurs possibles. 150M : 30 couches, on garde les couches 5, 10, …, 30 (6 couches comme pour 8M).
ENCODEURS = {
    "8m": {"nom": MODELE, "revision": REVISION, "dossier": ICI / ".esm2", "couches": [0, 1, 2, 3, 4, 5, 6], "suffixe": ""},
    "150m": {"nom": "facebook/esm2_t30_150M_UR50D", "revision": "a695f6045e2e32885fa60af20c13cb35398ce30c",
             "dossier": ICI / ".esm2_150m", "couches": [0, 5, 10, 15, 20, 25, 30], "suffixe": "_150m"},
}
DEFAUT = "150m"
ENC = ENCODEURS[os.environ.get("ESM_ENCODEUR", DEFAUT)]
EMP = ICI / "data" / f"empreintes_v2{ENC['suffixe']}.npz"
SORTIE = ICI / "resultats" / f"v2{ENC['suffixe']}"
SEUIL_COSINUS = 0.99


# ---------------------------------------------------------------- données
def familles_gh_pl(texte):
    return sorted({f for f in texte.split(";") if f.startswith(("GH", "PL"))})


def donnees_v2():
    """Cinq sucres (même règle EC que v1) + « autre » : GH/PL dont l'activité vise un autre substrat."""
    par_seq = defaultdict(list)
    for row in lire_tsv(ICI / "data" / "enzymes_uniprot.tsv"):
        if 50 <= len(row["sequence"]) <= MAX:
            par_seq[row["sequence"]].append(row)
    rows = []
    for seq, entrees in par_seq.items():
        ecs = {e.strip() for r in entrees for e in r["ec"].split(";") if e.strip()}
        row = entrees[0]
        etiquette = None
        for s in SUCRES:
            if ecs and ecs <= EC_V2[s]:
                etiquette = s
                break
        if etiquette is None:
            plantes = set().union(*(EC_V2[s] for s in SUCRES))
            labels = {r["sucre"] for r in entrees}
            if ecs and not ecs & plantes and not labels & DOUTEUX and familles_gh_pl(row["familles"]):
                etiquette = AUTRE
        if etiquette:
            rows.append({**row, "y": etiquette})
    return rows


# ---------------------------------------------------------------- empreintes
@torch.inference_mode()
def empreintes_couches(seqs, tok, modele, appareil):
    """Moyenne des résidus pour chaque couche (embeddings + 6 couches pour ESM-2 8M)."""
    garder = ENC["couches"]
    sortie = np.empty((len(seqs), len(garder), modele.config.hidden_size), dtype=np.float32)
    ordre = sorted(range(len(seqs)), key=lambda i: len(seqs[i]))
    debut = 0
    while debut < len(ordre):
        longueur = len(seqs[ordre[debut]]) + 2
        lot = ordre[debut:debut + min(16, 4096 // longueur)]
        tokens = tok([seqs[i] for i in lot], padding=True, return_tensors="pt",
                     return_special_tokens_mask=True).to(appareil)
        speciaux = tokens.pop("special_tokens_mask")
        masque = (tokens["attention_mask"].bool() & ~speciaux.bool()).unsqueeze(-1)
        etats = modele(**tokens, output_hidden_states=True).hidden_states
        for c, k in enumerate(garder):
            h = etats[k]
            sortie[lot, c] = ((h * masque).sum(1) / masque.sum(1)).float().cpu().numpy()
        debut += len(lot)
        if debut // 500 != (debut - len(lot)) // 500 or debut == len(ordre):
            print(f"{debut}/{len(seqs)}", file=sys.stderr, flush=True)
    return sortie


def charger_esm():
    """Charge l'encodeur choisi, uniquement depuis les poids locaux à la révision fixée."""
    from transformers import AutoModel, AutoTokenizer
    if ENC["nom"] == MODELE:
        return import_module("2_empreintes").charger_esm()
    dossier = ENC["dossier"]
    if not (dossier / "model.safetensors").is_file():
        raise SystemExit(f"Poids absents : {dossier}")
    appareil = "cuda" if torch.cuda.is_available() else "cpu"
    tok = AutoTokenizer.from_pretrained(str(dossier))
    modele = AutoModel.from_pretrained(str(dossier), use_safetensors=True, add_pooling_layer=False).to(appareil).eval()
    return tok, modele, appareil


def etape_empreintes():
    tok, modele, appareil = charger_esm()
    print("Calcul sur", appareil, flush=True)
    rows = donnees_v2()
    X = empreintes_couches([r["sequence"] for r in rows], tok, modele, appareil)
    np.savez_compressed(EMP, ids=[r["accession"] for r in rows], X=X, revision=ENC["revision"])
    print(len(rows), "références :", dict(Counter(r["y"] for r in rows)))


def charger():
    rows = donnees_v2()
    with np.load(EMP) as a:
        if a["revision"].item() != ENC["revision"] or a["ids"].tolist() != [r["accession"] for r in rows]:
            raise SystemExit("Relancer : python 8_ameliorer.py empreintes")
        return rows, a["X"]


def caracteristiques(X, mode):
    if mode == "derniere":
        return X[:, -1]
    if mode == "couches":
        return X[:, 1:].reshape(len(X), -1)          # 6 couches concaténées
    raise ValueError(mode)


# ---------------------------------------------------------------- modèles
def classifieur(C, equilibre):
    return make_pipeline(StandardScaler(),
                         LogisticRegression(C=C, max_iter=3000, class_weight="balanced" if equilibre else None))


def prior_familles(rows_train, y_train, classes):
    compte = defaultdict(Counter)
    for r, y in zip(rows_train, y_train):
        for f in familles_gh_pl(r["familles"]):
            compte[f.split("_")[0]][y] += 1
    return compte, list(classes)


def appliquer_prior(p, rows, prior, poids):
    """p ∝ p_modèle × (fréquence lissée du sucre dans la famille)^poids ; famille inconnue → modèle seul."""
    compte, classes = prior
    out = p.copy()
    for i, r in enumerate(rows):
        fams = [f.split("_")[0] for f in familles_gh_pl(r["familles"])]
        c = Counter()
        for f in fams:
            c.update(compte.get(f, {}))
        n = sum(c.values())
        if n:
            q = np.array([(c[k] + 0.5) / (n + 0.5 * len(classes)) for k in classes])
            out[i] = p[i] * q ** poids
            out[i] /= out[i].sum()
    return out


def temperature(p, y_idx):
    """Température qui rend les scores honnêtes (log-vraisemblance maximale)."""
    lp = np.log(np.clip(p, 1e-12, 1))
    def nll(t):
        z = lp / t
        z -= z.max(1, keepdims=True)
        q = np.exp(z) / np.exp(z).sum(1, keepdims=True)
        return -np.log(np.clip(q[np.arange(len(y_idx)), y_idx], 1e-12, 1)).mean()
    return minimize_scalar(nll, bounds=(0.3, 5), method="bounded").x


def chauffer(p, t):
    z = np.log(np.clip(p, 1e-12, 1)) / t
    z -= z.max(1, keepdims=True)
    q = np.exp(z)
    return q / q.sum(1, keepdims=True)


def ece(p, y_idx, bins=10):
    conf, pred = p.max(1), p.argmax(1)
    juste = pred == y_idx
    e = 0.0
    for a in range(bins):
        m = (conf > a / bins) & (conf <= (a + 1) / bins)
        if m.any():
            e += m.mean() * abs(juste[m].mean() - conf[m].mean())
    return float(e)


class Modele:
    def __init__(self, mode="couches", C=0.02, equilibre=True, poids=1.0, calibrer=True):
        self.mode, self.C, self.equilibre, self.poids, self.calibrer = mode, C, equilibre, poids, calibrer

    def _brut(self, X, y, rows):
        clf = classifieur(self.C, self.equilibre).fit(caracteristiques(X, self.mode), y)
        return clf, prior_familles(rows, y, clf.classes_)

    def fit(self, X, y, rows, groupes):
        self.clf, self.prior = self._brut(X, y, rows)
        self.classes_ = self.clf.classes_
        self.T = 1.0
        if self.calibrer:   # température apprise hors échantillon, à l'intérieur des données d'entraînement
            p = np.zeros((len(y), len(self.classes_)))
            for tr, te in StratifiedGroupKFold(4, shuffle=True, random_state=1).split(X, y, groupes):
                clf, prior = self._brut(X[tr], y[tr], [rows[i] for i in tr])
                pp = np.zeros((len(te), len(self.classes_)))
                pp[:, np.searchsorted(self.classes_, clf.classes_)] = clf.predict_proba(caracteristiques(X[te], self.mode))
                p[te] = self._fusion(pp, [rows[i] for i in te], prior)
            self.T = temperature(p, np.searchsorted(self.classes_, y))
        return self

    def _fusion(self, p, rows, prior):
        return appliquer_prior(p, rows, prior, self.poids) if self.poids else p

    def predict_proba(self, X, rows, avec_familles=True):
        p = self.clf.predict_proba(caracteristiques(X, self.mode))
        if avec_familles:
            p = self._fusion(p, rows, self.prior)
        return chauffer(p, self.T)


# ---------------------------------------------------------------- comparaison
def decoupages(rows, X):
    # Mêmes groupes « nouvelles enzymes » quel que soit l'encodeur : ceux de l'ESM-2 8M.
    base = ICI / "data" / "empreintes_v2.npz"
    ref = X[:, -1]
    if ENC["suffixe"] and base.exists():
        with np.load(base) as a:
            if a["ids"].tolist() == [r["accession"] for r in rows]:
                ref = a["X"][:, -1]
    Z = ref / np.linalg.norm(ref, axis=1, keepdims=True)
    _, cos = connected_components((Z @ Z.T) >= SEUIL_COSINUS, directed=False)
    fam = [next(iter(familles_gh_pl(r["familles"])), "").split("_")[0] for r in rows]
    org = [r["organisme"] for r in rows]
    return {"nouvelles_enzymes": cos, "organismes_inconnus": org, "familles_inconnues": fam}


def regle_famille(rows_train, y_train, rows_test, majorite):
    compte = defaultdict(Counter)
    for r, y in zip(rows_train, y_train):
        for f in familles_gh_pl(r["familles"]):
            compte[f.split("_")[0]][y] += 1
    out = []
    for r in rows_test:
        c = Counter()
        for f in familles_gh_pl(r["familles"]):
            c.update(compte.get(f.split("_")[0], {}))
        out.append(c.most_common(1)[0][0] if c else majorite)
    return np.array(out)


def evaluer(rows, X, y, groupes, fabriques):
    res = {nom: {"pred": np.empty(len(y), dtype=object), "p": np.zeros((len(y), len(np.unique(y))))}
           for nom in list(fabriques) + ["regle_famille"]}
    classes = np.unique(y)
    for tr, te in StratifiedGroupKFold(5, shuffle=True, random_state=0).split(X, y, groupes):
        rtr, rte = [rows[i] for i in tr], [rows[i] for i in te]
        for nom, fab in fabriques.items():
            m = fab().fit(X[tr], y[tr], rtr, np.asarray(groupes)[tr])
            p = np.zeros((len(te), len(classes)))
            p[:, np.searchsorted(classes, m.classes_)] = m.predict_proba(X[te], rte)
            res[nom]["p"][te] = p
            res[nom]["pred"][te] = classes[p.argmax(1)]
        res["regle_famille"]["pred"][te] = regle_famille(rtr, y[tr], rte, Counter(y[tr]).most_common(1)[0][0])
    y_idx = np.searchsorted(classes, y)
    sortie = {}
    cinq = np.isin(y, SUCRES)
    for nom, r in res.items():
        d = {"exactitude": float((r["pred"] == y).mean()),
             "exactitude_5_sucres": float((r["pred"][cinq] == y[cinq]).mean())}
        if nom != "regle_famille":
            p = r["p"]
            d["erreur_calibration"] = ece(p, y_idx)
            garde = p.max(1) >= SEUIL
            d["au_seuil"] = {"couverture": float(garde.mean()),
                             "exactitude": float((r["pred"][garde] == y[garde]).mean()) if garde.any() else None}
            if AUTRE in classes:
                autre = y == AUTRE
                d["autre_reconnu"] = float((r["pred"][autre] == AUTRE).mean()) if autre.any() else None
                d["faux_sucre_sur_autre"] = float(((r["pred"][autre] != AUTRE) & garde[autre]).mean()) if autre.any() else None
            d["rappel"] = {c: float((r["pred"][y == c] == c).mean()) for c in classes}
        sortie[nom] = d
    return sortie


def etape_comparer():
    rows, X = charger()
    y = np.array([r["y"] for r in rows])
    cinq = np.isin(y, SUCRES)
    rows5, X5, y5 = [r for r, k in zip(rows, cinq) if k], X[cinq], y[cinq]
    variantes = {
        "v1_ancien": lambda: Modele("derniere", 0.05, False, 0, False),
        "couches": lambda: Modele("couches", 0.02, True, 0, False),
        "couches_familles": lambda: Modele("couches", 0.02, True, 1.0, False),
        "v2_complet": lambda: Modele("couches", 0.02, True, 1.0, True),
    }
    rapport = {"references": dict(Counter(y)), "cinq_sucres": {}, "six_classes": {}}
    with threadpool_limits(limits=4):
        for nom, g in decoupages(rows5, X5).items():
            rapport["cinq_sucres"][nom] = evaluer(rows5, X5, y5, g, variantes)
            print("5 sucres", nom, {k: round(v["exactitude"], 3) for k, v in rapport["cinq_sucres"][nom].items()}, flush=True)
        six = {"v1_ancien": variantes["v1_ancien"], "v2_complet": variantes["v2_complet"]}
        for nom, g in decoupages(rows, X).items():
            rapport["six_classes"][nom] = evaluer(rows, X, y, g, six)
            print("6 classes", nom, {k: round(v["exactitude"], 3) for k, v in rapport["six_classes"][nom].items()}, flush=True)
    SORTIE.mkdir(parents=True, exist_ok=True)
    (SORTIE / "comparaison.json").write_text(json.dumps(rapport, indent=2) + "\n", encoding="utf-8")


def etape_entrainer():
    rows, X = charger()
    y = np.array([r["y"] for r in rows])
    groupes = decoupages(rows, X)["nouvelles_enzymes"]
    with threadpool_limits(limits=4):
        m = Modele().fit(X, y, rows, groupes)
    SORTIE.mkdir(parents=True, exist_ok=True)
    joblib.dump({"modele": m, "revision": ENC["revision"], "encodeur": ENC["nom"], "classes": list(m.classes_),
                 "references": dict(Counter(y))}, SORTIE / "modele_sucres_v2.joblib")
    print("Modèle v2 écrit, température", round(m.T, 3), dict(Counter(y)))


def charger_v2():
    m = joblib.load(SORTIE / "modele_sucres_v2.joblib")
    if m["revision"] != ENC["revision"]:
        raise RuntimeError("Les poids ESM-2 et le classifieur v2 ne correspondent pas.")
    return m["modele"]


def familles_connues(modele):
    return set(modele.prior[0])


def statut_v2(modele, p, familles, dbcan):
    """Décision lisible pour un gène de sample1."""
    classes = list(modele.classes_)
    i = int(p.argmax())
    candidat, score = classes[i], float(p[i])
    if not any(f.startswith(("GH", "PL")) for f in familles):
        return candidat, score, "", "hors_perimetre_cazy"
    if score < SEUIL:
        return candidat, score, "", "score_faible"
    if candidat == AUTRE:
        return candidat, score, AUTRE, "autre_sucre"
    connue = any(f.split("_")[0] in familles_connues(modele) for f in familles)
    if not connue:
        return candidat, score, "", "famille_jamais_vue"
    return candidat, score, candidat, "comparaison_dbcan" if dbcan else "hypothese_a_verifier"


def etape_predire():
    import csv
    from commun import ARCHEAFLOW, annotations_sample1
    modele = charger_v2()
    esm = import_module("2_empreintes")
    annotations = defaultdict(list)
    for row in annotations_sample1():
        annotations[row["gene_id"]].append(row)
    fasta = esm.lire_fasta(ARCHEAFLOW / "annotation" / "dbcan" / "sample1" / "uniInput.faa")
    ids = [g for g in annotations if 0 < len(fasta.get(g, "")) <= MAX]
    tok, enc, appareil = charger_esm()
    X = empreintes_couches([fasta[g] for g in ids], tok, enc, appareil)
    lignes = []
    for g in annotations:
        rows = annotations[g]
        familles = sorted({r["cazy_subfamily"] or r["cazyme_family"] for r in rows
                           if r["unclassified_family"].lower() != "true"})
        dbcan = sorted({r["substrate"] for r in rows if r["substrate"].strip()})
        ligne = {"gene": g, "familles_cazy": "; ".join(familles), "dbcan_sub": "; ".join(dbcan)}
        if g in ids:
            p = modele.predict_proba(X[[ids.index(g)]], [{"familles": ";".join(familles)}])[0]
            cand, score, prop, statut = statut_v2(modele, p, familles, dbcan)
            ligne.update({"substrat_propose": prop, "meilleur_candidat": cand, "score_modele": f"{score:.4f}",
                          "famille_connue": str(any(f.split("_")[0] in familles_connues(modele) for f in familles)),
                          "statut": statut,
                          **{f"p_{c}": f"{v:.4f}" for c, v in zip(modele.classes_, p)}})
        else:
            ligne.update({"substrat_propose": "", "meilleur_candidat": "", "score_modele": "", "famille_connue": "",
                          "statut": "sequence_absente_ou_longueur_hors_limites"
                          if any(f.startswith(("GH", "PL")) for f in familles) else "hors_perimetre_cazy"})
        lignes.append(ligne)
    champs = list(dict.fromkeys(k for l in lignes for k in l))
    with (SORTIE / "predictions_sample1.tsv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=champs, delimiter="\t", restval="")
        w.writeheader()
        w.writerows(lignes)
    print(Counter(l["statut"] for l in lignes))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("etape", choices=["empreintes", "comparer", "entrainer", "predire"])
    # Passer par le module importé : le modèle enregistré reste lisible depuis le serveur.
    mod = import_module("8_ameliorer")
    getattr(mod, "etape_" + ap.parse_args().etape)()
