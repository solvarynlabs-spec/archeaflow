"""Etape 1 : telecharger les enzymes des sucres d'UniProt et leur donner un sucre cible.

Le sucre vient du numero EC (l'activite prouvee de l'enzyme).
Exemple : EC 3.2.1.8 = xylanase, donc le sucre est le xylane.
Une enzyme dont les EC menent a plusieurs sucres differents est retiree (etiquette ambigue).
Une enzyme dont aucun EC n'est dans la table devient "other" : le modele apprend aussi a dire
"aucun de ces sucres".
"""
import csv, io, re, sys, time, urllib.parse, urllib.request
from collections import Counter
from pathlib import Path

ICI = Path(__file__).parent
SORTIE = ICI / "data" / "enzymes_uniprot.tsv"

# EC -> sucre cible. Seulement des EC dont le sucre est clair.
EC_SUCRE = {
    # cellulose
    "3.2.1.4": "cellulose", "3.2.1.91": "cellulose", "3.2.1.176": "cellulose", "3.2.1.74": "cellulose", "2.4.1.12": "cellulose",
    # beta-glucanes (laminarine, lichenine...)
    "3.2.1.6": "beta-glucan", "3.2.1.39": "beta-glucan", "3.2.1.58": "beta-glucan", "3.2.1.73": "beta-glucan", "2.4.1.34": "beta-glucan",
    # xylane
    "3.2.1.8": "xylan", "3.2.1.37": "xylan", "3.2.1.136": "xylan", "3.2.1.156": "xylan", "3.1.1.72": "xylan", "3.2.1.131": "xylan", "3.2.1.139": "xylan",
    # amidon et glycogene (alpha-glucanes)
    "3.2.1.1": "starch/glycogen", "3.2.1.2": "starch/glycogen", "3.2.1.3": "starch/glycogen", "3.2.1.20": "starch/glycogen",
    "3.2.1.41": "starch/glycogen", "3.2.1.68": "starch/glycogen", "3.2.1.133": "starch/glycogen", "3.2.1.10": "starch/glycogen",
    "3.2.1.33": "starch/glycogen", "2.4.1.18": "starch/glycogen", "2.4.1.25": "starch/glycogen", "2.4.1.1": "starch/glycogen",
    "2.4.1.21": "starch/glycogen", "2.4.1.11": "starch/glycogen", "2.4.1.19": "starch/glycogen", "3.2.1.98": "starch/glycogen", "3.2.1.60": "starch/glycogen",
    # pectine
    "3.2.1.15": "pectin", "3.2.1.67": "pectin", "3.2.1.82": "pectin", "4.2.2.2": "pectin", "4.2.2.10": "pectin", "4.2.2.9": "pectin",
    "3.1.1.11": "pectin", "4.2.2.23": "pectin", "3.2.1.171": "pectin", "3.2.1.172": "pectin", "3.2.1.173": "pectin", "3.2.1.174": "pectin",
    # chitine
    "3.2.1.14": "chitin", "3.5.1.41": "chitin", "3.2.1.200": "chitin", "3.2.1.202": "chitin", "2.4.1.16": "chitin",
    # mannane
    "3.2.1.78": "mannan", "3.2.1.25": "mannan", "3.2.1.100": "mannan",
    # arabinane
    "3.2.1.55": "arabinan", "3.2.1.99": "arabinan",
    # galactane et arabinogalactane
    "3.2.1.89": "galactan", "3.2.1.145": "galactan", "3.2.1.164": "galactan", "3.2.1.181": "galactan",
    # peptidoglycane (paroi des bacteries)
    "3.2.1.17": "peptidoglycan", "4.2.2.29": "peptidoglycan", "2.4.1.129": "peptidoglycan", "3.2.1.96": "peptidoglycan",
    # fructanes (inuline, levane)
    "3.2.1.7": "fructan", "3.2.1.80": "fructan", "2.4.1.10": "fructan", "2.4.1.9": "fructan", "3.2.1.65": "fructan",
    # saccharose
    "3.2.1.26": "sucrose", "2.4.1.13": "sucrose", "2.4.1.14": "sucrose", "2.4.1.7": "sucrose",
    # trehalose
    "3.2.1.28": "trehalose", "2.4.1.15": "trehalose", "2.4.1.245": "trehalose", "3.2.1.93": "trehalose",
    # alginate
    "4.2.2.3": "alginate", "4.2.2.11": "alginate",
    # glycosaminoglycanes (hyaluronane, chondroitine, heparine)
    "4.2.2.1": "glycosaminoglycan", "3.2.1.35": "glycosaminoglycan", "4.2.2.4": "glycosaminoglycan", "4.2.2.5": "glycosaminoglycan",
    "4.2.2.7": "glycosaminoglycan", "4.2.2.8": "glycosaminoglycan", "4.2.2.20": "glycosaminoglycan", "4.2.2.21": "glycosaminoglycan",
    # glycanes de l'hote (N-glycanes, acide sialique, mucines)
    "3.2.1.18": "host glycan", "3.2.1.113": "host glycan", "3.2.1.114": "host glycan", "3.2.1.24": "host glycan",
    "3.2.1.51": "host glycan", "3.2.1.97": "host glycan", "3.2.1.169": "host glycan",
    # lactose et beta-galactosides
    "3.2.1.23": "beta-galactoside", "3.2.1.108": "beta-galactoside",
    # alpha-galactosides (raffinose, melibiose)
    "3.2.1.22": "alpha-galactoside",
    # xyloglucane
    "3.2.1.151": "xyloglucan", "3.2.1.150": "xyloglucan", "2.4.1.207": "xyloglucan",
    # lignine (activites auxiliaires)
    "1.10.3.2": "lignin", "1.11.1.13": "lignin", "1.11.1.14": "lignin", "1.11.1.16": "lignin",
    # carraghenane et agar (algues)
    "3.2.1.83": "algal galactan", "3.2.1.157": "algal galactan", "3.2.1.81": "algal galactan", "3.2.1.158": "algal galactan",
}

REQUETES = [
    "reviewed:true AND database:cazy AND ec:*",
    "reviewed:false AND database:cazy AND ec:* AND (existence:1 OR existence:2)",
]
CHAMPS = "accession,ec,xref_cazy,organism_name,lineage_ids,protein_existence,sequence"


def telecharger(requete):
    url = "https://rest.uniprot.org/uniprotkb/search?" + urllib.parse.urlencode(
        {"query": requete, "format": "tsv", "fields": CHAMPS, "size": 500})
    lignes = []
    while url:
        for essai in range(5):
            try:
                with urllib.request.urlopen(url, timeout=120) as r:
                    texte = r.read().decode("utf-8")
                    lien = r.headers.get("Link", "")
                break
            except Exception as e:  # reseau instable : on reessaie
                print("  nouvel essai", essai + 1, e, file=sys.stderr)
                time.sleep(5 * (essai + 1))
        else:
            raise SystemExit("UniProt ne repond pas")
        lu = list(csv.DictReader(io.StringIO(texte), delimiter="\t"))
        lignes += lu
        print(f"  {len(lignes)} enzymes", file=sys.stderr)
        m = re.search(r'<([^>]+)>;\s*rel="next"', lien)
        url = m.group(1) if m else None
    return lignes


def sucre(ecs):
    s = {EC_SUCRE[e] for e in ecs if e in EC_SUCRE}
    if len(s) == 1:
        return s.pop()
    return "ambigu" if s else "other"


def main():
    toutes = {}
    for q in REQUETES:
        print("UniProt :", q, file=sys.stderr)
        for l in telecharger(q):
            toutes[l["Entry"]] = l
    vues, sortie = set(), []
    for l in toutes.values():
        seq = l["Sequence"]
        ecs = [e.strip() for e in l["EC number"].split(";") if e.strip()]
        s = sucre(ecs)
        if s == "ambigu" or seq in vues or not 50 <= len(seq) <= 3000:
            continue
        vues.add(seq)
        familles = [f for f in l["CAZy"].split(";") if f]
        sortie.append({"accession": l["Entry"], "sucre": s, "ec": ";".join(ecs), "familles": ";".join(familles),
                       "organisme": l["Organism"], "archee": "2157" in l["Taxonomic lineage (Ids)"].split(", ")[:3] or ", 2157" in l["Taxonomic lineage (Ids)"],
                       "preuve": l["Protein existence"], "sequence": seq})
    with open(SORTIE, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(sortie[0]), delimiter="\t")
        w.writeheader(); w.writerows(sortie)
    c = Counter(x["sucre"] for x in sortie)
    print(f"\n{len(sortie)} enzymes gardees dans {SORTIE.name}")
    for k, v in c.most_common():
        print(f"  {v:5d}  {k}")
    print("  dont archees :", sum(1 for x in sortie if x["archee"]))


if __name__ == "__main__":
    main()
