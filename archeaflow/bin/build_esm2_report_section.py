"""Render the optional ESM-2 analysis from the saved prediction exports."""

import argparse
import csv
import json
import os
import re
from html import escape
from pathlib import Path
from urllib.parse import quote

START = "<!-- archeaflow-esm2:start -->"
END = "<!-- archeaflow-esm2:end -->"
SUBSTRATS = {"cellulose": "Cellulose", "mannan": "Mannane", "pectin": "Pectine",
             "starch": "Amidon", "xylan": "Xylane"}


def lire(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def entier(n):
    return f"{int(n):,}".replace(",", "\u202f")


def pourcentage(n):
    return f"{n * 100:.1f} %".replace(".", ",")


def tableau(titre, entetes, rows):
    cellules = "".join(
        "<tr>" + "".join(f"<td>{escape(str(v))}</td>" for v in row) + "</tr>"
        for row in rows
    )
    colonnes = "".join(f'<th scope="col">{escape(v)}</th>' for v in entetes)
    return (f'<div class="tbl-wrap"><table class="tbl"><caption>{escape(titre)}</caption>'
            f'<thead><tr>{colonnes}</tr></thead><tbody>{cellules}</tbody></table></div>')


def section_esm2(resultats, sortie):
    evaluation = json.loads((resultats / "evaluation.json").read_text(encoding="utf-8"))
    sample = lire(resultats / "predictions_sample1.tsv")
    hypotheses = [r for r in sample if r["statut"] == "hypothese_a_verifier"]
    dbcan = sum(bool(r["dbcan_sub"]) for r in sample)
    entrainement = sum(evaluation["exemples_par_classe"].values())
    seuil = evaluation["par_groupes_cosinus"]["au_seuil"]["seuil"]
    arch = evaluation["archees_tenues_a_ecart"]
    dossiers = resultats / "Guerrero_9_tableaux"
    genomes = lire(dossiers / "bilan_par_genome.tsv")
    total = next(r for r in genomes if r["genome_id"] == "TOTAL")
    bins = [r for r in genomes if r["genome_id"] != "TOTAL"]
    substrats = lire(dossiers / "bilan_par_substrat.tsv")
    bandes = [
        ("Références UniProt", entrainement),
        ("Hypothèses pour sample1", len(hypotheses)),
        ("Hypothèses pour Guerrero", total["nouvelles_hypotheses"]),
    ]
    kpis = "".join(f"<div><b>{entier(n)}</b><span>{label}</span></div>" for label, n in bandes)
    validation = []
    for cle, label in [
        ("par_groupes_cosinus", "Groupes de représentations proches"),
        ("par_organisme_uniprot", "Organisme UniProt tenu à l’écart"),
        ("par_famille_cazy_principale", "Famille CAZy principale tenue à l’écart"),
    ]:
        rapport = evaluation[cle]
        validation.append((label, pourcentage(rapport["esm2"]["exactitude"]),
                           pourcentage(rapport["vote_cazy"]["exactitude"])))
    filtre = evaluation["par_famille_cazy_principale"]["au_seuil_avec_reference_cazy"]
    liens = []
    for nom, label in [
        ("predictions_sample1.tsv", "Prédictions de sample1"),
        ("Guerrero_9_tableaux.zip", "Les neuf tableaux de Guerrero"),
        ("Guerrero_9_tableaux/bilan_par_genome.tsv", "Bilan par génome"),
        ("evaluation.json", "Détails de la validation"),
    ]:
        url = quote(os.path.relpath(resultats / nom, sortie.parent).replace(os.sep, "/"))
        liens.append(f'<li><a href="{url}">{label}</a></li>')
    return f"""{START}
<section id="esm2-substrats" lang="fr" style="--acc:var(--acc-substrate)">
  <div class="sec-head"><div class="sec-rule"></div><div>
    <p class="sec-kicker">CAZymes · prédiction de substrats</p>
    <h2>Prédictions ESM‑2 <span class="badge badge-annotation">Hypothèses</span></h2>
  </div></div>
  <div class="qcard"><div class="q-label">Résultat</div>
    <div class="q-text">ArcheaFlow propose un substrat candidat à partir de la séquence protéique parmi cinq classes de polysaccharides végétaux.</div>
  </div>
  <div class="kpi secondary">{kpis}</div>
  <h3>Méthode</h3>
  <p>ESM‑2 8M transforme la séquence en vecteur, puis une régression logistique entraînée sur {entier(entrainement)} références UniProt associe ce vecteur à un substrat. Le modèle a été exécuté localement. Une proposition est retenue si le score atteint {pourcentage(seuil)} et si le couple famille CAZy–substrat est représenté dans le corpus. Les colonnes dbCAN-sub restent disponibles pour la comparaison.</p>
  <h3>Résultats sur sample1</h3>
  <p>Sur {entier(len(sample))} protéines CAZymes distinctes, {entier(dbcan)} ont déjà un substrat dbCAN-sub. Le modèle ajoute {entier(len(hypotheses))} hypothèses pour les protéines qui n’ont pas de substrat renseigné.</p>
  {tableau("Hypothèses pour sample1", ("Protéine", "Famille CAZy", "Substrat proposé", "Score"),
           [(r["gene"], r["familles_cazy"], SUBSTRATS[r["substrat_propose"]],
             pourcentage(float(r["score_modele"]))) for r in hypotheses])}
  <h3>Résultats sur Guerrero A5 10M</h3>
  <p>Les neuf tableaux fournis couvrent {entier(len(bins))} génomes assemblés et {entier(total["proteines_cazyme_distinctes"])} protéines CAZymes distinctes. ESM‑2 a analysé {entier(total["proteines_encodees_par_esm2"])} séquences. Le modèle a retenu {entier(int(total["propositions_deja_annotees_dbcan"]) + int(total["nouvelles_hypotheses"]))} propositions, dont {entier(total["nouvelles_hypotheses"])} concernent des protéines sans substrat dbCAN-sub. La présence d’une annotation dbCAN-sub sert au comptage et ne mesure pas l’accord entre méthodes.</p>
  {tableau("Propositions ESM‑2 dans Guerrero", ("Substrat", "Total", "Nouvelles hypothèses"),
           [(SUBSTRATS[r["substrat"]], r["total_propositions"], r["proteines_sans_substrat_dbcan"])
            for r in substrats])}
  <details><summary>Détail des {entier(len(bins))} génomes</summary>
  {tableau("Comptages par génome assemblé", ("Génome", "CAZymes distinctes", "Séquences analysées",
                                           "Déjà annotées dbCAN-sub", "Nouvelles hypothèses"),
           [(r["genome_id"], entier(r["proteines_cazyme_distinctes"]),
             entier(r["proteines_encodees_par_esm2"]), entier(r["propositions_deja_annotees_dbcan"]),
             entier(r["nouvelles_hypotheses"])) for r in bins])}
  </details>
  <h3>Validation et interprétation</h3>
  {tableau("Exactitude par découpage sur les références UniProt", ("Découpage", "ESM‑2", "Vote CAZy"), validation)}
  <p>Lorsque la famille CAZy principale est tenue à l’écart, le filtre conserve {entier(filtre["nombre"])} propositions sur {entier(entrainement)}. Le jeu de référence ne contient que {entier(arch["effectif"])} protéines d’archées, toutes associées à l’amidon. Les prédictions de sample1 et de Guerrero restent à vérifier expérimentalement.</p>
  <h3>Données disponibles</h3><ul>{"".join(liens)}</ul>
</section>
{END}
"""


def inserer(html, bloc):
    html = re.sub(re.escape(START) + ".*?" + re.escape(END) + r"\n?", "", html, flags=re.S)
    marque = re.search(r'<section id="(?:substrate|atlas)"', html)
    if marque is None:
        raise ValueError("Aucun ancrage de section dans le rapport CAZyme.")
    if re.search(r'<section id="substrate"', html):
        marque = re.search(r'<section id="substrate".*?</section>', html, flags=re.S)
        position = marque.end()
    else:
        position = marque.start()
    return html[:position] + "\n" + bloc.rstrip("\n") + "\n" + html[position:].lstrip("\n")


def ajouter_navigation(html):
    if 'href="#esm2-substrats"' in html:
        return html
    original = re.search(r'<a\b[^>]*href="#substrate"[^>]*>[^<]*</a>', html)
    if original:
        lien = original.group(0).replace("#substrate", "#esm2-substrats")
        lien = re.sub(r">[^<]+</a>$", ">Prédictions ESM‑2</a>", lien)
        return html[:original.end()] + lien + html[original.end():]
    nav = '<nav class="report-nav" aria-label="Report sections">'
    return html.replace(nav, nav + '<a href="#esm2-substrats">Prédictions ESM‑2</a>', 1)


def mettre_a_jour(path, resultats):
    with path.open(encoding="utf-8", newline="") as fichier:
        contenu = fichier.read()
    if path.name == "index.html":
        motif = re.search(r'\bREPORT=("(?:[^"\\]|\\.)*")', contenu)
        if motif is None:
            raise ValueError("Le rapport embarqué est introuvable.")
        rapport = json.loads(motif.group(1))
        enrichi = ajouter_navigation(inserer(rapport, section_esm2(resultats, path)))
        chaine = json.dumps(enrichi, ensure_ascii=False).replace("</", "<\\/")
        contenu = contenu[:motif.start(1)] + chaine + contenu[motif.end(1):]
        onglet = "['substrates','Substrates',['substrate'],[]]"
        corrige = "['substrates','Substrates',['substrate','esm2-substrats'],[]]"
        if onglet not in contenu and corrige not in contenu:
            raise ValueError("Onglet Substrates introuvable.")
        contenu = contenu.replace(onglet, corrige, 1)
    else:
        contenu = ajouter_navigation(inserer(contenu, section_esm2(resultats, path)))
    with path.open("w", encoding="utf-8", newline="") as fichier:
        fichier.write(contenu)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resultats", required=True, type=Path)
    parser.add_argument("rapports", nargs="+", type=Path)
    args = parser.parse_args()
    for rapport in args.rapports:
        mettre_a_jour(rapport, args.resultats)
        print(rapport)


if __name__ == "__main__":
    main()
