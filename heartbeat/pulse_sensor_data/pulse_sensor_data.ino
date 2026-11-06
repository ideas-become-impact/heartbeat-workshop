/* Heartbeat Lab wire protocol v1.
 * Install PulseSensor Playground in Arduino Library Manager.
 * Keep the library's 500 Hz acquisition; report the latest sample at ~50 Hz.
 * HB1,sequence,report_millis,raw_adc,bpm,ibi_ms,beat_counter
 * report_millis timestamps the report, not the exact ADC interrupt.
 * Intended for a 10-bit ADC and a Pulse Sensor Amped on A0.
 * Educational use; follow the sensor maker's mounting/power instructions.
 */
#include <PulseSensorPlayground.h>

PulseSensorPlayground pulseSensor;
const int PULSE_INPUT = A0;
const int THRESHOLD = 550;
const unsigned long REPORT_INTERVAL_MS = 20;
unsigned long sequenceNumber = 0;
unsigned long beatCounter = 0;
unsigned long lastReport = 0;

void setup() {
  Serial.begin(115200);
  pulseSensor.analogInput(PULSE_INPUT);
  pulseSensor.blinkOnPulse(LED_BUILTIN);
  pulseSensor.setThreshold(THRESHOLD);
  if (!pulseSensor.begin()) {
    pinMode(LED_BUILTIN, OUTPUT);
    while (true) {
      Serial.println("ERROR: PulseSensor initialization failed; check board support");
      digitalWrite(LED_BUILTIN, HIGH);
      delay(250);
      digitalWrite(LED_BUILTIN, LOW);
      delay(250);
    }
  }
  lastReport = millis();
}

void loop() {
  // Software-timed boards must call this often; no delay() in the working loop.
  if (!pulseSensor.UsingHardwareTimer) pulseSensor.sawNewSample();
  if (pulseSensor.sawStartOfBeat()) ++beatCounter;

  unsigned long now = millis();
  if ((unsigned long)(now - lastReport) >= REPORT_INTERVAL_MS) {
    lastReport = now;
    Serial.print("HB1,");
    Serial.print(sequenceNumber++);
    Serial.print(',');
    Serial.print(now);
    Serial.print(',');
    Serial.print(pulseSensor.getLatestSample());
    Serial.print(',');
    Serial.print(pulseSensor.getBeatsPerMinute());
    Serial.print(',');
    Serial.print(pulseSensor.getInterBeatIntervalMs());
    Serial.print(',');
    Serial.println(beatCounter);
  }
}
