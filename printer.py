import threading
from kivy.utils import platform

_verrou_impression = threading.Lock()

if platform == 'android':
    from jnius import autoclass
    from android.permissions import request_permissions, Permission
    BluetoothAdapter = autoclass('android.bluetooth.BluetoothAdapter')
    UUID = autoclass('java.util.UUID')
    SPP_UUID = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB")
else:
    BluetoothAdapter = None
    SPP_UUID = None

def demander_permissions_bluetooth():
    """À appeler au démarrage de l'application Kivy (dans on_start)."""
    if platform != 'android':
        return
    perms = [Permission.BLUETOOTH, Permission.BLUETOOTH_ADMIN]
    if hasattr(Permission, 'BLUETOOTH_CONNECT'):
        perms.append(Permission.BLUETOOTH_CONNECT)
    if hasattr(Permission, 'BLUETOOTH_SCAN'):
        perms.append(Permission.BLUETOOTH_SCAN)
    request_permissions(perms)

def lister_imprimantes_appairees():
    """Retourne un dictionnaire {nom_appareil: adresse_mac} des périphériques appairés."""
    if platform != 'android' or not BluetoothAdapter:
        return {}
    adapter = BluetoothAdapter.getDefaultAdapter()
    if not adapter or not adapter.isEnabled():
        return {}
    
    appareils = {}
    for device in adapter.getBondedDevices().toArray():
        appareils[device.getName()] = device.getAddress()
    return appareils

def _construire_payload_escpos(numero_cmd: int, articles: list[str], total: float) -> bytes:
    """Génère les octets ESC/POS pour un ticket 58mm (32 caractères par ligne)."""
    ESC = b'\x1b'
    GS = b'\x1d'

    # Encodage CP858 pour conserver le symbole € et les accents français
    enc = 'cp858'

    buf = bytearray()
    buf.extend(ESC + b'@')             # Réinitialisation imprimante
    buf.extend(ESC + b't\x13')         # Sélection table caractères CP858 (Euro)

    # En-tête centré
    buf.extend(ESC + b'a\x01')         # Alignement centre
    buf.extend(b"BUVETTE ASSOCIATION\n")
    buf.extend(b"--------------------------------\n")
    buf.extend("COMMANDE N°\n".encode(enc))

    # Numéro de commande géant (Largeur x4, Hauteur x4)
    buf.extend(GS + b'!\x33')
    buf.extend(f"#{numero_cmd:03d}\n".encode(enc))

    # Retour taille normale et alignement gauche
    buf.extend(GS + b'!\x00')
    buf.extend(b"--------------------------------\n")
    buf.extend(ESC + b'a\x00')         # Alignement gauche

    for ligne in articles:
        buf.extend(f"{ligne}\n".encode(enc, errors='replace'))

    buf.extend(b"--------------------------------\n")
    buf.extend(ESC + b'E\x01')         # Gras activé
    buf.extend(f"TOTAL : {total:.2f} EUR\n".encode(enc))
    buf.extend(ESC + b'E\x00')         # Gras désactivé

    # Pied de page + avance papier pour découpe manuelle
    buf.extend(ESC + b'a\x01')
    buf.extend(b"\nMerci et bon evenement !\n\n\n\n")

    return bytes(buf)


def imprimer_ticket_async(adresse_mac: str, numero_cmd: int, articles: list[str], total: float, callback_fin=None):
    """Lance l'impression en arrière-plan pour ne pas bloquer l'UI Kivy."""
    def _tache():
        with _verrou_impression:
            socket = None
            try:
                adapter = BluetoothAdapter.getDefaultAdapter()
                device = adapter.getRemoteDevice(adresse_mac)
                socket = device.createRfcommSocketToServiceRecord(SPP_UUID)
                socket.connect()

                payload = _construire_payload_escpos(numero_cmd, articles, total)
                out = socket.getOutputStream()
                out.write(payload)
                out.flush()

                if callback_fin:
                    callback_fin(True, "Ticket imprimé")
            except Exception as e:
                if callback_fin:
                    callback_fin(False, str(e))
            finally:
                if socket:
                    try:
                        socket.close()
                    except Exception:
                        pass

    threading.Thread(target=_tache, daemon=True).start()

def _construire_payload_qrcode(url: str) -> bytes:
    """Génère les commandes ESC/POS natives pour imprimer un QR Code centré."""
    ESC = b'\x1b'
    GS = b'\x1d'
    data = url.encode('utf-8')
    # Longueur des données + 3 octets de paramètres (pL, pH)
    longueur = len(data) + 3
    pL = longueur % 256
    pH = longueur // 256

    buf = bytearray()
    buf.extend(ESC + b'@')             # Réinitialisation
    buf.extend(ESC + b'a\x01')         # Centrer
    buf.extend(ESC + b'E\x01')         # Gras
    buf.extend(b"CONNEXION ECRAN BUVETTE\n\n")
    buf.extend(ESC + b'E\x00')

    # 1. Sélection du modèle QR Code (Modèle 2)
    buf.extend(GS + b'(k\x04\x00\x31\x41\x32\x00')
    # 2. Taille des points du QR Code (1 à 16, ici 6 est très lisible sur 58mm)
    buf.extend(GS + b'(k\x03\x00\x31\x43\x06')
    # 3. Niveau de correction d'erreur (48 = L, 49 = M, 50 = Q, 51 = H)
    buf.extend(GS + b'(k\x03\x00\x31\x45\x31')
    # 4. Stockage des données du QR Code dans la mémoire de l'imprimante
    buf.extend(GS + b'(k' + bytes([pL, pH]) + b'\x31\x50\x30' + data)
    # 5. Impression du QR Code stocké
    buf.extend(GS + b'(k\x03\x00\x31\x51\x30')

    # Affichage de l'URL en clair dessous en secours + avance papier
    buf.extend(f"\n{url}\n\n\n\n".encode('utf-8'))
    return bytes(buf)

def imprimer_qrcode_async(adresse_mac: str, url: str):
    """Imprime un ticket contenant le QR code d'accès à la buvette."""
    def _tache():
        with _verrou_impression:
            socket = None
            try:
                adapter = BluetoothAdapter.getDefaultAdapter()
                device = adapter.getRemoteDevice(adresse_mac)
                socket = device.createRfcommSocketToServiceRecord(SPP_UUID)
                socket.connect()

                payload = _construire_payload_qrcode(url)
                out = socket.getOutputStream()
                out.write(payload)
                out.flush()
            except Exception as e:
                print("Erreur impression QR Code :", e)
            finally:
                if socket:
                    try:
                        socket.close()
                    except Exception:
                        pass

    threading.Thread(target=_tache, daemon=True).start()

def _construire_payload_loto(articles: list[str], total: float) -> bytes:
    """Génère un ticket de retrait pour les cartons de loto (sans numéro d'attente)."""
    ESC = b'\x1b'
    GS = b'\x1d'
    enc = 'cp858'

    buf = bytearray()
    buf.extend(ESC + b'@')
    buf.extend(ESC + b't\x13')

    # En-tête bien visible pour le stand de remise des cartons
    buf.extend(ESC + b'a\x01')
    buf.extend(ESC + b'E\x01')
    buf.extend(b"ASSOCIATION - LOTO\n")
    buf.extend(b"--------------------------------\n")
    buf.extend(GS + b'!\x11')         # Taille double (largeur x2, hauteur x2)
    buf.extend(b"RETRAIT CARTONS\n")
    buf.extend(GS + b'!\x00')
    buf.extend(ESC + b'E\x00')
    buf.extend(b"--------------------------------\n")

    # Liste des plaques / cartons achetés en gros caractères
    buf.extend(ESC + b'a\x00')
    buf.extend(GS + b'!\x01')         # Hauteur x2 pour une lecture rapide au stand
    for ligne in articles:
        buf.extend(f"{ligne}\n".encode(enc, errors='replace'))
    buf.extend(GS + b'!\x00')

    buf.extend(b"--------------------------------\n")
    buf.extend(ESC + b'E\x01')
    buf.extend(f"REGLE : {total:.2f} EUR\n".encode(enc))
    buf.extend(ESC + b'E\x00')

    buf.extend(ESC + b'a\x01')
    buf.extend(b"\nPresentez ce ticket au stand\n\n\n\n")
    return bytes(buf)

def imprimer_ticket_loto_async(adresse_mac: str, articles: list[str], total: float):
    """Imprime un ticket de retrait cartons en file d'attente sécurisée."""
    def _tache():
        if platform != 'android':
            print(f"[SIMULATION TICKET LOTO] {articles} ({total:.2f} EUR)")
            return
        with _verrou_impression:
            socket = None
            try:
                adapter = BluetoothAdapter.getDefaultAdapter()
                device = adapter.getRemoteDevice(adresse_mac)
                socket = device.createRfcommSocketToServiceRecord(SPP_UUID)
                socket.connect()

                payload = _construire_payload_loto(articles, total)
                out = socket.getOutputStream()
                out.write(payload)
                out.flush()
            except Exception as e:
                print("Erreur impression ticket loto :", e)
            finally:
                if socket:
                    try:
                        socket.close()
                    except Exception:
                        pass

    threading.Thread(target=_tache, daemon=True).start()