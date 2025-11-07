#!/usr/bin/env python3
"""Client SuperTuxKart - Arduino + Smartphone optimisé

Reçoit les commandes Arduino et données smartphone via OSC.
Contrôle SuperTuxKart via UDP avec sécurité et timeouts.
"""

import socket, sys, signal, time, threading
from threading import Timer
from oscpy.server import OSCThreadServer

try:
    import serial
except ImportError:
    serial = None

# Configuration - VALEURS CONSERVÉES
UDP_ADDRESS = ("localhost", 6006)
PHONE_OSC_PORT = 8000
SERIAL_PORT = '/dev/ttyACM0'
SERIAL_BAUD = 9600
USE_SERIAL = serial is not None

VERBOSE_CMD = True
DEBUG_SENSORS = True
ARDUINO_TIMEOUT = 0.5
ARDUINO_SAFETY_CHECK = 1.0

# Seuils capteurs - VALEURS CONSERVÉES
ACCEL_THRESHOLD = 1.5
GYRO_THRESHOLD = 5.0
TILT_THRESHOLD = 0.15
TH_PAD = 0.2

# Communication
udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
osc = OSCThreadServer()

def send(cmd):
    """Envoie commande à SuperTuxKart"""
    if VERBOSE_CMD:
        print(f"STK→ {cmd}")
    udp_sock.sendto(cmd.encode(), UDP_ADDRESS)

def trigger_action(action):
    """Déclenche action momentanée (FIRE, NITRO, RESCUE)"""
    send(f'P_{action}')
    time.sleep(0.12)
    send(f'R_{action}')

# État du kart avec sécurité Arduino
class KartState:
    def __init__(self):
        self.dir = self.speed = self.drift = None
        self.arduino_timer = self.safety_timer = None
        self.arduino_last_command = None
        self.arduino_last_time = 0
        self.active_actions = set()
        self.drift_active = False

    def set_dir(self, d):
        if d == self.dir: return
        if self.dir: send(f'R_{self.dir}')
        if d: send(f'P_{d}')
        self.dir = d

    def set_speed(self, s):
        if s == self.speed: return
        if self.speed: send(f'R_{"ACCELERATE" if self.speed == "ACCEL" else "BRAKE"}')
        if s: send(f'P_{"ACCELERATE" if s == "ACCEL" else "BRAKE"}')
        self.speed = s

    def set_drift(self, d):
        if d == self.drift: return
        if self.drift: send('R_SKIDDING')
        if d: send('P_SKIDDING')
        self.drift = d

    def reset(self):
        if self.active_actions: self._stop_all_active_actions("reset")
        self.set_dir(None)
        self.set_speed(None) 
        self.set_drift(None)
        self._cancel_timers()
        self.active_actions.clear()
        self.drift_active = False

    def _cancel_timers(self):
        for timer in [self.arduino_timer, self.safety_timer]:
            if timer: timer.cancel()
        self.arduino_timer = self.safety_timer = None

    def _arduino_timeout_callback(self):
        if DEBUG_SENSORS: print(f"ARDUINO: Timeout {self.arduino_last_command}")
        self._stop_all_active_actions("timeout")
        self.arduino_last_command = None

    def _safety_check_callback(self):
        if (self.arduino_last_time > 0 and 
            time.time() - self.arduino_last_time > ARDUINO_SAFETY_CHECK and 
            self.active_actions):
            if DEBUG_SENSORS: print(f"ARDUINO: Arrêt sécurité {self.active_actions}")
            self._stop_all_active_actions("safety")
        self._start_safety_timer()

    def _stop_all_active_actions(self, reason="manual"):
        actions = []
        for action in self.active_actions:
            cmd = {'ACCELERE': 'R_ACCELERATE', 'FREINE': 'R_BRAKE', 'DRIFT': 'R_SKIDDING'}[action]
            send(cmd)
            actions.append(cmd)
        if action == 'DRIFT': self.drift_active = False
        self.active_actions.clear()
        if actions and DEBUG_SENSORS: print(f"ARDUINO: Arrêt {reason}: {actions}")

    def _start_safety_timer(self):
        if self.safety_timer: self.safety_timer.cancel()
        self.safety_timer = Timer(ARDUINO_SAFETY_CHECK, self._safety_check_callback)
        self.safety_timer.start()

    def arduino_command_received(self, cmd):
        continuous = ['ACCELERE', 'FREINE', 'DRIFT', 'ACCELERE_OFF', 'FREINE_OFF', 'DRIFT_OFF', 'NEUTRE']
        if cmd in continuous:
            self.arduino_last_command = cmd
            self.arduino_last_time = time.time()
            if self.arduino_timer: self.arduino_timer.cancel()
            
            if cmd in ['ACCELERE', 'FREINE', 'DRIFT']:
                self.active_actions.add(cmd)
                self.arduino_timer = Timer(ARDUINO_TIMEOUT, self._arduino_timeout_callback)
                self.arduino_timer.start()
                if not self.safety_timer: self._start_safety_timer()
            else:
                mapping = {'ACCELERE_OFF': 'ACCELERE', 'FREINE_OFF': 'FREINE', 'DRIFT_OFF': 'DRIFT'}
                if cmd == 'NEUTRE': self.active_actions.clear()
                else: self.active_actions.discard(mapping.get(cmd))

state = KartState()

# Communication Arduino
def handle_arduino_cmd(cmd):
    cmd = cmd.strip().upper()
    if DEBUG_SENSORS: print(f"ARDUINO: {cmd}")
    state.arduino_command_received(cmd)
    
    # Actions directes
    actions = {
        'ACCELERE': 'P_ACCELERATE', 'ACCELERE_OFF': 'R_ACCELERATE',
        'FREINE': 'P_BRAKE', 'FREINE_OFF': 'R_BRAKE',
        'DRIFT': 'P_SKIDDING', 'DRIFT_OFF': 'R_SKIDDING'
    }
    
    if cmd in actions:
        if cmd == 'DRIFT':
            send(actions[cmd])
            state.drift_active = True
        elif cmd == 'DRIFT_OFF':
            if state.drift_active:
                send(actions[cmd])
                state.drift_active = False
        else:
            send(actions[cmd])
    elif cmd == 'NEUTRE':
        for stop_cmd in ['R_ACCELERATE', 'R_BRAKE']:
            send(stop_cmd)
        if state.drift_active:
            send('R_SKIDDING')
            state.drift_active = False
    elif cmd in ['BOOST', 'FIRE', 'RESCUE']:
        trigger_action({'BOOST': 'NITRO', 'FIRE': 'FIRE', 'RESCUE': 'RESCUE'}[cmd])

def serial_reader():
    if not USE_SERIAL: return
    try:
        ser = serial.Serial(SERIAL_PORT, SERIAL_BAUD, timeout=1)
        print(f"Arduino connecté sur {SERIAL_PORT}")
        while True:
            line = ser.readline().decode(errors='ignore').strip()
            if line: handle_arduino_cmd(line)
    except Exception as e:
        print(f"Erreur série: {e}")

# Données smartphone
phone_data = {'accel_x': 0.0, 'accel_y': 0.0, 'accel_z': 9.81, 'gyro_x': 0.0, 'gyro_y': 0.0, 'gyro_z': 0.0, 'roll': 0.0, 'pitch': 0.0}
latest_pad_x = 0.0
last_pad_action = None

def as_float(v):
    try: return float(v.decode() if isinstance(v, (bytes, bytearray)) else v)
    except: return 0.0

def update_direction_accel():
    x = phone_data['accel_x']
    if abs(x) > ACCEL_THRESHOLD:
        state.set_dir('RIGHT' if x > 0 else 'LEFT')
        if DEBUG_SENSORS: print(f"SMARTPHONE: {'Droite' if x > 0 else 'Gauche'} (accel: {x:.1f})")
    else:
        state.set_dir(None)

def update_direction_tilt():
    r = phone_data['roll']
    if abs(r) > TILT_THRESHOLD:
        state.set_dir('RIGHT' if r > 0 else 'LEFT')
        if DEBUG_SENSORS: print(f"SMARTPHONE: {'Droite' if r > 0 else 'Gauche'} (roll: {r:.2f})")
    else:
        state.set_dir(None)

def check_gyro():
    gyros = [abs(phone_data[f'gyro_{axis}']) for axis in 'xyz']
    if any(g > GYRO_THRESHOLD for g in gyros):
        trigger_action('FIRE')
        if DEBUG_SENSORS: print(f"SMARTPHONE: Tir détecté (gyro: {gyros})")

def evaluate_pad():
    global last_pad_action
    x = latest_pad_x if -1 <= latest_pad_x <= 1 else latest_pad_x * 2 - 1
    new_action = 'DRIFT' if x > TH_PAD else 'RESCUE' if x < -TH_PAD else None
    
    if new_action != last_pad_action:
        if last_pad_action: send(f'R_{"SKIDDING" if last_pad_action == "DRIFT" else "RESCUE"}')
        if new_action: send(f'P_{"SKIDDING" if new_action == "DRIFT" else "RESCUE"}')
        last_pad_action = new_action

# Callbacks OSC optimisés
def on_accel_x(*v): 
    if v: phone_data['accel_x'] = as_float(v[0]); update_direction_accel()
def on_accel_y(*v): 
    if v: phone_data['accel_y'] = as_float(v[0])
def on_accel_z(*v): 
    if v: phone_data['accel_z'] = as_float(v[0])
def on_gyro_x(*v): 
    if v: phone_data['gyro_x'] = as_float(v[0]); check_gyro()
def on_gyro_y(*v): 
    if v: phone_data['gyro_y'] = as_float(v[0]); check_gyro()
def on_gyro_z(*v): 
    if v: phone_data['gyro_z'] = as_float(v[0]); check_gyro()
def on_roll(*v): 
    if v: phone_data['roll'] = as_float(v[0]); update_direction_tilt()
def on_pitch(*v): 
    if v: phone_data['pitch'] = as_float(v[0])
def on_pad_x(v): 
    global latest_pad_x; latest_pad_x = v[0] if isinstance(v, (list, tuple)) else v; evaluate_pad()
def on_pad_touch(up): 
    global last_pad_action
    if up and last_pad_action: send(f'R_{"SKIDDING" if last_pad_action == "DRIFT" else "RESCUE"}'); last_pad_action = None

def setup_osc():
    try:
        osc.listen(address="0.0.0.0", port=PHONE_OSC_PORT, default=True)
        # Bindings optimisés
        bindings = [
            (b"/multisense/accel/x", on_accel_x), (b"/multisense/accel/y", on_accel_y), (b"/multisense/accel/z", on_accel_z),
            (b"/multisense/gyro/x", on_gyro_x), (b"/multisense/gyro/y", on_gyro_y), (b"/multisense/gyro/z", on_gyro_z),
            (b"/multisense/gyro/roll", on_roll), (b"/multisense/gyro/pitch", on_pitch),
            (b"/multisense/pad/x", on_pad_x), (b"/multisense/pad/touchUP", on_pad_touch)
        ]
        for path, callback in bindings: osc.bind(path, callback)
        print(f"OSC smartphone sur port {PHONE_OSC_PORT}")
    except Exception as e:
        print(f"Erreur OSC: {e}")

def main():
    print("=== SuperTuxKart Client Arduino + Smartphone ===")
    print(f"Timeout: {ARDUINO_TIMEOUT}s, Sécurité: {ARDUINO_SAFETY_CHECK}s")
    
    if USE_SERIAL:
        threading.Thread(target=serial_reader, daemon=True).start()
    else:
        print("Arduino désactivé (pyserial manquant)")
    
    setup_osc()
    print("Client prêt! Ctrl+C pour quitter")

def shutdown(*_):
    print("\nArrêt...")
    state.reset()
    osc.stop()
    udp_sock.close()
    sys.exit(0)

signal.signal(signal.SIGINT, shutdown)
signal.signal(signal.SIGTERM, shutdown)

if __name__ == "__main__":
    main()
    signal.pause()
