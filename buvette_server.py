import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

commandes_en_cours = []
produits_buvette = []  # Liste synchronisée avec la caisse : [{"id": ..., "nom": ..., "epuise": False}]
verrou = threading.Lock()
callback_rupture_kivy = None  # Fonction appelée côté Kivy quand un stock change


def obtenir_ip_locale():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    except Exception:
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip

def synchroniser_produits_buvette(liste_produits, callback_ui=None):
    """Initialise les produits disponibles et enregistre le rafraîchissement Kivy."""
    global produits_buvette, callback_rupture_kivy
    if callback_ui is not None:
        callback_rupture_kivy = callback_ui
    with verrou:
        anciens_etats = {p["id"]: p.get("epuise", False) for p in produits_buvette}
        produits_buvette = [
            {
                "id": p["id"],
                "nom": p["nom"],
                "epuise": anciens_etats.get(p["id"], False) or p.get("epuise_auto", False)
            }
            for p in liste_produits
        ]

def est_produit_epuise(pid: str) -> bool:
    with verrou:
        for p in produits_buvette:
            if p["id"] == pid:
                return p.get("epuise", False)
    return False

def ajouter_commande_buvette(numero: int, articles: list[str], heure: str = ""):
    with verrou:
        commandes_en_cours.append({
            "numero": numero,
            "articles": articles,
            "heure": heure,
            "pris_par": None  # None = libre, sinon nom/ID du poste bénévole
        })


HTML_ECRAN_BUVETTE = """<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Écran Buvette</title>
<style>
  body { font-family: Arial, sans-serif; background: #1e1e24; color: #fff; margin: 0; padding: 12px; }
  .topbar { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 12px; }
  h1 { margin: 0; font-size: 22px; color: #f8b400; }
  .poste-badge { background: #2b2b36; padding: 8px 12px; border-radius: 8px; border: 1px solid #444; font-size: 15px; cursor: pointer; }
  .stock-panel { background: #252530; border-radius: 10px; padding: 10px; margin-bottom: 15px; border: 1px solid #3a3a4a; }
  .stock-titre { font-size: 14px; color: #bbb; margin-bottom: 8px; font-weight: bold; }
  .stock-liste { display: flex; flex-wrap: wrap; gap: 8px; }
  .btn-stock { border: none; border-radius: 6px; padding: 8px 12px; font-size: 14px; font-weight: bold; cursor: pointer; }
  .stock-ok { background: #2e4d36; color: #a3f7b5; border: 1px solid #3c7a4b; }
  .stock-ko { background: #7a1c1c; color: #ffcccc; text-decoration: line-through; border: 1px solid #ff4d4d; }

  .grille { display: grid; grid-template-columns: repeat(auto-fill, minmax(270px, 1fr)); gap: 15px; }
  .carte { background: #2b2b36; border-radius: 10px; padding: 15px; border-left: 8px solid #f8b400;
           display: flex; flex-direction: column; justify-content: space-between; }
  .carte.en-cours-moi { border-left-color: #17a2b8; background: #22333b; }
  .carte.en-cours-autre { border-left-color: #6c757d; opacity: 0.65; }
  .num { font-size: 40px; font-weight: bold; color: #f8b400; margin-bottom: 8px; }
  .carte.en-cours-moi .num { color: #4dd4ac; }
  .heure { font-size: 14px; color: #aaa; float: right; margin-top: 10px; }
  .statut-tag { display: inline-block; font-size: 13px; padding: 3px 8px; border-radius: 5px; margin-bottom: 8px; font-weight: bold; }
  .tag-moi { background: #17a2b8; color: #fff; }
  .tag-autre { background: #555; color: #ddd; }
  ul { list-style: none; padding: 0; margin: 0 0 15px 0; font-size: 20px; line-height: 1.5; }
  li { border-bottom: 1px solid #3f3f4e; padding: 4px 0; }
  .actions { display: flex; gap: 8px; }
  button.action { color: white; border: none; padding: 14px; font-size: 18px; font-weight: bold; border-radius: 8px; cursor: pointer; width: 100%; }
  .btn-prendre { background: #007bff; }
  .btn-servir { background: #28a745; flex: 3; }
  .btn-liberer { background: #dc3545; flex: 1; font-size: 15px !important; }
  .vide { text-align: center; font-size: 22px; color: #888; margin-top: 40px; }
</style>
</head>
<body>
  <div class="topbar">
    <h1>COMMANDES (<span id="compteur">0</span>)</h1>
    <div class="poste-badge" onclick="changerNomPoste()">👤 <span id="nomPoste"></span> ✎</div>
  </div>

  <div class="stock-panel">
    <div class="stock-titre" onclick="basculerPanneauStock()" style="cursor:pointer; display:flex; justify-content:space-between; align-items:center; margin-bottom:0;">
      <span>📦 STOCKS / RUPTURES <span id="badgeRupture" style="color:#ff6b6b;"></span></span>
      <span id="flecheStock">▼ Afficher</span>
    </div>
    <div id="stockListe" class="stock-liste" style="display:none; margin-top:10px;"></div>
  </div>

  <div id="conteneur" class="grille"></div>

<script>
let monPoste = localStorage.getItem('nom_poste_buvette');
if (!monPoste) {
  monPoste = 'Poste-' + Math.floor(100 + Math.random() * 900);
  localStorage.setItem('nom_poste_buvette', monPoste);
}
document.getElementById('nomPoste').innerText = monPoste;

function changerNomPoste() {
  const nouveau = prompt("Entrez votre prénom ou numéro de poste :", monPoste);
  if (nouveau && nouveau.trim()) {
    monPoste = nouveau.trim();
    localStorage.setItem('nom_poste_buvette', monPoste);
    document.getElementById('nomPoste').innerText = monPoste;
    rafraichir();
  }
}

let dernierNombreLibres = 0;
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

async function rafraichir() {
  try {
    const res = await fetch('/api/etat');
    const etat = await res.json();

    // 1. Affichage des stocks
    const nbEpuises = etat.produits.filter(p => p.epuise).length;
    document.getElementById('badgeRupture').innerText = nbEpuises > 0 ? `(${nbEpuises} épuisé${nbEpuises > 1 ? 's' : ''})` : '';

    const stockDiv = document.getElementById('stockListe');
    stockDiv.innerHTML = etat.produits.map(p => `
      <button class="btn-stock ${p.epuise ? 'stock-ko' : 'stock-ok'}"
              onclick="basculerStock('${p.id}')">
        ${p.epuise ? '⛔ ÉPUISÉ : ' : '✔ '} ${p.nom}
      </button>
    `).join('');

    // 2. Affichage des commandes
    const liste = etat.commandes;
    document.getElementById('compteur').innerText = liste.length;

    const nbLibres = liste.filter(c => !c.pris_par).length;
    if (nbLibres > dernierNombreLibres) jouerBip();
    dernierNombreLibres = nbLibres;

    const conteneur = document.getElementById('conteneur');
    if (liste.length === 0) {
      conteneur.className = '';
      conteneur.innerHTML = '<div class="vide">Aucune commande en attente</div>';
      return;
    }

    conteneur.className = 'grille';
    conteneur.innerHTML = liste.map(cmd => {
      const estLibre = !cmd.pris_par;
      const estAMoi = cmd.pris_par === monPoste;
      let classeCarte = 'carte';
      let badge = '';
      let boutons = '';

      if (estLibre) {
        boutons = `<button class="action btn-prendre" onclick="actionCmd(${cmd.numero}, 'prendre')">✋ JE M'EN OCCUPE</button>`;
      } else if (estAMoi) {
        classeCarte += ' en-cours-moi';
        badge = `<div class="statut-tag tag-moi">En préparation par vous</div>`;
        boutons = `
          <button class="action btn-servir" onclick="actionCmd(${cmd.numero}, 'servir')">✔ SERVIE</button>
          <button class="action btn-liberer" onclick="actionCmd(${cmd.numero}, 'liberer')">↩</button>
        `;
      } else {
        classeCarte += ' en-cours-autre';
        badge = `<div class="statut-tag tag-autre">Prise par : ${cmd.pris_par}</div>`;
        boutons = `<button class="action btn-liberer" onclick="actionCmd(${cmd.numero}, 'liberer')">Forcer libération</button>`;
      }

      return `
        <div class="${classeCarte}">
          <div>
            <span class="heure">${cmd.heure}</span>
            <div class="num">#${String(cmd.numero).padStart(3, '0')}</div>
            ${badge}
            <ul>${cmd.articles.map(a => `<li>${a}</li>`).join('')}</ul>
          </div>
          <div class="actions">${boutons}</div>
        </div>
      `;
    }).join('');
  } catch (e) {
    console.error("Erreur connexion caisse", e);
  }
}

async function actionCmd(numero, action) {
  await fetch('/api/commande', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ numero: numero, action: action, poste: monPoste })
  });
  rafraichir();
}

async function basculerStock(pid) {
  await fetch('/api/stock', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id: pid })
  });
  rafraichir();
}

function basculerPanneauStock() {
  const liste = document.getElementById('stockListe');
  const fleche = document.getElementById('flecheStock');
  if (liste.style.display === 'none') {
    liste.style.display = 'flex';
    fleche.innerText = '▲ Masquer';
  } else {
    liste.style.display = 'none';
    fleche.innerText = '▼ Afficher';
  }
}

setInterval(rafraichir, 1500);
rafraichir();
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

        elif self.path == "/api/etat":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            with verrou:
                data = json.dumps({
                    "commandes": commandes_en_cours,
                    "produits": produits_buvette
                })
            self.wfile.write(data.encode("utf-8"))
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        global commandes_en_cours
        longueur = int(self.headers.get("Content-Length", 0))
        corps = self.rfile.read(longueur).decode("utf-8") if longueur else "{}"
        payload = json.loads(corps)

        if self.path == "/api/commande":
            num = payload.get("numero")
            action = payload.get("action")
            poste = payload.get("poste", "Bénévole")

            with verrou:
                if action == "prendre":
                    for c in commandes_en_cours:
                        # On verrouille uniquement si la commande est encore libre
                        if c["numero"] == num and c["pris_par"] is None:
                            c["pris_par"] = poste
                elif action == "liberer":
                    for c in commandes_en_cours:
                        if c["numero"] == num:
                            c["pris_par"] = None
                elif action == "servir":
                    commandes_en_cours = [c for c in commandes_en_cours if c["numero"] != num]
            self.send_response(200)
            self.end_headers()
        elif self.path == "/api/stock":
            pid = payload.get("id")
            with verrou:
                for p in produits_buvette:
                    if p["id"] == pid:
                        p["epuise"] = not p.get("epuise", False)
                if callback_rupture_kivy:
                    callback_rupture_kivy()
            self.send_response(200)
            self.end_headers()

    def log_message(self, format, *args):
        pass


def demarrer_serveur_buvette(port=8080):
    serveur = ThreadingHTTPServer(("0.0.0.0", port), HandlerBuvette)
    thread = threading.Thread(target=serveur.serve_forever, daemon=True)
    thread.start()
    return f"http://{obtenir_ip_locale()}:{port}"