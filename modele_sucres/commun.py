"""Entrées et paramètres partagés par les étapes du modèle."""

import csv
from collections import Counter, defaultdict
from pathlib import Path

ICI = Path(__file__).resolve().parent
ARCHEAFLOW = ICI.parent / "archeaflow" / "Announecement"
CAZ = ARCHEAFLOW / "canonical" / "cazyme_table.tsv"
MODELE = "facebook/esm2_t6_8M_UR50D"
REVISION = "c731040fcd8d73dceaa04b0a8e6329b345b0f5df"
MAX = 1022
SEUIL = 0.60
MIN_EXEMPLES = 30

# Activités de dégradation de polysaccharides végétaux.
EC_SUBSTRAT = {
    "cellulose": {"3.2.1.4", "3.2.1.91", "3.2.1.176"},
    "xylan": {"3.2.1.8", "3.2.1.136", "3.2.1.156"},
    "starch": {"3.2.1.1", "3.2.1.2", "3.2.1.3", "3.2.1.41", "3.2.1.60"},
    "pectin": {"3.2.1.15", "3.2.1.67", "3.2.1.82", "4.2.2.2", "4.2.2.9", "4.2.2.10"},
    "mannan": {"3.2.1.78"},
    "arabinan": {"3.2.1.99"},
    "xyloglucan": {"3.2.1.151"},
}


def lire_tsv(path):
    with path.open(encoding="utf-8", newline="") as fichier:
        return list(csv.DictReader(fichier, delimiter="\t"))


def donnees_uniprot():
    par_sequence = defaultdict(dict)
    for row in lire_tsv(ICI / "data" / "enzymes_uniprot.tsv"):
        sequence = row["sequence"]
        ecs = {ec.strip() for ec in row["ec"].split(";") if ec.strip()}
        if 50 <= len(sequence) <= MAX:
            par_sequence[sequence][row["accession"]] = (row, ecs)
    rows = []
    for entrees in par_sequence.values():
        ecs = set().union(*(ec for _, ec in entrees.values()))
        for substrat, activites in EC_SUBSTRAT.items():
            if ecs and ecs <= activites:
                row, _ = next(iter(entrees.values()))
                rows.append({**row, "sucre": substrat})
                break
    effectifs = Counter(row["sucre"] for row in rows)
    return [row for row in rows if effectifs[row["sucre"]] >= MIN_EXEMPLES]


def annotations_sample1():
    return [row for row in lire_tsv(CAZ) if row["sample_id"] == "sample1"]
