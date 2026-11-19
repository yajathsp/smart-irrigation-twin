// Smart irrigation rig, Phase II test sketch (ESP32)
// Reads a capacitive soil sensor and a DHT22, drives a pump through a relay,
// and prints one CSV line every 10 seconds over USB serial.
//
// Arduino IDE setup:
//   Board:     "ESP32 Dev Module"   Serial Monitor: 115200 baud
//   Libraries: "DHT sensor library" and "Adafruit Unified Sensor" (both by Adafruit)
//
// Wiring:
//   Soil sensor  AOUT -> GPIO34, VCC -> 3V3, GND -> GND
//   DHT22 (module) DATA -> GPIO4, VCC -> 3V3, GND -> GND
//   Relay module IN -> GPIO26, VCC -> VIN (5V), GND -> GND
//   Pump: battery+ -> relay COM, relay NO -> pump+, pump- -> battery-
//         1N4007 across the pump (stripe/cathode on the pump+ side)
//
// Serial commands (type in the Serial Monitor, then press Enter):
//   cal         print the average raw soil reading (use for calibration)
//   pump N      run the pump for N seconds
//   stop        pump off and automatic mode off
//   auto on     start automatic watering   |   auto off   stop it
//   status      print the current settings
//
// Not tested on hardware yet. Test each step in the order given in the plan.

#include <DHT.h>

// ---------- Pins ----------
const int PIN_SOIL  = 34;  // ADC1, input only
const int PIN_DHT   = 4;
const int PIN_RELAY = 26;

// ---------- Settings you will change ----------
const bool RELAY_ACTIVE_LOW = true;  // most relay modules switch ON when IN is LOW. Flip if yours is reversed.
int   RAW_DRY  = 3000;   // PLACEHOLDER: raw reading in dry air. Replace after calibration.
int   RAW_WET  = 1300;   // PLACEHOLDER: raw reading in water up to the line. Replace after calibration.
float LOW_PCT  = 35.0;   // start watering below this moisture
float HIGH_PCT = 55.0;   // stop watering at or above this moisture
unsigned long BURST_MS = 5000;               // pump on time per burst
unsigned long SOAK_MS  = 60000;              // wait between bursts so water reaches the sensor
unsigned long MAX_PUMP_MS_PER_HOUR = 60000;  // safety cap on total pump time per hour
unsigned long MAX_SINGLE_RUN_MS    = 30000;  // safety cap on one run
unsigned long PRINT_MS = 10000;

DHT dht(PIN_DHT, DHT22);

// ---------- State ----------
bool autoMode = false;       // starts OFF for safety; type "auto on" to enable
bool watering = false;       // true while moisture is being brought back up
bool pumpOn = false;
unsigned long pumpStart = 0, pumpEndAt = 0;
unsigned long pumpTotalMs = 0, pumpThisHourMs = 0;
unsigned long hourStart = 0, lastBurstEnd = 0, lastPrint = 0, lastSoil = 0;
int   lastRaw = 0;
float lastPct = 0;
String cmd = "";

int relayLevel(bool on) {
  return (on == RELAY_ACTIVE_LOW) ? LOW : HIGH;  // active-low: ON=LOW, OFF=HIGH
}

void setPump(bool on) {
  if (on == pumpOn) return;
  digitalWrite(PIN_RELAY, relayLevel(on));
  if (on) {
    pumpStart = millis();
  } else {
    unsigned long ran = millis() - pumpStart;
    pumpTotalMs += ran;
    pumpThisHourMs += ran;
    lastBurstEnd = millis();
  }
  pumpOn = on;
}

void startBurst(unsigned long ms) {
  if (pumpOn) return;
  if (pumpThisHourMs + ms > MAX_PUMP_MS_PER_HOUR) {
    Serial.println("# refused: hourly pump limit reached");
    return;
  }
  if (ms > MAX_SINGLE_RUN_MS) ms = MAX_SINGLE_RUN_MS;
  pumpEndAt = millis() + ms;
  setPump(true);
}

int readSoilRaw() {
  long sum = 0;
  for (int i = 0; i < 20; i++) {
    sum += analogRead(PIN_SOIL);
    delay(5);
  }
  return (int)(sum / 20);
}

float rawToPct(int raw) {
  float pct = (RAW_DRY - raw) * 100.0 / (RAW_DRY - RAW_WET);
  if (pct < 0) pct = 0;
  if (pct > 100) pct = 100;
  return pct;
}

void handleCommand(String c) {
  c.trim();
  c.toLowerCase();
  if (c == "cal") {
    Serial.print("# cal raw="); Serial.println(readSoilRaw());
  } else if (c.startsWith("pump ")) {
    long s = c.substring(5).toInt();
    if (s > 0) startBurst((unsigned long)s * 1000UL);
  } else if (c == "stop") {
    setPump(false);
    autoMode = false;
    Serial.println("# stopped, auto off");
  } else if (c == "auto on") {
    autoMode = true;
    Serial.println("# auto on");
  } else if (c == "auto off") {
    autoMode = false;
    Serial.println("# auto off");
  } else if (c == "status") {
    Serial.print("# auto="); Serial.print(autoMode);
    Serial.print(" low="); Serial.print(LOW_PCT);
    Serial.print(" high="); Serial.print(HIGH_PCT);
    Serial.print(" dry="); Serial.print(RAW_DRY);
    Serial.print(" wet="); Serial.println(RAW_WET);
  } else if (c.length() > 0) {
    Serial.println("# unknown command");
  }
}

void setup() {
  digitalWrite(PIN_RELAY, relayLevel(false));  // pump OFF before the pin becomes an output
  pinMode(PIN_RELAY, OUTPUT);
  Serial.begin(115200);
  analogSetPinAttenuation(PIN_SOIL, ADC_11db);
  dht.begin();
  lastBurstEnd = millis() - SOAK_MS;  // allow a first burst straight away
  hourStart = millis();
  delay(1000);
  Serial.println("# timestamp_ms,raw,moisture_pct,temp_c,humidity_pct,pump_on,pump_total_s");
}

void loop() {
  // 1. Read typed commands
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n' || ch == '\r') { handleCommand(cmd); cmd = ""; }
    else if (cmd.length() < 40) cmd += ch;
  }

  // 2. Hourly pump budget reset
  if (millis() - hourStart >= 3600000UL) { hourStart = millis(); pumpThisHourMs = 0; }

  // 3. Stop the pump when its burst time is over (or the single-run cap is hit)
  if (pumpOn && ((long)(millis() - pumpEndAt) >= 0 || millis() - pumpStart > MAX_SINGLE_RUN_MS)) {
    setPump(false);
  }

  // 4. Update the soil reading once a second
  if (millis() - lastSoil >= 1000) {
    lastSoil = millis();
    lastRaw = readSoilRaw();
    lastPct = rawToPct(lastRaw);
    if (lastPct < LOW_PCT) watering = true;
    if (lastPct >= HIGH_PCT) watering = false;
  }

  // 5. Automatic watering: short bursts, then wait for the water to spread
  if (autoMode && watering && !pumpOn && millis() - lastBurstEnd >= SOAK_MS) {
    startBurst(BURST_MS);
  }

  // 6. Print one CSV line every PRINT_MS
  if (millis() - lastPrint >= PRINT_MS) {
    lastPrint = millis();
    float t = dht.readTemperature();
    float h = dht.readHumidity();
    unsigned long totalMs = pumpTotalMs + (pumpOn ? millis() - pumpStart : 0);
    Serial.print(millis());      Serial.print(',');
    Serial.print(lastRaw);       Serial.print(',');
    Serial.print(lastPct, 1);    Serial.print(',');
    Serial.print(t, 1);          Serial.print(',');   // prints "nan" if the DHT22 read failed
    Serial.print(h, 1);          Serial.print(',');
    Serial.print(pumpOn ? 1 : 0); Serial.print(',');
    Serial.println(totalMs / 1000.0, 1);
  }
}
