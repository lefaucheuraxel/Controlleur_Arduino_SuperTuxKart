#!/usr/bin/env python3
"""SuperTuxKart OSC client – Pad tactile 4 zones

Utilise l’application MultiSense OSC :
  /multisense/pad/x  → position horizontale (−1..1 ou 0..1)
  /multisense/pad/y  → position verticale   (−1..1 ou 0..1)
  /multisense/pad/touchUP → bool (True quand le doigt est levé)
  /multisense/gyro/roll   → radian (−π..π)  inclinaison gauche/droite
  /multisense/gyro/pitch  → radian (−π..π)  inclinaison avant/arrière

Zones logiques :
  Gauche  (< −0.3)         : Tourner à gauche (P_LEFT / R_LEFT)
  Droite  (>  0.3)         : Tourner à droite (P_RIGHT / R_RIGHT)
  Haut    (< −0.3 sur Y)   : Accélérer       (P_ACCELERATE / R_ACCELERATE)
  Bas     (>  0.3 sur Y)   : Freiner         (P_BRAKE / R_BRAKE)

Les commandes peuvent provenir indifféremment du Pad ou des capteurs
(gyroscope / accéléromètre). On combine toujours 1 axe de direction et 1 axe de
vitesse à l’instant t.
"""

import socket
import sys
import signal
import math
import time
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

TH = 0.3  # threshold pour le pad
ANG_TH = 0.25  # seuil principal (~14°)
ANG_HYST = 0.1  # hysteresis pour la vitesse
DIR_TH = 0.3    # seuil direction (rad)
DIR_HYST = 0.1   # hysteresis direction

# --------------------------------------------------------------------
# Orientation integration (gyroscope rates → absolute angles)
ori_roll = 0.0   # rad
ori_pitch = 0.0  # rad
_last_ts = time.time()

def _update_orientation(rate_roll: float | None = None, rate_pitch: float | None = None):
    """Integrate angular speed (rad/s) to orientation angles (rad)."""
    global ori_roll, ori_pitch, _last_ts
    now = time.time()
    dt = now - _last_ts if _last_ts else 0.0
    _last_ts = now
    if dt <= 0.0:
        return
    if rate_roll is not None:
        ori_roll += rate_roll * dt
    if rate_pitch is not None:
        ori_pitch += rate_pitch * dt
    # wrap within [-pi, pi]
    ori_roll = (ori_roll + math.pi) % (2 * math.pi) - math.pi
    ori_pitch = (ori_pitch + math.pi) % (2 * math.pi) - math.pi
    # Re-use existing handlers
    on_roll(ori_roll)
    on_pitch(ori_pitch)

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
# OSC callbacks (Pad)
osc = OSCThreadServer()
osc.listen(address="0.0.0.0", port=OSC_PORT, default=True)


def _as_float(v):
    if isinstance(v, (bytes, bytearray)):
        try:
            return float(v.decode())
        except ValueError:
            return 0.0
    return float(v)


def _acc_to_rad(v):
    """Convert an acceleration value (m/s^2) to a tilt angle (radians).
    We assume the device is mostly subject to gravity. For small tilts the
    ratio a/9.81 ≈ sin(θ) so we take asin(clamp(a/9.81))."""
    try:
        g = float(v) / 9.81
    except Exception:
        g = 0.0
    g = max(-1.0, min(1.0, g))
    return math.asin(g)

def on_x(*vals):
    v = vals[0] if vals else 0.0
    latest['x'] = _as_float(v)
    evaluate()

def on_y(*vals):
    v = vals[0] if vals else 0.0
    latest['y'] = _as_float(v)
    evaluate()

def on_touch(up):
    if bool(up):
        state.reset()

osc.bind(b"/multisense/pad/x", on_x)
osc.bind(b"/multisense/pad/y", on_y)
osc.bind(b"/multisense/pad/touchUP", on_touch)

# --- Gyroscope / Accéléromètre ---------------------------------------

def on_roll(*vals):
    roll = _as_float(vals[0]) if vals else 0.0  # rad
    current = state.dir
    # Positive roll (penché à droite) -> RIGHT
    if current != 'RIGHT' and roll > DIR_TH:
        state.set_dir('RIGHT')
    # Negative roll (penché à gauche) -> LEFT
    elif current != 'LEFT' and roll < -DIR_TH:
        state.set_dir('LEFT')
    # Release conditions with hysteresis
    elif current == 'RIGHT' and roll < DIR_TH - DIR_HYST:
        state.set_dir(None)
    elif current == 'LEFT' and roll > -DIR_TH + DIR_HYST:
        state.set_dir(None)

def on_pitch(*vals):
    pitch = _as_float(vals[0]) if vals else 0.0
    current = state.speed
    if current != 'ACCEL' and pitch < -ANG_TH:
        state.set_speed('ACCEL')
    elif current != 'BRAKE' and pitch > ANG_TH:
        state.set_speed('BRAKE')
    elif current == 'ACCEL' and pitch > -ANG_TH + ANG_HYST:
        state.set_speed(None)
    elif current == 'BRAKE' and pitch < ANG_TH - ANG_HYST:
        state.set_speed(None)

# --------------------------------------------------------------------
# Additional sensor handlers (new OSC address scheme)

# Gyroscope rate callbacks (rad/s)

def on_gyro_x_rate(*vals):
    rate = _as_float(vals[0]) if vals else 0.0
    _update_orientation(rate_roll=rate)


def on_gyro_y_rate(*vals):
    rate = _as_float(vals[0]) if vals else 0.0
    _update_orientation(rate_pitch=rate)

# Existing bindings
osc.bind(b"/multisense/gyro/roll", on_roll)
osc.bind(b"/multisense/gyro/pitch", on_pitch)
# Bind gyroscope raw rate axes (x≈roll rate, y≈pitch rate)
osc.bind(b"/multisense/gyroscope/x", on_gyro_x_rate)
osc.bind(b"/multisense/gyroscope/y", on_gyro_y_rate)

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
