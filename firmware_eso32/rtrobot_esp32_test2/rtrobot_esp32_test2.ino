#define RX2 16   // ke TX controller
#define TX2 17   // ke RX controller

void moveServo(int ch, int pos, int timeMs) {
  Serial2.printf("#%dP%dT%d\r\n", ch, pos, timeMs);
}

void readReply() {
  while (Serial2.available()) Serial.write(Serial2.read());
}

void setup() {
  Serial.begin(115200);
  Serial2.begin(115200, SERIAL_8N1, RX2, TX2);
  delay(500);
}

void loop() {
  moveServo(1, 1000, 1000);
  delay(1500);
  readReply();

  moveServo(1, 2000, 1000);
  delay(1500);
  readReply();

  moveServo(1, 1500, 1000);
  delay(1500);
  readReply();
}