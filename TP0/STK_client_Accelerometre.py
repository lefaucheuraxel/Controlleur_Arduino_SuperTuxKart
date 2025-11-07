#!/usr/bin/env python3
"""SuperTuxKart client – Contrôle par accéléromètre smartphone

Ce script reçoit les données OSC envoyées par l'application mobile
MultiSense OSC (ou équivalent) :
  /multisense/accel/x  → accélération axe X (m/s²)
  /multisense/accel/y  → accélération axe Y (m/s²)
  /multisense/accel/z  → accélération axe Z (m/s²)

En supposant que le téléphone est tenu horizontalement (écran vers le
haut) :
  • Pencher à gauche/droite (variation accX)  → diriger le kart
  • Pencher en avant/­arrière (variation accY) → accélérer / freiner

Les valeurs sont converties en angle à l’aide de asin(acc/9.81). Des
seuils et une hystérésis évitent les tremblements.
"""

import math
import signal
import socket
import sys
import time
from oscpy.server import OSCThreadServer

# --------------------------------------------------------------------
# Réglages
UDP_ADDRESS = ("localhost", 6006)  # vers STK_input_server.py
OSC_PORT = 8000                     # port d’écoute OSC pour le téléphone

# Seuils (radians)
ANG_TH = 0.25       # ~14° – angle principal pour accélérer/freiner
ANG_HYST = 0.1      # hystérésis pour la vitesse
DIR_TH = 0.3        # seuil direction (~17°)
DIR_HYST = 0.1      # hystérésis direction

# --------------------------------------------------------------------
# Socket UDP vers le serveur STK
udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


def send(cmd: str):
    """Envoie une commande texte au serveur STK."""
    print(f"CMD→ {cmd}")
    udp_sock.sendto(cmd.encode(), UDP_ADDRESS)


# --------------------------------------------------------------------
# État courant du kart
class KartState:
    def __init__(self):
        self.dir = None   # 'LEFT', 'RIGHT', or None
        self.speed = None # 'ACCEL', 'BRAKE', or None

    # -- Direction --------------------------------------------------
    def set_dir(self, d):
        if d == self.dir:
            return
        # Relâcher précédente
        if self.dir == 'LEFT':
            send('R_LEFT')
        elif self.dir == 'RIGHT':
            send('R_RIGHT')
        # Appuyer nouvelle
        if d == 'LEFT':
            send('P_LEFT')
        elif d == 'RIGHT':
            send('P_RIGHT')
        self.dir = d

    # -- Vitesse ----------------------------------------------------
    def set_speed(self, s):
        if s == self.speed:
            return
        if self.speed == 'ACCEL':
            send('R_ACCELERATE')
        elif self.speed == 'BRAKE':
            send('R_BRAKE')
        if s == 'ACCEL':
            send('P_ACCELERATE')
        elif s == 'BRAKE':
            send('P_BRAKE')
        self.speed = s

    def reset(self):
        self.set_dir(None)
        self.set_speed(None)


state = KartState()

# --------------------------------------------------------------------
# Helpers
_latest_acc = {'x': 0.0, 'y': 0.0}


def _as_float(v):
    if isinstance(v, (bytes, bytearray)):
        try:
            return float(v.decode())
        except ValueError:
            return 0.0
    return float(v)


def _acc_to_rad(v):
    """Convertit l’accélération (m/s²) en angle (rad)."""
    try:
        g = float(v) / 9.81
    except Exception:
        g = 0.0
    g = max(-1.0, min(1.0, g))
    return math.asin(g)


# --------------------------------------------------------------------
# Handlers OSC

def _update_controls():
    """Évalue les deux axes et envoie les commandes."""
    # Direction depuis accX
    roll = _acc_to_rad(_latest_acc['x'])
    cur_dir = state.dir
    if cur_dir != 'RIGHT' and roll > DIR_TH:
        state.set_dir('RIGHT')
    elif cur_dir != 'LEFT' and roll < -DIR_TH:
        state.set_dir('LEFT')
    elif cur_dir == 'RIGHT' and roll < DIR_TH - DIR_HYST:
        state.set_dir(None)
    elif cur_dir == 'LEFT' and roll > -DIR_TH + DIR_HYST:
        state.set_dir(None)

    # Vitesse depuis accY
    pitch = _acc_to_rad(_latest_acc['y'])
    cur_speed = state.speed
    if cur_speed != 'ACCEL' and pitch < -ANG_TH:
        state.set_speed('ACCEL')
    elif cur_speed != 'BRAKE' and pitch > ANG_TH:
        state.set_speed('BRAKE')
    elif cur_speed == 'ACCEL' and pitch > -ANG_TH + ANG_HYST:
        state.set_speed(None)
    elif cur_speed == 'BRAKE' and pitch < ANG_TH - ANG_HYST:
        state.set_speed(None)


def on_accel_x(*vals):
    _latest_acc['x'] = _as_float(vals[0]) if vals else 0.0
    _update_controls()


def on_accel_y(*vals):
    _latest_acc['y'] = _as_float(vals[0]) if vals else 0.0
    _update_controls()


# --------------------------------------------------------------------
# Serveur OSC
osc = OSCThreadServer()
osc.listen(address="0.0.0.0", port=OSC_PORT, default=True)
osc.bind(b"/multisense/accel/x", on_accel_x)
osc.bind(b"/multisense/accel/y", on_accel_y)

# Z ne sert qu’à la détection de secousses éventuelles – ignoré ici

# --------------------------------------------------------------------
# Arrêt propre

def shutdown(*_):
    state.reset()
    osc.stop()
    udp_sock.close()
    sys.exit(0)

signal.signal(signal.SIGINT, shutdown)
signal.signal(signal.SIGTERM, shutdown)

print(f"STK client accéléromètre prêt (port OSC {OSC_PORT}). Inclinez le téléphone pour conduire. Ctrl+C pour quitter.")
signal.pause()
