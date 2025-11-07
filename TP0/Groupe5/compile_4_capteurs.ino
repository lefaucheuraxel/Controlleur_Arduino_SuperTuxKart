#include "Wire.h"
#include "LSM6DS3.h"
#include "Ultrasonic.h"
// au cas ou la permission est nul tu fais ça! sudo chmod a+rw /dev/ttyACM0
// Déclaration des capteurs
LSM6DS3 myIMU(I2C_MODE, 0x6A);
Ultrasonic ultrasonic(7);

// Broches
const int tiltPin = 2;
const int touchPin = 3;

void setup() {
  Serial.begin(9600);
  
  // Initialisation gyroscope
  if (myIMU.begin() != 0) {
    Serial.println("Erreur gyroscope");
  }
  
  pinMode(tiltPin, INPUT);
  pinMode(touchPin, INPUT);
}

void loop() {
  bool commandeEnvoyee = false;
  
  // Lecture Gyroscope - ACCELERE
  float gz = myIMU.readFloatGyroZ();
  if (gz > 20.0 || gz < -20.0) {
    Serial.println("ACCELERE");
    commandeEnvoyee = true;
  }
  
  // Lecture Tilt Switch - BOOST
  int tiltState = digitalRead(tiltPin);
  if (tiltState == HIGH) {
    Serial.println("BOOST");
    commandeEnvoyee = true;
  }
  
  // Lecture Ultrason - FREINE
  long distance = ultrasonic.MeasureInCentimeters();
  if (distance < 10) {
    Serial.println("FREINE");
    commandeEnvoyee = true;
  }
  
  // Lecture Touch Sensor - FIRE
  int touchValue = digitalRead(touchPin);
  if (touchValue == 1) {
    Serial.println("FIRE");
    commandeEnvoyee = true;
  }
  
  // Si aucune commande n'a été envoyée, on peut envoyer un état neutre
  if (!commandeEnvoyee) {
    Serial.println("NEUTRE");
  }
  
  delay(200);
}
