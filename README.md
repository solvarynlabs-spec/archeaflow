# ArcheaFlow

**[Voir le site →](https://solvarynlabs-spec.github.io/archeaflow/)**

ArcheaFlow lit le génome d'une archée et cherche les enzymes qui construisent et
découpent les sucres. Il réunit trois choses en une seule page :

| Page | Ce qu'elle montre |
|---|---|
| **CAZyme report** | Les enzymes trouvées, leurs familles et leurs groupes de gènes. |
| **Genomic atlas** | La qualité du génome, sa taxonomie, ses gènes et protéines. |
| **AI model** | Un modèle qui devine quel sucre chaque enzyme découpe. |

Le génome d'exemple est `sample1`, proche de *Halarchaeum*, une archée qui vit
dans le sel. Sur ses 3 186 protéines, 58 enzymes du sucre sont confirmées par au
moins deux outils.

> **Version 0.1.0-dev.** Les résultats sont en cours de validation : ils ne sont
> pas prêts pour un usage en production.

## Le modèle d'IA

Le modèle lit la séquence d'une protéine et répond par un des cinq sucres de
plante — amidon, cellulose, xylane, pectine, mannane — ou « un autre sucre ».

- **L'encodeur** est ESM-2 (`facebook/esm2_t30_150M_UR50D`, 150 millions de
  paramètres). Six de ses trente couches décrivent la protéine en 6 × 640 nombres.
- **Le classifieur** est une régression logistique, entraînée sur 3 309 enzymes
  de UniProt, dont 2 203 pour « un autre sucre ».
- Il **mélange la règle des familles CAZy** et **calibre ses scores**, pour qu'un
  score de 80 % soit juste environ 8 fois sur 10. En dessous de 60 %, il répond
  qu'il n'est pas sûr.

### Ce qu'il vaut

Chaque test cache une partie des données d'entraînement, puis interroge le modèle
sur ce qu'il n'a jamais vu. Les trois modèles sont comparés sur les mêmes groupes.

| Test | Ancien modèle | ESM-2 8M | **ESM-2 150M** |
|---|---|---|---|
| Enzymes nouvelles | 91,1 % | 96,7 % | **98,2 %** |
| Organismes jamais vus | 94,4 % | 98,1 % | **99,2 %** |
| Familles jamais vues | 35,1 % | 42,4 % | **61,8 %** |

**La limite à connaître :** quand la famille CAZy est inconnue, le modèle ne
répond que 39 % du temps, et il a raison 63 % des fois. Il trouve alors rarement
le xylane (19 %) et le mannane (5 %). Une réponse reste une piste à vérifier.

Détails de la méthode : [`modele_sucres/README.md`](modele_sucres/README.md).

## Faire tourner le projet

### Voir le site

Le site est un seul fichier, déjà construit. Ouvre
[`plateforme/index.html`](plateforme/index.html), ou sers le dossier :

```powershell
python -m http.server 8765
```

### Essayer ta propre séquence

Le prédicteur tourne sur ta machine, pas sur le site en ligne : les poids d'ESM-2
font 568 Mo et ne sont pas dans ce dépôt. Pour l'installer :

```powershell
python -m venv modele_sucres\.venv
modele_sucres\.venv\Scripts\python.exe -m pip install torch transformers scikit-learn joblib numpy
```

Les poids se téléchargent tout seuls au premier calcul. Ensuite, lance le serveur
et ouvre le site sur le port 8770 :

```powershell
modele_sucres\.venv\Scripts\python.exe modele_sucres\serveur_site.py
```

### Refaire le modèle

```powershell
modele_sucres\.venv\Scripts\python.exe modele_sucres\8_ameliorer.py empreintes
modele_sucres\.venv\Scripts\python.exe modele_sucres\8_ameliorer.py comparer
modele_sucres\.venv\Scripts\python.exe modele_sucres\8_ameliorer.py entrainer
```

`ESM_ENCODEUR=8m` revient au petit encodeur. Pour reconstruire le site après un
nouvel entraînement :

```powershell
python plateforme\construire.py
```

### Relancer le pipeline

[`archeaflow/`](archeaflow/) est le pipeline Nextflow qui a produit les rapports.
Il demande Nextflow et un moteur de conteneurs ; voir
[`archeaflow/README.md`](archeaflow/README.md).

## Ce qui n'est pas dans le dépôt

Pour le garder léger (10 Mo au lieu de 5,7 Go), ces fichiers sont exclus. Ils se
recalculent ou se retéléchargent.

- L'environnement Python et les poids d'ESM-2 (5,6 Go).
- Les empreintes déjà calculées, `modele_sucres/data/*.npz` (85 Mo).
- Les sorties d'exécution du pipeline et les génomes de test (180 Mo).

## Comment c'est organisé

```
plateforme/       Le site : gabarit.html + accueil.css + accueil.js → index.html
modele_sucres/    Le modèle d'IA, du téléchargement des données au serveur local
archeaflow/       Le pipeline Nextflow qui annote le génome
rapports_execution/   Les deux rapports HTML, tels que le pipeline les a écrits
```

## Crédits

Par **Mohammed Tayyib Benaissa**. Sous licence MIT (voir
[`archeaflow/LICENSE`](archeaflow/LICENSE)).

Le projet s'appuie sur ESM-2 (Meta AI), dbCAN, Prodigal, CAZy, UniProt et
Nextflow. La vidéo et les photos de la page d'accueil viennent de Higgsfield AI.
