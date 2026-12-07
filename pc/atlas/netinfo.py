"""Adresses de ce PC : sur le Wi-Fi de la maison et sur Tailscale (accessible de partout)."""

import ipaddress
import os
import shutil
import socket
import subprocess

_TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")


def wifi_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            return "" if ipaddress.ip_address(ip) in _TAILSCALE_NET else ip
    except OSError:
        return ""


def tailscale_ip() -> str:
    """Adresse Tailscale (100.x.y.z) si Tailscale est installé et connecté, sinon ""."""
    exe = shutil.which("tailscale")
    if not exe and os.name == "nt":
        p = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Tailscale", "tailscale.exe")
        exe = p if os.path.exists(p) else None
    if exe:
        try:
            out = subprocess.run([exe, "ip", "-4"], capture_output=True, text=True, timeout=5,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            for line in out.split():
                if ipaddress.ip_address(line.strip()) in _TAILSCALE_NET:
                    return line.strip()
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    try:  # sans la commande : on cherche une adresse 100.64.0.0/10 parmi celles du PC
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ipaddress.ip_address(ip) in _TAILSCALE_NET:
                return ip
    except OSError:
        pass
    return ""


def addresses(port: int) -> dict:
    w, t = wifi_ip(), tailscale_ip()
    return {"wifi": f"http://{w}:{port}" if w else "", "tailscale": f"http://{t}:{port}" if t else ""}
