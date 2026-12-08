const long bauds[] = {9600, 115200, 19200, 38400, 57600, 4800};
const int pinSets[][2] = {{16, 17}, {17, 16}};  // {RX, TX}

void setup() { Serial.begin(115200); delay(2000); }

void loop() {
  for (auto &ps : pinSets) {
    for (long b : bauds) {
      Serial2.end();
      Serial2.begin(b, SERIAL_8N1, ps[0], ps[1]);
      Serial.printf("\nRX=%d TX=%d baud=%ld\n", ps[0], ps[1], b);
      for (int p : {1000, 2000}) {
        Serial2.printf("#1P%dT500\r\n", p);
        delay(1000);
        while (Serial2.available()) Serial.write(Serial2.read());
      }
    }
  }
}