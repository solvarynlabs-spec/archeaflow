"""Exporte les propositions de substrats pour sample1 ou un FASTA de CAZymes végétales."""

import argparse
import csv
from collections import defaultdict
from importlib import import_module
from pathlib import Path

import joblib
import numpy as np

from commun import ICI, MAX, REVISION, SEUIL, annotations_sample1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fasta", type=Path, help="FASTA de CAZymes de polysaccharides végétaux")
    parser.add_argument("--sortie", type=Path)
    args = parser.parse_args()
    if args.fasta and args.sortie is None:
        parser.error("--fasta nécessite --sortie")

    fichier = ICI / "resultats" / "modele_sucres.joblib"
    modele = joblib.load(fichier)
    if modele["revision"] != REVISION:
        raise ValueError("Le classifieur utilise une autre version d'ESM-2.")
    classifieur = modele["classifieur"]
    annotations = defaultdict(list)
    if args.fasta:
        esm = import_module("2_empreintes")
        fasta = esm.lire_fasta(args.fasta)
        genes = list(fasta)
        ids = [g for g in genes if 0 < len(fasta[g]) <= MAX]
        X = esm.empreintes([fasta[g] for g in ids], *esm.charger_esm()) if ids else None
    else:
        for row in annotations_sample1():
            annotations[row["gene_id"]].append(row)
        genes = list(annotations)
        with np.load(ICI / "data" / "empreintes_sample1.npz") as archive:
            if archive["revision"].item() != REVISION:
                raise ValueError("Recalculer les empreintes de sample1.")
            ids, X = archive["ids"].tolist(), archive["X"]
    probs = dict(zip(ids, classifieur.predict_proba(X))) if ids else {}
    sorties = []
    for gene in genes:
        rows = annotations[gene]
        familles = sorted({r["cazy_subfamily"] or r["cazyme_family"] for r in rows
                           if r["unclassified_family"].lower() != "true"})
        dbcan = sorted({r["substrate"] for r in rows if r["substrate"].strip()})
        score, candidat, prediction, support = "", "", "", ""
        if not args.fasta and not any(f.startswith(("GH", "PL")) for f in familles):
            statut = "hors_perimetre_cazy"
        elif gene not in probs:
            statut = "sequence_absente_ou_longueur_hors_limites"
        else:
            p = probs[gene]
            meilleur = int(p.argmax())
            candidat = classifieur.classes_[meilleur]
            score = f"{p[meilleur]:.4f}"
            support = max(
                (modele["support_cazy"].get((f.split("_")[0], candidat), 0) for f in familles),
                default=0,
            ) if not args.fasta else ""
            statut = "score_faible"
            if p[meilleur] >= SEUIL:
                statut = "couple_famille_substrat_non_observe"
                if args.fasta or support:
                    prediction = candidat
                    statut = "comparaison_dbcan" if dbcan else "hypothese_a_verifier"
        sorties.append({
            "gene": gene, "familles_cazy": "; ".join(familles),
            "dbcan_sub": "; ".join(dbcan), "substrat_propose": prediction,
            "meilleur_candidat": candidat, "score_modele": score,
            "references_cazy_max": support, "statut": statut,
        })
    if not sorties:
        raise SystemExit("Aucune séquence à annoter.")
    sortie = args.sortie or ICI / "resultats" / "predictions_sample1.tsv"
    with sortie.open("w", encoding="utf-8", newline="") as fichier:
        writer = csv.DictWriter(fichier, fieldnames=list(sorties[0]), delimiter="\t")
        writer.writeheader()
        writer.writerows(sorties)
    connues = sum(bool(r["dbcan_sub"]) for r in sorties)
    nouvelles = sum(r["statut"] == "hypothese_a_verifier" for r in sorties)
    print(f"{len(sorties)} protéines, {connues} annotations dbCAN-sub, {nouvelles} hypothèses nouvelles")


if __name__ == "__main__":
    main()
