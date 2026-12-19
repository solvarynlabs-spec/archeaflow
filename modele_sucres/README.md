# Classifieur de substrats pour ArcheaFlow

Le modèle estime quel polysaccharide végétal une CAZyme peut dégrader parmi cinq classes : cellulose, xylane, amidon, pectine et mannane. Il utilise la représentation moyenne des résidus produite par [ESM-2 8M](https://huggingface.co/facebook/esm2_t6_8M_UR50D), suivie d'une régression logistique.

## Reproduire les résultats

Depuis le dossier `modele_sucres`, avec Python 3.12 dans PowerShell :

```powershell
.\.venv\Scripts\python.exe 2_empreintes.py
.\.venv\Scripts\python.exe 3_entrainer.py
.\.venv\Scripts\python.exe 4_predire.py
```

L'environnement local contient les dépendances. Pour le recréer, installer PyTorch 2.5.1, Transformers 4.57.6, scikit-learn 1.9.1, NumPy 2.5.5 et joblib 1.6.0. L'encodeur est téléchargé au premier lancement si les poids locaux sont absents. PyTorch utilise CUDA si disponible, sinon le CPU.

Pour un FASTA contenant des CAZymes candidates à la dégradation des polysaccharides végétaux :

```powershell
.\.venv\Scripts\python.exe 4_predire.py --fasta enzymes.faa --sortie predictions.tsv
```

## Lire les sorties

- `resultats/evaluation.json` compare ESM-2 au vote majoritaire par famille CAZy sur les mêmes plis. Deux découpages sont présentés : par composantes de similarité cosinus des représentations ESM-2 et par famille CAZy principale tenue à l'écart. Le cosinus des embeddings diffère de l'identité des séquences et la famille principale ne rend pas les plis indépendants pour chaque domaine des protéines multidomaines.
- `resultats/predictions_sample1.tsv` contient une ligne par protéine et reprend les annotations dbCAN-sub de la table canonique. Le modèle propose un substrat au seuil de score de 0,60 pour les GH et PL classées, avec une longueur compatible et un couple famille CAZy de base et substrat observé dans le corpus. La colonne references_cazy_max donne le nombre maximal de références pour ce couple parmi les familles du gène. Le candidat brut et son score restent consultables. Ce filtre est absent en mode FASTA où la famille est inconnue. Filtrer sur `hypothese_a_verifier` pour isoler les propositions sans substrat dbCAN-sub.
- `resultats/modele_sucres.joblib` contient le classifieur utilisé avec cette révision d'ESM-2. Charger uniquement l'artefact local ou un artefact de confiance.

Les classes sont dérivées des EC du TSV UniProt déjà présent. CAZy sert à la comparaison et dbCAN-sub à la lecture des résultats de sample1. Les annotations UniProt peuvent provenir de prédictions. Le score est relatif aux cinq classes et l'abstention à 0,60 est un choix exploratoire. La validation croisée mesure la concordance avec les étiquettes UniProt sur ce corpus. L'exactitude sur les archées de sample1 et le taux de faux positifs pour les substrats hors des cinq classes restent à établir.


## Export des tableaux ArcheaFlow

Lancer `5_exporter_tableaux.py` avec le même environnement après `4_predire.py`. Les copies sont écrites dans `resultats/tableaux/Announecement` et conservent les colonnes d'origine. Les colonnes `esm2_*` portent des résultats exploratoires. Les valeurs jointes aux lignes de domaines HMM s'appliquent à la protéine entière. Les colonnes ESM-2 des clusters regroupent les propositions des protéines membres. Les matrices de comptage dédupliquent les protéines par substrat et les matrices de présence-absence indiquent 0 ou 1.

Le dossier `test_results` contient des tableaux CAZymes et dbCAN vides. Cet export porte sur les tableaux renseignés de `Announecement`.

## Audit de la validation

Le rapport inclut trois découpages, par proximité des représentations ESM-2, par nom complet d'organisme UniProt et par famille CAZy principale. La validation par nom d'organisme regroupe les entrées de même nom, y compris la souche si elle figure dans ce nom. Des organismes proches et des protéines homologues peuvent se trouver dans des plis différents. Le vote CAZy revient à la classe majoritaire du pli quand la famille est absente. Les métriques de ce vote et de la classe majoritaire sont toutes deux enregistrées.

Pour chaque découpage, le rapport mesure aussi le comportement du filtre utilisé dans sample1. Cela exige un score d'au moins 0,60 et un couple famille de base et substrat attesté dans le pli d'entraînement. Sur le découpage par famille CAZy principale, seules 9 des 1 008 séquences passent ce filtre et 8 retrouvent leur étiquette UniProt. Ces 9 cas peuvent partager une famille secondaire avec des références du pli d'entraînement.

Les cinq entrées étiquetées comme archées ont toutes l'étiquette amidon. Écartées ensemble de l'entraînement, elles reçoivent toutes la proposition amidon. Un vote constant amidon obtiendrait le même résultat sur ces cinq entrées. Les autres classes chez les archées et les quatre hypothèses de sample1 restent à valider sur des références indépendantes.

## Interface locale

Depuis ce dossier, lancer `.\.venv\Scripts\python.exe .\tableau_bord.py`, puis ouvrir http://127.0.0.1:8765 dans le navigateur. L’onglet Prédire exécute ESM-2 sur le PC. Les onglets sample1 et Validation lisent les derniers fichiers de résultats. Le bouton Charger l’exemple utilise une séquence du tableau sample1. Arrêter avec Ctrl+C dans PowerShell.

## Intégration dans le rapport CAZyme

Depuis la racine du projet, le générateur accepte l'option `--esm2-results-dir modele_sucres/resultats` en plus de `--canonical-dir` et `--output`. Le dossier fourni doit contenir les prédictions de sample1, l'évaluation et les deux bilans de Guerrero. L'intégration lit les résultats enregistrés et ne relance pas l'inférence.

Pour actualiser la version web et les deux copies de présentation après un nouveau calcul :

```powershell
.\modele_sucres\.venv\Scripts\python.exe archeaflow\bin\build_esm2_report_section.py --resultats modele_sucres\resultats site\index.html nouveau_design\rapport.html rapports_execution\rapport_cazymes_design.html rapports_execution\rapport_cazymes.html
```

## Tester une séquence dans le rapport

La section « Prédictions ESM-2 » de `rapports_execution/rapport_cazymes.html` contient un outil « Tester une séquence ». Il faut d'abord lancer le serveur local depuis le dossier `archeaflow` :

```powershell
.\modele_sucres\.venv\Scripts\python.exe modele_sucres\serveur_site.py
```

Ensuite, ouvrir le rapport par double-clic, ou à l'adresse http://127.0.0.1:8770/rapports_execution/rapport_cazymes.html. Si `build_esm2_report_section.py` réécrit la section, relancer `7_outil_rapport.py` pour remettre l'outil.

## Version 2 (`8_ameliorer.py`)

La v2 garde ESM-2 8M et ne télécharge rien. Elle ajoute :

- une sixième réponse `other` : 2 208 GH/PL d'UniProt dont l'activité vise un autre substrat que les cinq sucres (chitine, saccharose, glycanes de l'hôte…). Les entrées dont l'étiquette du TSV est proche d'un des cinq sucres sans passer la règle EC stricte sont écartées ;
- les moyennes des 6 couches d'ESM-2 au lieu de la dernière seule, et des poids de classes équilibrés ;
- la fusion avec la fréquence du sucre dans la famille CAZy, quand la famille est connue ;
- une température apprise hors échantillon, pour que les scores soient calibrés.

```powershell
.\.venv\Scripts\python.exe 8_ameliorer.py empreintes
.\.venv\Scripts\python.exe 8_ameliorer.py comparer
.\.venv\Scripts\python.exe 8_ameliorer.py entrainer
.\.venv\Scripts\python.exe 8_ameliorer.py predire
```

Les sorties sont dans `resultats/v2/`. Les fichiers v1 restent inchangés. `comparaison.json` compare v1, v2 et la règle des familles sur les mêmes découpages. Le serveur local utilise la v2 dès que `resultats/v2/modele_sucres_v2.joblib` existe. Pour une séquence collée, la famille est inconnue et le modèle travaille seul. Les bilans Guerrero et la section ESM-2 du rapport CAZyme viennent encore de la v1.

La v2 élargit aussi les étiquettes : isoamylase (3.2.1.68), amylomaltase GH77 (2.4.1.25), CGTase (2.4.1.19), enzyme débranchante (3.2.1.33) et 3.2.1.133, 3.2.1.98, 3.2.1.135 comptent pour l'amidon ; β-xylosidase (3.2.1.37), α-glucuronidase GH67 (3.2.1.139) et 3.2.1.131 comptent pour le xylane. Les deux gènes GH13_11 de sample1 (NZ_CP054707.1_62 et NZ_CP054709.1_139) restent « other » : seul DIAMOND les classe GH13_11, ils font 415 acides aminés et leurs plus proches références sont des GH4 et GH3.

### Encodeur ESM-2 150M

Les poids `facebook/esm2_t30_150M_UR50D` (révision a695f6045e2e32885fa60af20c13cb35398ce30c, `model.safetensors`, 595 Mo) sont dans `.esm2_150m`. La v2 les utilise par défaut (`DEFAUT = "150m"` dans `8_ameliorer.py`) avec les couches 5, 10, 15, 20, 25 et 30. Les résultats sont dans `resultats/v2_150m/`. La variable d'environnement `ESM_ENCODEUR=8m` revient à ESM-2 8M et à `resultats/v2/`. Les groupes « nouvelles enzymes » sont ceux de l'ESM-2 8M pour les deux encodeurs, donc les comparaisons portent sur les mêmes plis.

Sur les 5 sucres, familles CAZy tenues à l'écart : 42,4 % avec 8M, 61,8 % avec 150M. Enzymes nouvelles : 96,7 % puis 98,2 %. Organismes inconnus : 98,1 % puis 99,2 %.
