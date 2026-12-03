from kivy.uix.widget import Widget
from kivy.graphics import Color, Rectangle

def _generer_matrice_qr_v2(texte: str):
    """Génère une matrice QR Code Version 2 (25x25) en pur Python."""
    data = texte.encode('utf-8')
    if len(data) > 32:
        raise ValueError("URL trop longue pour un QR V2 (max 32 caractères)")

    # Encodage mode Byte (0100) + longueur sur 8 bits
    bits = [0, 1, 0, 0]
    for i in range(7, -1, -1):
        bits.append((len(data) >> i) & 1)
    for b in data:
        for i in range(7, -1, -1):
            bits.append((b >> i) & 1)

    # Terminateur et bourrage jusqu'à 34 octets (272 bits, correction L)
    bits.extend([0] * min(4, 272 - len(bits)))
    while len(bits) % 8 != 0:
        bits.append(0)
    pad_bytes = [0xEC, 0x11]
    idx = 0
    while len(bits) < 272:
        for i in range(7, -1, -1):
            bits.append((pad_bytes[idx % 2] >> i) & 1)
        idx += 1

    codewords = [int(''.join(str(b) for b in bits[i:i+8]), 2) for i in range(0, 272, 8)]

    # Calcul Reed-Solomon (10 octets de correction pour V2-L)
    gf_exp = [0] * 512
    gf_log = [0] * 256
    x = 1
    for i in range(255):
        gf_exp[i] = x
        gf_log[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11d
    for i in range(255, 512):
        gf_exp[i] = gf_exp[i - 255]

    def gf_mul(a, b):
        return 0 if a == 0 or b == 0 else gf_exp[gf_log[a] + gf_log[b]]

    gen = [1]
    for i in range(10):
        nxt = [0] * (len(gen) + 1)
        for j, c in enumerate(gen):
            nxt[j] ^= c
            nxt[j + 1] ^= gf_mul(c, gf_exp[i])
        gen = nxt

    ecc = [0] * 10
    for b in codewords:
        factor = b ^ ecc[0]
        ecc = ecc[1:] + [0]
        for j in range(10):
            ecc[j] ^= gf_mul(gen[j + 1], factor)

    all_bits = []
    for b in codewords + ecc:
        for i in range(7, -1, -1):
            all_bits.append((b >> i) & 1)
    all_bits.extend([0] * 7)

    size = 25
    mat = [[None] * size for _ in range(size)]
    reserved = [[False] * size for _ in range(size)]

    def set_mod(r, c, val, res=True):
        if 0 <= r < size and 0 <= c < size:
            mat[r][c] = val
            if res:
                reserved[r][c] = True

    # Motifs de détection (3 coins)
    for r0, c0 in [(0, 0), (0, size - 7), (size - 7, 0)]:
        for r in range(-1, 8):
            for c in range(-1, 8):
                if 0 <= r <= 6 and 0 <= c <= 6:
                    val = 1 if (r in (0, 6) or c in (0, 6) or (2 <= r <= 4 and 2 <= c <= 4)) else 0
                else:
                    val = 0
                set_mod(r0 + r, c0 + c, val)

    # Motif d'alignement (V2 -> centre à 18, 18)
    for r in range(-2, 3):
        for c in range(-2, 3):
            val = 1 if (abs(r) == 2 or abs(c) == 2 or (r == 0 and c == 0)) else 0
            set_mod(18 + r, 18 + c, val)

    # Lignes de synchronisation
    for i in range(8, size - 8):
        set_mod(6, i, 1 if i % 2 == 0 else 0)
        set_mod(i, 6, 1 if i % 2 == 0 else 0)

    # Réservation des zones de format et module sombre
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True
    set_mod(size - 8, 8, 1)

    # Placement des bits en zigzag
    bit_idx = 0
    up = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for row in rows:
            for dc in (0, -1):
                c = col + dc
                if not reserved[row][c]:
                    b = all_bits[bit_idx] if bit_idx < len(all_bits) else 0
                    bit_idx += 1
                    # Masque 0 : (row + c) % 2 == 0
                    mat[row][c] = b ^ (1 if (row + c) % 2 == 0 else 0)
        up = not up
        col -= 2

    # Format info précalculé pour Niveau L (01) + Masque 0 (000) -> 0x77C4
    fmt = 0x77C4
    fmt_bits = [(fmt >> i) & 1 for i in range(14, -1, -1)]
    coords1 = [(8,0),(8,1),(8,2),(8,3),(8,4),(8,5),(8,7),(8,8),(7,8),(5,8),(4,8),(3,8),(2,8),(1,8),(0,8)]
    coords2 = [(24,8),(23,8),(22,8),(21,8),(20,8),(19,8),(18,8),(8,17),(8,18),(8,19),(8,20),(8,21),(8,22),(8,23),(8,24)]
    for i in range(15):
        mat[coords1[i][0]][coords1[i][1]] = fmt_bits[i]
        mat[coords2[i][0]][coords2[i][1]] = fmt_bits[i]

    return mat

class QRCodeWidget(Widget):
    def __init__(self, url: str, **kwargs):
        super().__init__(**kwargs)
        self.matrice = _generer_matrice_qr_v2(url)
        self.bind(pos=self._dessiner, size=self._dessiner)

    def _dessiner(self, *args):
        self.canvas.clear()
        n = len(self.matrice)
        marge = 2  # Zone calme blanche indispensable autour du QR code
        total_modules = n + 2 * marge
        cote = min(self.width, self.height)
        pas = cote / total_modules
        x0 = self.center_x - cote / 2
        y0 = self.center_y - cote / 2

        with self.canvas:
            # Fond blanc
            Color(1, 1, 1, 1)
            Rectangle(pos=(x0, y0), size=(cote, cote))
            # Modules noirs
            Color(0, 0, 0, 1)
            for r in range(n):
                for c in range(n):
                    if self.matrice[r][c] == 1:
                        px = x0 + (c + marge) * pas
                        # Inversion Y car l'origine Kivy est en bas à gauche
                        py = y0 + (n - 1 - r + marge) * pas
                        Rectangle(pos=(px, py), size=(pas + 0.5, pas + 0.5))
