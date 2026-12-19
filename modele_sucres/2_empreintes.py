"""Calcule les représentations ESM-2 des références et de sample1."""

import argparse
import sys

import numpy as np
import torch
from transformers import AutoModel, AutoTokenizer

from commun import ARCHEAFLOW, ICI, MAX, MODELE, REVISION, annotations_sample1, donnees_uniprot


def lire_fasta(path):
    seqs = {}
    nom = None
    with path.open(encoding="utf-8") as fichier:
        for ligne in fichier:
            ligne = ligne.strip()
            if ligne.startswith(">"):
                nom = ligne[1:].split()[0]
                if nom in seqs:
                    raise ValueError(f"Identifiant FASTA en double : {nom}")
                seqs[nom] = []
            elif ligne and nom is not None:
                seqs[nom].append(ligne)
    return {nom: "".join(parts).upper().rstrip("*") for nom, parts in seqs.items()}


def charger_esm():
    dossier = ICI / ".esm2"
    source = str(dossier) if (dossier / "model.safetensors").is_file() else MODELE
    appareil = "cuda" if torch.cuda.is_available() else "cpu"
    if appareil == "cpu":
        torch.set_num_threads(min(torch.get_num_threads(), 4))
    tokenizer = AutoTokenizer.from_pretrained(source, revision=REVISION)
    modele = AutoModel.from_pretrained(
        source, revision=REVISION, use_safetensors=True, add_pooling_layer=False
    ).to(appareil).eval()
    return tokenizer, modele, appareil


@torch.inference_mode()
def empreintes(seqs, tok, modele, appareil):
    ordre = sorted(range(len(seqs)), key=lambda i: len(seqs[i]))
    sortie = np.empty((len(seqs), modele.config.hidden_size), dtype=np.float32)
    debut = 0
    while debut < len(ordre):
        longueur = len(seqs[ordre[debut]]) + 2
        taille = min(16, 4096 // longueur)
        lot = ordre[debut:debut + taille]
        tokens = tok([seqs[i] for i in lot], padding=True, return_tensors="pt",
                     return_special_tokens_mask=True).to(appareil)
        speciaux = tokens.pop("special_tokens_mask")
        masque = (tokens["attention_mask"].bool() & ~speciaux.bool()).unsqueeze(-1)
        etats = modele(**tokens).last_hidden_state
        sortie[lot] = ((etats * masque).sum(1) / masque.sum(1)).cpu().numpy()
        fin = debut + len(lot)
        if debut // 100 != fin // 100 or fin == len(ordre):
            print(f"{fin}/{len(seqs)} séquences", file=sys.stderr, flush=True)
        debut = fin
    return sortie


def sauvegarder(nom, ids, seqs, esm):
    vecteurs = empreintes(seqs, *esm)
    np.savez_compressed(ICI / "data" / f"empreintes_{nom}.npz",
                        ids=ids, X=vecteurs, revision=REVISION)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample1-seulement", action="store_true")
    args = parser.parse_args()
    esm = charger_esm()
    print(f"Calcul sur {esm[2]}", flush=True)
    if not args.sample1_seulement:
        rows = donnees_uniprot()
        sauvegarder("uniprot", [r["accession"] for r in rows], [r["sequence"] for r in rows], esm)
    genes = list(dict.fromkeys(r["gene_id"] for r in annotations_sample1()))
    fasta = lire_fasta(ARCHEAFLOW / "annotation" / "dbcan" / "sample1" / "uniInput.faa")
    ids = [g for g in genes if 0 < len(fasta.get(g, "")) <= MAX]
    sauvegarder("sample1", ids, [fasta[g] for g in ids], esm)


if __name__ == "__main__":
    main()
