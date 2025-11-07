#!/usr/bin/env python3
"""SuperTuxKart OSC client – Pad tactile 4 zones

Utilise l’application MultiSense OSC :
  /multisense/pad/x  → position horizontale (−1..1 ou 0..1)
  /multisense/pad/y  → position verticale   (−1..1 ou 0..1)
  /multisense/pad/touchUP → bool (True quand le doigt est levé)

Zones logiques :
  Gauche  (< −0.3)         : Tourner à gauche (P_LEFT / R_LEFT)
  Droite  (>  0.3)         : Tourner à droite (P_RIGHT / R_RIGHT)
  Haut    (< −0.3 sur Y)   : Accélérer       (P_ACCELERATE / R_ACCELERATE)
  Bas     (>  0.3 sur Y)   : Freiner         (P_BRAKE / R_BRAKE)

Le script ne gère qu’un seul axe de direction et un seul axe vitesse à la fois.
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
    udp_sock.sendto(cmd.encode(), UDP_ADDRESS)

# --------------------------------------------------------------------
# Kart state
class KartState:
    def __init__(self):
        self.dir = None   # 'LEFT', 'RIGHT', or None
        self.speed = None # 'ACCEL', 'BRAKE', or None

    def set_dir(self, d):
        if d == self.dir:
            return
        if self.dir == 'LEFT':
            send('R_LEFT')
        elif self.dir == 'RIGHT':
            send('R_RIGHT')
        if d == 'LEFT':
            send('P_LEFT')
        elif d == 'RIGHT':
            send('P_RIGHT')
        self.dir = d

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
latest = {'x': 0.0, 'y': 0.0}

# --------------------------------------------------------------------
# Helpers to normalise values 0..1 → −1..1

def norm(v):
    if -1.0 <= v <= 1.0:
        return v
    # suppose 0..1
    return v * 2 - 1

TH = 0.3  # threshold

def evaluate():
    x = norm(latest['x'])
    y = norm(latest['y'])
    # Direction
    if x < -TH:
        state.set_dir('LEFT')
    elif x > TH:
        state.set_dir('RIGHT')
    else:
        state.set_dir(None)
    # Speed
    if y < -TH:
        state.set_speed('ACCEL')
    elif y > TH:
        state.set_speed('BRAKE')
    else:
        state.set_speed(None)

# --------------------------------------------------------------------
# OSC callbacks
osc = OSCThreadServer()
osc.listen(address="0.0.0.0", port=OSC_PORT, default=True)


def on_x(val):
    latest['x'] = val[0] if isinstance(val, (list, tuple)) else val
    evaluate()

def on_y(val):
    latest['y'] = val[0] if isinstance(val, (list, tuple)) else val
    evaluate()

def on_touch(up):
    if bool(up):
        state.reset()

osc.bind(b"/multisense/pad/x", on_x)
osc.bind(b"/multisense/pad/y", on_y)
osc.bind(b"/multisense/pad/touchUP", on_touch)

# --------------------------------------------------------------------
# Graceful shutdown

def shutdown(*_):
    state.reset()
    osc.stop()
    udp_sock.close()
    sys.exit(0)

signal.signal(signal.SIGINT, shutdown)
signal.signal(signal.SIGTERM, shutdown)

print(f"STK tactile client prêt (port OSC {OSC_PORT}). Ctrl+C pour quitter.")
signal.pause()
#Michael ORTEGA - 09 jan 2018

###############################################################################
## Global libs
import socket
import sys
import select
from time import sleep

address = ('localhost', 6006)
client_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

sleep(3)
data = b'P_LEFT'
client_socket.sendto(data, address)
sleep(3)
data = b'R_LEFT'
client_socket.sendto(data, address)
sleep(3)
data = b'BLAH BLAH BLAH'
client_socket.sendto(data, address)
