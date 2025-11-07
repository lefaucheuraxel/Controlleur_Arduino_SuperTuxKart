#!/usr/bin/env python3
"""
Client SuperTuxKart - Intégration Arduino + Smartphone

Reçoit les commandes de deux sources :
1. Arduino via série : ACCELERE, FREINE, DRIFT, BOOST, FIRE, RESCUE, NEUTRE
2. Smartphone via OSC : Accéléromètre (direction), Gyroscope (gestes)

Traduction des entrées en commandes UDP pour SuperTuxKart.
"""

import socket, sys, signal, time, threading
from threading import Timer
from oscpy.server import OSCThreadServer

try:
    import serial
except ImportError:
    serial = None

# Configuration
UDP_ADDRESS = ("localhost", 6006)
PHONE_OSC_PORT = 8000
SERIAL_PORT = '/dev/ttyACM0'
SERIAL_BAUD = 9600
USE_SERIAL = serial is not None

VERBOSE_CMD = True
DEBUG_SENSORS = True
ARDUINO_TIMEOUT = 0.5
ARDUINO_SAFETY_CHECK = 1.0

# Seuils capteurs smartphone
ACCEL_THRESHOLD = 3.0
GYRO_THRESHOLD = 5.0
TILT_THRESHOLD = 0.15
ACTION_PULSE_DURATION = 0.12

# Objets de communication
udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
osc = OSCThreadServer()

# Fonctions de commande STK
def send(cmd):
    """Envoie une commande à SuperTuxKart"""
    if VERBOSE_CMD:
        print(f"STK→ {cmd}")
    udp_sock.sendto(cmd.encode(), UDP_ADDRESS)

def trigger_action(action):
    """Déclenche une action momentanée"""
    send(f'P_{action}')
    time.sleep(ACTION_PULSE_DURATION)
    send(f'R_{action}')

def trigger_fire():
    trigger_action('FIRE')

def trigger_nitro():
    trigger_action('NITRO')

def trigger_rescue():
    trigger_action('RESCUE')

# Gestion de l'état du kart
class KartState:
    """Gère l'état du kart et les timeouts Arduino"""
    
    def __init__(self):
        self.direction = None
        self.speed = None
        self.drift = None
        self.arduino_timer = None
        self.arduino_last_command = None
        self.arduino_last_time = 0
        self.safety_timer = None
        self.active_actions = set()

    def set_direction(self, direction):
        """Définit la direction du kart"""
        if direction == self.direction:
            return
        if self.direction == 'LEFT':
            send('R_LEFT')
        elif self.direction == 'RIGHT':
            send('R_RIGHT')
        if direction == 'LEFT':
            send('P_LEFT')
        elif direction == 'RIGHT':
            send('P_RIGHT')
        self.direction = direction

    def set_speed(self, speed):
        """Définit la vitesse du kart"""
        if speed == self.speed:
            return
        if self.speed == 'ACCEL':
            send('R_ACCELERATE')
        elif self.speed == 'BRAKE':
            send('R_BRAKE')
        if speed == 'ACCEL':
            send('P_ACCELERATE')
        elif speed == 'BRAKE':
            send('P_BRAKE')
        self.speed = speed

    def set_drift(self, drift):
        """Définit l'état de drift"""
        if drift == self.drift:
            return
        if self.drift == 'DRIFT':
            send('R_SKIDDING')
        if drift == 'DRIFT':
            send('P_SKIDDING')
        self.drift = drift

    def reset(self):
        """Remet à zéro tous les états du kart"""
        if self.active_actions:
            self._stop_all_active_actions("reset")
        self.set_direction(None)
        self.set_speed(None)
        self.set_drift(None)
        self._cancel_arduino_timer()
        self._cancel_safety_timer()
        self.active_actions.clear()
    
    def _cancel_arduino_timer(self):
        """Annule le timer Arduino"""
        if self.arduino_timer:
            self.arduino_timer.cancel()
            self.arduino_timer = None
    
    def _cancel_safety_timer(self):
        """Annule le timer de sécurité"""
        if self.safety_timer:
            self.safety_timer.cancel()
            self.safety_timer = None
    
    def _arduino_timeout_callback(self):
        """Appelé lors d'un timeout Arduino"""
        if DEBUG_SENSORS:
            print(f"ARDUINO: Timeout détecté pour {self.arduino_last_command}")
        self._stop_all_active_actions("timeout")
        self.arduino_last_command = None
    
    def _safety_check_callback(self):
        """Vérification de sécurité périodique"""
        current_time = time.time()
        if (self.arduino_last_time > 0 and 
            (current_time - self.arduino_last_time) > ARDUINO_SAFETY_CHECK):
            if self.active_actions:
                if DEBUG_SENSORS:
                    print(f"ARDUINO: Arrêt de sécurité: {self.active_actions}")
                self._stop_all_active_actions("safety_check")
        self._start_safety_timer()
    
    def _stop_all_active_actions(self, reason="manual"):
        """Arrête toutes les actions actives"""
        actions_stopped = []
        if 'ACCELERE' in self.active_actions:
            send('R_ACCELERATE')
            actions_stopped.append('R_ACCELERATE')
        if 'FREINE' in self.active_actions:
            send('R_BRAKE')
            actions_stopped.append('R_BRAKE')
        if 'DRIFT' in self.active_actions:
            send('R_SKIDDING')
            actions_stopped.append('R_SKIDDING')
        self.active_actions.clear()
        if actions_stopped and DEBUG_SENSORS:
            print(f"ARDUINO: Actions arrêtées ({reason}): {', '.join(actions_stopped)}")
    
    def _start_safety_timer(self):
        """Démarre le timer de sécurité"""
        self._cancel_safety_timer()
        self.safety_timer = Timer(ARDUINO_SAFETY_CHECK, self._safety_check_callback)
        self.safety_timer.start()
    
    def arduino_command_received(self, cmd):
        """Traite une commande reçue de l'Arduino"""
        continuous_actions = ['ACCELERE', 'FREINE', 'DRIFT', 'ACCELERE_OFF', 'FREINE_OFF', 'DRIFT_OFF', 'NEUTRE']
        
        if cmd in continuous_actions:
            self.arduino_last_command = cmd
            self.arduino_last_time = time.time()
            self._cancel_arduino_timer()
            
            if cmd in ['ACCELERE', 'FREINE', 'DRIFT']:
                self.active_actions.add(cmd)
            elif cmd in ['ACCELERE_OFF', 'FREINE_OFF', 'DRIFT_OFF', 'NEUTRE']:
                action_mapping = {'ACCELERE_OFF': 'ACCELERE', 'FREINE_OFF': 'FREINE', 'DRIFT_OFF': 'DRIFT'}
                if cmd == 'NEUTRE':
                    self.active_actions.clear()
                else:
                    self.active_actions.discard(action_mapping[cmd])
            
            if cmd in ['ACCELERE', 'FREINE', 'DRIFT']:
                self.arduino_timer = Timer(ARDUINO_TIMEOUT, self._arduino_timeout_callback)
                self.arduino_timer.start()
        
        if cmd in ['ACCELERE', 'FREINE', 'DRIFT'] and not self.safety_timer:
            self._start_safety_timer()

kart_state = KartState()

# Communication Arduino
def handle_arduino_command(cmd):
    """Traite les commandes Arduino"""
    cmd = cmd.strip().upper()
    kart_state.arduino_command_received(cmd)
    
    if cmd == 'ACCELERE':
        send('P_ACCELERATE')
    elif cmd == 'ACCELERE_OFF':
        send('R_ACCELERATE')
    elif cmd == 'FREINE':
        send('P_BRAKE')
    elif cmd == 'FREINE_OFF':
        send('R_BRAKE')
    elif cmd == 'DRIFT':
        send('P_SKIDDING')
    elif cmd == 'DRIFT_OFF':
        send('R_SKIDDING')
    elif cmd == 'NEUTRE':
        send('R_ACCELERATE')
        send('R_BRAKE')
        send('R_SKIDDING')
    elif cmd == 'BOOST':
        trigger_nitro()
    elif cmd == 'FIRE':
        trigger_fire()
    elif cmd == 'RESCUE':
        trigger_rescue()
    
    if DEBUG_SENSORS:
        print(f"ARDUINO: {cmd}")

def arduino_serial_reader():
    """Lit les données série de l'Arduino"""
    if not USE_SERIAL:
        return
    try:
        ser = serial.Serial(SERIAL_PORT, SERIAL_BAUD, timeout=1)
        print(f"Arduino connecté sur {SERIAL_PORT}")
    except Exception as e:
        print(f"Erreur port série: {e}")
        return
    
    while True:
        try:
            line = ser.readline().decode(errors='ignore').strip()
            if line:
                handle_arduino_command(line)
        except Exception as e:
            print(f"Erreur lecture série: {e}")
            break

# Données smartphone
phone_data = {
    'accel_x': 0.0, 'accel_y': 0.0, 'accel_z': 9.81,
    'gyro_x': 0.0, 'gyro_y': 0.0, 'gyro_z': 0.0,
    'roll': 0.0, 'pitch': 0.0
}

def to_float(v):
    """Convertit en float"""
    if isinstance(v, (bytes, bytearray)):
        try:
            return float(v.decode())
        except:
            return 0.0
    try:
        return float(v)
    except:
        return 0.0

# Callbacks OSC
def on_accel_x(*vals):
    if vals:
        phone_data['accel_x'] = to_float(vals[0])
        update_direction_from_accel()

def on_accel_y(*vals):
    if vals:
        phone_data['accel_y'] = to_float(vals[0])

def on_accel_z(*vals):
    if vals:
        phone_data['accel_z'] = to_float(vals[0])

def on_gyro_x(*vals):
    if vals:
        phone_data['gyro_x'] = to_float(vals[0])
        check_gyro_actions()

def on_gyro_y(*vals):
    if vals:
        phone_data['gyro_y'] = to_float(vals[0])
        check_gyro_actions()

def on_gyro_z(*vals):
    if vals:
        phone_data['gyro_z'] = to_float(vals[0])
        check_gyro_actions()

def on_roll(*vals):
    if vals:
        phone_data['roll'] = to_float(vals[0])
        update_direction_from_tilt()

def on_pitch(*vals):
    if vals:
        phone_data['pitch'] = to_float(vals[0])

# Traitement des données smartphone
def update_direction_from_accel():
    """Contrôle la direction avec l'accéléromètre X"""
    accel_x = phone_data['accel_x']
    if accel_x > ACCEL_THRESHOLD:
        kart_state.set_direction('RIGHT')
        if DEBUG_SENSORS:
            print(f"SMARTPHONE: Droite (accel: {accel_x:.1f})")
    elif accel_x < -ACCEL_THRESHOLD:
        kart_state.set_direction('LEFT')
        if DEBUG_SENSORS:
            print(f"SMARTPHONE: Gauche (accel: {accel_x:.1f})")
    else:
        kart_state.set_direction(None)

def update_direction_from_tilt():
    """Contrôle la direction avec l'inclinaison"""
    roll = phone_data['roll']
    if roll > TILT_THRESHOLD:
        kart_state.set_direction('RIGHT')
        if DEBUG_SENSORS:
            print(f"SMARTPHONE: Droite (roll: {roll:.2f})")
    elif roll < -TILT_THRESHOLD:
        kart_state.set_direction('LEFT')
        if DEBUG_SENSORS:
            print(f"SMARTPHONE: Gauche (roll: {roll:.2f})")
    else:
        kart_state.set_direction(None)

def check_gyro_actions():
    """Détecte les gestes pour les actions spéciales"""
    gyro_x = abs(phone_data['gyro_x'])
    gyro_y = abs(phone_data['gyro_y'])
    gyro_z = abs(phone_data['gyro_z'])
    
    if gyro_x > GYRO_THRESHOLD or gyro_y > GYRO_THRESHOLD or gyro_z > GYRO_THRESHOLD:
        trigger_fire()
        if DEBUG_SENSORS:
            print(f"SMARTPHONE: Geste détecté - Tir (gyro: {gyro_x:.1f}, {gyro_y:.1f}, {gyro_z:.1f})")

# Configuration OSC
def setup_phone_osc():
    """Configure la réception des données OSC du smartphone"""
    try:
        osc.listen(address="0.0.0.0", port=PHONE_OSC_PORT, default=True)
        
        osc.bind(b"/multisense/accel/x", on_accel_x)
        osc.bind(b"/multisense/accel/y", on_accel_y)
        osc.bind(b"/multisense/accel/z", on_accel_z)
        
        osc.bind(b"/multisense/gyro/x", on_gyro_x)
        osc.bind(b"/multisense/gyro/y", on_gyro_y)
        osc.bind(b"/multisense/gyro/z", on_gyro_z)
        
        osc.bind(b"/multisense/gyro/roll", on_roll)
        osc.bind(b"/multisense/gyro/pitch", on_pitch)
        
        print(f"Écoute OSC smartphone sur le port {PHONE_OSC_PORT}")
        
    except Exception as e:
        print(f"Erreur configuration OSC: {e}")

# Application principale
def main():
    """Point d'entrée principal"""
    print("=== Client SuperTuxKart Arduino + Smartphone ===")
    print(f"Timeout Arduino: {ARDUINO_TIMEOUT}s")
    print(f"Vérification sécurité: {ARDUINO_SAFETY_CHECK}s")
    
    if USE_SERIAL:
        threading.Thread(target=arduino_serial_reader, daemon=True).start()
        print("✓ Arduino initialisé")
    else:
        print("⚠ pyserial non installé - Arduino désactivé")
    
    try:
        setup_phone_osc()
        print("✓ Serveur OSC initialisé")
    except Exception as e:
        print(f"✗ Erreur OSC: {e}")
        return
    
    print("\n🎮 Client prêt! En attente des données...")
    print("Arduino: ACCELERE, FREINE, DRIFT, BOOST, FIRE, RESCUE, NEUTRE")
    print("Smartphone: Accéléromètre, Gyroscope")
    print("Ctrl+C pour quitter")

def shutdown(*_):
    """Arrêt propre du client"""
    print("\nArrêt en cours...")
    try:
        kart_state._stop_all_active_actions("shutdown")
        kart_state.reset()
        osc.stop()
        udp_sock.close()
        print("✓ Arrêt terminé")
    except Exception as e:
        print(f"⚠ Erreur arrêt: {e}")
    sys.exit(0)

if __name__ == "__main__":
    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)
    
    try:
        main()
        signal.pause()
    except KeyboardInterrupt:
        shutdown()
    except Exception as e:
        print(f"\nErreur: {e}")
        shutdown()