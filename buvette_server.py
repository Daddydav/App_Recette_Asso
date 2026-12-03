import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Liste en mémoire des commandes en attente de préparation
commandes_en_cours = []
verrou = threading.Lock()


def obtenir_ip_locale():
    """Récupère l'adresse IP locale du téléphone/tablette caisse sur le Wi-Fi."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # Ne nécessite pas d'accès internet réel, sert juste à trouver l'interface active
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    except Exception:
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip


def ajouter_commande_buvette(numero: int, articles: list[str], heure: str = ""):
    """À appeler depuis votre bouton de validation de paiement."""
    with verrou:
        commandes_en_cours.append({
            "numero": numero,
            "articles": articles,
            "heure": heure
        })


HTML_ECRAN_BUVETTE = """<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Écran Buvette</title>
<style>
  body { font-family: Arial, sans-serif; background: #1e1e24; color: #fff; margin: 0; padding: 15px; }
  h1 { text-align: center; margin: 0 0 15px 0; font-size: 24px; color: #f8b400; }
  .grille { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 15px; }
  .carte { background: #2b2b36; border-radius: 10px; padding: 15px; border-left: 8px solid #f8b400;
           display: flex; flex-direction: column; justify-content: space-between; }
  .num { font-size: 42px; font-weight: bold; color: #f8b400; margin-bottom: 10px; }
  .heure { font-size: 14px; color: #aaa; float: right; margin-top: 12px; }
  ul { list-style: none; padding: 0; margin: 0 0 15px 0; font-size: 20px; line-height: 1.5; }
  li { border-bottom: 1px solid #3f3f4e; padding: 4px 0; }
  button { background: #28a745; color: white; border: none; padding: 15px; font-size: 20px;
           font-weight: bold; border-radius: 8px; cursor: pointer; width: 100%; }
  button:active { background: #1e7e34; }
  .vide { text-align: center; font-size: 22px; color: #888; margin-top: 50px; }
</style>
</head>
<body>
  <h1>COMMANDES À PRÉPARER (<span id="compteur">0</span>)</h1>
  <div id="conteneur" class="grille"></div>

<script>
let dernierNombre = 0;

function jouerBip() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const osc = ctx.createOscillator();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(880, ctx.currentTime);
    osc.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.15);
  } catch (e) {}
}

async function chargerCommandes() {
  try {
    const res = await fetch('/api/commandes');
    const liste = await res.json();
    document.getElementById('compteur').innerText = liste.length;

    if (liste.length > dernierNombre) {
      jouerBip();
    }
    dernierNombre = liste.length;

    const conteneur = document.getElementById('conteneur');
    if (liste.length === 0) {
      conteneur.className = '';
      conteneur.innerHTML = '<div class="vide">Aucune commande en attente</div>';
      return;
    }

    conteneur.className = 'grille';
    conteneur.innerHTML = liste.map(cmd => `
      <div class="carte">
        <div>
          <span class="heure">${cmd.heure}</span>
          <div class="num">#${String(cmd.numero).padStart(3, '0')}</div>
          <ul>${cmd.articles.map(a => `<li>${a}</li>`).join('')}</ul>
        </div>
        <button onclick="terminer(${cmd.numero})">✔ COMMANDE PRÊTE</button>
      </div>
    `).join('');
  } catch (e) {
    console.error("Erreur de connexion à la caisse", e);
  }
}

async function terminer(numero) {
  await fetch('/api/terminer/' + numero, { method: 'POST' });
  chargerCommandes();
}

// Rafraîchissement automatique toutes les 2 secondes
setInterval(chargerCommandes, 2000);
chargerCommandes();
</script>
</body>
</html>
"""


class HandlerBuvette(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(HTML_ECRAN_BUVETTE.encode("utf-8"))

        elif self.path == "/api/commandes":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            with verrou:
                data = json.dumps(commandes_en_cours)
            self.wfile.write(data.encode("utf-8"))
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        if self.path.startswith("/api/terminer/"):
            try:
                num = int(self.path.split("/")[-1])
                with verrou:
                    global commandes_en_cours
                    commandes_en_cours = [c for c in commandes_en_cours if c["numero"] != num]
                self.send_response(200)
                self.end_headers()
            except ValueError:
                self.send_response(400)
                self.end_headers()

    def log_message(self, format, *args):
        # Coupe les logs console pour garder la sortie Kivy propre
        pass


def demarrer_serveur_buvette(port=8080):
    """Démarre le serveur web en arrière-plan et retourne l'URL à afficher sur la caisse."""
    serveur = ThreadingHTTPServer(("0.0.0.0", port), HandlerBuvette)
    thread = threading.Thread(target=serveur.serve_forever, daemon=True)
    thread.start()
    ip = obtenir_ip_locale()
    return f"http://{ip}:{port}"
