"""Applique le modèle de substrats aux neuf tableaux de Guerrero."""

import argparse
import csv
import importlib
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import joblib

from commun import ICI, MAX, REVISION, SEUIL, lire_tsv


TABLES = {
    "cazyme_table.tsv": "gene_id",
    "gene_table.tsv": "gene_id",
    "protein_table.tsv": "gene_id",
    "cgc_gene_table.tsv": "gene_id",
    "sulfatase_table.tsv": "target_id",
    "amp_table.tsv": "target_id",
    "arg_table(1).tsv": "gene_id",
    "cgc_annotation_matrix.tsv": None,
    "proteome_pi_profile.tsv": None,
}
CLASSES = ("cellulose", "mannan", "pectin", "starch", "xylan")
COLONNES = ("esm2_substrat_propose", "esm2_meilleur_candidat", "esm2_score",
            "esm2_references_cazy_max", "esm2_statut")
STATUTS_RENSEIGNES = {"hypothese_a_verifier", "comparaison_dbcan"}


def cle(row, champ="gene_id"):
    return row["genome_id"], row[champ]


def fichier_tsv(path):
    return path.open(encoding="utf-8-sig", newline="")


def indexer(path, champs):
    with fichier_tsv(path) as fichier:
        for row in csv.DictReader(fichier, delimiter="\t"):
            yield {champ: row[champ] for champ in champs}


def predire(source):
    modele = joblib.load(ICI / "resultats" / "modele_sucres.joblib")
    if modele["revision"] != REVISION:
        raise ValueError("Le modèle n'utilise pas la révision ESM-2 attendue.")
    support = modele["support_cazy"]
    familles_apprises = {famille for famille, _ in support}
    annotations = defaultdict(set)
    dbcan = set()
    for row in indexer(source / "cazyme_table.tsv",
                       ("genome_id", "gene_id", "base_family", "unclassified_family", "substrate")):
        g = cle(row)
        familles = annotations[g]
        if row["unclassified_family"].lower() != "true":
            familles.add(row["base_family"])
        if row["substrate"].strip():
            dbcan.add(g)

    candidats = {g for g, familles in annotations.items() if familles & familles_apprises}
    seqs = {}
    for row in indexer(source / "protein_table.tsv", ("genome_id", "gene_id", "sequence")):
        g = cle(row)
        if g in candidats:
            seq = "".join(row["sequence"].split()).upper().removesuffix("*")
            if g in seqs and seqs[g] != seq:
                raise ValueError(f"Séquences contradictoires pour {g}.")
            seqs[g] = seq

    a_encoder = {g: seq for g, seq in seqs.items()
                 if 0 < len(seq) <= MAX and re.fullmatch(r"[ACDEFGHIKLMNPQRSTVWYBXZOU]+", seq)}
    print(f"{len(annotations)} CAZymes distinctes, {len(candidats)} familles couvertes par gène, "
          f"{len(a_encoder)} séquences admissibles", flush=True)
    resultats = {
        g: dict(zip(COLONNES, ("", "", "", "", "sequence_indisponible"
                    if g in candidats else "famille_hors_perimetre")))
        for g in annotations
    }
    if a_encoder:
        esm = importlib.import_module("2_empreintes")
        uniques = list(dict.fromkeys(a_encoder.values()))
        vecteurs = esm.empreintes(uniques, *esm.charger_esm())
        classifieur = modele["classifieur"]
        par_seq = dict(zip(uniques, classifieur.predict_proba(vecteurs)))
        for g, seq in a_encoder.items():
            p = par_seq[seq]
            i = p.argmax()
            candidat = str(classifieur.classes_[i])
            score = p[i]
            n = max(support.get((f, candidat), 0) for f in annotations[g])
            proposition = ""
            if score < SEUIL:
                statut = "score_faible"
            elif not n:
                statut = "couple_famille_substrat_non_observe"
            else:
                proposition = candidat
                statut = "comparaison_dbcan" if g in dbcan else "hypothese_a_verifier"
            resultats[g] = dict(zip(COLONNES, (proposition, candidat, f"{score:.4f}", n, statut)))
    return resultats, seqs


def exporter(source, sortie, predictions, seqs):
    membres = {cle(r) for r in indexer(source / "cgc_gene_table.tsv", ("genome_id", "gene_id"))}
    sys.path.insert(0, str(ICI.parent / "archeaflow" / "bin" / "builders"))
    from build_proteome_table import isoelectric_point, pi_bin

    par_cgc = Counter()
    par_pi = Counter()
    for g, r in predictions.items():
        s = r["esm2_substrat_propose"]
        if s:
            if g in membres:
                par_cgc[g[0], s] += 1
            par_pi[g[0], pi_bin(isoelectric_point(seqs[g])), s] += 1

    sortie.mkdir(parents=True, exist_ok=True)
    bilan = []
    for name, champ in TABLES.items():
        champs_ajoutes = COLONNES if champ else tuple(f"esm2_n_{s}" for s in CLASSES)
        n = correspondances = retenues = 0
        with fichier_tsv(source / name) as entree, (sortie / name).open(
            "w", encoding="utf-8", newline=""
        ) as fichier:
            lecteur = csv.DictReader(entree, delimiter="\t")
            assert not set(lecteur.fieldnames) & set(champs_ajoutes), name
            writer = csv.DictWriter(fichier, fieldnames=[*lecteur.fieldnames, *champs_ajoutes],
                                    delimiter="\t")
            writer.writeheader()
            for row in lecteur:
                n += 1
                if champ:
                    valeurs = predictions.get(cle(row, champ))
                    correspondances += valeurs is not None
                    if valeurs is None:
                        valeurs = {"esm2_statut": "sans_correspondance_cazyme"}
                    retenues += valeurs["esm2_statut"] in STATUTS_RENSEIGNES
                else:
                    genome = row["genome_id"]
                    valeurs = {
                        f"esm2_n_{s}": par_pi[genome, float(row["pi_bin"]), s]
                        if name == "proteome_pi_profile.tsv" else par_cgc[genome, s]
                        for s in CLASSES
                    }
                    retenues += any(valeurs.values())
                writer.writerow({**row, **valeurs})
        with fichier_tsv(source / name) as original, fichier_tsv(sortie / name) as enrichi:
            avant = csv.reader(original, delimiter="\t")
            apres = csv.reader(enrichi, delimiter="\t")
            from itertools import zip_longest
            for r, t in zip_longest(avant, apres):
                assert r is not None and t is not None and t[:len(r)] == r, name
        bilan.append([name, n, correspondances if champ else "", retenues])
    with (sortie / "bilan_export.tsv").open("w", encoding="utf-8", newline="") as fichier:
        writer = csv.writer(fichier, delimiter="\t")
        if len(bilan) != 9:
            raise AssertionError("Neuf tableaux attendus.")
        writer.writerow(("tableau", "lignes", "lignes_liees_a_une_cazyme",
                         "lignes_avec_proposition_ou_compte_positif"))
        writer.writerows(bilan)
    return bilan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--sortie", type=Path, required=True)
    args = parser.parse_args()
    if args.source.resolve() == args.sortie.resolve():
        raise ValueError("Choisir un dossier de sortie distinct des originaux.")
    predictions, seqs = predire(args.source)
    bilan = exporter(args.source, args.sortie, predictions, seqs)
    statuts = Counter(r["esm2_statut"] for r in predictions.values())
    classes = Counter(r["esm2_substrat_propose"] for r in predictions.values()
                       if r["esm2_statut"] == "hypothese_a_verifier")
    note = (
        "Guerrero A5 10M — 9 tableaux enrichis\n\n"
        "Les colonnes originales ont été vérifiées ligne par ligne.\n"
        f"Statuts sur les protéines CAZymes distinctes : {dict(statuts)}\n"
        f"Hypothèses sans substrat d'origine, par classe : {dict(classes)}\n\n"
        "Jointure par génome et identifiant exact du gène ou de la protéine.\n"
        "Sulfatase, AMP et ARG : report uniquement lorsqu'un identifiant correspond "
        "à une CAZyme du tableau fourni. Le modèle ne prédit ni activité de sulfatase, "
        "ni activité antimicrobienne, ni résistance.\n"
        "Matrice CGC : comptage des protéines distinctes par génome et substrat parmi "
        "les protéines présentes dans cgc_gene_table.\n"
        "Profil de pI : comptage par intervalle pI calculé avec la fonction ArcheaFlow, "
        "sur les protéines portant une proposition ESM-2.\n"
        "Propositions exploratoires, limitées aux cinq substrats du modèle et aux "
        "couples famille–substrat observés dans le corpus.\n"
    )
    (args.sortie / "LISEZ_MOI.txt").write_text(note, encoding="utf-8")
    with ZipFile(args.sortie.with_suffix(".zip"), "w", ZIP_DEFLATED) as archive:
        for name in [*TABLES, "bilan_export.tsv", "LISEZ_MOI.txt"]:
            archive.write(args.sortie / name, name)
    with ZipFile(args.sortie.with_suffix(".zip")) as archive:
        assert archive.testzip() is None
    print(dict(statuts), dict(classes), bilan, flush=True)


if __name__ == "__main__":
    main()
