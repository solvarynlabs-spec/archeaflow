"""Assemble le site ArcheaFlow (plateforme/index.html).

Le site contient les deux rapports en entier, sans les modifier, et la page du modèle d'IA.
Relancer après une nouvelle exécution d'ArcheaFlow ou un nouvel entraînement :
    python plateforme\\construire.py
"""

import csv
import html
import json
import re
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
RAPPORT = RACINE / "rapports_execution" / "rapport_cazymes.html"
ATLAS = RACINE / "rapports_execution" / "atlas_genomique.html"
IA = RACINE / "modele_sucres"
RES = IA / "resultats"


def lire(chemin):
    return chemin.read_bytes().decode("utf-8")


def tsv(chemin):
    with chemin.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def json_dans_script(valeur):
    """JSON sûr à placer dans une balise <script>."""
    return json.dumps(valeur, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


ANNOT = RACINE / "archeaflow" / "Announecement" / "annotation"
CODE = dict(zip((a + b + c for a in "TCAG" for b in "TCAG" for c in "TCAG"),
                "FFLLSSSSYY**CC*WLLLLPPPPHHQQRRRRIIIMTTTTNNKKSSRRVVVVAAAADDEEGGGG"))


def genes_exemples():
    """Un vrai gène par classe : celui sur lequel le plus d'outils dbCAN s'accordent."""
    vue = ANNOT / "dbcan" / "sample1" / "overview.tsv"
    fna = ANNOT / "prodigal" / "sample1.prodigal.fna"
    if not (vue.exists() and fna.exists()):
        return {}
    choix = {}
    for r in tsv(vue):
        fam = re.sub(r"\(.*", "", r["dbCAN_hmm"].split("+")[0]).strip()
        k = re.match(r"(GH|GT|CE|PL|AA|CBM)\d", fam)
        if not k:
            continue
        cle = (int(r["#ofTools"] or 0), -len(choix))
        if k.group(1) not in choix or cle[0] > choix[k.group(1)][0][0]:
            choix[k.group(1)] = (cle, r["Gene ID"], fam, int(r["#ofTools"] or 0))
    seqs, nom, tete = {}, None, {}
    for ligne in fna.read_text(encoding="utf-8").splitlines():
        if ligne.startswith(">"):
            nom = ligne[1:].split()[0]
            p = [x.strip() for x in ligne[1:].split("#")]
            tete[nom] = (int(p[1]), int(p[2]), "+" if p[3] == "1" else "-", re.search(r"gc_cont=([\d.]+)", ligne).group(1))
            seqs[nom] = []
        elif nom:
            seqs[nom].append(ligne.strip())
    out = {}
    for k, (_, gene, fam, outils) in choix.items():
        if gene not in seqs:
            continue
        adn = "".join(seqs[gene]).upper()
        debut, fin, brin, gc = tete[gene]
        prot = "".join(CODE.get(adn[i:i + 3], "X") for i in range(0, len(adn) - 2, 3)).rstrip("*")
        out[k] = {"gene": gene, "family": fam, "tools": outils, "start": debut, "end": fin, "strand": brin,
                  "bp": len(adn), "aa": len(prot), "gc": round(float(gc) * 100), "dna": adn[:60], "protein": prot[:20]}
    return out


def donnees_rapport(page):
    m = re.search(r"(?:const|var|let)\s+REPORT_DATA\s*=\s*", page)
    G, _ = json.JSONDecoder().raw_decode(page[m.end():])
    caz = G["cazyme"]["tiers"]["consensus"]["classes"]
    sul = G["sulfatase"]["per_genome"]
    prot = G["proteome"]["summary"]
    res = G["cazyme"]["tiers"]["resolved"]
    familles = {}
    for valeurs in res["families"].values():
        for f, n in valeurs.items():
            familles[f] = familles.get(f, 0) + n
    classes = []
    for k in ("GH", "GT", "CE", "PL", "AA", "CBM"):
        fam = sorted(((f, n) for f, n in familles.items() if re.match(k + r"\d", f)), key=lambda x: (-x[1], x[0]))
        classes.append({"k": k, "confirmed": sum(v.get(k, 0) for v in caz.values()),
                        "total": sum(v.get(k, 0) for v in res["classes"].values()),
                        "families": len(fam), "top": [f for f, _ in fam[:3]]})
    ex = genes_exemples()
    for c in classes:
        c["gene"] = ex.get(c["k"])
    return G["run_id"], {
        "classes": classes,
        "cazymes": sum(sum(v.values()) for v in caz.values()),
        "clusters": len(G["clusters"]),
        "sulfatases": sum(v["total"] for v in sul.values()),
        "proteins": sum(v["n_proteins"] for v in prot.values()),
    }


def liens(page, motif):
    return [(i, html.unescape(t).strip()) for i, t in re.findall(motif, page)]


def donnees_ia():
    ev = json.loads((RES / "evaluation.json").read_text(encoding="utf-8"))
    ev["total"] = sum(ev["exemples_par_classe"].values())
    pred = tsv(RES / "predictions_sample1.tsv")
    ordre = {"hypothese_a_verifier": 0, "score_faible": 1, "couple_famille_substrat_non_observe": 2}
    pred.sort(key=lambda r: (ordre.get(r["statut"], 3), -float(r["score_modele"] or 0)))
    garder = ("gene", "familles_cazy", "dbcan_sub", "meilleur_candidat", "score_modele", "statut")
    ia = {
        "eval": {k: ev[k] for k in ("total", "exemples_par_classe", "par_groupes_cosinus",
                                    "par_organisme_uniprot", "par_famille_cazy_principale")},
        "pred": [{k: r[k] for k in garder} for r in pred],
        "leads": sum(r["statut"] == "hypothese_a_verifier" for r in pred),
        "dbcan": sum(bool(r["dbcan_sub"]) for r in pred),
        "encoder": ev["encodeur"].split("/")[-1],
        "dim": json.loads((IA / ".esm2" / "config.json").read_text(encoding="utf-8"))["hidden_size"],
        "seuil": 0.60,
        "archaea": ev["archees_tenues_a_ecart"]["effectif"],
        "guerrero": None,
    }
    # Encodeur choisi pour la v2 (DEFAUT dans 8_ameliorer.py) : 8m -> resultats/v2, 150m -> resultats/v2_150m.
    m = re.search(r'^DEFAUT = "(\w+)"', (IA / "8_ameliorer.py").read_text(encoding="utf-8"), re.M)
    choix = m.group(1) if m else "8m"
    v2 = RES / ("v2" if choix == "8m" else "v2_" + choix)
    if choix == "150m" and (IA / ".esm2_150m" / "config.json").exists():
        ia["encoder"] = "esm2_t30_150M_UR50D"
        ia["dim"] = json.loads((IA / ".esm2_150m" / "config.json").read_text(encoding="utf-8"))["hidden_size"]
    if (v2 / "comparaison.json").exists() and (v2 / "predictions_sample1.tsv").exists():
        # Modèle v2 : mêmes 5 sucres comparés sur les mêmes découpages, plus la réponse « other ».
        cmp_ = json.loads((v2 / "comparaison.json").read_text(encoding="utf-8"))
        # « Ancien modèle » = méthode v1 sur ESM-2 8M, mêmes données et mêmes groupes de test.
        ref8 = RES / "v2" / "comparaison.json"
        old = json.loads(ref8.read_text(encoding="utf-8")) if ref8.exists() else cmp_
        noms = {"par_groupes_cosinus": "nouvelles_enzymes", "par_organisme_uniprot": "organismes_inconnus",
                "par_famille_cazy_principale": "familles_inconnues"}
        for cle, nom in noms.items():
            c = cmp_["cinq_sucres"][nom]
            o = old["cinq_sucres"][nom]
            ia["eval"][cle] = {
                "esm2": {"exactitude": c["v2_complet"]["exactitude"]},
                "v1": {"exactitude": o["v1_ancien"]["exactitude"]},
                "vote_cazy": {"exactitude": c["regle_famille"]["exactitude"]},
                "majorite": ev[cle]["majorite"],
                "classes": {k: {"recall": v} for k, v in c["v2_complet"]["rappel"].items()},
                "classes_v1": {k: {"recall": v} for k, v in o["v1_ancien"]["rappel"].items()},
                "calibration": {"v1": o["v1_ancien"]["erreur_calibration"], "v2": c["v2_complet"]["erreur_calibration"]},
                "au_seuil": c["v2_complet"]["au_seuil"], "au_seuil_v1": o["v1_ancien"]["au_seuil"],
            }
        six = cmp_["six_classes"]["nouvelles_enzymes"]["v2_complet"]
        ia["eval"]["autre"] = {"reconnu": six["autre_reconnu"], "faux": six["faux_sucre_sur_autre"]}
        ia["eval"]["exemples_par_classe"] = cmp_["references"]
        ia["eval"]["total"] = sum(cmp_["references"].values())
        pred = tsv(v2 / "predictions_sample1.tsv")
        ordre = {"hypothese_a_verifier": 0, "famille_jamais_vue": 1, "score_faible": 2, "autre_sucre": 3}
        pred.sort(key=lambda r: (ordre.get(r["statut"], 4), -float(r["score_modele"] or 0)))
        ia["pred"] = [{k: r[k] for k in garder} for r in pred]
        ia["leads"] = sum(r["statut"] == "hypothese_a_verifier" for r in pred)
        ia["dbcan"] = sum(bool(r["dbcan_sub"]) for r in pred)
        ia["autres"] = sum(r["statut"] == "autre_sucre" for r in pred)
        ia["version"] = 2
        ia["layers"] = 6
    dossier = RES / "Guerrero_9_tableaux"
    if (dossier / "bilan_par_substrat.tsv").exists():
        subs = tsv(dossier / "bilan_par_substrat.tsv")
        genomes = [g for g in tsv(dossier / "bilan_par_genome.tsv") if g["genome_id"].upper() != "TOTAL"]
        ia["guerrero"] = {
            "genomes": len(genomes),
            "cazymes": sum(int(g["proteines_cazyme_distinctes"]) for g in genomes),
            "encodees": sum(int(g["proteines_encodees_par_esm2"]) for g in genomes),
            "total": sum(int(s["total_propositions"]) for s in subs),
            "nouvelles": sum(int(s["proteines_sans_substrat_dbcan"]) for s in subs),
            "substrats": [{"k": s["substrat"], "total": int(s["total_propositions"]),
                           "nouvelles": int(s["proteines_sans_substrat_dbcan"])} for s in subs],
            "par_genome": [{"id": "Genome " + g["genome_id"].rsplit(".", 1)[-1],
                            "n": int(g["nouvelles_hypotheses"])} for g in genomes],
        }
    return ia


def main():
    rapport, atlas = lire(RAPPORT), lire(ATLAS)
    run, stats = donnees_rapport(rapport)
    data = {
        "stats": stats,
        "reportNav": [(i, "ESM-2 predictions" if t.startswith("Prédictions ESM") else t) for i, t in
                      liens(rapport, r'<a class="nav-link"[^>]*href="#([^"]+)"[^>]*>([^<]+)</a>')],
        "atlasNav": [(i, re.sub(r"^\d+\s*·\s*", "", t)) for i, t in
                     liens(re.search(r'<nav class="toc">.*?</nav>', atlas, re.S).group(0),
                           r'<a href="#([^"]+)">([^<]+)</a>')],
        "ai": donnees_ia(),
    }
    page = lire(ICI / "gabarit.html")
    js = lire(ICI / "accueil.js")
    assert "</script" not in js.lower()
    for cle, valeur in (("/*__ACCUEIL_CSS__*/", lire(ICI / "accueil.css")), ("/*__ACCUEIL_JS__*/", js),
                        ("__DATA__", json_dans_script(data)), ("__REPORT__", json_dans_script(rapport)),
                        ("__ATLAS__", json_dans_script(atlas)), ("__RUN__", html.escape(run))):
        assert page.count(cle) == 1, cle
        page = page.replace(cle, valeur)
    (ICI / "index.html").write_bytes(page.encode("utf-8"))
    print(f"Site écrit : {ICI / 'index.html'} ({len(page) // 1024} Ko)")


if __name__ == "__main__":
    main()
