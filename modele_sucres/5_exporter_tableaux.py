"""Reporte les prédictions par protéine dans les tableaux ArcheaFlow associés."""

import csv
from collections import defaultdict

from commun import ARCHEAFLOW, ICI, lire_tsv

COLONNES = {
    "substrat_propose": "esm2_substrat_propose",
    "meilleur_candidat": "esm2_meilleur_candidat",
    "score_modele": "esm2_score",
    "references_cazy_max": "esm2_references_cazy_max",
    "statut": "esm2_statut",
}
SORTIE = ICI / "resultats" / "tableaux" / "Announecement"


def ecrire(path, champs, rows, commentaire=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fichier:
        fichier.write(commentaire)
        writer = csv.DictWriter(fichier, fieldnames=champs, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)


def enrichir(source, cle, predictions):
    path = ARCHEAFLOW / source
    with path.open(encoding="utf-8", newline="") as fichier:
        lecteur = csv.DictReader(fichier, delimiter="\t")
        champs = lecteur.fieldnames
        lignes = [
            {**row, **{col: predictions.get(row[cle], {}).get(nom, "")
                       for nom, col in COLONNES.items()}}
            for row in lecteur
        ]
    ecrire(SORTIE / source, [*champs, *COLONNES.values()], lignes)
    return lignes


def main():
    rows = lire_tsv(ICI / "resultats" / "predictions_sample1.tsv")
    predictions = {r["gene"]: r for r in rows}
    canoniques = lire_tsv(ARCHEAFLOW / "canonical" / "cazyme_table.tsv")
    if {r["sample_id"] for r in canoniques} != {"sample1"} or (
        {r["gene_id"] for r in canoniques} != set(predictions)
    ):
        raise ValueError("Les prédictions ne correspondent pas aux gènes de la table canonique.")

    tables = {
        "canonical/cazyme_table.tsv": "gene_id",
        "canonical/cgc_gene_table.tsv": "gene_id",
        "canonical/gene_table.tsv": "gene_id",
        "canonical/protein_table.tsv": "gene_id",
        "annotation/dbcan/sample1/overview.tsv": "Gene ID",
        "annotation/dbcan/sample1/dbCAN_hmm_results.tsv": "Target Name",
        "annotation/dbcan/sample1/dbCANsub_hmm_results.tsv": "Target Name",
        "annotation/dbcan/sample1/cgc_standard_out.tsv": "Protein ID",
    }
    for source, cle in tables.items():
        enrichir(source, cle, predictions)

    par_famille = defaultdict(set)
    par_substrat = defaultdict(set)
    for row in canoniques:
        gene = row["gene_id"]
        substrat = predictions[gene]["substrat_propose"]
        if substrat:
            par_substrat[substrat].add(gene)
            famille = row["cazy_subfamily"] or row["cazyme_family"]
            if row["unclassified_family"].lower() != "true":
                par_famille[(famille, substrat)].add(gene)
    ecrire(SORTIE / "canonical" / "synthese_esm2_par_famille.tsv",
           ["genome_id", "famille_cazy", "substrat_esm2", "proteines_distinctes", "genes"],
           [{"genome_id": "sample1", "famille_cazy": famille, "substrat_esm2": substrat,
             "proteines_distinctes": len(genes), "genes": ";".join(sorted(genes))}
            for (famille, substrat), genes in sorted(par_famille.items())])
    ecrire(SORTIE / "canonical" / "synthese_esm2_par_substrat.tsv",
           ["genome_id", "substrat_esm2", "proteines_distinctes", "genes"],
           [{"genome_id": "sample1", "substrat_esm2": substrat,
             "proteines_distinctes": len(genes), "genes": ";".join(sorted(genes))}
            for substrat, genes in sorted(par_substrat.items())])

    matrices = sorted((ARCHEAFLOW / "canonical").glob("cazyme_matr*.tsv"))
    matrices += sorted((ARCHEAFLOW / "canonical").glob("cazyme_presence_absence*.tsv"))
    for path in matrices:
        with path.open(encoding="utf-8", newline="") as fichier:
            commentaire = fichier.readline()
            lecteur = csv.DictReader(fichier, delimiter="\t")
            champs, lignes = lecteur.fieldnames, list(lecteur)
        effectifs = defaultdict(set)
        for row in canoniques:
            famille = row["cazy_subfamily"] or row["cazyme_family"]
            if famille not in champs or row["unclassified_family"].lower() == "true":
                continue
            if "tier=consensus" in commentaire and row["consensus_call"].lower() != "true":
                continue
            gene = row["gene_id"]
            substrat = predictions[gene]["substrat_propose"]
            if substrat:
                effectifs[(row["genome_id"], substrat)].add(gene)
        colonnes = {s: f"esm2_{s}" for s in sorted(par_substrat)}
        for row in lignes:
            for substrat, col in colonnes.items():
                n = len(effectifs[(row["genome_id"], substrat)])
                row[col] = int(n > 0) if "presence_absence" in path.name else n
        ecrire(SORTIE / "canonical" / path.name, [*champs, *colonnes.values()], lignes, commentaire)

    source = "canonical/substrate_matrix.tsv"
    lignes = lire_tsv(ARCHEAFLOW / source)
    colonnes = [f"esm2_{s}" for s in sorted(par_substrat)]
    champs = [*lignes[0], *colonnes]
    for row in lignes:
        for substrat, col in zip(sorted(par_substrat), colonnes):
            row[col] = len(par_substrat[substrat]) if row["genome_id"] == "sample1" else 0
    ecrire(SORTIE / source, champs, lignes)

    par_cgc = defaultdict(set)
    for row in lire_tsv(ARCHEAFLOW / "canonical" / "cgc_gene_table.tsv"):
        gene = row["gene_id"]
        substrat = predictions.get(gene, {}).get("substrat_propose")
        if substrat:
            par_cgc[f'{row["contig_id"]}|{row["cgc_id"]}'].add((gene, substrat))
    dossier = "annotation/dbcan/sample1"
    source = f"{dossier}/substrate_prediction.tsv"
    dbcan = lire_tsv(ARCHEAFLOW / source)
    par_id = {r["#cgcid"]: r for r in dbcan}
    champs = [*dbcan[0], "esm2_substrats_des_proteines", "esm2_proteines_et_substrats"]
    ecrire(SORTIE / source, champs, [
        {"#cgcid": cgc, **par_id.get(cgc, {}),
         "esm2_substrats_des_proteines": ";".join(sorted({s for _, s in par_cgc[cgc]})),
         "esm2_proteines_et_substrats": ";".join(f"{g}={s}" for g, s in sorted(par_cgc[cgc]))}
        for cgc in sorted(par_id.keys() | par_cgc.keys())
    ])
    print(f"{len(tables) + len(matrices) + 4} tableaux exportés dans {SORTIE}")


if __name__ == "__main__":
    main()

