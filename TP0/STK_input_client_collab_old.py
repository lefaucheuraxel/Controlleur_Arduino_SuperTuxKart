#!/usr/bin/env python3
"""SuperTuxKart OSC client – Intégration Arduino + Smartphone

Reçoit les commandes Arduino :
- ACCELERE, ACCELERE_OFF, FREINE, FREINE_OFF, BOOST, FIRE, NEUTRE, DRIFT, DRIFT_OFF, RESCUE

Et les données du smartphone via OSC :
- Accéléromètre (direction)
- Gyroscope (mouvements)
- Pad tactile
"""

import socket
import sys
import signal
import math
import time
from oscpy.server import OSCThreadServer
import threading
from threading import Timer
try:
    import serial  # pyserial for Arduino USB communication
except ImportError:
    serial = None

# Configuration
UDP_ADDRESS = ("localhost", 6006)
PHONE_OSC_PORT = 8000  # Port pour le smartphone (MultiSense OSC)
SERIAL_PORT = '/dev/ttyACM0'
SERIAL_BAUD = 9600
USE_SERIAL = serial is not None

VERBOSE_CMD = True
DEBUG_SENSORS = True  # Afficher les données des capteurs
ARDUINO_TIMEOUT = 0.5  # Timeout en secondes pour détecter l'arrêt des commandes Arduino
ARDUINO_SAFETY_CHECK = 1.0  # Vérification de sécurité périodique en secondes

# --------------------------------------------------------------------
# UDP et OSC setup
udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
osc = OSCThreadServer()

def send(cmd: str):
    """Envoie une commande à SuperTuxKart"""
    if VERBOSE_CMD:
        print(f"STK→ {cmd}")
    udp_sock.sendto(cmd.encode(), UDP_ADDRESS)

def trigger_fire():
    send('P_FIRE')
    time.sleep(0.12)
    send('R_FIRE')

def trigger_nitro():
    send('P_NITRO')
    time.sleep(0.12)
    send('R_NITRO')


def trigger_driftOn():
    """Active le mode drift."""
    send('P_SKIDDING')

def trigger_driftOff():
    """Désactive le mode drift."""
    send('R_SKIDDING')

def trigger_rescue():
    """Active la commande rescue."""
    send('P_RESCUE')
    time.sleep(0.12)
    send('R_RESCUE')

# --------------------------------------------------------------------
# Gestion de l'état du kart et timeout Arduino
class KartState:
    def __init__(self):
        self.dir = None   # 'LEFT', 'RIGHT', None
        self.speed = None # 'ACCEL', 'BRAKE', None
        self.drift = None # 'DRIFT', None
        self.arduino_timer = None  # Timer pour détecter l'arrêt des commandes Arduino
        self.arduino_last_command = None  # Dernière commande reçue de l'Arduino
        self.arduino_last_time = 0  # Timestamp de la dernière commande Arduino
        self.safety_timer = None  # Timer de vérification de sécurité
        self.active_actions = set()  # Actions actuellement actives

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

    def set_drift(self, d):
        if d == self.drift:
            return
        if self.drift == 'DRIFT':
            send('R_SKIDDING')
        if d == 'DRIFT':
            send('P_SKIDDING')
        self.drift = d

    def reset(self):
        # Arrêter toutes les actions actives avant de reset
        if self.active_actions:
            self._stop_all_active_actions("reset")
        
        self.set_dir(None)
        self.set_speed(None)
        self.set_drift(None)
        self._cancel_arduino_timer()
        self._cancel_safety_timer()
        self.active_actions.clear()
    
    def _cancel_arduino_timer(self):
        """Annule le timer Arduino s'il existe"""
        if self.arduino_timer:
            self.arduino_timer.cancel()
            self.arduino_timer = None
    
    def _cancel_safety_timer(self):
        """Annule le timer de sécurité s'il existe"""
        if self.safety_timer:
            self.safety_timer.cancel()
            self.safety_timer = None
    
    def _arduino_timeout_callback(self):
        """Appelé quand l'Arduino arrête d'envoyer des commandes"""
        if DEBUG_SENSORS:
            print(f"ARDUINO: Timeout détecté pour {self.arduino_last_command} - Arrêt automatique")
        
        # Envoyer toutes les commandes d'arrêt pour les actions actives
        self._stop_all_active_actions("timeout")
        self.arduino_last_command = None
    
    def _safety_check_callback(self):
        """Vérification de sécurité périodique"""
        current_time = time.time()
        
        # Si aucune commande Arduino reçue depuis trop longtemps
        if self.arduino_last_time > 0 and (current_time - self.arduino_last_time) > ARDUINO_SAFETY_CHECK:
            if self.active_actions:
                if DEBUG_SENSORS:
                    print(f"ARDUINO: Vérification de sécurité - Arrêt de toutes les actions actives: {self.active_actions}")
                self._stop_all_active_actions("safety_check")
        
        # Redémarrer le timer de sécurité
        self._start_safety_timer()
    
    def _stop_all_active_actions(self, reason="manual"):
        """Arrête toutes les actions actives et envoie les commandes R_ correspondantes"""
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
            print(f"ARDUINO: Actions arrêtées par timeout ({reason}): {', '.join(actions_stopped)}")
    
    def _start_safety_timer(self):
        """Démarre le timer de vérification de sécurité"""
        self._cancel_safety_timer()
        self.safety_timer = Timer(ARDUINO_SAFETY_CHECK, self._safety_check_callback)
        self.safety_timer.start()
    
    def arduino_command_received(self, cmd):
        """Appelé quand une commande Arduino est reçue"""
        # Mémoriser la dernière commande et le timestamp seulement pour les actions continues
        if cmd in ['ACCELERE', 'FREINE', 'DRIFT', 'ACCELERE_OFF', 'FREINE_OFF', 'DRIFT_OFF', 'NEUTRE']:
            self.arduino_last_command = cmd
            self.arduino_last_time = time.time()
            
            # Annuler le timer précédent
            self._cancel_arduino_timer()
            
            # Gérer les actions actives
            if cmd in ['ACCELERE', 'FREINE', 'DRIFT']:
                self.active_actions.add(cmd)
            elif cmd in ['ACCELERE_OFF', 'FREINE_OFF', 'DRIFT_OFF', 'NEUTRE']:
                # Retirer les actions correspondantes
                if cmd == 'ACCELERE_OFF':
                    self.active_actions.discard('ACCELERE')
                elif cmd == 'FREINE_OFF':
                    self.active_actions.discard('FREINE')
                elif cmd == 'DRIFT_OFF':
                    self.active_actions.discard('DRIFT')
                elif cmd == 'NEUTRE':
                    self.active_actions.clear()
            
            # Démarrer un nouveau timer pour toutes les commandes actives
            if cmd in ['ACCELERE', 'FREINE', 'DRIFT']:
                self.arduino_timer = Timer(ARDUINO_TIMEOUT, self._arduino_timeout_callback)
                self.arduino_timer.start()
        
        # Démarrer le timer de sécurité si ce n'est pas déjà fait (seulement pour les actions continues)
        if cmd in ['ACCELERE', 'FREINE', 'DRIFT'] and not self.safety_timer:
            self._start_safety_timer()

state = KartState()

# --------------------------------------------------------------------
# Communication Arduino
def _handle_serial_command(cmd: str):
    """Traite les commandes venant de l'Arduino"""
    cmd = cmd.strip().upper()
    
    # Notifier qu'une commande Arduino a été reçue (pour le système de timeout)
    state.arduino_command_received(cmd)
    
    if cmd == 'ACCELERE':
        # Envoi direct comme BOOST - simple et efficace
        send('P_ACCELERATE')
        if DEBUG_SENSORS:
            print("ARDUINO: Accélération (P_ACCELERATE)")
    elif cmd == 'ACCELERE_OFF':
        # Envoi direct comme BOOST - simple et efficace
        send('R_ACCELERATE')
        if DEBUG_SENSORS:
            print("ARDUINO: Arrêt accélération (R_ACCELERATE)")
    elif cmd == 'FREINE':
        # Envoi direct comme BOOST - simple et efficace
        send('P_BRAKE')
        if DEBUG_SENSORS:
            print("ARDUINO: Freinage (P_BRAKE)")
    elif cmd == 'FREINE_OFF':
        # Envoi direct comme BOOST - simple et efficace
        send('R_BRAKE')
        if DEBUG_SENSORS:
            print("ARDUINO: Arrêt freinage (R_BRAKE)")
    elif cmd == 'NEUTRE':
        # Envoi direct de toutes les commandes d'arrêt comme BOOST
        send('R_ACCELERATE')
        send('R_BRAKE')
        send('R_SKIDDING')
        if DEBUG_SENSORS:
            print("ARDUINO: Neutre (R_ACCELERATE + R_BRAKE + R_SKIDDING)")
    elif cmd == 'BOOST':
        trigger_nitro()
        if DEBUG_SENSORS:
            print("ARDUINO: Boost")
    elif cmd == 'FIRE':
        trigger_fire()
        if DEBUG_SENSORS:
            print("ARDUINO: Tir")
    elif cmd == 'DRIFT':
        # Envoi direct comme BOOST - simple et efficace
        send('P_SKIDDING')
        if DEBUG_SENSORS:
            print("ARDUINO: Drift activé (P_SKIDDING)")
    elif cmd == 'DRIFT_OFF':
        # Envoi direct comme BOOST - simple et efficace
        send('R_SKIDDING')
        if DEBUG_SENSORS:
            print("ARDUINO: Drift désactivé (R_SKIDDING)")
    elif cmd == 'RESCUE':
        trigger_rescue()
        if DEBUG_SENSORS:
            print("ARDUINO: Rescue")
    else:
        if DEBUG_SENSORS:
            print(f"ARDUINO: Commande inconnue: {cmd}")

def _serial_reader():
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
                _handle_serial_command(line)
        except Exception as e:
            print(f"Erreur lecture série: {e}")
            break

# --------------------------------------------------------------------
# Gestion des données smartphone (OSC)
# Seuils pour la sensibilité
ACCEL_THRESHOLD = 3.0    # m/s² pour la direction (sensibilité réduite de 2x)
GYRO_THRESHOLD = 5.0     # rad/s pour la rotation
TILT_THRESHOLD = 0.15    # radians (~8.5°) pour l'inclinaison

# --- Constantes héritées de l'ancienne version (compatibilité) -----
DIR_TH = TILT_THRESHOLD      # seuil direction (rad)
DIR_HYST = 0.1               # hysteresis direction
ANG_TH = TILT_THRESHOLD      # seuil vitesse (rad)
ANG_HYST = 0.1               # hysteresis vitesse
DEBUG_SHAKE = False          # placeholder (non utilisé)

# Dernières valeurs reçues du smartphone
phone_data = {
    'accel_x': 0.0, 'accel_y': 0.0, 'accel_z': 9.81,
    'gyro_x': 0.0, 'gyro_y': 0.0, 'gyro_z': 0.0,
    'roll': 0.0, 'pitch': 0.0
}

def _as_float(v):
    """Convertit une valeur en float"""
    if isinstance(v, (bytes, bytearray)):
        try:
            return float(v.decode())
        except ValueError:
            return 0.0
    return float(v)

# Callbacks pour les données OSC du smartphone
def on_accel_x(*vals):
    if vals:
        phone_data['accel_x'] = _as_float(vals[0])
        _update_direction_from_accel()

def on_accel_y(*vals):
    if vals:
        phone_data['accel_y'] = _as_float(vals[0])
        # Speed control disabled – only steering via accel_x

def on_accel_z(*vals):
    if vals:
        phone_data['accel_z'] = _as_float(vals[0])

def on_gyro_x(*vals):
    if vals:
        phone_data['gyro_x'] = _as_float(vals[0])
        _check_gyro_actions()

def on_gyro_y(*vals):
    if vals:
        phone_data['gyro_y'] = _as_float(vals[0])
        _check_gyro_actions()

def on_gyro_z(*vals):
    if vals:
        phone_data['gyro_z'] = _as_float(vals[0])
        _check_gyro_actions()

def on_roll(*vals):
    if vals:
        phone_data['roll'] = _as_float(vals[0])
        _update_direction_from_tilt()

def on_pitch(*vals):
    # Tilt pitch ignored for speed – smartphone controls only steering
    if vals:
        phone_data['pitch'] = _as_float(vals[0])
        _update_speed_from_tilt()

def _update_direction_from_accel():
    """Contrôle la direction avec l'accéléromètre X"""
    accel_x = phone_data['accel_x']
    
    if accel_x > ACCEL_THRESHOLD:
        state.set_dir('RIGHT')
        if DEBUG_SENSORS:
            print(f"SMARTPHONE: Tourne à droite (accel: {accel_x:.1f})")
    elif accel_x < -ACCEL_THRESHOLD:
        state.set_dir('LEFT')
        if DEBUG_SENSORS:
            print(f"SMARTPHONE: Tourne à gauche (accel: {accel_x:.1f})")
    else:
        state.set_dir(None)

def _update_speed_from_accel():
    """Speed control disabled – smartphone accelerometer Y ignored."""
    pass
    """Contrôle la vitesse avec l'accéléromètre Y"""
    accel_y = phone_data['accel_y']
    
    if accel_y > ACCEL_THRESHOLD:
        state.set_speed('BRAKE')
        if DEBUG_SENSORS:
            print(f"SMARTPHONE: Freinage (accel: {accel_y:.1f})")
    elif accel_y < -ACCEL_THRESHOLD:
        state.set_speed('ACCEL')
        if DEBUG_SENSORS:
            print(f"SMARTPHONE: Accélération (accel: {accel_y:.1f})")
    else:
        state.set_speed(None)

def _update_direction_from_tilt():
    """Contrôle la direction avec l'inclinaison (roll)"""
    roll = phone_data['roll']
    
    if roll > TILT_THRESHOLD:
        state.set_dir('RIGHT')
        if DEBUG_SENSORS:
            print(f"SMARTPHONE: Tourne à droite (roll: {roll:.2f})")
    elif roll < -TILT_THRESHOLD:
        state.set_dir('LEFT')
        if DEBUG_SENSORS:
            print(f"SMARTPHONE: Tourne à gauche (roll: {roll:.2f})")
    else:
        state.set_dir(None)

def _update_speed_from_tilt():
    """Speed control disabled – smartphone pitch ignored."""
    pass

def _check_gyro_actions():
    """Détecte les mouvements rapides pour les actions spéciales"""
    gyro_x = abs(phone_data['gyro_x'])
    gyro_y = abs(phone_data['gyro_y'])
    gyro_z = abs(phone_data['gyro_z'])
    
    # Détection de secousse pour le tir
    if gyro_x > GYRO_THRESHOLD or gyro_y > GYRO_THRESHOLD or gyro_z > GYRO_THRESHOLD:
        trigger_fire()
        if DEBUG_SENSORS:
            print(f"SMARTPHONE: Tir détecté (gyro: {gyro_x:.1f}, {gyro_y:.1f}, {gyro_z:.1f})")

# Configuration des bindings OSC pour le smartphone
def setup_phone_osc():
    """Configure la réception des données OSC du smartphone"""
    try:
        osc.listen(address="0.0.0.0", port=PHONE_OSC_PORT, default=True)
        
        # Accéléromètre
        osc.bind(b"/multisense/accel/x", on_accel_x)
        osc.bind(b"/multisense/accel/y", on_accel_y)
        osc.bind(b"/multisense/accel/z", on_accel_z)
        
        # Gyroscope
        osc.bind(b"/multisense/gyro/x", on_gyro_x)
        osc.bind(b"/multisense/gyro/y", on_gyro_y)
        osc.bind(b"/multisense/gyro/z", on_gyro_z)
        
        # Inclinaison
        osc.bind(b"/multisense/gyro/roll", on_roll)
        osc.bind(b"/multisense/gyro/pitch", on_pitch)
        
        print(f"Écoute OSC smartphone sur le port {PHONE_OSC_PORT}")
        
    except Exception as e:
        print(f"Erreur configuration OSC: {e}")

# --------------------------------------------------------------------
# Initialisation
def main():
    print("=== SuperTuxKart Client Arduino + Smartphone ===")
    print(f"Timeout Arduino: {ARDUINO_TIMEOUT}s")
    print(f"Vérification sécurité: {ARDUINO_SAFETY_CHECK}s")
    
    # Démarrer la lecture Arduino
    if USE_SERIAL:
        threading.Thread(target=_serial_reader, daemon=True).start()
    else:
        print("pyserial non installé - Arduino désactivé")
    
    # Configurer OSC smartphone
    setup_phone_osc()
    
    print("Client prêt! En attente des données...")
    print("Arduino: ACCELERE, ACCELERE_OFF, FREINE, FREINE_OFF, BOOST, FIRE, DRIFT, RESCUE, NEUTRE")
    print("Smartphone: Accéléromètre, Gyroscope, Inclinaison")
    print("Ctrl+C pour quitter")

def shutdown(*_):
    """Arrêt propre"""
    print("\nArrêt en cours...")
    # Arrêter toutes les actions actives avant de fermer
    state._stop_all_active_actions("shutdown")
    state.reset()
    osc.stop()
    udp_sock.close()
    print("Arrêt du client")
    sys.exit(0)

# Gestion des signaux d'arrêt
signal.signal(signal.SIGINT, shutdown)
signal.signal(signal.SIGTERM, shutdown)

if __name__ == "__main__":
    main()
    signal.pause()