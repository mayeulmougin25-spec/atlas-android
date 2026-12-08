"""La petite bulle d'Atlas en bas de l'écran (Windows) + le raccourci Ctrl + Espace.

Fenêtre Windows dessinée directement (sans navigateur) : toujours au premier plan,
elle ne prend jamais le focus (on peut continuer à jouer ou écrire), et n'apparaît pas
dans la barre des tâches. Clic gauche : ouvre Atlas. Clic droit : cache la bulle.
"""

import ctypes
import shutil
import subprocess
import threading
import time
import webbrowser
from ctypes import wintypes as W

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32")
kernel32 = ctypes.WinDLL("kernel32")

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", W.UINT), ("style", W.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", W.HINSTANCE), ("hIcon", W.HICON), ("hCursor", W.HANDLE),
                ("hbrBackground", W.HBRUSH), ("lpszMenuName", W.LPCWSTR), ("lpszClassName", W.LPCWSTR),
                ("hIconSm", W.HICON)]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", W.HDC), ("fErase", W.BOOL), ("rcPaint", W.RECT), ("fRestore", W.BOOL),
                ("fIncUpdate", W.BOOL), ("rgbReserved", ctypes.c_byte * 32)]


def _sig(f, args, res=None):
    f.argtypes = args
    if res is not None:
        f.restype = res


_sig(user32.DefWindowProcW, [W.HWND, W.UINT, W.WPARAM, W.LPARAM], LRESULT)
_sig(user32.RegisterClassExW, [ctypes.POINTER(WNDCLASSEXW)], W.ATOM)
_sig(user32.CreateWindowExW, [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID], W.HWND)
_sig(user32.GetMessageW, [ctypes.POINTER(W.MSG), W.HWND, W.UINT, W.UINT], W.BOOL)
_sig(user32.TranslateMessage, [ctypes.POINTER(W.MSG)], W.BOOL)
_sig(user32.DispatchMessageW, [ctypes.POINTER(W.MSG)], LRESULT)
_sig(user32.PostMessageW, [W.HWND, W.UINT, W.WPARAM, W.LPARAM], W.BOOL)
_sig(user32.BeginPaint, [W.HWND, ctypes.POINTER(PAINTSTRUCT)], W.HDC)
_sig(user32.EndPaint, [W.HWND, ctypes.POINTER(PAINTSTRUCT)], W.BOOL)
_sig(user32.FillRect, [W.HDC, ctypes.POINTER(W.RECT), W.HBRUSH], ctypes.c_int)
_sig(user32.DrawTextW, [W.HDC, W.LPCWSTR, ctypes.c_int, ctypes.POINTER(W.RECT), W.UINT], ctypes.c_int)
_sig(user32.SetWindowPos, [W.HWND, W.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.UINT], W.BOOL)
_sig(user32.SetWindowRgn, [W.HWND, W.HRGN, W.BOOL], ctypes.c_int)
_sig(user32.SetLayeredWindowAttributes, [W.HWND, W.COLORREF, W.BYTE, W.DWORD], W.BOOL)
_sig(user32.RegisterHotKey, [W.HWND, ctypes.c_int, W.UINT, W.UINT], W.BOOL)
_sig(user32.UnregisterHotKey, [W.HWND, ctypes.c_int], W.BOOL)
_sig(user32.SetTimer, [W.HWND, ctypes.c_size_t, W.UINT, ctypes.c_void_p], ctypes.c_size_t)
_sig(user32.InvalidateRect, [W.HWND, ctypes.c_void_p, W.BOOL], W.BOOL)
_sig(user32.ShowWindow, [W.HWND, ctypes.c_int], W.BOOL)
_sig(user32.IsWindowVisible, [W.HWND], W.BOOL)
_sig(user32.SystemParametersInfoW, [W.UINT, W.UINT, ctypes.c_void_p, W.UINT], W.BOOL)
_sig(user32.LoadCursorW, [W.HINSTANCE, ctypes.c_void_p], W.HANDLE)
_sig(user32.GetDC, [W.HWND], W.HDC)
_sig(user32.ReleaseDC, [W.HWND, W.HDC], ctypes.c_int)
_sig(gdi32.CreateFontW, [ctypes.c_int] * 5 + [W.DWORD] * 8 + [W.LPCWSTR], W.HFONT)
_sig(gdi32.SelectObject, [W.HDC, W.HGDIOBJ], W.HGDIOBJ)
_sig(gdi32.SetTextColor, [W.HDC, W.COLORREF], W.COLORREF)
_sig(gdi32.SetBkMode, [W.HDC, ctypes.c_int], ctypes.c_int)
_sig(gdi32.CreateSolidBrush, [W.COLORREF], W.HBRUSH)
_sig(gdi32.DeleteObject, [W.HGDIOBJ], W.BOOL)
_sig(gdi32.CreateRoundRectRgn, [ctypes.c_int] * 6, W.HRGN)
_sig(gdi32.Ellipse, [W.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int], W.BOOL)
_sig(gdi32.GetStockObject, [ctypes.c_int], W.HGDIOBJ)
_sig(kernel32.GetModuleHandleW, [W.LPCWSTR], W.HMODULE)

WM_DESTROY, WM_PAINT, WM_TIMER, WM_HOTKEY = 0x0002, 0x000F, 0x0113, 0x0312
WM_LBUTTONUP, WM_RBUTTONUP, WM_MOUSEACTIVATE = 0x0202, 0x0205, 0x0021
WM_APP = 0x8000
MSG_MONTRER, MSG_CACHER, MSG_RACCOURCI = WM_APP + 1, WM_APP + 2, WM_APP + 3
WS_POPUP = 0x80000000
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_LAYERED, WS_EX_NOACTIVATE = 0x8, 0x80, 0x80000, 0x08000000
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
SWP_NOZORDER, SWP_NOACTIVATE = 0x4, 0x10
MOD_CONTROL, MOD_NOREPEAT, VK_SPACE = 0x2, 0x4000, 0x20
DT_WORDBREAK, DT_CALCRECT, DT_SINGLELINE, DT_NOPREFIX, DT_RIGHT, DT_END_ELLIPSIS = 0x10, 0x400, 0x20, 0x800, 0x2, 0x8000
MA_NOACTIVATE = 3
HOTKEY_ID = 1


def _rgb(r, g, b):
    return r | (g << 8) | (b << 16)


FOND, CYAN, TEXTE, GRIS, ROUGE = _rgb(11, 22, 38), _rgb(56, 189, 248), _rgb(226, 236, 247), _rgb(123, 139, 161), _rgb(225, 29, 42)

PHASES = {"prepare": "Préparation…", "ecoute": "Je t'écoute…", "reflechit": "Réflexion…", "parle": "Atlas répond", "repos": ""}


class Bulle:
    def __init__(self, etat: dict, niveau, au_raccourci, raccourci_actif: bool = True):
        self.etat, self.niveau, self.au_raccourci = etat, niveau, au_raccourci
        self.raccourci_actif = raccourci_actif
        self.hwnd = None
        self._proc = WNDPROC(self._wndproc)      # gardé en mémoire (sinon Python le libère)
        self._cacher_a = 0.0
        self.echelle = 1.0
        self.largeur, self.hauteur = 520, 120

    # ---- appelé depuis n'importe quel fil ----
    def lancer(self):
        threading.Thread(target=self._fil, daemon=True, name="atlas-bulle").start()

    def montrer(self):
        self._cacher_a = 0.0
        if self.hwnd:
            user32.PostMessageW(self.hwnd, MSG_MONTRER, 0, 0)

    def cacher_dans(self, secondes: float):
        self._cacher_a = time.time() + secondes

    def raccourci(self, actif: bool):
        self.raccourci_actif = actif
        if self.hwnd:
            user32.PostMessageW(self.hwnd, MSG_RACCOURCI, 1 if actif else 0, 0)

    # ---- fil de la fenêtre ----
    def _fil(self):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)     # texte net sur les écrans haute résolution
        except Exception:
            pass
        try:
            self.echelle = max(1.0, user32.GetDpiForSystem() / 96.0)
        except Exception:
            self.echelle = 1.0
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(32649))   # main (lien cliquable)
        wc.lpszClassName = "AtlasBulle"
        user32.RegisterClassExW(ctypes.byref(wc))
        self.hwnd = user32.CreateWindowExW(WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_NOACTIVATE,
                                           "AtlasBulle", "Atlas", WS_POPUP, 0, 0, 10, 10, None, None, hinst, None)
        user32.SetLayeredWindowAttributes(self.hwnd, 0, 242, 0x2)       # légèrement transparente
        s = self.echelle
        self.f_titre = gdi32.CreateFontW(-int(13 * s), 0, 0, 0, 700, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
        self.f_petit = gdi32.CreateFontW(-int(13 * s), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
        self.f_texte = gdi32.CreateFontW(-int(16 * s), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
        self._appliquer_raccourci(self.raccourci_actif)
        user32.SetTimer(self.hwnd, 1, 80, None)
        msg = W.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _appliquer_raccourci(self, actif: bool):
        user32.UnregisterHotKey(self.hwnd, HOTKEY_ID)
        if actif:
            ok = bool(user32.RegisterHotKey(self.hwnd, HOTKEY_ID, MOD_CONTROL | MOD_NOREPEAT, VK_SPACE))
            self.etat["raccourci_ok"] = ok
            if not ok:
                print("Ctrl + Espace est déjà utilisé par une autre application.")
        else:
            self.etat["raccourci_ok"] = None

    def _textes(self):
        e = self.etat
        statut = e.get("message") if e["phase"] in ("prepare", "repos") and e.get("message") else PHASES.get(e["phase"], "")
        entendu = e.get("entendu") or ""
        reponse = (e.get("reponse") or "").strip()
        if len(reponse) > 420:
            reponse = reponse[:420].rsplit(" ", 1)[0] + "…"
        return statut, entendu, reponse

    def _mesurer(self):
        """Calcule la hauteur de la bulle selon le texte, puis la place en bas au centre de l'écran."""
        s = self.echelle
        w = int(520 * s)
        statut, entendu, reponse = self._textes()
        hdc = user32.GetDC(self.hwnd)
        h_rep = 0
        if reponse:
            gdi32.SelectObject(hdc, self.f_texte)
            r = W.RECT(0, 0, w - int(40 * s), 0)
            user32.DrawTextW(hdc, reponse, -1, ctypes.byref(r), DT_WORDBREAK | DT_CALCRECT | DT_NOPREFIX)
            h_rep = min(r.bottom, int(200 * s))
        if statut and not entendu and not reponse:
            gdi32.SelectObject(hdc, self.f_petit)
            r = W.RECT(0, 0, w - int(40 * s), 0)
            user32.DrawTextW(hdc, statut, -1, ctypes.byref(r), DT_WORDBREAK | DT_CALCRECT | DT_NOPREFIX)
            h_rep = max(h_rep, min(r.bottom, int(80 * s)) - int(18 * s))
        user32.ReleaseDC(self.hwnd, hdc)
        h = int(58 * s) + (int(22 * s) if entendu else 0) + (h_rep + int(10 * s) if h_rep > 0 else 0) + int(8 * s)
        h = max(h, int(66 * s))
        zone = W.RECT()
        user32.SystemParametersInfoW(0x30, 0, ctypes.byref(zone), 0)          # zone de travail (sans la barre des tâches)
        x = zone.left + (zone.right - zone.left - w) // 2
        y = zone.bottom - h - int(24 * s)
        self.largeur, self.hauteur = w, h
        user32.SetWindowPos(self.hwnd, None, x, y, w, h, SWP_NOZORDER | SWP_NOACTIVATE)
        user32.SetWindowRgn(self.hwnd, gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, int(26 * s), int(26 * s)), True)

    def _dessiner(self, hdc):
        s = self.echelle
        w, h = self.largeur, self.hauteur
        fond = gdi32.CreateSolidBrush(FOND)
        user32.FillRect(hdc, ctypes.byref(W.RECT(0, 0, w, h)), fond)
        gdi32.DeleteObject(fond)
        gdi32.SetBkMode(hdc, 1)
        statut, entendu, reponse = self._textes()
        phase = self.etat["phase"]
        # pastille (cyan, rouge pendant l'écoute)
        pinceau = gdi32.CreateSolidBrush(ROUGE if phase == "ecoute" else CYAN)
        ancien = gdi32.SelectObject(hdc, pinceau)
        ancien_stylo = gdi32.SelectObject(hdc, gdi32.GetStockObject(8))     # NULL_PEN
        d = int(12 * s)
        gdi32.Ellipse(hdc, int(20 * s), int(21 * s), int(20 * s) + d, int(21 * s) + d)
        gdi32.SelectObject(hdc, ancien)
        gdi32.SelectObject(hdc, ancien_stylo)
        gdi32.DeleteObject(pinceau)
        # « ATLAS »  ………  état
        gdi32.SelectObject(hdc, self.f_titre)
        gdi32.SetTextColor(hdc, CYAN)
        user32.DrawTextW(hdc, "A T L A S", -1, ctypes.byref(W.RECT(int(42 * s), int(16 * s), w, int(40 * s))),
                         DT_SINGLELINE | DT_NOPREFIX)
        raccourci = "Ctrl + Espace" if self.etat.get("raccourci_ok") else ""
        haut_droite = PHASES.get(phase, "") if (entendu or reponse or phase == "ecoute") else raccourci
        if haut_droite:
            gdi32.SelectObject(hdc, self.f_petit)
            gdi32.SetTextColor(hdc, GRIS)
            user32.DrawTextW(hdc, haut_droite, -1, ctypes.byref(W.RECT(0, int(17 * s), w - int(20 * s), int(40 * s))),
                             DT_SINGLELINE | DT_RIGHT | DT_NOPREFIX)
        # niveau du micro pendant l'écoute
        y = int(46 * s)
        if phase == "ecoute":
            niveau = max(0.04, min(1.0, float(self.niveau() or 0)))
            fond_barre = gdi32.CreateSolidBrush(_rgb(30, 50, 72))
            user32.FillRect(hdc, ctypes.byref(W.RECT(int(20 * s), y, w - int(20 * s), y + int(4 * s))), fond_barre)
            gdi32.DeleteObject(fond_barre)
            barre = gdi32.CreateSolidBrush(CYAN)
            user32.FillRect(hdc, ctypes.byref(W.RECT(int(20 * s), y, int(20 * s) + int((w - 40 * s) * niveau),
                                                    y + int(4 * s))), barre)
            gdi32.DeleteObject(barre)
        y += int(12 * s)
        if entendu:
            gdi32.SelectObject(hdc, self.f_petit)
            gdi32.SetTextColor(hdc, GRIS)
            user32.DrawTextW(hdc, "Toi : " + entendu, -1, ctypes.byref(W.RECT(int(20 * s), y, w - int(20 * s), y + int(20 * s))),
                             DT_SINGLELINE | DT_END_ELLIPSIS | DT_NOPREFIX)
            y += int(22 * s)
        texte = reponse or (statut if not entendu else "")
        if texte and not (texte == PHASES.get(phase) and entendu):
            gdi32.SelectObject(hdc, self.f_texte if reponse else self.f_petit)
            gdi32.SetTextColor(hdc, TEXTE if reponse else GRIS)
            user32.DrawTextW(hdc, texte, -1, ctypes.byref(W.RECT(int(20 * s), y, w - int(20 * s), h - int(8 * s))),
                             DT_WORDBREAK | DT_NOPREFIX)

    def _ouvrir_atlas(self):
        from . import config
        url = f"http://localhost:{config.PORT}/"
        for exe in (shutil.which("msedge"), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
            if exe:
                try:
                    subprocess.Popen([exe, f"--app={url}", "--disable-pinch", "--window-size=1200,850"])
                    return
                except OSError:
                    continue
        webbrowser.open(url)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_PAINT:
                ps = PAINTSTRUCT()
                hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
                self._dessiner(hdc)
                user32.EndPaint(hwnd, ctypes.byref(ps))
                return 0
            if msg == MSG_MONTRER:
                self._mesurer()
                user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
                user32.InvalidateRect(hwnd, None, True)
                return 0
            if msg == MSG_CACHER:
                user32.ShowWindow(hwnd, SW_HIDE)
                return 0
            if msg == MSG_RACCOURCI:
                self._appliquer_raccourci(bool(wparam))
                return 0
            if msg == WM_TIMER:
                if self._cacher_a and time.time() >= self._cacher_a:
                    self._cacher_a = 0.0
                    user32.ShowWindow(hwnd, SW_HIDE)
                elif self.etat["phase"] == "ecoute" and user32.IsWindowVisible(hwnd):
                    user32.InvalidateRect(hwnd, None, False)
                return 0
            if msg == WM_HOTKEY and wparam == HOTKEY_ID:
                threading.Thread(target=self.au_raccourci, args=("raccourci",), daemon=True).start()
                return 0
            if msg == WM_MOUSEACTIVATE:
                return MA_NOACTIVATE
            if msg == WM_LBUTTONUP:
                user32.ShowWindow(hwnd, SW_HIDE)
                threading.Thread(target=self._ouvrir_atlas, daemon=True).start()
                return 0
            if msg == WM_RBUTTONUP:
                user32.ShowWindow(hwnd, SW_HIDE)
                return 0
        except Exception as e:      # une erreur de dessin ne doit jamais faire tomber Atlas
            print("Bulle :", e)
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
