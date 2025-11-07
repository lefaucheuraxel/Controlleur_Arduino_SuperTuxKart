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
import threading
try:
    import serial  # pyserial for Arduino USB communication
except ImportError:
    serial = None  # Allow script to run even if pyserial not installed

# Debug flag for shake detection
DEBUG_SHAKE =  False 

UDP_ADDRESS = ("localhost", 6006)
OSC_PORT = 7000  # must match tracking/face_tracking.py

# --------------------------------------------------------------------
# UDP helper
udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

VERBOSE_CMD = True  # print every translated command

# --------------------------------------------------------------------
# Arduino serial input ------------------------------------------------
SERIAL_PORT = '/dev/ttyACM0'  # Adjust if your Arduino uses another port
SERIAL_BAUD = 9600
USE_SERIAL = serial is not None  # disable if pyserial missing

def _handle_serial_command(cmd: str):
    """Map a text command from Arduino to SuperTuxKart inputs."""
    cmd = cmd.strip().upper()
    if cmd == 'ACCELERE':
        state.set_speed('ACCEL')
    elif cmd == 'FREINE':
        state.set_speed('BRAKE')
    elif cmd == 'NEUTRE':
        state.set_speed(None)
    elif cmd == 'BOOST':
        trigger_nitro()
    elif cmd == 'FIRE':
        trigger_fire()


def _serial_reader():
    if not USE_SERIAL:
        return
    try:
        ser = serial.Serial(SERIAL_PORT, SERIAL_BAUD, timeout=1)
        print(f"Listening to Arduino on {SERIAL_PORT} ({SERIAL_BAUD} baud)...")
    except Exception as e:
        print(f"Could not open serial port {SERIAL_PORT}: {e}")
        return
    while True:
        try:
            line = ser.readline().decode(errors='ignore').strip()
            if line:
                if VERBOSE_CMD:
                    print(f"ARDUINO→ {line}")
                _handle_serial_command(line)
        except Exception as e:
            print(f"Serial error: {e}")
            break

# Launch the serial reader thread early so it is ready before signal.pause()
if USE_SERIAL:
    threading.Thread(target=_serial_reader, daemon=True).start()
else:
    print("pyserial not installed – skipping Arduino serial input.")

def send(cmd: str):
    if VERBOSE_CMD:
        print(f"CMD→ {cmd}")
    udp_sock.sendto(cmd.encode(), UDP_ADDRESS)

# Helper to press then release a command

def trigger_fire():
    send('P_FIRE')
    time.sleep(0.12)
    send('R_FIRE')

def trigger_nitro():
    """Trigger a nitro boost when the screen is touched."""
    send('P_NITRO')
    time.sleep(0.12)
    send('R_NITRO')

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
# Helpers to normalise values 0..1 → −1..1STK_input_client.py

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

# --------------------------------------------------------------------
# Shake detection (accelerometer magnitude)
SHAKE_TH = 12.0          # m/s² deviation from gravity (less sensitive)
DELTA_TH = 25.0         # instantaneous change threshold (less sensitive)
FIRE_COOLDOWN = 3.0     # seconds between two FIRE commands
BOOST_COOLDOWN = 1.0    # seconds between two BOOST commands
GYRO_RATE_TH = 20.0     # rad/s rate threshold for gyro shake
last_fire_time = 0.0
last_boost_time = 0.0
latest_acc = {'x': 0.0, 'y': 0.0, 'z': 9.81}
prev_acc = {'x': 0.0, 'y': 0.0, 'z': 9.81}

def _check_shake():
    global last_fire_time
    ax, ay, az = latest_acc['x'], latest_acc['y'], latest_acc['z']
    mag = math.sqrt(ax*ax + ay*ay + az*az)
    # Compare to gravity and also to previous sample
    dax = ax - prev_acc['x']
    day = ay - prev_acc['y']
    daz = az - prev_acc['z']
    delta = math.sqrt(dax*dax + day*day + daz*daz)
    if DEBUG_SHAKE:
        print(f"Accel mag={mag:.2f} delta={delta:.2f}")
    if abs(mag - 9.81) > SHAKE_TH or delta > DELTA_TH:
        if DEBUG_SHAKE:
            print("Shake detected by accelerometer!")
        now = time.time()
        if now - last_fire_time > FIRE_COOLDOWN:
            trigger_fire()
            last_fire_time = now
    # update prev values
    prev_acc['x'] = ax
    prev_acc['y'] = ay
    prev_acc['z'] = az

# Accelerometer axis callbacks

def on_accel_x(*vals):
    val = _as_float(vals[0]) if vals else 0.0
    latest_acc['x'] = val
    _check_shake()
    # Map accelerometer X to roll control (direction)
    roll_angle = _acc_to_rad(val)
    on_roll(roll_angle)

def on_accel_y(*vals):
    val = _as_float(vals[0]) if vals else 0.0
    latest_acc['y'] = val
    _check_shake()
    # Map accelerometer Y to pitch control 
    pitch_angle = _acc_to_rad(val)
    on_pitch(pitch_angle)

def on_accel_z(*vals):
    latest_acc['z'] = _as_float(vals[0]) if vals else 9.81
    _check_shake()

def evaluate():
    """Tactile pad evaluation disabled – screen exclusively triggers nitro."""
    pass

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

def on_x(*_):
    # Ignore tactile X axis
    pass

def on_y(*_):
    # Ignore tactile Y axis
    pass

def on_touch(up):
    global last_boost_time
    if bool(up):
        # Finger lifted – reset current direction/speed states
        state.reset()
    else:
        # Finger is touching the screen → trigger nitro (boost) with cooldown
        now = time.time()
        if now - last_boost_time > BOOST_COOLDOWN:
            trigger_nitro()
            last_boost_time = now





# --- Face tracking OSC ---------------------------------------

ROLL_TH_DEG = 40.0  # degrees tilt for steering

# -------- Face tracking position handler --------

INIT_Z = None  # reference depth
DIR_TH_CM = 15.0  # cm lateral threshold (large head lean)
Z_TH_CM = 5.0   # cm forward/back threshold  # cm forward/back threshold


def on_head_pos(x_cm, y_cm, z_cm):
    """Drive the kart using head position from face_tracking.py.
    x_cm : +right  ; y_cm: +up (ignored) ; z_cm: distance to camera
    Lean forward (z smaller than baseline) → accelerate; lean backward → brake.
    Shift head left/right → steer.
    """
    global INIT_Z
    if INIT_Z is None:
        INIT_Z = z_cm
        return

    # Debug
    print(f"HEAD {x_cm:.2f} {z_cm:.2f} (Δx,Δz) ->", end=' ')
    # Direction handled by roll (dead-zone implemented there)

    # Speed
    delta_z = z_cm - INIT_Z
    if delta_z < -Z_TH_CM:
        state.set_speed('ACCEL')
    elif delta_z > Z_TH_CM:
        state.set_speed('BRAKE')
    else:
        state.set_speed(None)

last_roll_dir = None  # track current steering command

def _on_head_data(*vals):
    """vals: x_cm, y_cm, z_cm, roll_deg"""
    if len(vals) >= 4:
        try:
            x_cm = float(vals[0])
            y_cm = float(vals[1])
            z_cm = float(vals[2])
            roll = float(vals[3])
            global last_roll_dir
            # Only consider steering if roll within physical range (<150°)
            if abs(roll) < 160:
                if roll > ROLL_TH_DEG:
                    last_roll_dir = 'LEFT'
                    state.set_dir('LEFT')
                elif roll < -ROLL_TH_DEG:
                    last_roll_dir = 'RIGHT'
                    state.set_dir('RIGHT')
                else:
                    # head neutral – release steering and accelerate
                    if last_roll_dir is not None:
                        state.set_dir(None)
                        last_roll_dir = None
                    send('P_ACCELERATE')
            else:
                # extreme angles: treat as neutral
                if last_roll_dir is not None:
                    state.set_dir(None)
                    last_roll_dir = None

            # Speed from z only
            on_head_pos(0.0, y_cm, z_cm)  # ignore lateral x for speed
        except Exception:
            pass

# Bind OSC from face tracking

def _on_head_pos_osc(*vals):
    if len(vals) >= 3:
        try:
            x_cm = float(vals[0])
            y_cm = float(vals[1])
            z_cm = float(vals[2])
            on_head_pos(x_cm, y_cm, z_cm)
        except Exception:
            pass

osc.bind(b"/tracker/head/pos_xyz", _on_head_pos_osc)
osc.bind(b"/tracker/head/pos_xyzr", _on_head_data)

def on_roll(*vals):
    # legacy gyro roll disabled
    return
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
# Register the face-tracking OSC path (must be after osc.listen)
osc.bind(b"/tracker/head/pos_xyz", _on_head_pos_osc)

# Additional sensor handlers (old sensors disabled)

# Gyroscope rate callbacks (rad/s)

def _check_gyro_shake(rate):
    global last_fire_time
    if DEBUG_SHAKE:
        print(f"Gyro rate={rate:.2f}")
    if abs(rate) > GYRO_RATE_TH:
        if DEBUG_SHAKE:
            print("Shake detected by gyroscope!")
        now = time.time()
        if now - last_fire_time > FIRE_COOLDOWN:
            trigger_fire()
            last_fire_time = now


def on_gyro_x_rate(*vals):
    rate = _as_float(vals[0]) if vals else 0.0
    _update_orientation(rate_roll=rate)
    _check_gyro_shake(rate)


def on_gyro_y_rate(*vals):
    rate = _as_float(vals[0]) if vals else 0.0
    _update_orientation(rate_pitch=rate)
    _check_gyro_shake(rate)

# Existing bindings


# Bind gyroscope raw rate axes (x≈roll rate, y≈pitch rate)


# Accelerometer bindings for shake detection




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
