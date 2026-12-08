import os, xlsxwriter, json, math
from datetime import datetime
from kivy.app import App
from kivy.graphics import Color, Line
from kivy.clock import Clock
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.button import Button
from kivy.uix.textinput import TextInput
from kivy.uix.gridlayout import GridLayout
from kivy.metrics import dp
from kivy.utils import platform
from kivy.uix.scrollview import ScrollView
from kivy.uix.popup import Popup
from kivy.uix.spinner import Spinner
import configparser
from buvette_server import (
    demarrer_serveur_buvette, 
    ajouter_commande_buvette, 
    synchroniser_produits_buvette, 
    est_produit_epuise
)
from qr_widget import QRCodeWidget
from kivy.uix.checkbox import CheckBox
from printer import (
    demander_permissions_bluetooth,
    imprimer_qrcode_async,
    lister_imprimantes_appairees,
    imprimer_ticket_categorie_async
)

if platform == 'android':
    from jnius import autoclass
    from android.permissions import request_permissions, Permission

def verifier_acces_fichiers_android():
    """Vérifie l'accès complet aux fichiers (Android 11+) et ouvre les paramètres si besoin."""
    if platform != 'android':
        return True

    BuildVersion = autoclass('android.os.Build$VERSION')
    # Android 11 correspond à SDK_INT >= 30
    if BuildVersion.SDK_INT >= 30:
        Environment = autoclass('android.os.Environment')
        if not Environment.isExternalStorageManager():
            PythonActivity = autoclass('org.kivy.android.PythonActivity')
            Intent = autoclass('android.content.Intent')
            Settings = autoclass('android.provider.Settings')
            Uri = autoclass('android.net.Uri')

            activity = PythonActivity.mActivity
            uri = Uri.parse("package:" + activity.getPackageName())
            intent = Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, uri)
            activity.startActivity(intent)
            return False
    else:
        request_permissions([Permission.READ_EXTERNAL_STORAGE, Permission.WRITE_EXTERNAL_STORAGE])
    return True

class LotoUniversel(BoxLayout):
    def __init__(self, **kwargs):
        super(LotoUniversel, self).__init__(**kwargs)
        self.orientation = 'vertical'
        self.padding = [dp(15), dp(40), dp(15), dp(15)]
        self.spacing = dp(10)

        self.path_json, self.path_xlsx, self.path_txt = self.get_all_paths()

        # Chargement des produits
        cfg = self.charger_config_json()
        self.categories = cfg.get("categories", self.default_config()["categories"])
        self.produits = cfg.get("produits", [])
        articles = self._articles_vendables()
        self.cur_stats = {a['id']: 0 for a in articles}
        self.glob_stats = {a['id']: 0 for a in articles}
        self.grand_total_argent = 0.0
        self.total_especes = 0.0
        self.total_carte = 0.0
        self.cur_prix_vente = 0.0
        self.historique_ventes = []
        self.journal_commandes = []
        self.derniere_impression = None
        self.numero_commande = 1
        self.mac_imprimante = self.charger_mac_imprimante()
        self.categorie_active = None  # None = "Tout", sinon l'id de la catégorie


        self.restaurer_session_txt()
        synchroniser_produits_buvette(
            self._articles_pour_buvette(),
            callback_ui=lambda: Clock.schedule_once(lambda dt: self.create_interface(), 0)
        )

        self.create_interface()

    def _chemin_ini(self):
        if platform == 'android':
            from android.storage import primary_external_storage_path
            return os.path.join(primary_external_storage_path(), 'Download', 'configuration.ini')
        return 'configuration.ini'

    def charger_mac_imprimante(self):
        path_ini = self._chemin_ini()
        config = configparser.ConfigParser()
        if os.path.exists(path_ini):
            config.read(path_ini, encoding='utf-8')
            return config.get('Config', 'mac_imprimante', fallback='XX:XX:XX:XX:XX:XX')
        return 'XX:XX:XX:XX:XX:XX'

    def sauvegarder_mac_imprimante(self, nouvelle_mac):
        path_ini = self._chemin_ini()
        config = configparser.ConfigParser()
        if os.path.exists(path_ini):
            config.read(path_ini, encoding='utf-8')
        if not config.has_section('Config'):
            config.add_section('Config')
        config.set('Config', 'mac_imprimante', nouvelle_mac)
        with open(path_ini, 'w', encoding='utf-8') as f:
            config.write(f)

    def charger_fich_conf(self):
            # Chemin vers le fichier ini dans Download
            if platform == 'android':
                from android.storage import primary_external_storage_path
                path_ini = os.path.join(primary_external_storage_path(), 'Download', 'configuration.ini')
            else:
                path_ini = 'configuration.ini'
    
            config = configparser.ConfigParser()
    
            if os.path.exists(path_ini):
                config.read(path_ini)
                # On récupère les valeurs (en s'assurant qu'elles sont converties en float)
                try:
                    s = config.get('Config', 'fich_conf', fallback='produits.json')
                    print("Succès", f"Fichier chargé depuis :\n{path_ini}")
                except Exception as e:
                    print(f"Erreur de lecture ini, utilisation des prix par défaut: {e}")
                    s = 'produits.json'
            else:
                s = 'produits.json'
    
            return s

    def get_all_paths(self):
            date_s = datetime.now().strftime('%Y-%m-%d')
            if platform == 'android':
                from android.storage import primary_external_storage_path
                base = os.path.join(primary_external_storage_path(), 'Download')
            else:
                base = os.getcwd()
    
            return (os.path.join(base, self.charger_fich_conf()), 
                    os.path.join(base, f"Ventes_{date_s}.xlsx"), 
                    os.path.join(base, f".session_{date_s}.txt"))

    def default_config(self):
        return {
            "categories": [
                {"id": "cat_buvette", "nom": "Buvette", "imprimer": True, "numeroter": True, "envoyer_web": True},
                {"id": "cat_cartons", "nom": "Cartons", "imprimer": True, "numeroter": False, "envoyer_web": False},
                {"id": "cat_autres", "nom": "Jetons / Tombola", "imprimer": False, "numeroter": False, "envoyer_web": False}
            ],
            "produits": [
                {"id": "item1", "nom": "Produit de Secours", "prix": 1.0, "categorie": "cat_buvette"}
            ]
        }

    def charger_config_json(self):
        if os.path.exists(self.path_json):
            try:
                with open(self.path_json, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if not content:
                        return self.default_config()
                    data = json.loads(content)
                    # Migration automatique si l'ancien format (liste simple) est détecté
                    if isinstance(data, list):
                        defaut = self.default_config()
                        for p in data:
                            p.setdefault("categorie", "cat_buvette")
                        return {"categories": defaut["categories"], "produits": data}
                    return data
            except Exception as e:
                print(f"Erreur lors de la lecture : {e}")
                return self.default_config()
        return self.default_config()

    def restaurer_session_txt(self):
            if os.path.exists(self.path_txt):
                try:
                    with open(self.path_txt, "r") as f:
                        data = json.load(f)
                        self.grand_total_argent = data.get('total', 0.0)
                        self.total_especes = data.get('total_especes', self.grand_total_argent)
                        self.total_carte = data.get('total_carte', 0.0)
                        self.numero_commande = data.get('numero_commande', 1)
                        self.journal_commandes = data.get('journal_commandes', [])
                        historique = data.get('historique_ventes')
                        if historique is not None:
                            self.historique_ventes = historique
                            self.glob_stats = {}
                            for ligne in historique:
                                pid = ligne['id']
                                self.glob_stats[pid] = self.glob_stats.get(pid, 0) + ligne['quantite']
                        else:
                            self.glob_stats.update(data.get('stats', {}))
                            produits_par_id = {p['id']: p for p in self.produits}
                            for pid, quantite in self.glob_stats.items():
                                if quantite > 0:
                                    produit = produits_par_id.get(pid, {
                                        'nom': f"Produit retiré ({pid})",
                                        'prix': 0.0
                                    })
                                    self.historique_ventes.append({
                                        'id': pid,
                                        'nom': produit['nom'],
                                        'prix': produit['prix'],
                                        'quantite': quantite
                                    })
                except (OSError, ValueError, TypeError, KeyError) as e:
                    print(f"Erreur lors de la restauration de la session : {e}")
            #for produit in self.produits:
            #    self.glob_stats.setdefault(produit['id'], 0)
            for article in self._articles_vendables():
                self.glob_stats.setdefault(article['id'], 0)
                self.cur_stats.setdefault(article['id'], 0)
    
    def changer_categorie_active(self, cat_id):
        self.categorie_active = cat_id
        self.create_interface()

    def _articles_pour_buvette(self):
        """Prépare les articles dont la catégorie a l'option 'envoyer_web' cochée."""
        cats_web = {c["id"]: c["nom"] for c in self.categories if c.get("envoyer_web", False)}
        liste = []
        for a in self._articles_vendables():
            if a["categorie"] not in cats_web:
                continue
            restant = self._stock_restant(a["id"])
            liste.append({
                "id": a["id"],
                "nom": a["nom"],
                "categorie": cats_web[a["categorie"]],
                "epuise_auto": (restant is not None and restant <= 0)
            })
        return liste

    
    
    def _articles_vendables(self):
        """Retourne la liste plate des articles réels avec leur catégorie et stock."""
        cat_defaut = self.categories[0]["id"] if self.categories else "cat_buvette"
        liste = []
        for p in self.produits:
            cat_id = p.get("categorie", cat_defaut)
            if p.get("variantes"):
                for v in p["variantes"]:
                    liste.append({
                        "id": v["id"],
                        "nom": f"{p['nom']} - {v['nom']}",
                        "prix": p["prix"],
                        "categorie": cat_id,
                        "stock": v.get("stock")
                    })
            else:
                liste.append({
                    "id": p["id"],
                    "nom": p["nom"],
                    "prix": p["prix"],
                    "categorie": cat_id,
                    "stock": p.get("stock")
                })
        return liste
    
    def _stock_restant(self, pid):
        """Retourne le stock disponible (int) ou None si stock illimité."""
        for a in self._articles_vendables():
            if a["id"] == pid:
                if a.get("stock") is None:
                    return None
                return max(0, a["stock"] - self.glob_stats.get(pid, 0) - self.cur_stats.get(pid, 0))
        return None
    
        
    def ouvrir_choix_variantes(self, groupe):
        """Ouvre une popup permettant de sélectionner la quantité par variante d'un groupe."""
        contenu = BoxLayout(orientation='vertical', spacing=dp(10), padding=dp(12))
        scroll = ScrollView()
        liste_box = BoxLayout(orientation='vertical', size_hint_y=None, spacing=dp(8))
        liste_box.bind(minimum_height=liste_box.setter('height'))

        labels_qte = {}
        labels_nom = {}
        boutons_plus = {}
    
        def texte_variante(v):
            vid = v["id"]
            restant = self._stock_restant(vid)
            if est_produit_epuise(vid) or (restant is not None and restant <= 0):
                return f"{v['nom']} [ÉPUISÉ]"
            if restant is not None:
                return f"{v['nom']} (Reste: {restant})"
            return v['nom']
            
        def maj_variante(vid, delta):
            if delta > 0:
                if est_produit_epuise(vid):
                    return
                restant = self._stock_restant(vid)
                if restant is not None and restant <= 0:
                    return
            if self.cur_stats.get(vid, 0) + delta >= 0:
                self.cur_stats[vid] = self.cur_stats.get(vid, 0) + delta
                labels_qte[vid].text = str(self.cur_stats[vid])
                # Mise à jour dynamique du stock affiché et de l'état du bouton +
                v_obj = next(v for v in groupe["variantes"] if v["id"] == vid)
                restant = self._stock_restant(vid)
                bloque = est_produit_epuise(vid) or (restant is not None and restant <= 0)
                labels_nom[vid].text = texte_variante(v_obj)
                labels_nom[vid].color = (1, 0.35, 0.35, 1) if bloque else (1, 1, 1, 1)
                boutons_plus[vid].disabled = bloque
                boutons_plus[vid].text = "X" if bloque else "+"
                boutons_plus[vid].background_color = (0.4, 0.4, 0.4, 1) if bloque else (0, 1, 0, 1)

                self.cur_prix_vente = sum(
                    self.cur_stats.get(a['id'], 0) * a['prix']
                    for a in self._articles_vendables()
                )
                self.lbl_payer.text = f"À PAYER : {self.cur_prix_vente:.2f} €"
    
        for v in groupe["variantes"]:
            vid = v["id"]
            restant = self._stock_restant(vid)
            bloque = est_produit_epuise(vid) or (restant is not None and restant <= 0)
            row = BoxLayout(orientation='horizontal', size_hint_y=None, height=dp(60), spacing=dp(8))

            lbl_n = Label(
                text=texte_variante(v), size_hint_x=0.45, font_size='17sp', bold=True,
                color=(1, 0.35, 0.35, 1) if bloque else (1, 1, 1, 1)
            )
            labels_nom[vid] = lbl_n
            row.add_widget(lbl_n)
    
            btn_m = Button(text="-", size_hint_x=0.18, font_size='24sp', bold=True, background_color=(1, 0, 0, 1))
            btn_m.bind(on_press=lambda _x, i=vid: maj_variante(i, -1))

            lbl = Label(text=str(self.cur_stats.get(vid, 0)), size_hint_x=0.19, font_size='22sp', bold=True)
            labels_qte[vid] = lbl

            btn_p = Button(
                text="X" if bloque else "+", size_hint_x=0.18, font_size='24sp', bold=True,
                disabled=bloque,
                background_color=(0.4, 0.4, 0.4, 1) if bloque else (0, 1, 0, 1)
            )
            boutons_plus[vid] = btn_p
            btn_p.bind(on_press=lambda _x, i=vid: maj_variante(i, 1))

            row.add_widget(btn_m)
            row.add_widget(lbl)
            row.add_widget(btn_p)
            liste_box.add_widget(row)
    
        scroll.add_widget(liste_box)
        contenu.add_widget(scroll)

        btn_ok = Button(text="VALIDER LE CHOIX", size_hint_y=None, height=dp(50), bold=True, background_color=(0.1, 0.7, 0.2, 1))
        contenu.add_widget(btn_ok)

        popup = Popup(
            title=f"{groupe['nom']} ({groupe['prix']:.2f} €)",
            content=contenu, size_hint=(0.92, 0.75)
        )
        btn_ok.bind(on_press=lambda _b: (popup.dismiss(), self.create_interface()))
        popup.open()
    
    def imprimer_qr_buvette(self, instance):
        from buvette_server import obtenir_ip_locale
        ip = obtenir_ip_locale()
        if ip == "127.0.0.1":
            self.afficher_message(
                "Réseau manquant",
                "Activez d'abord le Wi-Fi ou le partage\nde connexion sur ce téléphone."
            )
            return

        url = f"http://{ip}:8080"
        self.url_buvette = url

        # Contenu de la popup (affichage uniquement à l'ouverture)
        contenu = BoxLayout(orientation='vertical', spacing=dp(10), padding=dp(15))
        contenu.add_widget(QRCodeWidget(url=url, size_hint=(1, 1)))
        lbl_info = Label(text=url, size_hint_y=None, height=dp(40), halign='center')
        contenu.add_widget(lbl_info)
    
        # Barre de boutons en bas : Imprimer + Fermer
        barre_actions = BoxLayout(orientation='horizontal', size_hint_y=None, height=dp(48), spacing=dp(10))
        btn_imprimer = Button(
            text="IMPRIMER LE QR",
            bold=True,
            background_color=(0.1, 0.6, 0.25, 1)
        )
        btn_fermer = Button(text="FERMER")
    
        def lancer_impression_qr(_btn):
            if platform == 'android' and self.mac_imprimante != "XX:XX:XX:XX:XX:XX":
                imprimer_qrcode_async(self.mac_imprimante, url)
                lbl_info.text = f"{url}\n(Impression lancée...)"
            else:
                lbl_info.text = f"{url}\n(Aucune imprimante Bluetooth configurée)"

        btn_imprimer.bind(on_press=lancer_impression_qr)
        barre_actions.add_widget(btn_imprimer)
        barre_actions.add_widget(btn_fermer)
        contenu.add_widget(barre_actions)
    
        popup = Popup(title="Scanner pour ouvrir la buvette", content=contenu, size_hint=(0.9, 0.75))
        btn_fermer.bind(on_press=popup.dismiss)
        popup.open()

    def ouvrir_rendu_monnaie(self, instance):
        if not any(q > 0 for q in self.cur_stats.values()):
            return

        a_payer = round(self.cur_prix_vente, 2)
        montant_recu = [0.0]  # Liste mutable pour modification dans les callbacks

        contenu = BoxLayout(orientation='vertical', spacing=dp(8), padding=dp(12))

        # 1. Total à payer & Montant reçu
        lbl_du = Label(
            text=f"À PAYER : {a_payer:.2f} €",
            font_size='22sp', bold=True, size_hint_y=None, height=dp(36),
            color=(0.3, 0.75, 1, 1)
        )
        contenu.add_widget(lbl_du)

        lbl_recu = Label(
            text="REÇU : 0.00 €",
            font_size='22sp', bold=True, size_hint_y=None, height=dp(36),
            color=(1, 1, 1, 1)
        )
        contenu.add_widget(lbl_recu)

        # 2. Grille de pièces et billets cumulatifs (5 colonnes x 2 lignes)
        grille_especes = GridLayout(cols=5, spacing=dp(5), size_hint_y=None, height=dp(115))

        def maj_affichage():
            recu = round(montant_recu[0], 2)
            lbl_recu.text = f"REÇU : {recu:.2f} €"
            diff = round(recu - a_payer, 2)
            if diff < 0:
                lbl_rendu.text = f"MANQUE : {abs(diff):.2f} €"
                lbl_rendu.color = (1, 0.35, 0.35, 1)
                btn_encaisser.disabled = True
            else:
                lbl_rendu.text = f"À RENDRE : {diff:.2f} €"
                lbl_rendu.color = (0.2, 0.9, 0.3, 1)
                btn_encaisser.disabled = False

        def ajouter_espece(valeur):
            montant_recu[0] = round(montant_recu[0] + valeur, 2)
            maj_affichage()

        def fixer_espece(valeur):
            montant_recu[0] = round(valeur, 2)
            maj_affichage()

        # Ligne 1 : 5 pièces
        pieces = [("0,10€", 0.1), ("0,20€", 0.2), ("0,50€", 0.5), ("1 €", 1.0), ("2 €", 2.0)]
        for texte, val in pieces:
            btn = Button(text=f"+{texte}", font_size='15sp', bold=True, background_color=(0.35, 0.45, 0.55, 1))
            btn.bind(on_press=lambda _x, v=val: ajouter_espece(v))
            grille_especes.add_widget(btn)

        # Ligne 2 : 5 billets
        billets = [("5 €", 5.0), ("10 €", 10.0), ("20 €", 20.0), ("50 €", 50.0), ("100 €", 100.0)]
        for texte, val in billets:
            btn = Button(text=f"+{texte}", font_size='16sp', bold=True, background_color=(0.2, 0.4, 0.65, 1))
            btn.bind(on_press=lambda _x, v=val: ajouter_espece(v))
            grille_especes.add_widget(btn)

        contenu.add_widget(grille_especes)

        # 3. Raccourcis rapides : Compte juste / Remettre à 0
        barre_outils = BoxLayout(orientation='horizontal', size_hint_y=None, height=dp(44), spacing=dp(8))
        btn_juste = Button(text="COMPTE JUSTE", font_size='16sp', bold=True, background_color=(0.2, 0.6, 0.4, 1))
        btn_juste.bind(on_press=lambda _x: fixer_espece(a_payer))

        btn_raz = Button(text="EFFACER (0 €)", font_size='16sp', bold=True, background_color=(0.45, 0.45, 0.45, 1))
        btn_raz.bind(on_press=lambda _x: fixer_espece(0.0))

        barre_outils.add_widget(btn_juste)
        barre_outils.add_widget(btn_raz)
        contenu.add_widget(barre_outils)

        # 4. Affichage géant de la monnaie à rendre
        lbl_rendu = Label(
            text="",
            font_size='30sp', bold=True, size_hint_y=None, height=dp(60)
        )
        contenu.add_widget(lbl_rendu)

        # 5. Validation ou Annulation
        actions = BoxLayout(orientation='horizontal', size_hint_y=None, height=dp(55), spacing=dp(10))
        btn_annuler = Button(text="ANNULER", font_size='18sp', bold=True, background_color=(0.75, 0.25, 0.25, 1))
        btn_encaisser = Button(text="ENCAISSER", font_size='20sp', bold=True, background_color=(0.1, 0.7, 0.2, 1))
        actions.add_widget(btn_annuler)
        actions.add_widget(btn_encaisser)
        contenu.add_widget(actions)

        maj_affichage()

        popup = Popup(
            title="Encaissement Liquide",
            content=contenu,
            size_hint=(0.94, 0.72),
            auto_dismiss=False
        )

        def confirmer(_btn):
            popup.dismiss()
            self.valider_vente(instance, 'especes')

        btn_annuler.bind(on_press=popup.dismiss)
        btn_encaisser.bind(on_press=confirmer)
        popup.open()


    def create_interface(self):
        self.clear_widgets()
        
        # Header global
        header = BoxLayout(orientation='horizontal', size_hint_y=None, height=dp(50),
                            spacing=dp(10))
        btn_produits = Button(text="", size_hint=(None, None), size=(dp(48), dp(48)),
                                background_color=(0.2, 0.35, 0.65, 1))
        with btn_produits.canvas.after:
            Color(1, 1, 1, 1)
            contour_crayon = Line(points=[], width=dp(1.8))
            trait_crayon = Line(points=[], width=dp(1.2))
            cap_crayon = Line(points=[], width=dp(1.2))
    
        def dessiner_crayon(bouton, _valeur):
            cx, cy = bouton.center
            echelle = min(bouton.size) * 0.85
            racine_deux = 2 ** 0.5

            def point(position, largeur):
                return [
                    cx + (position - largeur) * echelle / racine_deux,
                    cy + (position + largeur) * echelle / racine_deux
                ]

            contour_crayon.points = (
                point(-0.42, 0) + point(-0.20, -0.10) + point(0.30, -0.10)
                + point(0.36, -0.05) + point(0.36, 0.05)
                + point(0.30, 0.10) + point(-0.20, 0.10) + point(-0.42, 0)
            )
            trait_crayon.points = point(-0.11, 0) + point(0.25, 0)
            cap_crayon.points = point(0.25, -0.10) + point(0.25, 0.10)
    
        btn_produits.bind(pos=dessiner_crayon, size=dessiner_crayon)
        dessiner_crayon(btn_produits, None)
        btn_produits.bind(on_press=self.ouvrir_editeur_produits)
        header.add_widget(Label(text=f"SESSION CUMULÉE : {self.grand_total_argent:.2f}€",
                                font_size='16sp', color=(0.8, 0.8, 0.8, 1)))
        header.add_widget(btn_produits)
        btn_qr = Button(
            text="QR", size_hint=(None, None), size=(dp(48), dp(48)),
            bold=True, background_color=(0.85, 0.55, 0.1, 1)
        )
        btn_qr.bind(on_press=self.imprimer_qr_buvette)
        header.add_widget(btn_qr)
        btn_reimprimer = Button(
            text="", size_hint=(None, None), size=(dp(48), dp(48)),
            background_color=(0.35, 0.55, 0.35, 1)
        )
        with btn_reimprimer.canvas.after:
            Color(1, 1, 1, 1)
            corps_imp = Line(points=[], width=dp(1.6))
            feuille_haut = Line(points=[], width=dp(1.4))
            feuille_bas = Line(points=[], width=dp(1.4))

        def dessiner_imprimante(bouton, _valeur):
            cx, cy = bouton.center
            w, h = bouton.size
            # Corps central de l'imprimante
            corps_imp.points = [
                cx - w * 0.30, cy - h * 0.12,
                cx - w * 0.30, cy + h * 0.12,
                cx + w * 0.30, cy + h * 0.12,
                cx + w * 0.30, cy - h * 0.12,
                cx - w * 0.30, cy - h * 0.12
            ]
            # Bac papier supérieur
            feuille_haut.points = [
                cx - w * 0.18, cy + h * 0.12,
                cx - w * 0.18, cy + h * 0.28,
                cx + w * 0.18, cy + h * 0.28,
                cx + w * 0.18, cy + h * 0.12
            ]
            # Ticket qui sort en bas
            feuille_bas.points = [
                cx - w * 0.18, cy - h * 0.04,
                cx - w * 0.18, cy - h * 0.28,
                cx + w * 0.18, cy - h * 0.28,
                cx + w * 0.18, cy - h * 0.04
            ]
    
        btn_reimprimer.bind(pos=dessiner_imprimante, size=dessiner_imprimante)
        dessiner_imprimante(btn_reimprimer, None)
        btn_reimprimer.bind(on_press=self.reimprimer_dernier_ticket)
        header.add_widget(btn_reimprimer)


        self.add_widget(header)

        # --- BARRE D'ONGLETS PAR CATÉGORIE ---
        scroll_tabs = ScrollView(size_hint_y=None, height=dp(44), do_scroll_x=True, do_scroll_y=False)
        barre_tabs = BoxLayout(orientation='horizontal', size_hint_x=None, height=dp(44), spacing=dp(6))
        barre_tabs.bind(minimum_width=barre_tabs.setter('width'))

        # Si la catégorie active a été supprimée dans l'éditeur, on revient sur "Tout"
        ids_cats_valides = {c['id'] for c in self.categories}
        if self.categorie_active is not None and self.categorie_active not in ids_cats_valides:
            self.categorie_active = None

        # Onglet "TOUT"
        est_tout = (self.categorie_active is None)
        btn_tout = Button(
            text="TOUT",
            size_hint_x=None,
            width=dp(95),
            bold=True,
            font_size='15sp',
            background_color=(0.15, 0.55, 0.85, 1) if est_tout else (0.28, 0.28, 0.34, 1)
        )
        btn_tout.bind(on_press=lambda _x: self.changer_categorie_active(None))
        barre_tabs.add_widget(btn_tout)

        # Un onglet par catégorie configurée
        for cat in self.categories:
            cid = cat['id']
            est_active = (self.categorie_active == cid)
            btn_cat = Button(
                text=cat['nom'].upper(),
                size_hint_x=None,
                width=max(dp(110), dp(len(cat['nom']) * 11 + 24)),
                bold=True,
                font_size='15sp',
                background_color=(0.15, 0.55, 0.85, 1) if est_active else (0.28, 0.28, 0.34, 1)
            )
            btn_cat.bind(on_press=lambda _x, c=cid: self.changer_categorie_active(c))
            barre_tabs.add_widget(btn_cat)

        scroll_tabs.add_widget(barre_tabs)
        self.add_widget(scroll_tabs)

    
        # Zone de défilement pour les produits (si la liste est longue)
        scroll = ScrollView(size_hint=(1, 1))
        layout_produits = BoxLayout(orientation='vertical', size_hint_y=None, spacing=dp(5))
        layout_produits.bind(minimum_height=layout_produits.setter('height'))

        cat_defaut = self.categories[0]["id"] if self.categories else "cat_buvette"

        for p in self.produits:
            if self.categorie_active is not None and p.get("categorie", cat_defaut) != self.categorie_active:
                continue
            row = BoxLayout(orientation='horizontal', size_hint_y=None, height=dp(65), spacing=dp(10))

            if p.get("variantes"):
                ids_var = [v['id'] for v in p['variantes']]
                qte_groupe_cur = sum(self.cur_stats.get(vid, 0) for vid in ids_var)
                qte_groupe_glob = sum(self.glob_stats.get(vid, 0) for vid in ids_var)
                toutes_epuisees = all(
                    est_produit_epuise(vid) or (self._stock_restant(vid) is not None and self._stock_restant(vid) <= 0)
                    for vid in ids_var
                )
                # Somme des stocks restants si toutes les variantes ont un stock défini
                stocks_vars = [self._stock_restant(vid) for vid in ids_var]
                info_stock = f"Reste: {sum(s for s in stocks_vars if s is not None)}" if any(s is not None for s in stocks_vars) else f"Vendus: {qte_groupe_glob}"

                etat_txt = " [ÉPUISÉ]" if toutes_epuisees else ""
                txt_prod = f"{p['nom']}{etat_txt}\n({p['prix']}€) | {info_stock}"
                row.add_widget(Label(
                    text=txt_prod, size_hint_x=0.4, font_size='18sp', bold=True, halign='center',
                    color=(1, 0.35, 0.35, 1) if toutes_epuisees else (1, 1, 1, 1)
                ))
    
                # Affiche la quantité totale sélectionnée pour ce groupe dans la commande en cours
                row.add_widget(Label(
                    text=str(qte_groupe_cur), size_hint_x=0.2, font_size='24sp', bold=True
                ))

                # Bouton CHOISIR qui ouvre la popup des variantes
                btn_choisir = Button(
                    text="ÉPUISÉ" if toutes_epuisees else "CHOISIR",
                    size_hint_x=0.4,
                    font_size='20sp',
                    bold=True,
                    disabled=toutes_epuisees,
                    background_color=(0.4, 0.4, 0.4, 1) if toutes_epuisees else (0.15, 0.55, 0.85, 1)
                )
                btn_choisir.bind(on_press=lambda _x, grp=p: self.ouvrir_choix_variantes(grp))
                row.add_widget(btn_choisir)

            else:
                # --- CAS PRODUIT SIMPLE (inchangé) ---
                restant = self._stock_restant(p['id'])
                epuise = est_produit_epuise(p['id']) or (restant is not None and restant <= 0)
                total_cumul = self.glob_stats.get(p['id'], 0)
                info_stock = f"Reste: {restant}" if restant is not None else f"Vendus: {total_cumul}"
                etat_txt = " [ÉPUISÉ]" if epuise else ""
                txt_prod = f"{p['nom']}{etat_txt}\n({p['prix']}€) | {info_stock}"
                row.add_widget(Label(
                    text=txt_prod, size_hint_x=0.4, font_size='18sp', bold=True, halign='center',
                    color=(1, 0.35, 0.35, 1) if epuise else (1, 1, 1, 1)
                ))
    
                btn_m = Button(text="-", size_hint_x=0.2, font_size='25sp', bold=True, background_color=(1.0, 0.0, 0.0, 1))
                btn_m.bind(on_press=lambda x, pid=p['id']: self.modifier_quantite(pid, -1))

                lbl_qte = Label(text=str(self.cur_stats.get(p['id'], 0)),
                                size_hint_x=0.2, font_size='24sp', bold=True)
                setattr(self, f"lbl_cur_{p['id']}", lbl_qte)

                btn_p = Button(
                    text="X" if epuise else "+", size_hint_x=0.2, font_size='25sp', bold=True,
                    disabled=epuise,
                    background_color=(0.4, 0.4, 0.4, 1) if epuise else (0.0, 1.0, 0.0, 1)
                )
                btn_p.bind(on_press=lambda x, pid=p['id']: self.modifier_quantite(pid, 1))

                row.add_widget(btn_m)
                row.add_widget(lbl_qte)
                row.add_widget(btn_p)

            layout_produits.add_widget(row)
        
        scroll.add_widget(layout_produits)
        self.add_widget(scroll)
    
        # Affichage Prix Vente en cours
        self.lbl_payer = Label(text=f"À PAYER : {self.cur_prix_vente:.2f} €",
                                font_size='38sp', bold=True,
                                size_hint_y=None, height=dp(90), color=(0.2, 0.6, 1, 1))
        self.add_widget(self.lbl_payer)

        # Boutons de validation par mode de paiement
        actions_paiement = BoxLayout(
            orientation='horizontal', size_hint_y=None, height=dp(85), spacing=dp(10)
        )

        btn_especes = Button(
            text="VALIDER\nLIQUIDE", background_color=(0.1, 0.7, 0.2, 1),
            font_size='20sp', bold=True
        )
        btn_especes.bind(on_press=self.ouvrir_rendu_monnaie)


        btn_carte = Button(
            text="VALIDER\nCARTE BANCAIRE", background_color=(0.1, 0.45, 0.75, 1),
            font_size='20sp', bold=True
        )
        btn_carte.bind(on_press=lambda instance: self.valider_vente(instance, 'carte'))
        actions_paiement.add_widget(btn_especes)
        actions_paiement.add_widget(btn_carte)
        self.add_widget(actions_paiement)
    
    def ouvrir_editeur_produits(self, instance):
        contenu = BoxLayout(orientation='vertical', spacing=dp(6), padding=dp(8))
        scroll = ScrollView()
        zone_globale = GridLayout(cols=1, spacing=dp(6), size_hint_y=None)
        zone_globale.bind(minimum_height=zone_globale.setter('height'))

        champs_cats = []
        champs_prods = []

        # --- SECTION 1 : CATÉGORIES ---
        entete_cat = BoxLayout(orientation='horizontal', size_hint_y=None, height=dp(30))
        entete_cat.add_widget(Label(text="CATÉGORIES", bold=True, size_hint_x=0.43, color=(1, 0.8, 0.2, 1)))
        entete_cat.add_widget(Label(text="Impr.", font_size='12sp', size_hint_x=0.14))
        entete_cat.add_widget(Label(text="N°", font_size='12sp', size_hint_x=0.14))
        entete_cat.add_widget(Label(text="Web", font_size='12sp', size_hint_x=0.14))
        entete_cat.add_widget(Label(text="", size_hint_x=0.15))
        zone_globale.add_widget(entete_cat)

        box_cats = GridLayout(cols=1, spacing=dp(4), size_hint_y=None)
        box_cats.bind(minimum_height=box_cats.setter('height'))

        def noms_categories_actuels():
            return [c['nom'].text.strip() or f"Catégorie {i+1}" for i, c in enumerate(champs_cats)]

        def rafraichir_spinners_produits(*_args):
            noms = noms_categories_actuels()
            for ep in champs_prods:
                ep['spinner'].values = noms
                if ep['spinner'].text not in noms and noms:
                    ep['spinner'].text = noms[0]

        def ajouter_ligne_categorie(cat):
            ligne = BoxLayout(orientation='horizontal', size_hint_y=None, height=dp(42), spacing=dp(4))
            inp_nom = TextInput(text=cat['nom'], hint_text="Nom catégorie", multiline=False, size_hint_x=0.43)
            inp_nom.bind(text=rafraichir_spinners_produits)

            chk_imp = CheckBox(active=cat.get('imprimer', True), size_hint_x=0.14)
            chk_num = CheckBox(active=cat.get('numeroter', True), size_hint_x=0.14)
            chk_web = CheckBox(active=cat.get('envoyer_web', True), size_hint_x=0.14)
            btn_sup = Button(text="X", size_hint_x=0.15, background_color=(0.8, 0.2, 0.2, 1))

            entree_c = {
                'id': cat['id'], 'nom': inp_nom,
                'imprimer': chk_imp, 'numeroter': chk_num, 'envoyer_web': chk_web,
                'ligne': ligne
            }

            def supprimer_cat(_btn):
                if len(champs_cats) <= 1:
                    return
                box_cats.remove_widget(ligne)
                champs_cats.remove(entree_c)
                rafraichir_spinners_produits()

            btn_sup.bind(on_press=supprimer_cat)
            ligne.add_widget(inp_nom)
            ligne.add_widget(chk_imp)
            ligne.add_widget(chk_num)
            ligne.add_widget(chk_web)
            ligne.add_widget(btn_sup)
            box_cats.add_widget(ligne)
            champs_cats.append(entree_c)

        for c in self.categories:
            ajouter_ligne_categorie(c)

        zone_globale.add_widget(box_cats)
        btn_add_cat = Button(text="+ AJOUTER UNE CATÉGORIE", size_hint_y=None, height=dp(38), background_color=(0.3, 0.4, 0.6, 1))
        btn_add_cat.bind(on_press=lambda _b: (
            ajouter_ligne_categorie({
                'id': f"cat_{len(champs_cats)+1}_{int(datetime.now().timestamp())}",
                'nom': 'Nouvelle', 'imprimer': True, 'numeroter': False, 'envoyer_web': False
            }),
            rafraichir_spinners_produits()
        ))
        zone_globale.add_widget(btn_add_cat)

        # --- SECTION 2 : PRODUITS ---
        zone_globale.add_widget(Label(text="PRODUITS", bold=True, size_hint_y=None, height=dp(32), color=(0.4, 0.85, 1, 1)))
        box_prods = GridLayout(cols=1, spacing=dp(5), size_hint_y=None)
        box_prods.bind(minimum_height=box_prods.setter('height'))

        def extraire_nom_et_stock(texte):
            texte = texte.strip()
            if texte.endswith(")") and "(" in texte:
                partie_nom, partie_stock = texte.rsplit("(", 1)
                contenu_par = partie_stock[:-1].strip()
                if contenu_par.isdigit():
                    return partie_nom.strip(), int(contenu_par)
            return texte, None

        id_vers_nom_init = {c['id']: c['nom'] for c in self.categories}
        nom_defaut_init = self.categories[0]['nom'] if self.categories else "Buvette"

        def ajouter_ligne_produit(produit):
            ligne = BoxLayout(orientation='horizontal', size_hint_y=None, height=dp(46), spacing=dp(4))
            if produit.get('variantes'):
                morceaux = [f"{v['nom']} ({v['stock']})" if v.get('stock') is not None else v['nom'] for v in produit['variantes']]
                nom_affiche = f"{produit['nom']} : " + ", ".join(morceaux)
            else:
                s_txt = f" ({produit['stock']})" if produit.get('stock') is not None else ""
                nom_affiche = f"{produit['nom']}{s_txt}"

            nom = TextInput(text=nom_affiche, hint_text="Nom (ou Groupe : Var1, Var2)", multiline=False, size_hint_x=0.42)
            prix = TextInput(text=str(produit['prix']), hint_text="Prix", multiline=False, input_filter='float', size_hint_x=0.18)

            nom_cat_prod = id_vers_nom_init.get(produit.get('categorie'), nom_defaut_init)
            spinner_cat = Spinner(text=nom_cat_prod, values=noms_categories_actuels(), size_hint_x=0.27, font_size='13sp')

            btn_sup = Button(text="X", size_hint_x=0.13, background_color=(0.8, 0.2, 0.2, 1))
            entree = {
                'id': produit['id'],
                'variantes_existantes': {v['nom'].lower(): v['id'] for v in produit.get('variantes', [])},
                'nom': nom, 'prix': prix, 'spinner': spinner_cat, 'ligne': ligne
            }
            btn_sup.bind(on_press=lambda _b, e=entree: (box_prods.remove_widget(e['ligne']), champs_prods.remove(e)))
            ligne.add_widget(nom)
            ligne.add_widget(prix)
            ligne.add_widget(spinner_cat)
            ligne.add_widget(btn_sup)
            box_prods.add_widget(ligne)
            champs_prods.append(entree)

        for produit in self.produits:
            ajouter_ligne_produit(produit)

        zone_globale.add_widget(box_prods)
        scroll.add_widget(zone_globale)
        contenu.add_widget(scroll)

        btn_ajouter = Button(text="+ AJOUTER UN PRODUIT", size_hint_y=None, height=dp(42))
        contenu.add_widget(btn_ajouter)

        # --- SÉLECTEUR IMPRIMANTE BLUETOOTH (identique à ton code) ---
        appareils_bt = lister_imprimantes_appairees()
        options_bt = ["Aucune imprimante"] + [f"{nom} ({mac})" for nom, mac in appareils_bt.items()]
        texte_actuel = "Aucune imprimante"
        for nom, mac in appareils_bt.items():
            if mac == self.mac_imprimante:
                texte_actuel = f"{nom} ({mac})"
                break
        if texte_actuel == "Aucune imprimante" and self.mac_imprimante != "XX:XX:XX:XX:XX:XX":
            texte_actuel = f"Enregistrée ({self.mac_imprimante})"
            options_bt.append(texte_actuel)

        ligne_imprimante = BoxLayout(orientation='horizontal', size_hint_y=None, height=dp(44), spacing=dp(5))
        ligne_imprimante.add_widget(Label(text="Imprimante :", size_hint_x=0.32, bold=True))
        spinner_imprimante = Spinner(text=texte_actuel, values=options_bt, size_hint_x=0.68)
        ligne_imprimante.add_widget(spinner_imprimante)
        contenu.add_widget(ligne_imprimante)

        actions = BoxLayout(orientation='horizontal', size_hint_y=None, height=dp(48), spacing=dp(8))
        btn_annuler = Button(text="ANNULER")
        btn_enregistrer = Button(text="ENREGISTRER", background_color=(0.1, 0.7, 0.2, 1))
        actions.add_widget(btn_annuler)
        actions.add_widget(btn_enregistrer)
        contenu.add_widget(actions)

        popup = Popup(title="Configuration Catégories & Produits", content=contenu, size_hint=(0.96, 0.92), auto_dismiss=False)

        def ajouter_nouveau_produit(_btn):
            ids = ({e['id'] for e in champs_prods} | set(self.glob_stats) | {l['id'] for l in self.historique_ventes})
            numero = 1
            while f"item{numero}" in ids:
                numero += 1
            ajouter_ligne_produit({'id': f"item{numero}", 'nom': '', 'prix': 0.0, 'categorie': champs_cats[0]['id']})

        def enregistrer(_btn):
            try:
                nouvelles_cats = []
                nom_vers_id_cat = {}
                for ec in champs_cats:
                    nom_c = ec['nom'].text.strip()
                    if not nom_c:
                        raise ValueError("Chaque catégorie doit avoir un nom.")
                    if nom_c in nom_vers_id_cat:
                        raise ValueError(f"Nom de catégorie en double : {nom_c}")
                    nom_vers_id_cat[nom_c] = ec['id']
                    nouvelles_cats.append({
                        'id': ec['id'],
                        'nom': nom_c,
                        'imprimer': bool(ec['imprimer'].active),
                        'numeroter': bool(ec['numeroter'].active),
                        'envoyer_web': bool(ec['envoyer_web'].active)
                    })

                nouveaux_produits = []
                for entree in champs_prods:
                    texte_brut = entree['nom'].text.strip()
                    prix_texte = entree['prix'].text.strip().replace(',', '.')
                    if not texte_brut:
                        raise ValueError("Chaque produit doit avoir un nom.")
                    prix = float(prix_texte)
                    if not math.isfinite(prix) or prix < 0:
                        raise ValueError("Les prix doivent être positifs ou nuls.")
                    cat_id = nom_vers_id_cat.get(entree['spinner'].text, nouvelles_cats[0]['id'])
                    if ":" in texte_brut:
                        nom_groupe, liste_var_txt = texte_brut.split(":", 1)
                        nom_groupe = nom_groupe.strip()
                        items_vars = [v.strip() for v in liste_var_txt.split(",") if v.strip()]
                        if not nom_groupe or not items_vars:
                            raise ValueError("Format groupe invalide. Exemple : Soda : Coca (48), Orangina (24)")
                        variantes = []
                        for idx_v, item_v in enumerate(items_vars, start=1):
                            nv, stock_v = extraire_nom_et_stock(item_v)
                            vid = entree['variantes_existantes'].get(nv.lower(), f"{entree['id']}_v{idx_v}")
                            var_dict = {'id': vid, 'nom': nv}
                            if stock_v is not None:
                                var_dict['stock'] = stock_v
                            variantes.append(var_dict)
                        nouveaux_produits.append({'id': entree['id'], 'nom': nom_groupe, 'prix': prix, 'categorie': cat_id, 'variantes': variantes})
                    else:
                        nom_seul, stock_p = extraire_nom_et_stock(texte_brut)
                        prod_dict = {'id': entree['id'], 'nom': nom_seul, 'prix': prix, 'categorie': cat_id}
                        if stock_p is not None:
                            prod_dict['stock'] = stock_p
                        nouveaux_produits.append(prod_dict)
                if not nouveaux_produits:
                    raise ValueError("La liste doit contenir au moins un produit.")
                self.sauvegarder_session_txt()
                self.sauvegarder_config_json(nouvelles_cats, nouveaux_produits)
                choix_bt = spinner_imprimante.text
                nouvelle_mac = choix_bt.split("(")[-1][:-1] if ("(" in choix_bt and choix_bt.endswith(")")) else "XX:XX:XX:XX:XX:XX"
                self.mac_imprimante = nouvelle_mac
                self.sauvegarder_mac_imprimante(nouvelle_mac)
            except (OSError, ValueError, TypeError) as e:
                self.afficher_message("Enregistrement impossible", str(e))
                return
            anciennes_quantites = self.cur_stats
            self.categories = nouvelles_cats
            self.produits = nouveaux_produits
            articles = self._articles_vendables()
            self.cur_stats = {a['id']: anciennes_quantites.get(a['id'], 0) for a in articles}
            for a in articles:
                self.glob_stats.setdefault(a['id'], 0)
            self.cur_prix_vente = sum(self.cur_stats[a['id']] * a['prix'] for a in articles)
            synchroniser_produits_buvette(self._articles_pour_buvette())
            popup.dismiss()
            self.create_interface()
        btn_ajouter.bind(on_press=ajouter_nouveau_produit)
        btn_annuler.bind(on_press=lambda _btn: popup.dismiss())
        btn_enregistrer.bind(on_press=enregistrer)
        popup.open()

    def sauvegarder_config_json(self, categories, produits):
        chemin_temporaire = self.path_json + ".tmp"
        try:
            with open(chemin_temporaire, 'w', encoding='utf-8') as f:
                json.dump({"categories": categories, "produits": produits}, f, ensure_ascii=False, indent=4)
            os.replace(chemin_temporaire, self.path_json)
        except Exception:
            if os.path.exists(chemin_temporaire):
                try:
                    os.remove(chemin_temporaire)
                except OSError:
                    pass
            raise
    
    def sauvegarder_session_txt(self):
        chemin_temporaire = self.path_txt + ".tmp"
        try:
            with open(chemin_temporaire, "w", encoding='utf-8') as f:
                json.dump({
                    'stats': self.glob_stats,
                    'total': self.grand_total_argent,
                    'total_especes': self.total_especes,
                    'total_carte': self.total_carte,
                    'numero_commande': self.numero_commande,
                    'historique_ventes': self.historique_ventes,
                    'journal_commandes': self.journal_commandes
                }, f, ensure_ascii=False)
            os.replace(chemin_temporaire, self.path_txt)
        except Exception:
            if os.path.exists(chemin_temporaire):
                try:
                    os.remove(chemin_temporaire)
                except OSError as e:
                    print(f"Erreur de nettoyage du fichier temporaire : {e}")
            raise
    
    def afficher_message(self, titre, message):
        contenu = BoxLayout(orientation='vertical', spacing=dp(10), padding=dp(10))
        contenu.add_widget(Label(text=message))
        bouton = Button(text="OK", size_hint_y=None, height=dp(45))
        contenu.add_widget(bouton)
        popup = Popup(title=titre, content=contenu, size_hint=(0.9, 0.4))
        bouton.bind(on_press=popup.dismiss)
        popup.open()

    def modifier_quantite(self, pid, delta):
        if delta > 0:
            if est_produit_epuise(pid):
                return
            restant = self._stock_restant(pid)
            if restant is not None and restant <= 0:
                return
        if self.cur_stats.get(pid, 0) + delta >= 0:
            self.cur_stats[pid] = self.cur_stats.get(pid, 0) + delta
            # Rafraîchit l'interface pour mettre à jour le compteur "Reste: X" et griser "+" si 0
            self.cur_prix_vente = sum(
                self.cur_stats.get(a['id'], 0) * a['prix']
                for a in self._articles_vendables()
            )
            self.create_interface()
    
    
    def valider_vente(self, instance, mode_paiement):
        if not any(q > 0 for q in self.cur_stats.values()):
            return

        if mode_paiement == 'especes':
            self.total_especes += self.cur_prix_vente
        elif mode_paiement == 'carte':
            self.total_carte += self.cur_prix_vente
        else:
            raise ValueError(f"Mode de paiement inconnu : {mode_paiement}")

        articles_tous = []
        panier_par_cat = {}  # {cat_id: {"articles": [...], "total": 0.0}}
        total_vente = self.cur_prix_vente
        cats_map = {c["id"]: c for c in self.categories}

        for p in self._articles_vendables():
            p_id = p['id']
            quantite = self.cur_stats.get(p_id, 0)
            self.glob_stats[p_id] = self.glob_stats.get(p_id, 0) + quantite
            if quantite > 0:
                libelle = f"{quantite}x {p['nom']}"
                articles_tous.append(libelle)

                cat_id = p['categorie']
                nom_cat = cats_map.get(cat_id, {}).get("nom", "Autre")
                groupe_cat = panier_par_cat.setdefault(cat_id, {"articles": [], "total": 0.0})
                groupe_cat["articles"].append(libelle)
                groupe_cat["total"] += quantite * p['prix']

                ligne_existante = next((
                    ligne for ligne in self.historique_ventes
                    if ligne['id'] == p_id and ligne['nom'] == p['nom']
                    and ligne['prix'] == p['prix'] and ligne.get('categorie', nom_cat) == nom_cat
                ), None)
                if ligne_existante:
                    ligne_existante['quantite'] += quantite
                    ligne_existante['categorie'] = nom_cat
                else:
                    self.historique_ventes.append({
                        'id': p_id,
                        'nom': p['nom'],
                        'categorie': nom_cat,
                        'prix': p['prix'],
                        'quantite': quantite
                    })
            self.cur_stats[p_id] = 0

        heure_vente = datetime.now().strftime("%H:%M:%S")
        imprimante_ok = (platform == 'android' and self.mac_imprimante != "XX:XX:XX:XX:XX:XX")
        cats_map = {c["id"]: c for c in self.categories}

        a_utilise_numero = False
        tickets_a_reimprimer = []

        for cat_id, contenu_cat in panier_par_cat.items():
            cat_info = cats_map.get(cat_id, {"nom": "Commande", "imprimer": True, "numeroter": True, "envoyer_web": True})
            besoin_num = cat_info.get("numeroter", False) or cat_info.get("envoyer_web", False)
            num_attribue = self.numero_commande if besoin_num else None

            if besoin_num:
                a_utilise_numero = True

            if cat_info.get("envoyer_web", False):
                ajouter_commande_buvette(
                    numero=num_attribue,
                    articles=contenu_cat["articles"],
                    heure=heure_vente[:5],
                    categorie=cat_info["nom"]
                )

            if cat_info.get("imprimer", False):
                ticket_data = {
                    "nom_categorie": cat_info["nom"],
                    "articles": list(contenu_cat["articles"]),
                    "total": contenu_cat["total"],
                    "numero_cmd": num_attribue if cat_info.get("numeroter", False) else None
                }
                tickets_a_reimprimer.append(ticket_data)
                if imprimante_ok:
                    imprimer_ticket_categorie_async(
                        adresse_mac=self.mac_imprimante,
                        **ticket_data
                    )

        num_journal = self.numero_commande if a_utilise_numero else 0
        if a_utilise_numero:
            self.numero_commande += 1

        self.journal_commandes.append({
            'numero': num_journal,
            'heure': heure_vente,
            'articles': ", ".join(articles_tous),
            'paiement': "Liquide" if mode_paiement == 'especes' else "Carte Bancaire",
            'total': total_vente
        })

        self.derniere_impression = tickets_a_reimprimer
        self.grand_total_argent += total_vente
        self.cur_prix_vente = 0.0

        self.sauvegarde_fichiers()
        synchroniser_produits_buvette(self._articles_pour_buvette())
        self.create_interface()

    def reimprimer_dernier_ticket(self, instance):
        if not self.derniere_impression:
            self.afficher_message("Réimpression", "Aucun ticket imprimable sur la dernière vente.")
            return

        if platform != 'android' or self.mac_imprimante == "XX:XX:XX:XX:XX:XX":
            self.afficher_message("Réimpression", "Aucune imprimante Bluetooth configurée.")
            return

        for ticket in self.derniere_impression:
            imprimer_ticket_categorie_async(
                adresse_mac=self.mac_imprimante,
                **ticket
            )
        self.afficher_message("Réimpression", "Le dernier ticket a été renvoyé à l'imprimante.")


    def sauvegarde_fichiers(self):
        # 1. Sauvegarde TXT (Format JSON)
        try:
            self.sauvegarder_session_txt()
        except OSError as e:
            print(f"Erreur lors de la sauvegarde de la session : {e}")

        # 2. Sauvegarde EXCEL
        try:
            wb = xlsxwriter.Workbook(self.path_xlsx)
            fmt_header = wb.add_format({'bold': True, 'align': 'center', 'valign': 'vcenter', 'bg_color': '#EFEFEF', 'border': 1})
            fmt_money = wb.add_format({'num_format': '#,##0.00 €'})
            fmt_res_money = wb.add_format({'bold': True, 'bg_color': '#D3D3D3', 'num_format': '#,##0.00 €'})
            fmt_res = wb.add_format({'bold': True, 'bg_color': '#D3D3D3'})
            fmt_cat_tot = wb.add_format({'bold': True, 'bg_color': '#E8F1FA'})
            fmt_cat_money = wb.add_format({'bold': True, 'bg_color': '#E8F1FA', 'num_format': '#,##0.00 €'})
            fmt_center = wb.add_format({'align': 'center'})
            fmt_alerte = wb.add_format({'align': 'center', 'bold': True, 'font_color': '#9C0006', 'bg_color': '#FFC7CE'})

            ws = wb.add_worksheet("Ventes")
            headers = ["CATÉGORIE", "PRODUIT", "QUANTITÉ VENDUE", "PRIX UNIT.", "TOTAL", "STOCK INIT.", "STOCK RESTANT"]
            for c, h in enumerate(headers):
                ws.write(0, c, h, fmt_header)

            articles_map = {a['id']: a for a in self._articles_vendables()}
            cats_map = {c['id']: c['nom'] for c in self.categories}
            totaux_par_categorie = {}

            row_idx = 1
            for ligne in self.historique_ventes:
                pid = ligne['id']
                qte_vendue = ligne['quantite']
                article_info = articles_map.get(pid, {})
                stock_init = article_info.get('stock')
                montant_ligne = qte_vendue * ligne['prix']

                # Récupère la catégorie enregistrée ou actuelle du produit
                nom_cat = ligne.get('categorie') or cats_map.get(article_info.get('categorie'), "Autre")
                totaux_par_categorie[nom_cat] = totaux_par_categorie.get(nom_cat, 0.0) + montant_ligne

                ws.write(row_idx, 0, nom_cat, fmt_center)
                ws.write(row_idx, 1, ligne['nom'], fmt_center)
                ws.write(row_idx, 2, qte_vendue, fmt_center)
                ws.write(row_idx, 3, ligne['prix'], fmt_money)
                ws.write(row_idx, 4, montant_ligne, fmt_money)

                if stock_init is not None:
                    stock_restant = max(0, stock_init - self.glob_stats.get(pid, qte_vendue))
                    ws.write(row_idx, 5, stock_init, fmt_center)
                    style_restant = fmt_alerte if stock_restant == 0 else fmt_center
                    ws.write(row_idx, 6, stock_restant, style_restant)
                else:
                    ws.write(row_idx, 5, "Illimité", fmt_center)
                    ws.write(row_idx, 6, "Illimité", fmt_center)

                row_idx += 1

            # Produits avec stock initial défini mais 0 vente
            ids_deja_ecrits = {ligne['id'] for ligne in self.historique_ventes}
            for a in self._articles_vendables():
                if a['id'] not in ids_deja_ecrits and a.get('stock') is not None:
                    nom_cat = cats_map.get(a.get('categorie'), "Autre")
                    totaux_par_categorie.setdefault(nom_cat, 0.0)
                    ws.write(row_idx, 0, nom_cat, fmt_center)
                    ws.write(row_idx, 1, a['nom'], fmt_center)
                    ws.write(row_idx, 2, 0, fmt_center)
                    ws.write(row_idx, 3, a['prix'], fmt_money)
                    ws.write(row_idx, 4, 0.0, fmt_money)
                    ws.write(row_idx, 5, a['stock'], fmt_center)
                    ws.write(row_idx, 6, a['stock'], fmt_center)
                    row_idx += 1

            # --- SOUS-TOTAUX PAR CATÉGORIE ---
            row_idx += 1
            for nom_cat, montant_cat in totaux_par_categorie.items():
                ws.write(row_idx, 2, f"TOTAL {nom_cat.upper()}", fmt_cat_tot)
                ws.write(row_idx, 3, "", fmt_cat_tot)
                ws.write(row_idx, 4, montant_cat, fmt_cat_money)
                row_idx += 1

            # --- TOTAUX PAR MODE DE PAIEMENT & GÉNÉRAL ---
            row_idx += 1
            ws.write(row_idx, 2, "TOTAL LIQUIDE", fmt_res)
            ws.write(row_idx, 3, "", fmt_res)
            ws.write(row_idx, 4, self.total_especes, fmt_res_money)
            row_idx += 1
            ws.write(row_idx, 2, "TOTAL CARTE BANCAIRE", fmt_res)
            ws.write(row_idx, 3, "", fmt_res)
            ws.write(row_idx, 4, self.total_carte, fmt_res_money)
            row_idx += 1
            ws.write(row_idx, 2, "TOTAL GÉNÉRAL", fmt_res)
            ws.write(row_idx, 3, "", fmt_res)
            ws.write(row_idx, 4, self.grand_total_argent, fmt_res_money)

            ws.set_column(0, 0, 20)
            ws.set_column(1, 1, 28)
            ws.set_column(2, 6, 20)

            # --- 2ème ONGLET : DÉTAIL DES COMMANDES ---
            ws_cmd = wb.add_worksheet("Détail des commandes")
            headers_cmd = ["N° TICKET", "HEURE", "DÉTAIL COMMANDE", "PAIEMENT", "MONTANT"]
            for c, h in enumerate(headers_cmd):
                ws_cmd.write(0, c, h, fmt_header)

            for idx, cmd in enumerate(self.journal_commandes, start=1):
                ws_cmd.write(idx, 0, f"#{cmd['numero']:03d}" if cmd['numero'] > 0 else "Direct", fmt_center)
                ws_cmd.write(idx, 1, cmd['heure'], fmt_center)
                ws_cmd.write(idx, 2, cmd['articles'])
                ws_cmd.write(idx, 3, cmd['paiement'], fmt_center)
                ws_cmd.write(idx, 4, cmd['total'], fmt_money)

            ligne_tot_cmd = len(self.journal_commandes) + 2
            ws_cmd.write(ligne_tot_cmd, 3, "TOTAL ENCAISSÉ", fmt_res)
            ws_cmd.write(ligne_tot_cmd, 4, self.grand_total_argent, fmt_res_money)

            ws_cmd.set_column(0, 1, 14)
            ws_cmd.set_column(2, 2, 45)
            ws_cmd.set_column(3, 4, 18)

            wb.close()
        except Exception as e:
            print(f"Erreur lors de la sauvegarde du fichier Excel : {e}")

    
class LotoApp(App):
    def build(self):
        self.icon = "icon.png"
        self.racine = LotoUniversel()
        return self.racine

    def on_start(self):
        # Vérifie la permission au premier lancement
        verifier_acces_fichiers_android()
        demander_permissions_bluetooth()
        #url_buvette = demarrer_serveur_buvette(port=8080)
        self.racine.url_buvette = demarrer_serveur_buvette(port=8080)
        self.racine.create_interface()

        # Affichez cette URL (ex: http://192.168.43.1:8080) dans un petit Label sur votre écran de caisse

    def on_resume(self):
        # S'exécute quand vous revenez des paramètres Android vers l'application
        if platform == 'android':
            Environment = autoclass('android.os.Environment')
            if Environment.isExternalStorageManager():
                # Recharge la config et la session maintenant que l'accès est autorisé
                self.racine.path_json, self.racine.path_xlsx, self.racine.path_txt = self.racine.get_all_paths()
                cfg = self.racine.charger_config_json()
                self.racine.categories = cfg.get("categories", self.racine.default_config()["categories"])
                self.racine.produits = cfg.get("produits", [])
                self.racine.restaurer_session_txt()
                synchroniser_produits_buvette(self.racine._articles_pour_buvette())
                self.racine.create_interface()

if __name__ == '__main__':
    LotoApp().run()