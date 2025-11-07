
#include <Wire.h>
#include <Gesture.h>
#include "Ultrasonic.h"

#include "paj7620.h"

paj7620 capteur;
Ultrasonic ultrasonic(7);
const int tiltPin = 2;
const int touchPin = 3;
const int vibraPin = 4;
#define emgPin A0

const int LUX_SEUIL = 2500;
const int EMG_SEUIL = 25;


int max_analog_dta      = 300;              // max analog data
int min_analog_dta      = 100;              // min analog data
int static_analog_dta   = 0;                // static analog data

// get analog value
int getAnalog(int pin)
{
    long sum = 0;
    
    for(int i=0; i<32; i++)
    {
        sum += analogRead(pin);
    }
    
    int dta = sum>>5;
    
    max_analog_dta = dta>max_analog_dta ? dta : max_analog_dta;         // if max data
    min_analog_dta = min_analog_dta>dta ? dta : min_analog_dta;         // if min data
    
    return sum>>5;
}

void setup() {
  Serial.begin(9600);

  // EMG Detector
  long sum = 0;

  for(int i=0; i<=10; i++)
  {
    for(int j=0; j<100; j++)
    {
      sum += getAnalog(emgPin);
      delay(1);
    }
  }
    
  sum /= 1100;
    
  static_analog_dta = sum;

  Serial.print("[EMG] static_analog_dta = ");
  Serial.println(static_analog_dta);

  // Gesture init
  capteur.init();
  
  pinMode(tiltPin, INPUT);
  pinMode(touchPin, INPUT);
  pinMode(vibraPin, INPUT);
}

void loop() {
  bool commandeEnvoyee = false;
  
 int tiltState = digitalRead(tiltPin);
  if (tiltState == HIGH) {
    Serial.println("ACCELERE");
    commandeEnvoyee = true;
  }else{
    Serial.println("ACCELERE_OFF");
    commandeEnvoyee = true;
  }

  // Lecture Touch Sensor - BOOST
  int touchValue = digitalRead(touchPin);
  if (touchValue == 1) {
    Serial.println("BOOST");
    commandeEnvoyee = true;
  }
  
  // Lecture Gesture Sensor - FREINE
  paj7620_gesture_type_t data = UP;  // Read Bank_0_Reg_0x43/0x44 for gesture result.
  capteur.getResult(data);
  if (data == CLOCKWISE)
  {
    Serial.println("FREINE");
    commandeEnvoyee = true;
  }else{
    Serial.println("FREINE_OFF");
    commandeEnvoyee = true;
  }

    
  // Lecture Ultrason - FREINE
  long distance = ultrasonic.MeasureInCentimeters();
  if (distance < 10) {
    Serial.println("DRIFT");
    commandeEnvoyee = true;
  }else{
    Serial.println("DRIFT_OFF");
    commandeEnvoyee = true;
  }

  // Lecture Vibration Sensor - FIRE
  int vibraSensorState = digitalRead(vibraPin);
  if (vibraSensorState == HIGH)
  {
    Serial.println("FIRE");
    commandeEnvoyee = true;
  }

  // Lecture EMG Detector - RESCUE
  int val = getAnalog(emgPin);
  if (abs(val - static_analog_dta) > EMG_SEUIL)
  {
    Serial.println("RESCUE");
    commandeEnvoyee = true;
  }
  
  
  // Si aucune commande n'a été envoyée, on peut envoyer un état neutre
  if (!commandeEnvoyee) {
    Serial.println("NEUTRE");
  }
  
  delay(200);
}
