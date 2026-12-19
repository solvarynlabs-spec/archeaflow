"""Sert le site ArcheaFlow et le prédicteur ESM-2 sur ce PC.

Lancer depuis le dossier archeaflow :
    .\\modele_sucres\\.venv\\Scripts\\python.exe modele_sucres\\serveur_site.py
puis ouvrir le rapport : http://127.0.0.1:8770/rapports_execution/rapport_cazymes.html
(ou par double-clic sur le fichier).
"""

import argparse
import json
import re
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from commun import ICI
from tableau_bord import TableauBord

RACINE = ICI.parent


ORIGINES = re.compile(r"^(null|http://(127\.0\.0\.1|localhost)(:\d+)?)$")


class Handler(SimpleHTTPRequestHandler):
    def cors(self):
        # Le rapport ouvert par double-clic (origine « null ») ou servi en local
        # peut appeler l'API ; les autres sites web ne le peuvent pas.
        origine = self.headers.get("Origin", "")
        if ORIGINES.match(origine):
            self.send_header("Access-Control-Allow-Origin", origine)
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST")
            self.send_header("Vary", "Origin")

    def do_OPTIONS(self):
        self.send_response(204)
        self.cors()
        self.end_headers()

    def json(self, statut, valeur):
        contenu = json.dumps(valeur, ensure_ascii=False).encode("utf-8")
        self.send_response(statut)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(contenu)))
        self.send_header("Cache-Control", "no-store")
        self.cors()
        self.end_headers()
        self.wfile.write(contenu)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.send_response(302)
            self.send_header("Location", "/plateforme/index.html")
            self.end_headers()
        elif self.path == "/api/etat":
            self.json(200, {"pret": True})
        elif self.path == "/api/exemple":
            self.json(200, self.server.tableau.exemple())
        elif self.path.startswith("/api/"):
            self.json(404, {"erreur": "Page introuvable."})
        else:
            super().do_GET()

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
                raise ValueError("Séquence absente ou trop longue.")
            corps = json.loads(self.rfile.read(taille))
            if not isinstance(corps, dict):
                raise ValueError("Séquence absente.")
            with self.server.verrou:
                self.json(200, self.server.tableau.predire(corps.get("fasta")))
        except ValueError as erreur:
            self.json(400, {"erreur": str(erreur)})
        except (OSError, RuntimeError) as erreur:
            self.log_error("%s", erreur)
            self.json(500, {"erreur": "Le modèle local n'a pas pu être chargé ou exécuté."})


def main():
    import threading

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8770)
    args = parser.parse_args()
    handler = partial(Handler, directory=str(RACINE))
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as serveur:
        serveur.tableau = TableauBord()
        serveur.verrou = threading.Lock()
        print(f"ArcheaFlow : http://127.0.0.1:{args.port}/", flush=True)
        try:
            serveur.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
