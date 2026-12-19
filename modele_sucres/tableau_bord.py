"""Interface locale du classifieur ArcheaFlow."""

import argparse
import json
import re
from functools import cached_property
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib import import_module

import joblib

from commun import ARCHEAFLOW, ICI, MAX, REVISION, SEUIL, lire_tsv

RESULTATS = ICI / "resultats"
EXEMPLE = "NZ_CP054708.1_80"


class TableauBord:
    @cached_property
    def calcul(self):
        esm = import_module("2_empreintes")
        v2 = import_module("8_ameliorer")
        if (v2.SORTIE / "modele_sucres_v2.joblib").exists():
            # Modèle v2 : 6 couches ESM-2 (encodeur v2.ENC), réponse « other », scores calibrés.
            return esm, v2.charger_esm(), v2.charger_v2(), v2
        modele = joblib.load(RESULTATS / "modele_sucres.joblib")
        if modele["revision"] != REVISION:
            raise RuntimeError("Les poids ESM-2 et le classifieur ne correspondent pas.")
        return esm, esm.charger_esm(), modele["classifieur"], None

    def donnees(self):
        predictions = lire_tsv(RESULTATS / "predictions_sample1.tsv")
        rapport = json.loads((RESULTATS / "evaluation.json").read_text(encoding="utf-8"))
        return {"predictions": predictions, "evaluation": rapport}

    def exemple(self):
        esm = import_module("2_empreintes")
        fasta = ARCHEAFLOW / "annotation" / "dbcan" / "sample1" / "uniInput.faa"
        return {"fasta": f">{EXEMPLE}\n{esm.lire_fasta(fasta)[EXEMPLE]}"}

    def predire(self, fasta):
        if not isinstance(fasta, str):
            raise ValueError("Il faut une séquence protéique.")
        lignes = [l.strip() for l in fasta.splitlines() if l.strip()]
        if lignes and lignes[0].startswith(">"):
            lignes = lignes[1:]
        sequence = "".join("".join(lignes).split()).upper().removesuffix("*")
        if not 1 <= len(sequence) <= MAX or not re.fullmatch(r"[ACDEFGHIKLMNPQRSTVWYBXZOU]+", sequence):
            raise ValueError(f"Colle une seule séquence protéique de 1 à {MAX} résidus.")
        esm, encodeur, modele, v2 = self.calcul
        if v2:
            # Sans famille CAZy connue pour une séquence collée : modèle seul, score calibré.
            vecteur = v2.empreintes_couches([sequence], *encodeur)
            p = modele.predict_proba(vecteur, [{"familles": ""}], avec_familles=False)[0]
        else:
            vecteur = esm.empreintes([sequence], *encodeur)
            p = modele.predict_proba(vecteur)[0]
        ordre = p.argsort()[::-1]
        return {
            "longueur": len(sequence), "appareil": encodeur[2], "seuil": SEUIL,
            "classe": modele.classes_[ordre[0]] if p[ordre[0]] >= SEUIL else None,
            "scores": [{"substrat": modele.classes_[i], "score": float(p[i])} for i in ordre],
        }


class Handler(BaseHTTPRequestHandler):
    def envoyer(self, statut, contenu, type_mime="application/json; charset=utf-8"):
        self.send_response(statut)
        self.send_header("Content-Type", type_mime)
        self.send_header("Content-Length", str(len(contenu)))
        self.end_headers()
        self.wfile.write(contenu)

    def json(self, statut, valeur):
        self.envoyer(statut, json.dumps(valeur, ensure_ascii=False).encode("utf-8"))

    def do_GET(self):
        if self.path == "/":
            self.envoyer(200, (ICI / "tableau_bord.html").read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/api/donnees":
            self.json(200, self.server.tableau.donnees())
        elif self.path == "/api/exemple":
            self.json(200, self.server.tableau.exemple())
        else:
            self.json(404, {"erreur": "Page introuvable."})

    def do_POST(self):
        if self.path != "/api/predire":
            self.json(404, {"erreur": "Page introuvable."})
            return
        if self.headers.get_content_type() != "application/json":
            self.json(415, {"erreur": "Requête JSON attendue."})
            return
        try:
            taille = int(self.headers.get("Content-Length", "0"))
            if not 0 < taille <= 16000:
                raise ValueError("Séquence absente ou fichier trop volumineux.")
            corps = json.loads(self.rfile.read(taille))
            if not isinstance(corps, dict):
                raise ValueError("Séquence absente.")
            self.json(200, self.server.tableau.predire(corps.get("fasta")))
        except ValueError as erreur:
            self.json(400, {"erreur": str(erreur)})
        except (OSError, RuntimeError) as erreur:
            self.log_error("%s", erreur)
            self.json(500, {"erreur": "Le modèle local n'a pas pu être chargé ou exécuté."})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with HTTPServer(("127.0.0.1", args.port), Handler) as serveur:
        serveur.tableau = TableauBord()
        print(f"ArcheaFlow : http://127.0.0.1:{args.port}", flush=True)
        try:
            serveur.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
