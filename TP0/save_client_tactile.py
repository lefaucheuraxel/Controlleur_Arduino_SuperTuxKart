#!/usr/bin/env python3
"""SuperTuxKart OSC client – Drift / Rescue only

Reçoit uniquement la coordonnée X du pad tactile MultiSense OSC :
  /multisense/pad/x   (-1..1 ou 0..1)

Règles :
  x >  +TH   → envoie la commande DRIFT
  x <  −TH   → envoie la commande RESCUE

Aucune autre commande n’est envoyée. Les commandes identiques consécutives
ne sont pas répétées afin d’éviter le spam.
"""

import socket
import sys
import signal
from oscpy.server import OSCThreadServer

UDP_ADDRESS = ("localhost", 6006)
OSC_PORT = 8000

# --------------------------------------------------------------------
# UDP helper
udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

def send(cmd: str):
    """Envoie la commande texte `cmd` sur le port UDP utilisé par STK."""
    udp_sock.sendto(cmd.encode(), UDP_ADDRESS)

# --------------------------------------------------------------------
# État courant
TH = 0.2               # zone morte
latest_x = 0.0          # dernière valeur reçue sur X (-1..1)
last_action = None      # 'DRIFT', 'RESCUE' ou None
isTouchUp = False       # True si le doigt est levé


def _norm(v: float) -> float:
    """Normalise une valeur 0..1 en −1..1 si nécessaire."""
    return v if -1.0 <= v <= 1.0 else v * 2 - 1


def evaluate() -> None:
    """Décide s’il faut envoyer DRIFT ou RESCUE suivant la position X."""
    global last_action

    x = _norm(latest_x)
    # Détermine l'action souhaitée selon le seuil
    if x > TH:
        new_action = "DRIFT"
    elif x < -TH:
        new_action = "RESCUE"
    else:
        new_action = None

    # Si l'action change, relâcher l'ancienne (eventuelle) puis presser la nouvelle
    if new_action != last_action:
        # Relâcher l'action précédente si besoin
        if last_action == "DRIFT":
            send("R_SKIDDING")
        elif last_action == "RESCUE":
            send("R_RESCUE")

        # Presser la nouvelle action
        if new_action == "DRIFT":
            send("P_SKIDDING")
        elif new_action == "RESCUE":
            send("P_RESCUE")

        last_action = new_action

# --------------------------------------------------------------------
# OSC
osc = OSCThreadServer()
osc.listen(address="0.0.0.0", port=OSC_PORT, default=True)


def on_x(val):
    """Callback OSC pour la coordonnée X."""
    global latest_x
    latest_x = val[0] if isinstance(val, (list, tuple)) else val
    evaluate()


def on_touch(up):
    """Réinitialise l’état lorsqu’on lève le doigt."""
    global last_action
    if bool(up):
        isTouchUp = True
        if last_action == "DRIFT":
            send("R_SKIDDING")
        elif last_action == "RESCUE":
            send("R_RESCUE")
        last_action = None

osc.bind(b"/multisense/pad/x", on_x)
osc.bind(b"/multisense/pad/touchUP", on_touch)

# --------------------------------------------------------------------
# Arrêt propre

def shutdown(*_):
    osc.stop()
    udp_sock.close()
    sys.exit(0)

signal.signal(signal.SIGINT, shutdown)
signal.signal(signal.SIGTERM, shutdown)

print(f"STK Drift/Rescue client prêt (port OSC {OSC_PORT}). Ctrl+C pour quitter.")
signal.pause()

