 /*
  ==========================================
     NARAYAN HUMANOID CORE v1.8.2 RGB STATUS
     ESP32 + RTRobot Servo Controller (SSC)
  ==========================================

  v1.1: perintah 'ssc' diperpanjang (sampai 440 karakter) agar aplikasi PC bisa
        menggerakkan banyak servo serempak (panel 32 channel). Buffer RX serial
        dibesarkan dan I2C OLED dipercepat agar baris panjang tidak terpotong.
        'ssc' kini ikut mati saat STOP/servooff. CATATAN: 'ssc' meneruskan teks
        apa adanya sehingga TIDAK memakai batas servolimit; aplikasi PC yang
        membatasi posisi.

  v1.2: + IMU MPU6050 (bus I2C yang sama dengan OLED, alamat 0x68) dan kalibrasi
        gyro. Perintah USB: imu | imucal | imuclear. Offset gyro disimpan di NVS
        sehingga tidak perlu kalibrasi ulang tiap boot. Kalibrasi non-blocking
        (servo/PS4/OLED tetap jalan; servo ditahan diam selama kalibrasi).

  v1.8.2: indikator RGB eksternal untuk status WiFi (biru), PS4 (hijau),
          dan link SSC (merah); pembaruan non-blocking tanpa mengubah fitur lama.
  v1.8.1b: Chat Bridge USB/WiFi: perintah chat <teks> dan say <teks> khusus,
           ACK @NARAYAN JSON; pesan tidak pernah diperlakukan sebagai perintah servo.
  v1.8.1: Emotion & Personality Engine: respons event GPS, WiFi, PS4, startup,
          dan perintah jaringan; prioritas ekspresi + durasi non-blocking.
  v1.8.0: Sensor Intelligence: klasifikasi orientasi (pitch/roll), aktivitas
          diam/bergerak/guncangan, indikasi jatuh (free-fall diikuti benturan),
          dan perintah imustatus. Fitur v1.7.0 dipertahankan.
  v1.7.0: System Health Monitor (perintah 'health'): memantau uptime, heap,
          OLED, IMU, GNSS/fix, NTP, WiFi, SSC reply dan status E-STOP.
          Monitor bersifat read-only dan tidak mengubah konfigurasi robot.
  v1.6.0: Jam WIB via NTP, menu jam + waktu sholat berbasis koordinat GNSS,
          notifikasi jam 09/12/15/18/21 dan pengingat waktu sholat.
  v1.5.0: Personality Engine: bosan, mengantuk, tidur, bangun, dan marah saat diguncang.
  v1.4.0: Integrasi DFRobot TEL0157 (Quectel L76K) via I2C, status GNSS,
          penyimpanan 8 waypoint di NVS, GPS lock/geofence, dan perintah Serial.
  v1.3.3: 10 ekspresi wajah, deteksi miring/guncangan MPU6050, menu sensor,
          dan buzzer pasif untuk efek suara/notifikasi.
  v1.3.1: indikator koneksi PS4: LED biru GPIO2 menyala saat stik terhubung,
          mati saat semua stik terputus; OLED menampilkan notifikasi singkat.
  v1.3: SSC dibatasi throttle tanpa bypass, perintah raw SSC divalidasi,
        emergency stop menjadi latch (tidak bisa aktif lagi dari SHARE),
        reset E-STOP hanya melalui USB lalu servo harus di-enable manual,
        laporan gagal kirim diperbaiki, dan PS4 disconnect menghentikan output.

  Turunan dari NARAYAN VOLIOFUN INTEGRATED (versi robot beroda).
  Bagian roda/relay/navigasi RSSI DIHAPUS, diganti driver servo humanoid:

  - Wajah OLED 10 ekspresi + reaksi MPU6050
  - Identitas permanen di NVS + protokol @URMK (USB + WiFi TCP 7788 + UDP 7789)
  - Driver RTRobot SSC lewat UART2 (teks ASCII, terbukti jalan di 115200)
  - 1 servo interaksi (default channel 1) dengan batas aman + gerakan (gesture)
  - Ekspresi terhubung ke gerakan servo (senang = melambai, sedih = menunduk, dst)
  - PS4 (Bluepad32): mode AI dan mode MANUAL, menu OPTIONS, STOP darurat (SHARE)

  WIRING
    ESP32 GPIO16 (RX2) <- TX  controller SSC
    ESP32 GPIO17 (TX2) -> RX  controller SSC
    ESP32 GND          -- GND controller SSC   (WAJIB common)
    OLED SDA=21, SCL=22
    MPU6050 SDA=21, SCL=22 (satu bus dengan OLED), VCC 3.3V, AD0 ke GND (0x68)
    DFRobot TEL0157 GNSS: SDA/D-T=21, SCL/C-R=22, GND, VCC; switch posisi I2C
    Buzzer pasif (+) GPIO25, (-) GND
    Daya servo dari TERMINAL BIRU SSC (4.2-7.2V), bukan dari ESP32.
    Pin 5V dan USB-C SSC jangan dipakai bersamaan sebagai sumber daya CPU.

  Library : Adafruit GFX, Adafruit SSD1306, DFRobot_GNSS, Bluepad32 (board package
            esp32_bluepad32). WiFi/Preferences bawaan core.
  Board   : ESP32 DevKit (ESP32 klasik)
  Ukuran  : Tools -> Partition Scheme -> "Huge APP (3MB No OTA/1MB SPIFFS)"
  Tanpa PS4: set ENABLE_PS4 0 (library Bluepad32 tidak diperlukan).

  KEAMANAN (jujur):
  - Perintah yang menggerakkan servo atau mengubah konfigurasi HANYA lewat USB
    dan PS4. Jalur WiFi hanya: info, verifikasi identitas, dan ganti wajah.
  - Link Key bukan secure element; siapa pun dengan akses USB bisa membacanya.
  - SSC TIDAK punya perintah "lepas torsi". Tombol STOP darurat hanya berhenti
    mengirim perintah baru (servo menahan posisi). Untuk memutus tenaga, putuskan
    daya terminal biru.
  - Ini bukan safety controller. Atur batas servo (servolimit) sesuai mekanik.
*/

#define ENABLE_WIFI 1
#define ENABLE_PS4  1

#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <Preferences.h>
#include <time.h>

// Shared NVS storage; opened in loadRobotIdentity() before gpsInit().
Preferences robotPrefs;
#include "DFRobot_GNSS.h"
#include "mbedtls/md.h"
#include "esp_system.h"

#if ENABLE_PS4
  #include <Bluepad32.h>
#endif

#if ENABLE_PS4
extern bool hadController;  // didefinisikan pada bagian callback PS4
#endif

#if ENABLE_WIFI
  #include <WiFi.h>
  #include <WiFiUdp.h>
  #include <lwip/sockets.h>
  #include <errno.h>
#endif

// Forward declarations: Arduino IDE may generate function prototypes before
// the enum definitions below. Fixed underlying types make these declarations valid.
enum Channel : int;
enum RobotMode : int;
enum Expression : int;
enum EmotionPriority : uint8_t;  // diperlukan sebelum prototype otomatis Arduino IDE

// ---------- DISPLAY ----------
#define SCREEN_WIDTH  128
#define SCREEN_HEIGHT 64
#define OLED_RESET    -1
#define OLED_ADDRESS  0x3C
#define OLED_SDA      21
#define OLED_SCL      22
Adafruit_SSD1306 display(SCREEN_WIDTH, SCREEN_HEIGHT, &Wire, OLED_RESET);
bool oledReady = false;

// ---------- INDIKATOR PS4 ----------
// ESP32 DevKit V1 umumnya memakai LED onboard biru pada GPIO2.
// Jika board berbeda, ubah pin ini. Untuk LED eksternal gunakan resistor 220-1k ohm.
#define PS4_LED_PIN 2
#define PS4_LED_ACTIVE HIGH
#define PS4_LED_INACTIVE LOW
bool ps4LedReady = false;
bool ps4IndicatorConnected = false;

void setPs4Indicator(bool connected) {
  ps4IndicatorConnected = connected;
  if (ps4LedReady) digitalWrite(PS4_LED_PIN, connected ? PS4_LED_ACTIVE : PS4_LED_INACTIVE);
}

// ---------- INDIKATOR RGB KONEKSI ----------
// LED RGB 4 kaki: default diasumsikan COMMON CATHODE (kaki common ke GND).
// Jika ternyata COMMON ANODE (common ke 3V3), ubah menjadi 1.
// Setiap jalur R/G/B wajib memakai resistor 220-330 ohm jika LED polos.
#define RGB_LED_R_PIN 18
#define RGB_LED_G_PIN 19
#define RGB_LED_B_PIN 23
#define RGB_COMMON_ANODE 0

bool rgbLedReady = false;
bool rgbLastWifi = false;
bool rgbLastPs4 = false;
bool rgbLastSsc = false;

void rgbWrite(uint8_t pin, bool on) {
  if (!rgbLedReady) return;
#if RGB_COMMON_ANODE
  digitalWrite(pin, on ? LOW : HIGH);
#else
  digitalWrite(pin, on ? HIGH : LOW);
#endif
}

void rgbInit() {
  pinMode(RGB_LED_R_PIN, OUTPUT);
  pinMode(RGB_LED_G_PIN, OUTPUT);
  pinMode(RGB_LED_B_PIN, OUTPUT);
  rgbLedReady = true;
  rgbWrite(RGB_LED_R_PIN, false);
  rgbWrite(RGB_LED_G_PIN, false);
  rgbWrite(RGB_LED_B_PIN, false);
}

// Merah = SSC, hijau = PS4, biru = WiFi. Ketiganya dapat menyala bersamaan.
// Status SSC mengikuti balasan OK aktual, bukan sekadar UART yang aktif.
void rgbUpdate() {
  const bool wifiConnected = wifiIsConnected();
#if ENABLE_PS4
  const bool ps4Connected = hadController;
#else
  const bool ps4Connected = false;
#endif
  const bool sscConnected = (strcmp(sscStatusText(), "LINK OK") == 0);

  if (wifiConnected != rgbLastWifi) {
    rgbLastWifi = wifiConnected;
    rgbWrite(RGB_LED_B_PIN, wifiConnected);
  }
  if (ps4Connected != rgbLastPs4) {
    rgbLastPs4 = ps4Connected;
    rgbWrite(RGB_LED_G_PIN, ps4Connected);
  }
  if (sscConnected != rgbLastSsc) {
    rgbLastSsc = sscConnected;
    rgbWrite(RGB_LED_R_PIN, sscConnected);
  }
}

// ---------- BUZZER ----------
// Gunakan buzzer PASIF pada GPIO25 ke GND. Pin dapat diubah sesuai rangkaian.
#define BUZZER_PIN 25
bool buzzerReady = false;
bool buzzerTalking = false;
uint8_t buzzerStep = 0;
unsigned long buzzerNext = 0;
const uint16_t TALK_NOTES[] = {880, 1175, 988, 784, 1047};
const uint16_t TALK_DURATIONS[] = {90, 100, 90, 130, 180};
const uint8_t TALK_NOTE_COUNT = sizeof(TALK_NOTES) / sizeof(TALK_NOTES[0]);

void buzzerBeep(uint16_t frequency = 1000, uint16_t duration = 100) {
  if (!buzzerReady) return;
  buzzerTalking = false;
  tone(BUZZER_PIN, frequency, duration);
}

void buzzerStartTalk() {
  if (!buzzerReady) return;
  buzzerTalking = true;
  buzzerStep = 0;
  buzzerNext = 0;
}

void buzzerUpdate() {
  if (!buzzerTalking || !buzzerReady) return;
  unsigned long now = millis();
  if (now < buzzerNext) return;
  if (buzzerStep >= TALK_NOTE_COUNT) {
    noTone(BUZZER_PIN);
    buzzerTalking = false;
    return;
  }
  tone(BUZZER_PIN, TALK_NOTES[buzzerStep], TALK_DURATIONS[buzzerStep]);
  buzzerNext = now + TALK_DURATIONS[buzzerStep] + 35;
  buzzerStep++;
}


// ---------- DFRobot TEL0157 GNSS (Quectel L76K, I2C) ----------
#define GNSS_I2C_ADDRESS GNSS_DEVICE_ADDR  // DFRobot library default: 0x20
#define GNSS_UPDATE_MS 1000
#define GNSS_MAX_LOCATIONS 8
#define GNSS_DEFAULT_LOCK_RADIUS_M 30.0f
DFRobot_GNSS_I2C gnss(&Wire, GNSS_I2C_ADDRESS);
bool gnssReady = false;
bool gnssDataValid = false;
bool gnssLockEnabled = false;
bool gnssOutsideAlerted = false;
uint8_t gnssSatellites = 0;
uint8_t gnssConstellationMode = 0;
double gnssLatitude = 0.0, gnssLongitude = 0.0, gnssAltitude = 0.0;
double gnssSpeedKmh = 0.0, gnssCourse = 0.0;
unsigned long gnssLastRead = 0;
float gnssLockRadiusM = GNSS_DEFAULT_LOCK_RADIUS_M;
double gnssLockLat = 0.0, gnssLockLon = 0.0;
String gnssLastEvent = "NORMAL";

struct GpsSavedLocation { String name; double lat; double lon; };
GpsSavedLocation gpsLocations[GNSS_MAX_LOCATIONS];
uint8_t gpsLocationCount = 0;

bool gpsCoordinateValid(double lat, double lon) {
  return isfinite(lat) && isfinite(lon) && fabs(lat) <= 90.0 && fabs(lon) <= 180.0 &&
         (fabs(lat) > 0.000001 || fabs(lon) > 0.000001);
}

void gpsLoadMemory() {
  gpsLocationCount = (uint8_t)constrain((int)robotPrefs.getUChar("gps_count", 0), 0, GNSS_MAX_LOCATIONS);
  for (uint8_t i = 0; i < GNSS_MAX_LOCATIONS; i++) {
    String nk = "gps_n" + String(i), lk = "gps_l" + String(i), ok = "gps_o" + String(i);
    gpsLocations[i].name = robotPrefs.getString(nk.c_str(), "");
    gpsLocations[i].lat = robotPrefs.getDouble(lk.c_str(), 0.0);
    gpsLocations[i].lon = robotPrefs.getDouble(ok.c_str(), 0.0);
    if (i >= gpsLocationCount) gpsLocations[i].name = "";
  }
  gnssLockEnabled = robotPrefs.getBool("gps_lock", false);
  gnssLockLat = robotPrefs.getDouble("gps_locklat", 0.0);
  gnssLockLon = robotPrefs.getDouble("gps_locklon", 0.0);
  gnssLockRadiusM = robotPrefs.getFloat("gps_radius", GNSS_DEFAULT_LOCK_RADIUS_M);
  if (gnssLockRadiusM < 5.0f || gnssLockRadiusM > 1000.0f) gnssLockRadiusM = GNSS_DEFAULT_LOCK_RADIUS_M;
}

void gpsInit() {
  // Wire.begin() sudah dipanggil sebelum fungsi ini; GNSS berbagi bus I2C OLED + MPU6050.
  if (!gnss.begin()) {
    Serial.println("GNSS TEL0157 TIDAK TERDETEKSI pada I2C 0x20; cek switch I2C/kabel.");
    return;
  }
  gnss.enablePower();
  gnss.setGnss(eGPS_BeiDou_GLONASS);
  gnss.setRgbOn();
  gnssReady = true;
  gpsLoadMemory();
  Serial.println("GNSS TEL0157 READY (I2C 0x20, GPS+BeiDou+GLONASS)");
}

void gpsUpdate() {
  if (!gnssReady || millis() - gnssLastRead < GNSS_UPDATE_MS) return;
  gnssLastRead = millis();
  sLonLat_t lat = gnss.getLat();
  sLonLat_t lon = gnss.getLon();
  gnssSatellites = gnss.getNumSatUsed();
  gnssAltitude = gnss.getAlt();
  gnssSpeedKmh = gnss.getSog() * 1.852; // library returns knots
  gnssCourse = gnss.getCog();
  gnssConstellationMode = gnss.getGnssMode();
  gnssLatitude = lat.latitudeDegree;
  gnssLongitude = lon.lonitudeDegree;
  gnssDataValid = gnssSatellites >= 4 && gpsCoordinateValid(gnssLatitude, gnssLongitude);

  if (gnssLockEnabled && gnssDataValid) {
    double dLat = radians(gnssLatitude - gnssLockLat);
    double dLon = radians(gnssLongitude - gnssLockLon);
    double a = sin(dLat/2)*sin(dLat/2) + cos(radians(gnssLockLat))*cos(radians(gnssLatitude))*sin(dLon/2)*sin(dLon/2);
    double distanceM = 6371000.0 * 2.0 * atan2(sqrt(a), sqrt(1.0-a));
    if (distanceM > gnssLockRadiusM) {
      gnssLastEvent = "DI LUAR AREA";
      if (!gnssOutsideAlerted) {
        gnssOutsideAlerted = true;
        buzzerBeep(950, 250);
        Serial.printf("GPS ALERT: DI LUAR AREA (%.1f m, radius %.1f m)\n", distanceM, gnssLockRadiusM);
      }
    } else {
      gnssLastEvent = "DALAM AREA";
      gnssOutsideAlerted = false;
    }
  } else if (!gnssDataValid) {
    gnssLastEvent = "DATA BELUM VALID";
  } else {
    gnssLastEvent = "LOCK NONAKTIF";
  }
}

double gpsDistanceMeters(double lat1, double lon1, double lat2, double lon2) {
  double dLat = radians(lat2-lat1), dLon = radians(lon2-lon1);
  double a = sin(dLat/2)*sin(dLat/2) + cos(radians(lat1))*cos(radians(lat2))*sin(dLon/2)*sin(dLon/2);
  return 6371000.0 * 2.0 * atan2(sqrt(a), sqrt(1.0-a));
}

bool gpsSaveLocation(const String& rawName, Print* reply) {
  String name = rawName; name.trim();
  if (!gnssReady || !gnssDataValid) { reply->println("GPS SAVE GAGAL: koordinat belum valid (perlu >=4 satelit dan koordinat valid)."); return false; }
  if (name.length() == 0) name = "TITIK";
  if (name.length() > 14) name = name.substring(0,14);
  int slot = -1;
  for (uint8_t i=0; i<gpsLocationCount; i++) if (gpsLocations[i].name.equalsIgnoreCase(name)) { slot=i; break; }
  if (slot < 0) { if (gpsLocationCount >= GNSS_MAX_LOCATIONS) { reply->println("MEMORI PENUH: maksimum 8 lokasi."); return false; } slot = gpsLocationCount++; }
  gpsLocations[slot].name = name;
  gpsLocations[slot].lat = gnssLatitude;
  gpsLocations[slot].lon = gnssLongitude;
  String nk="gps_n"+String(slot), lk="gps_l"+String(slot), ok="gps_o"+String(slot);
  robotPrefs.putString(nk.c_str(), name);
  robotPrefs.putDouble(lk.c_str(), gnssLatitude);
  robotPrefs.putDouble(ok.c_str(), gnssLongitude);
  robotPrefs.putUChar("gps_count", gpsLocationCount);
  reply->print("LOKASI TERSIMPAN: "); reply->print(name); reply->print(" | ");
  reply->print(gnssLatitude,6); reply->print(", "); reply->println(gnssLongitude,6);
  return true;
}

void gpsPrintStatus(Print* outp) {
  outp->println("========== GNSS TEL0157 ==========");
  outp->print("Status       : "); outp->println(gnssReady ? (gnssDataValid ? "DATA VALID (indikasi satelit >=4)" : "MENUNGGU DATA VALID") : "TIDAK TERDETEKSI");
  if (gnssReady) {
    outp->print("Latitude     : "); outp->println(gnssLatitude,6);
    outp->print("Longitude    : "); outp->println(gnssLongitude,6);
    outp->print("Satelit dipakai: "); outp->println(gnssSatellites);
    outp->print("Altitude     : "); outp->print(gnssAltitude,2); outp->println(" m");
    outp->print("Speed        : "); outp->print(gnssSpeedKmh,2); outp->println(" km/h");
    outp->print("Course       : "); outp->print(gnssCourse,2); outp->println(" deg");
    outp->print("Constellation: "); outp->println(gnssConstellationMode);
    outp->print("Location Lock: "); outp->println(gnssLockEnabled ? "ON" : "OFF");
    if (gnssLockEnabled) { outp->print("Radius       : "); outp->print(gnssLockRadiusM,1); outp->println(" m"); }
  }
  outp->println("==================================");
}

void gpsPrintLocations(Print* outp) {
  outp->println("===== LOKASI TERSIMPAN =====");
  if (!gpsLocationCount) outp->println("Belum ada lokasi.");
  for (uint8_t i=0; i<gpsLocationCount; i++) {
    outp->print(i+1); outp->print(". "); outp->print(gpsLocations[i].name); outp->print(" : ");
    outp->print(gpsLocations[i].lat,6); outp->print(", "); outp->println(gpsLocations[i].lon,6);
  }
  outp->println("============================");
}

bool gpsSetLock(float radiusM, Print* reply) {
  if (!gnssDataValid) { reply->println("GPS LOCK GAGAL: data lokasi belum valid."); return false; }
  if (radiusM < 5.0f || radiusM > 1000.0f) { reply->println("Radius harus 5 sampai 1000 meter."); return false; }
  gnssLockLat = gnssLatitude; gnssLockLon = gnssLongitude; gnssLockRadiusM = radiusM;
  gnssLockEnabled = true; gnssOutsideAlerted = false;
  robotPrefs.putDouble("gps_locklat", gnssLockLat);
  robotPrefs.putDouble("gps_locklon", gnssLockLon);
  robotPrefs.putFloat("gps_radius", gnssLockRadiusM);
  robotPrefs.putBool("gps_lock", true);
  reply->print("LOCATION LOCK AKTIF. Radius "); reply->print(radiusM,1); reply->println(" meter.");
  return true;
}

void gpsUnlock(Print* reply) {
  gnssLockEnabled = false; gnssOutsideAlerted = false;
  robotPrefs.putBool("gps_lock", false);
  reply->println("LOCATION LOCK DIMATIKAN.");
}

// ---------- SSC (RTRobot Servo Controller) ----------
#define SSC_RX_PIN 16     // ke TX controller
#define SSC_TX_PIN 17     // ke RX controller
#define SSC_DEFAULT_BAUD 115200
#define SSC_MIN_INTERVAL_MS 40   // jeda minimal antar perintah

// ---------- IDENTITAS ----------
const char* DEFAULT_ROBOT_NAME = "Jaka";
const char* FIRMWARE        = "HUMANOID v1.8.2 RGB";
const char* PREF_NAMESPACE  = "narayan_h";
const char* DEFAULT_PROFILE = "humanoid";
const int   URMK_PROTO      = 1;

String robotName = DEFAULT_ROBOT_NAME;
String robotId = "";
String deviceProfile = DEFAULT_PROFILE;
String linkKeyHex = "";
uint8_t linkKey[16];
bool savedAutoIdle = true;

// ---------- JALUR KOMUNIKASI ----------
enum Channel : int { CH_USB, CH_WIFI };
const unsigned int LINE_MAX_LEN = 480;
const uint16_t TCP_PORT = 7788;
const uint16_t UDP_PORT = 7789;

Print* out = &Serial;
Channel currentChannel = CH_USB;
String usbBuffer = "";

#if ENABLE_WIFI
WiFiServer tcpServer(TCP_PORT);
WiFiClient tcpClient;
WiFiUDP udp;
String tcpBuffer = "";
String wifiSsid = "";
String wifiPass = "";
bool wifiConfigured = false;
bool serversStarted = false;
unsigned long lastWifiTry = 0;
#endif

// ---------- MODE ROBOT ----------
// (enum harus dideklarasikan SEBELUM fungsi pertama agar prototipe otomatis Arduino IDE valid)
enum RobotMode : int { MODE_AI, MODE_MANUAL };
RobotMode robotMode = MODE_AI;

// ---------- EKSPRESI ----------
enum Expression : int { NORMAL, THINKING, SORRY, BLINK, SLEEPY, HAPPY, SURPRISED, SLEEP, THANKS, ANGRY };
const char* EXPRESSION_NAMES[] = {"normal", "mikir", "maaf", "kedip", "ngantuk", "senang", "kaget", "tidur", "makasih", "marah"};
const uint8_t EXPRESSION_COUNT = sizeof(EXPRESSION_NAMES) / sizeof(EXPRESSION_NAMES[0]);
Expression currentExpression = NORMAL;

// ---------- PERSONALITY ENGINE v1.0 ----------
// Tanpa sensor sentuh: interaksi fisik hanya bisa diperkirakan dari MPU6050.
// Tombol X pada PS4 berfungsi sebagai simulasi sapaan/sentuhan positif.
bool personalityEnabled = true;
unsigned long personalityLastActivity = 0;
unsigned long personalityMoodUntil = 0;
unsigned long personalityShakeWindow = 0;
uint8_t personalityShakeCount = 0;
bool personalityShakeWasHigh = false;
const unsigned long PERSONALITY_BORED_MS  = 45000UL;
const unsigned long PERSONALITY_SLEEPY_MS = 90000UL;
const unsigned long PERSONALITY_SLEEP_MS  = 180000UL;
const unsigned long PERSONALITY_SHAKE_WINDOW_MS = 10000UL;
const unsigned long PERSONALITY_ANGRY_MS = 7000UL;

// ---------- EMOTION & PERSONALITY ENGINE v1.8.1 ----------
enum EmotionPriority : uint8_t { EMO_NONE=0, EMO_CONNECTIVITY=1, EMO_DEVICE=2, EMO_INTERACTION=3, EMO_MOTION=4, EMO_SAFETY=5 };
Expression emotionBaseExpression = NORMAL;
Expression emotionEventExpression = NORMAL;
EmotionPriority emotionPriority = EMO_NONE;
unsigned long emotionUntil = 0;
bool emotionOverrideActive = false;
bool emotionGpsFixSeen = false;
#if ENABLE_WIFI
bool emotionWifiStateKnown = false;
bool emotionWifiWasConnected = false;
#endif


bool autoIdle = true;
bool blinking = false;
int gazeX = 0, gazeY = 0;
int thinkFrame = 0;
unsigned long lastBlink = 0, blinkStart = 0, nextBlink = 3000;
unsigned long moodStart = 0, lastGaze = 0, gazeHoldUntil = 0;
unsigned long lastAuth = 0, lastDisplay = 0;

char msgText[22] = "";
unsigned long msgUntil = 0;
void setMsg(const char* s) {
  strncpy(msgText, s, sizeof(msgText) - 1);
  msgText[sizeof(msgText) - 1] = 0;
  msgUntil = millis() + 1800;
}

void emotionPost(Expression e, EmotionPriority priority, unsigned long durationMs, const char* message) {
  const unsigned long now = millis();
  if (emotionOverrideActive && now < emotionUntil && priority < emotionPriority) return;
  if (!emotionOverrideActive || now >= emotionUntil) emotionBaseExpression = currentExpression;
  emotionEventExpression = e;
  emotionPriority = priority;
  emotionUntil = now + durationMs;
  emotionOverrideActive = true;
  currentExpression = e;
  moodStart = now;
  if (message && message[0]) setMsg(message);
}

void emotionUpdate() {
  if (!emotionOverrideActive) return;
  if (millis() < emotionUntil) {
    currentExpression = emotionEventExpression;
    return;
  }
  emotionOverrideActive = false;
  emotionPriority = EMO_NONE;
  currentExpression = emotionBaseExpression;
  moodStart = millis();
}

void emotionGpsUpdate() {
  if (gnssDataValid && !emotionGpsFixSeen) {
    emotionGpsFixSeen = true;
    emotionPost(THINKING, EMO_DEVICE, 3500UL, "GPS MENEMUKAN LOKASI");
  } else if (!gnssDataValid) {
    emotionGpsFixSeen = false;
  }
}

// ---------- JAM WIB + JADWAL NOTIFIKASI + WAKTU SHOLAT ----------
// Jam disinkronkan dari NTP ketika Wi-Fi tersambung. Zona waktu default WIB (UTC+7).
// Waktu sholat dihitung lokal dari koordinat GNSS dengan pendekatan astronomi:
// Fajr -20°, Isha -18°, Asr Syafi'i (faktor bayangan 1), sunset -0.833°.
bool clockNtpStarted = false;
bool clockValid = false;
bool hourlyNotifyEnabled = true;
bool prayerNotifyEnabled = true;
int lastClockDayKey = -1;
int lastHourlyKey = -1;
uint8_t prayerNotifiedMask = 0;
struct PrayerTimes { int fajr, dhuhr, asr, maghrib, isha; bool valid; } todayPrayer = {0,0,0,0,0,false};
unsigned long lastPrayerCalc = 0;

void clockStartNtp() {
#if ENABLE_WIFI
  if (clockNtpStarted) return;
  setenv("TZ", "WIB-7", 1);
  tzset();
  configTime(0, 0, "pool.ntp.org", "time.google.com", "time.cloudflare.com");
  clockNtpStarted = true;
  Serial.println("NTP: sinkronisasi dimulai (WIB / UTC+7)");
#endif
}

bool getLocalClock(struct tm &ti) {
  time_t now = time(nullptr);
  if (now < 1700000000) { clockValid = false; return false; }
  localtime_r(&now, &ti);
  clockValid = true;
  return true;
}

int wrapMinutes(double v) {
  int n = (int)lround(v);
  while (n < 0) n += 1440;
  while (n >= 1440) n -= 1440;
  return n;
}

double julianDay(int year, int month, int day) {
  if (month <= 2) { year--; month += 12; }
  int A = year / 100;
  int B = 2 - A + A / 4;
  return floor(365.25 * (year + 4716)) + floor(30.6001 * (month + 1)) + day + B - 1524.5;
}

// Equation of time (menit) dan deklinasi matahari (radian).
void solarPositionTerms(int year, int month, int day, double &eqMinutes, double &declRad) {
  double T = (julianDay(year, month, day) - 2451545.0) / 36525.0;
  double L0 = fmod(280.46646 + T * (36000.76983 + 0.0003032*T), 360.0);
  double M = 357.52911 + T * (35999.05029 - 0.0001537*T);
  double Mr = radians(M);
  double e = 0.016708634 - T * (0.000042037 + 0.0000001267*T);
  double C = sin(Mr)*(1.914602 - T*(0.004817 + 0.000014*T)) + sin(2*Mr)*(0.019993 - 0.000101*T) + sin(3*Mr)*0.000289;
  double omega = 125.04 - 1934.136*T;
  double lambda = radians(L0 + C - 0.00569 - 0.00478*sin(radians(omega)));
  double epsilon0 = 23.0 + (26.0 + (21.448 - T*(46.815 + T*(0.00059 - T*0.001813)))/60.0)/60.0;
  double epsilon = radians(epsilon0 + 0.00256*cos(radians(omega)));
  declRad = asin(sin(epsilon)*sin(lambda));
  double y = tan(epsilon/2.0); y *= y;
  double L0r = radians(L0);
  double eq = y*sin(2*L0r) - 2*e*sin(Mr) + 4*e*y*sin(Mr)*cos(2*L0r) - 0.5*y*y*sin(4*L0r) - 1.25*e*e*sin(2*Mr);
  eqMinutes = 4.0 * degrees(eq);
}

double solarHourAngle(double altitudeDeg, double latRad, double declRad) {
  double alt = radians(altitudeDeg);
  double den = cos(latRad)*cos(declRad);
  if (fabs(den) < 1e-9) return NAN;
  double c = (sin(alt) - sin(latRad)*sin(declRad)) / den;
  if (c < -1.0 || c > 1.0) return NAN;
  return degrees(acos(c));
}

// Mengisi variabel global todayPrayer dan mengembalikan status berhasil.
// Return type dibuat bool agar prototype otomatis Arduino IDE tidak perlu
// mengenali tipe struct khusus sebelum deklarasinya.
bool calculatePrayerTimes(int year, int month, int day, double lat, double lon) {
  todayPrayer.valid = false;
  if (!gpsCoordinateValid(lat, lon)) return false;
  double eq, dec;
  solarPositionTerms(year, month, day, eq, dec);
  double latR = radians(lat);
  const double tz = 7.0; // WIB
  double noon = 720.0 - 4.0*lon + tz*60.0 - eq;
  double fajrH = solarHourAngle(-20.0, latR, dec);
  double riseH = solarHourAngle(-0.833, latR, dec);
  double setH  = riseH;
  double ishaH = solarHourAngle(-18.0, latR, dec);
  double asrAlt = degrees(atan(1.0 / (1.0 + tan(fabs(latR-dec)))));
  double asrH = solarHourAngle(asrAlt, latR, dec);
  if (!isfinite(fajrH) || !isfinite(riseH) || !isfinite(ishaH) || !isfinite(asrH)) return false;
  todayPrayer.fajr = wrapMinutes(noon - 4.0*fajrH);
  todayPrayer.dhuhr = wrapMinutes(noon + 2.0); // zawal buffer 2 menit
  todayPrayer.asr = wrapMinutes(noon + 4.0*asrH);
  todayPrayer.maghrib = wrapMinutes(noon + 4.0*setH);
  todayPrayer.isha = wrapMinutes(noon + 4.0*ishaH);
  todayPrayer.valid = true;
  return true;
}

String formatPrayerMinute(int minute) {
  if (minute < 0 || minute >= 1440) return "--:--";
  char b[6]; snprintf(b, sizeof(b), "%02d:%02d", minute/60, minute%60);
  return String(b);
}

void prayerRefresh(const struct tm &ti) {
  if (!gnssDataValid) { todayPrayer.valid = false; return; }
  if (millis() - lastPrayerCalc < 60000UL && todayPrayer.valid) return;
  lastPrayerCalc = millis();
  calculatePrayerTimes(ti.tm_year+1900, ti.tm_mon+1, ti.tm_mday, gnssLatitude, gnssLongitude);
}

void clockPrayerUpdate() {
  struct tm ti;
  if (!getLocalClock(ti)) return;
  if (ti.tm_yday != lastClockDayKey) {
    lastClockDayKey = ti.tm_yday;
    prayerNotifiedMask = 0;
    lastHourlyKey = -1;
    lastPrayerCalc = 0;
  }
  prayerRefresh(ti);
  int minuteNow = ti.tm_hour*60 + ti.tm_min;
  bool prayerFired = false;
  if (prayerNotifyEnabled && todayPrayer.valid && ti.tm_sec < 8) {
    const int mins[5] = {todayPrayer.fajr,todayPrayer.dhuhr,todayPrayer.asr,todayPrayer.maghrib,todayPrayer.isha};
    const char* names[5] = {"SUBUH", "DZUHUR", "ASHAR", "MAGHRIB", "ISYA"};
    for (int i=0; i<5; i++) {
      uint8_t bit = (uint8_t)(1U<<i);
      if (minuteNow == mins[i] && !(prayerNotifiedMask & bit)) {
        prayerNotifiedMask |= bit;
        prayerFired = true;
        currentExpression = THANKS;
        moodStart = millis();
        setMsg(names[i]);
        buzzerBeep(1100, 180);
        Serial.print("NOTIF WAKTU SHOLAT: "); Serial.println(names[i]);
      }
    }
  }
  // Pengingat jam pilihan: 09:00, 12:00, 15:00, 18:00, 21:00.
  const uint8_t notifyHours[] = {9,12,15,18,21};
  if (hourlyNotifyEnabled && ti.tm_min == 0 && ti.tm_sec < 8 && !prayerFired) {
    int key = (ti.tm_yday*24) + ti.tm_hour;
    bool selected = false;
    for (uint8_t i=0; i<sizeof(notifyHours); i++) if (ti.tm_hour == notifyHours[i]) selected = true;
    if (selected && key != lastHourlyKey) {
      lastHourlyKey = key;
      char msg[22]; snprintf(msg, sizeof(msg), "SEKARANG %02d:00 WIB", ti.tm_hour);
      setMsg(msg);
      buzzerBeep(1500, 100);
      Serial.print("NOTIF JAM: "); Serial.println(msg);
    }
  }
}

String clockText() {
  struct tm ti;
  if (!getLocalClock(ti)) return "BELUM SYNC";
  char b[16]; snprintf(b, sizeof(b), "%02d:%02d:%02d", ti.tm_hour, ti.tm_min, ti.tm_sec);
  return String(b);
}


// ---------- MODE ROBOT ----------
const char* modeName() { return robotMode == MODE_AI ? "AI" : "MANUAL"; }

// ==========================================
// STATE SERVO / SSC
// ==========================================
uint32_t sscBaud = SSC_DEFAULT_BAUD;
int svCh  = 1;        // channel SSC 1..32
int svMin = 1000;     // batas aman (default sempit; lebarkan dengan servolimit)
int svMax = 2000;
int svCtr = 1500;
int svPos = 1500;     // perintah terakhir yang dikirim
bool servoEnabled = true;
bool emergencyStopLatched = false;  // latch E-STOP; hanya reset eksplisit via USB
bool autoGesture = true;

unsigned long lastSscSend = 0, lastSscOk = 0;
uint32_t sscSent = 0, sscOkCount = 0;
char sscPrev = 0;
bool imuCalibrating = false;   // true saat kalibrasi gyro: servo ditahan diam

// ==========================================
// UTILITAS
// ==========================================
String jsonEscape(const String& s) {
  String o = "";
  for (unsigned int i = 0; i < s.length(); i++) {
    char c = s[i];
    if (c == '"' || c == '\\') { o += '\\'; o += c; }
    else if ((uint8_t)c >= 32 && (uint8_t)c < 127) { o += c; }
  }
  return o;
}

String bytesToHex(const uint8_t* data, size_t len) {
  const char* h = "0123456789abcdef";
  String s = "";
  for (size_t i = 0; i < len; i++) { s += h[data[i] >> 4]; s += h[data[i] & 0x0F]; }
  return s;
}

int hexVal(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

bool hexToBytes(const String& hex, uint8_t* outBuf, size_t len) {
  if (hex.length() != len * 2) return false;
  for (size_t i = 0; i < len; i++) {
    int hi = hexVal(hex[i * 2]), lo = hexVal(hex[i * 2 + 1]);
    if (hi < 0 || lo < 0) return false;
    outBuf[i] = (uint8_t)((hi << 4) | lo);
  }
  return true;
}

bool isHexString(const String& s) {
  if (s.length() == 0) return false;
  for (unsigned int i = 0; i < s.length(); i++) if (hexVal(s[i]) < 0) return false;
  return true;
}

bool hmacSha256(const uint8_t* key, size_t keyLen, const uint8_t* msg, size_t msgLen, uint8_t result[32]) {
  const mbedtls_md_info_t* info = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
  if (info == NULL) return false;
  return mbedtls_md_hmac(info, key, keyLen, msg, msgLen, result) == 0;
}

const char* channelName(int ch) { return ch == CH_USB ? "usb" : "wifi"; }

// ==========================================
// DRIVER SSC
// ==========================================
void sscBegin() {
  Serial2.end();
  Serial2.begin(sscBaud, SERIAL_8N1, SSC_RX_PIN, SSC_TX_PIN);
}

// Kirim satu servo. T = durasi gerak (ms) 100..9999. Posisi dibatasi svMin..svMax.
bool sscMove(int pos, int timeMs) {
  if (!servoEnabled || emergencyStopLatched) return false;
  if (imuCalibrating) return false;   // getaran servo merusak kalibrasi
  if (millis() - lastSscSend < SSC_MIN_INTERVAL_MS) return false;
  pos = constrain(pos, svMin, svMax);
  timeMs = constrain(timeMs, 100, 9999);
  Serial2.print("#"); Serial2.print(svCh);
  Serial2.print("P"); Serial2.print(pos);
  Serial2.print("T"); Serial2.print(timeMs);
  Serial2.print("\r\n");
  svPos = pos;
  sscSent++;
  lastSscSend = millis();
  return true;
}

// Validasi paket multi-servo SSC: #channelPpositionTduration berulang.
// Setiap posisi dibatasi svMin..svMax; format mentah lain ditolak.
bool isSafeSscBatch(const String& cmd) {
  if (cmd.length() == 0 || cmd.length() > 440) return false;
  int i = 0, count = 0;
  while (i < (int)cmd.length()) {
    if (cmd[i++] != '#') return false;
    int start = i;
    while (i < (int)cmd.length() && isDigit(cmd[i])) i++;
    if (i == start || i >= (int)cmd.length()) return false;
    int ch = cmd.substring(start, i).toInt();
    if (ch < 1 || ch > 32 || cmd[i++] != 'P') return false;
    start = i;
    while (i < (int)cmd.length() && isDigit(cmd[i])) i++;
    if (i == start || i >= (int)cmd.length()) return false;
    int pos = cmd.substring(start, i).toInt();
    if (pos < svMin || pos > svMax || cmd[i++] != 'T') return false;
    start = i;
    while (i < (int)cmd.length() && isDigit(cmd[i])) i++;
    if (i == start) return false;
    int duration = cmd.substring(start, i).toInt();
    if (duration < 100 || duration > 9999) return false;
    count++;
  }
  return count > 0;
}

bool sscSendBatch(const String& cmd) {
  if (!servoEnabled || emergencyStopLatched || imuCalibrating) return false;
  if (!isSafeSscBatch(cmd)) return false;
  if (millis() - lastSscSend < SSC_MIN_INTERVAL_MS) return false;
  Serial2.print(cmd); Serial2.print("\r\n");
  sscSent++;
  lastSscSend = millis();
  return true;
}

// Baca balasan "OK" dari controller (bisa tanpa newline).
void sscPoll() {
  while (Serial2.available()) {
    char c = (char)Serial2.read();
    if (sscPrev == 'O' && c == 'K') { sscOkCount++; lastSscOk = millis(); }
    sscPrev = c;
  }
}

const char* sscStatusText() {
  if (sscSent == 0) return "IDLE";
  if (sscOkCount == 0) return "NO REPLY";
  if (lastSscSend > lastSscOk && lastSscSend - lastSscOk > 1500) return "NO REPLY";
  return "LINK OK";
}

// ==========================================
// GERAKAN (GESTURE) NON-BLOCKING
// delta = selisih dari posisi tengah (us), ms = durasi gerak
// ==========================================
struct GStep { int16_t delta; uint16_t ms; };
struct Gesture { const char* name; const GStep* steps; uint8_t n; };

const GStep G_WAVE[]    = {{300,350},{-300,350},{300,350},{-300,350},{0,400}};
const GStep G_NOD[]     = {{200,300},{-100,300},{200,300},{0,300}};
const GStep G_SHAKE[]   = {{250,200},{-250,200},{250,200},{-250,200},{0,250}};
const GStep G_SWEEP[]   = {{-400,800},{400,1600},{0,800}};
const GStep G_PEEK[]    = {{180,600},{180,900},{0,600}};
const GStep G_DROOP[]   = {{-300,900},{-300,1500},{0,900}};
const GStep G_THINKG[]  = {{120,700},{-120,700},{0,500}};
const GStep G_IDLE[]    = {{70,500},{-70,500},{0,500}};

const Gesture GESTURES[] = {
  {"wave",  G_WAVE,   sizeof(G_WAVE)   / sizeof(GStep)},
  {"nod",   G_NOD,    sizeof(G_NOD)    / sizeof(GStep)},
  {"shake", G_SHAKE,  sizeof(G_SHAKE)  / sizeof(GStep)},
  {"sweep", G_SWEEP,  sizeof(G_SWEEP)  / sizeof(GStep)},
  {"peek",  G_PEEK,   sizeof(G_PEEK)   / sizeof(GStep)},
  {"droop", G_DROOP,  sizeof(G_DROOP)  / sizeof(GStep)},
  {"think", G_THINKG, sizeof(G_THINKG) / sizeof(GStep)},
  {"idle",  G_IDLE,   sizeof(G_IDLE)   / sizeof(GStep)},
};
const int GESTURE_COUNT = sizeof(GESTURES) / sizeof(Gesture);
const int GESTURE_MENU_COUNT = 7;       // "idle" tidak ditampilkan di menu
const char* gestureMenuItems[] = {"wave", "nod", "shake", "sweep", "peek", "droop", "think"};

// ekspresi -> gerakan (-1 = kembali ke tengah)
const int8_t EXPR_GESTURE[] = {-1, 6, 5, -1, 5, 0, 4, 5, 0, 2};

int gestIdx = -1;
uint8_t gestStep = 0;
unsigned long gestNext = 0;
unsigned long nextIdleMove = 15000;

bool gestureBusy() { return gestIdx >= 0; }
void stopGesture() { gestIdx = -1; }

int findGesture(const String& name) {
  for (int i = 0; i < GESTURE_COUNT; i++) if (name == GESTURES[i].name) return i;
  return -1;
}

void startGesture(int idx) {
  if (!servoEnabled || idx < 0 || idx >= GESTURE_COUNT) return;
  gestIdx = idx;
  gestStep = 0;
  gestNext = 0;
}

void updateGesture() {
  if (gestIdx < 0) return;
  unsigned long now = millis();
  if (now < gestNext) return;
  const Gesture& g = GESTURES[gestIdx];
  if (gestStep >= g.n) { gestIdx = -1; return; }
  const GStep& s = g.steps[gestStep];
  if (!sscMove(svCtr + s.delta, s.ms)) {
    if (!servoEnabled) gestIdx = -1;
    return;                              // coba lagi di putaran berikutnya
  }
  gestNext = now + s.ms + 40;
  gestStep++;
}

// ==========================================
// IMU MPU6050 + KALIBRASI GYRO
// Range: accel +-8g (4096 LSB/g), gyro +-500 dps (65.5 LSB/dps)
// ==========================================
#define MPU_ADDR 0x68
const float IMU_GYRO_SCALE = 65.5;
const float IMU_ACC_SCALE  = 4096.0;
const int   IMU_CAL_SAMPLES = 1000;
const unsigned long IMU_CAL_SETTLE_MS  = 2000;    // jeda agar robot benar-benar diam
const unsigned long IMU_CAL_TIMEOUT_MS = 20000;   // batal bila sensor tidak merespons

bool imuReady = false;
float gyroOffX = 0, gyroOffY = 0, gyroOffZ = 0;   // deg/s (disimpan di NVS)

int imuCalCount = 0;
long imuCalSumX = 0, imuCalSumY = 0, imuCalSumZ = 0;
unsigned long imuCalStart = 0, imuCalLast = 0;

float imuPitch = 0.0f, imuRoll = 0.0f;
float imuGx = 0.0f, imuGy = 0.0f, imuGz = 0.0f;
float imuMotionMagnitude = 0.0f;
float imuAccelMagnitude = 1.0f;
const char* imuOrientationText = "TEGAK";
const char* imuActivityText = "DIAM";
unsigned long imuLastUpdate = 0, imuLastEvent = 0;
unsigned long imuFreeFallStart = 0, imuFallArmedUntil = 0;
bool imuFreeFallDetected = false;
const float IMU_TILT_TRIGGER_DEG = 25.0f;
const float IMU_SHAKE_TRIGGER_DPS = 180.0f;
const float IMU_IMPACT_TRIGGER_G = 2.50f;       // ambang awal, perlu diuji pada rangka robot
const float IMU_FREEFALL_TRIGGER_G = 0.35f;     // indikasi jatuh bebas, bukan diagnosis pasti
const unsigned long IMU_FREEFALL_MIN_MS = 120;
const unsigned long IMU_FALL_WINDOW_MS = 1800;
const unsigned long IMU_EVENT_COOLDOWN_MS = 2200;
const char* imuEventText = "NORMAL";

bool imuWrite(byte reg, byte val) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(reg);
  Wire.write(val);
  return Wire.endTransmission() == 0;
}

// Burst 14 byte dari 0x3B: r[0..2]=accel XYZ, r[3]=suhu, r[4..6]=gyro XYZ
bool imuReadRaw(int16_t r[7]) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x3B);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((uint8_t)MPU_ADDR, (uint8_t)14) != 14) return false;
  for (int i = 0; i < 7; i++) {
    uint8_t hi = Wire.read();
    uint8_t lo = Wire.read();
    r[i] = (int16_t)((hi << 8) | lo);
  }
  return true;
}

void imuBegin() {
  imuReady = imuWrite(0x6B, 0x00);   // bangunkan dari sleep
  if (!imuReady) return;
  imuWrite(0x1C, 0x10);              // accel +-8g
  imuWrite(0x1B, 0x08);              // gyro  +-500 dps
  delay(100);
}

void imuLoadOffsets() {
  gyroOffX = robotPrefs.getFloat("gyro_ox", 0);
  gyroOffY = robotPrefs.getFloat("gyro_oy", 0);
  gyroOffZ = robotPrefs.getFloat("gyro_oz", 0);
}

void imuSaveOffsets() {
  robotPrefs.putFloat("gyro_ox", gyroOffX);
  robotPrefs.putFloat("gyro_oy", gyroOffY);
  robotPrefs.putFloat("gyro_oz", gyroOffZ);
}

void imuStartCal() {
  stopGesture();
  imuCalibrating = true;
  imuCalCount = 0;
  imuCalSumX = imuCalSumY = imuCalSumZ = 0;
  imuCalStart = millis();
  imuCalLast = 0;
  Serial.println();
  Serial.println("KALIBRASI GYRO - JANGAN GERAKKAN ROBOT! (+-5 detik)");
}

// Dipanggil dari loop(); mengambil sampel tanpa menahan program lain.
void imuUpdateCal() {
  if (!imuCalibrating) return;
  unsigned long now = millis();

  if (now - imuCalStart > IMU_CAL_TIMEOUT_MS) {
    imuCalibrating = false;
    Serial.println("KALIBRASI GAGAL: sensor tidak merespons (offset lama dipertahankan)");
    return;
  }
  if (now - imuCalStart < IMU_CAL_SETTLE_MS) return;
  if (now - imuCalLast < 3) return;
  imuCalLast = now;

  int16_t r[7];
  if (!imuReadRaw(r)) return;        // sampel gagal tidak ikut dihitung
  imuCalSumX += r[4]; imuCalSumY += r[5]; imuCalSumZ += r[6];
  imuCalCount++;

  if (imuCalCount >= IMU_CAL_SAMPLES) {
    gyroOffX = (float)imuCalSumX / IMU_CAL_SAMPLES / IMU_GYRO_SCALE;
    gyroOffY = (float)imuCalSumY / IMU_CAL_SAMPLES / IMU_GYRO_SCALE;
    gyroOffZ = (float)imuCalSumZ / IMU_CAL_SAMPLES / IMU_GYRO_SCALE;
    imuSaveOffsets();
    imuCalibrating = false;
    Serial.println("KALIBRASI SELESAI (tersimpan di NVS)");
    Serial.print("Offset X: "); Serial.println(gyroOffX, 3);
    Serial.print("Offset Y: "); Serial.println(gyroOffY, 3);
    Serial.print("Offset Z: "); Serial.println(gyroOffZ, 3);
  }
}

void printImu() {
  if (!imuReady) { out->println("IMU: TIDAK TERDETEKSI (cek SDA21/SCL22, VCC 3.3V, alamat 0x68)"); return; }
  int16_t r[7];
  if (!imuReadRaw(r)) { out->println("IMU: GAGAL BACA"); return; }

  float ax = r[0] / IMU_ACC_SCALE, ay = r[1] / IMU_ACC_SCALE, az = r[2] / IMU_ACC_SCALE;
  float gx = r[4] / IMU_GYRO_SCALE - gyroOffX;
  float gy = r[5] / IMU_GYRO_SCALE - gyroOffY;
  float gz = r[6] / IMU_GYRO_SCALE - gyroOffZ;
  float pitch = atan2(ax, sqrt(ay * ay + az * az)) * 180.0 / PI;
  float roll  = atan2(ay, az) * 180.0 / PI;

  out->println("===== IMU =====");
  out->print("ACC  (g)  : "); out->print(ax, 3); out->print(" | "); out->print(ay, 3); out->print(" | "); out->println(az, 3);
  out->print("GYRO (dps): "); out->print(gx, 2); out->print(" | "); out->print(gy, 2); out->print(" | "); out->println(gz, 2);
  out->print("PITCH     : "); out->println(pitch, 2);
  out->print("ROLL      : "); out->println(roll, 2);
  out->println("===============");
}

void printImuStatus() {
  if (!imuReady) { out->println("IMU STATUS: MPU6050 TIDAK TERDETEKSI"); return; }
  if (imuLastUpdate == 0) { out->println("IMU STATUS: menunggu sampel pertama"); return; }
  out->println("===== IMU INTELLIGENCE v1.8 =====");
  out->print("ORIENTASI : "); out->println(imuOrientationText);
  out->print("AKTIVITAS : "); out->println(imuActivityText);
  out->print("PITCH     : "); out->print(imuPitch, 1); out->println(" deg");
  out->print("ROLL      : "); out->print(imuRoll, 1); out->println(" deg");
  out->print("ACC MAG   : "); out->print(imuAccelMagnitude, 2); out->println(" g");
  out->print("GYRO MAG  : "); out->print(imuMotionMagnitude, 1); out->println(" dps");
  out->print("EVENT     : "); out->println(imuEventText);
  out->print("UPDATE    : "); out->print((millis() - imuLastUpdate) / 1000UL); out->println(" detik lalu");
  out->println("=================================");
}

void imuUpdateMotion() {
  if (!imuReady || imuCalibrating || millis() - imuLastUpdate < 40) return;
  imuLastUpdate = millis();
  int16_t r[7];
  if (!imuReadRaw(r)) return;

  float ax = r[0] / IMU_ACC_SCALE;
  float ay = r[1] / IMU_ACC_SCALE;
  float az = r[2] / IMU_ACC_SCALE;
  imuGx = r[4] / IMU_GYRO_SCALE - gyroOffX;
  imuGy = r[5] / IMU_GYRO_SCALE - gyroOffY;
  imuGz = r[6] / IMU_GYRO_SCALE - gyroOffZ;
  imuPitch = atan2(ax, sqrt(ay * ay + az * az)) * 180.0f / PI;
  imuRoll = atan2(ay, az) * 180.0f / PI;
  imuMotionMagnitude = sqrt(imuGx * imuGx + imuGy * imuGy + imuGz * imuGz);
  imuAccelMagnitude = sqrt(ax * ax + ay * ay + az * az);

  // Klasifikasi orientasi relatif terhadap pemasangan MPU6050.
  // Arah fisik DEPAN/BELAKANG/KIRI/KANAN perlu diverifikasi saat uji rangka.
  if (fabs(imuPitch) < 12.0f && fabs(imuRoll) < 12.0f) {
    imuOrientationText = "TEGAK";
  } else if (fabs(imuPitch) >= fabs(imuRoll)) {
    imuOrientationText = (imuPitch >= 0) ? "MIRING DEPAN" : "MIRING BELAKANG";
  } else {
    imuOrientationText = (imuRoll >= 0) ? "MIRING KANAN" : "MIRING KIRI";
  }

  // Aktivitas berbasis besar kecepatan sudut.
  if (imuMotionMagnitude >= IMU_SHAKE_TRIGGER_DPS) imuActivityText = "DIGUNCANG";
  else if (imuMotionMagnitude >= 45.0f || fabs(imuPitch) >= 12.0f || fabs(imuRoll) >= 12.0f)
    imuActivityText = "BERGERAK";
  else imuActivityText = "DIAM";

  const unsigned long now = millis();

  // Deteksi jatuh hanya sebagai indikasi: akselerasi rendah harus diikuti benturan.
  // Kondisi ini tidak digunakan untuk mengaktifkan/mematikan servo.
  if (imuAccelMagnitude < IMU_FREEFALL_TRIGGER_G) {
    if (imuFreeFallStart == 0) imuFreeFallStart = now;
    if (!imuFreeFallDetected && now - imuFreeFallStart >= IMU_FREEFALL_MIN_MS) {
      imuFreeFallDetected = true;
      imuFallArmedUntil = now + IMU_FALL_WINDOW_MS;
    }
  } else {
    imuFreeFallStart = 0;
  }
  if (imuFreeFallDetected && now > imuFallArmedUntil) imuFreeFallDetected = false;

  if (now - imuLastEvent < IMU_EVENT_COOLDOWN_MS) return;

  if (imuFreeFallDetected && imuAccelMagnitude >= IMU_IMPACT_TRIGGER_G) {
    imuLastEvent = now;
    imuEventText = "INDIKASI JATUH";
    imuFreeFallDetected = false;
    imuFreeFallStart = 0;
    setExpression(SURPRISED, false);
    setMsg("INDIKASI ROBOT JATUH!");
    buzzerBeep(520, 260);
  } else if (imuAccelMagnitude >= IMU_IMPACT_TRIGGER_G) {
    imuLastEvent = now;
    imuEventText = "BENTURAN";
    setExpression(SURPRISED, false);
    setMsg("BENTURAN TERDETEKSI");
    buzzerBeep(900, 150);
  } else if (fabs(imuPitch) >= IMU_TILT_TRIGGER_DEG || fabs(imuRoll) >= IMU_TILT_TRIGGER_DEG) {
    imuLastEvent = now;
    imuEventText = "MIRING";
    setExpression(SURPRISED, false);
    setMsg("ROBOT MIRING!");
    buzzerBeep(1450, 160);
  } else if (imuMotionMagnitude >= IMU_SHAKE_TRIGGER_DPS) {
    imuLastEvent = now;
    imuEventText = "DIGUNCANG";
    setExpression(SURPRISED, false);
    setMsg("ADA GERAKAN!");
    buzzerBeep(1900, 100);
  } else if (fabs(imuPitch) < 12.0f && fabs(imuRoll) < 12.0f &&
             imuMotionMagnitude < 45.0f && imuAccelMagnitude > 0.80f && imuAccelMagnitude < 1.20f) {
    imuEventText = "NORMAL";
  }
}

// ==========================================
// EKSPRESI
// ==========================================
void setExpression(int expressionValue, bool trusted) {
  Expression e = (Expression)expressionValue;
  currentExpression = e;
  moodStart = millis();
  if (trusted) {
    personalityLastActivity = millis();
    personalityMoodUntil = 0;
  }
  // Hanya sumber tepercaya (USB / PS4) yang boleh menggerakkan servo.
  if (trusted && autoGesture && servoEnabled && robotMode == MODE_AI) {
    int g = EXPR_GESTURE[e];
    if (g >= 0) startGesture(g);
    else { stopGesture(); sscMove(svCtr, 700); }
  }
}

void setMode(int modeValue) {
  RobotMode m = (RobotMode)modeValue;
  stopGesture();
  robotMode = m;
  personalityLastActivity = millis();
  personalityMoodUntil = 0;
  if (m == MODE_AI) { currentExpression = HAPPY; setMsg("AI MODE"); }
  else { currentExpression = THINKING; setMsg("MANUAL MODE"); }
  moodStart = millis();
}

// ==========================================
// IDENTITAS & NVS
// ==========================================
void buildRobotId() {
  uint64_t chipId = ESP.getEfuseMac();
  char b[20];
  snprintf(b, sizeof(b), "NR-%04X%08X", (uint16_t)(chipId >> 32), (uint32_t)chipId);
  robotId = String(b);
}

void generateLinkKey() {
  for (int i = 0; i < 16; i++) linkKey[i] = (uint8_t)(esp_random() & 0xFF);
  linkKeyHex = bytesToHex(linkKey, 16);
  robotPrefs.putString("link_key", linkKeyHex);
}

void loadLinkKey() {
  linkKeyHex = robotPrefs.getString("link_key", "");
  if (!hexToBytes(linkKeyHex, linkKey, 16)) generateLinkKey();
}

void loadRobotIdentity() {
  robotPrefs.begin(PREF_NAMESPACE, false);

  robotName = robotPrefs.getString("robot_name", DEFAULT_ROBOT_NAME);
  robotName.trim();
  if (robotName.length() == 0) { robotName = DEFAULT_ROBOT_NAME; robotPrefs.putString("robot_name", robotName); }

  buildRobotId();
  if (robotPrefs.getString("device_id", "") != robotId) robotPrefs.putString("device_id", robotId);

  deviceProfile = robotPrefs.getString("profile", DEFAULT_PROFILE);
  if (deviceProfile.length() == 0) { deviceProfile = DEFAULT_PROFILE; robotPrefs.putString("profile", deviceProfile); }

  savedAutoIdle = robotPrefs.getBool("auto_idle", true);
  autoIdle = savedAutoIdle;
  autoGesture = robotPrefs.getBool("auto_gest", true);

  sscBaud = robotPrefs.getUInt("ssc_baud", SSC_DEFAULT_BAUD);
  svCh  = robotPrefs.getInt("sv_ch", 1);
  svMin = robotPrefs.getInt("sv_min", 1000);
  svMax = robotPrefs.getInt("sv_max", 2000);
  svCtr = robotPrefs.getInt("sv_ctr", 1500);
  if (svCh < 1 || svCh > 32) svCh = 1;
  if (svMin < 500 || svMax > 2500 || svMin >= svMax) { svMin = 1000; svMax = 2000; }
  svCtr = constrain(svCtr, svMin, svMax);
  svPos = svCtr;

  loadLinkKey();

#if ENABLE_WIFI
  wifiSsid = robotPrefs.getString("wifi_ssid", "");
  wifiPass = robotPrefs.getString("wifi_pass", "");
  wifiConfigured = wifiSsid.length() > 0;
#endif
}

bool saveRobotName(String n) {
  n.trim();
  if (n.length() == 0 || n.length() > 16) return false;
  for (unsigned int i = 0; i < n.length(); i++) if ((uint8_t)n[i] < 32 || (uint8_t)n[i] > 126) return false;
  if (robotPrefs.putString("robot_name", n) == 0) return false;
  robotName = n;
  return true;
}

bool saveDeviceProfile(String p) {
  p.trim(); p.toLowerCase();
  if (p.length() == 0 || p.length() > 16) return false;
  for (unsigned int i = 0; i < p.length(); i++) {
    char c = p[i];
    if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '-')) return false;
  }
  if (robotPrefs.putString("profile", p) == 0) return false;
  deviceProfile = p;
  return true;
}

bool saveAutoIdleSetting(bool en) {
  if (robotPrefs.putBool("auto_idle", en) == 0) return false;
  savedAutoIdle = en;
  autoIdle = en;
  if (en) { currentExpression = NORMAL; gazeX = gazeY = 0; moodStart = millis(); }
  return true;
}

void saveServoConfig() {
  robotPrefs.putInt("sv_ch", svCh);
  robotPrefs.putInt("sv_min", svMin);
  robotPrefs.putInt("sv_max", svMax);
  robotPrefs.putInt("sv_ctr", svCtr);
}

void printRobotIdentity() {
  out->println();
  out->println("===== DEVICE IDENTITY =====");
  out->print("ROBOT NAME : "); out->println(robotName);
  out->print("ROBOT ID   : "); out->println(robotId);
  out->print("FIRMWARE   : "); out->println(FIRMWARE);
  out->print("PROFILE    : "); out->println(deviceProfile);
  out->println("===========================");
}

void printMemoryStatus() {
  out->println();
  out->println("===== PERMANENT LOCAL MEMORY =====");
  out->print("NVS NAMESPACE : "); out->println(PREF_NAMESPACE);
  out->print("AUTO IDLE CFG : "); out->println(savedAutoIdle ? "ON" : "OFF");
  out->print("AUTO GESTURE  : "); out->println(autoGesture ? "ON" : "OFF");
  out->print("SSC BAUD      : "); out->println(sscBaud);
  out->print("SERVO CH      : "); out->println(svCh);
  out->print("SERVO LIMIT   : "); out->print(svMin); out->print(" - "); out->println(svMax);
  out->print("SERVO CENTER  : "); out->println(svCtr);
  out->print("GYRO OFFSET   : "); out->print(gyroOffX, 3); out->print(" / "); out->print(gyroOffY, 3);
  out->print(" / "); out->println(gyroOffZ, 3);
  out->println("LINK KEY      : TERSIMPAN (lihat: pairkey, hanya USB)");
  out->println("==================================");
}

void printStatus() {
  out->println();
  out->println("===== STATUS =====");
  out->print("MODE       : "); out->println(modeName());
  out->print("EXPRESSION : "); out->println(EXPRESSION_NAMES[currentExpression]);
  out->print("SERVO      : "); out->println(emergencyStopLatched ? "E-STOP LATCHED" : (servoEnabled ? "ENABLED" : "DISABLED"));
  out->print("  channel  : "); out->println(svCh);
  out->print("  posisi   : "); out->println(svPos);
  out->print("  batas    : "); out->print(svMin); out->print(" - "); out->println(svMax);
  out->print("  gerakan  : "); out->println(gestureBusy() ? GESTURES[gestIdx].name : "-");
  out->print("SSC        : "); out->print(sscStatusText());
  out->print(" (baud "); out->print(sscBaud); out->print(", sent "); out->print(sscSent);
  out->print(", ok "); out->print(sscOkCount); out->println(")");
  out->print("IMU        : "); out->print(imuReady ? "OK" : "TIDAK ADA");
  out->print(" (gyro offset "); out->print(gyroOffX, 2); out->print(" / "); out->print(gyroOffY, 2);
  out->print(" / "); out->print(gyroOffZ, 2); out->println(")");
  out->println("==================");
}


// ==========================================
// SYSTEM HEALTH MONITOR v1.7.0 (dipertahankan pada v1.8.0)
// Hanya membaca status; tidak mengubah mode atau menggerakkan servo.
// ==========================================
void printHealth() {
  const unsigned long now = millis();
  out->println();
  out->println("========== NARAYAN SYSTEM HEALTH ==========");
  out->print("Firmware       : "); out->println(FIRMWARE);
  out->print("Uptime         : "); out->print(now / 1000UL); out->println(" detik");
  out->print("Free heap      : "); out->print(ESP.getFreeHeap()); out->println(" byte");
  out->print("E-STOP         : "); out->println(emergencyStopLatched ? "AKTIF (LATCHED)" : "NORMAL");
  out->print("Servo output   : "); out->println(servoEnabled ? "ENABLED" : "DISABLED");

  out->print("OLED           : "); out->println(oledReady ? "READY" : "TIDAK TERDETEKSI");
  out->print("MPU6050        : ");
  if (!imuReady) out->println("TIDAK TERDETEKSI");
  else if (imuCalibrating) out->println("KALIBRASI");
  else if (imuLastUpdate == 0) out->println("READY / MENUNGGU PEMBACAAN");
  else {
    out->print("AKTIF, data "); out->print((now - imuLastUpdate) / 1000UL); out->println(" detik lalu");
  }

  out->print("GNSS TEL0157   : ");
  if (!gnssReady) out->println("TIDAK TERDETEKSI");
  else if (!gnssDataValid) {
    out->print("READY, BELUM FIX ("); out->print(gnssSatellites); out->println(" satelit)");
  } else {
    out->print("FIX VALID, "); out->print(gnssSatellites);
    out->print(" satelit, data "); out->print((now - gnssLastRead) / 1000UL);
    out->println(" detik lalu");
  }

  out->print("NTP / JAM WIB  : "); out->println(clockValid ? "VALID" : "BELUM SINKRON");
#if ENABLE_WIFI
  out->print("WiFi           : ");
  if (!wifiConfigured) out->println("BELUM DIKONFIGURASI");
  else if (WiFi.status() == WL_CONNECTED) {
    out->print("CONNECTED, RSSI "); out->print(WiFi.RSSI());
    out->print(" dBm, IP "); out->println(WiFi.localIP());
  } else out->println("DISCONNECTED");
#else
  out->println("WiFi           : NONAKTIF DI FIRMWARE");
#endif

#if ENABLE_PS4
  out->print("PS4            : "); out->println(hadController ? "TERHUBUNG" : "TIDAK TERHUBUNG");
#else
  out->println("PS4            : NONAKTIF DI FIRMWARE");
#endif

  out->print("SSC            : "); out->print(sscStatusText());
  out->print(" | command sent "); out->print(sscSent);
  out->print(" | reply OK "); out->println(sscOkCount);
  if (sscOkCount > 0) {
    out->print("SSC last reply : "); out->print((now - lastSscOk) / 1000UL);
    out->println(" detik lalu");
  } else if (sscSent == 0) {
    out->println("SSC note       : belum ada perintah gerak sejak boot");
  } else {
    out->println("SSC note       : belum menerima balasan OK sejak boot");
  }
  out->println("==========================================");
}

// ==========================================
// PROTOKOL @URMK
// ==========================================
#if ENABLE_WIFI
bool wifiIsConnected() { return WiFi.status() == WL_CONNECTED; }
String liveSsid() { return WiFi.SSID(); }
String liveIp()   { return WiFi.localIP().toString(); }
int    liveRssi() { return WiFi.RSSI(); }
const char* wifiStateText() {
  if (!wifiConfigured) return "NOT SET";
  return wifiIsConnected() ? "CONNECTED" : "DISCONNECTED";
}
bool tcpClientAlive() {
  int fd = tcpClient.fd();
  if (fd < 0) return false;
  uint8_t b;
  int r = recv(fd, &b, 1, MSG_PEEK | MSG_DONTWAIT);
  if (r > 0) return true;
  if (r == 0) return false;
  return (errno == EWOULDBLOCK || errno == EAGAIN);
}
bool urmkAppConnected() { return serversStarted && wifiIsConnected() && tcpClientAlive(); }
#else
bool wifiIsConnected() { return false; }
String liveSsid() { return "-"; }
String liveIp()   { return "-"; }
int    liveRssi() { return 0; }
const char* wifiStateText() { return "DISABLED"; }
bool urmkAppConnected() { return false; }
#endif

String buildInfoJson() {
  String j = "{\"ok\":true,\"proto\":";
  j += String(URMK_PROTO);
  j += ",\"device\":\"narayan-humanoid-esp32\",\"robot_id\":\"";
  j += robotId;
  j += "\",\"name\":\"" + jsonEscape(robotName);
  j += "\",\"fw\":\"" + String(FIRMWARE);
  j += "\",\"profile\":\"" + jsonEscape(deviceProfile);
  j += "\",\"auto_idle\":" + String(savedAutoIdle ? "true" : "false");
  j += ",\"expression\":\"" + String(EXPRESSION_NAMES[currentExpression]);
  j += "\",\"robot_mode\":\"" + String(modeName());
  j += "\",\"uptime_s\":" + String((unsigned long)(millis() / 1000UL));
  j += ",\"heap\":" + String((unsigned long)ESP.getFreeHeap());
  j += ",\"channel\":\"" + String(channelName(currentChannel));
  j += "\",\"servo\":{\"ch\":" + String(svCh);
  j += ",\"pos\":" + String(svPos);
  j += ",\"min\":" + String(svMin);
  j += ",\"max\":" + String(svMax);
  j += ",\"enabled\":" + String(servoEnabled ? "true" : "false");
  j += ",\"ssc\":\"" + String(sscStatusText());
  j += "\",\"baud\":" + String(sscBaud) + "}";
#if ENABLE_WIFI
  j += ",\"wifi\":{\"enabled\":true,\"configured\":" + String(wifiConfigured ? "true" : "false");
  j += ",\"connected\":" + String(wifiIsConnected() ? "true" : "false");
  if (wifiIsConnected()) {
    j += ",\"ip\":\"" + WiFi.localIP().toString();
    j += "\",\"rssi\":" + String(WiFi.RSSI());
    j += ",\"tcp_port\":" + String(TCP_PORT);
  }
  j += "}";
#else
  j += ",\"wifi\":{\"enabled\":false}";
#endif
  j += "}";
  return j;
}

void sendUrmk(const String& json) { out->print("@URMK "); out->println(json); }

void urmkError(const char* code) {
  String j = "{\"ok\":false,\"err\":\"";
  j += code;
  j += "\"}";
  sendUrmk(j);
}

// urmk.auth <nonce_hex> -> HMAC-SHA256(link_key, "URMK1|<robot_id>|<nonce_hex>")
void urmkAuth(String nonce) {
  nonce.trim(); nonce.toLowerCase();
  if (nonce.length() < 16 || nonce.length() > 64 || !isHexString(nonce)) { urmkError("bad_nonce"); return; }
  if (millis() - lastAuth < 150) { urmkError("too_fast"); return; }
  lastAuth = millis();

  String msg = "URMK1|" + robotId + "|" + nonce;
  uint8_t digest[32];
  if (!hmacSha256(linkKey, 16, (const uint8_t*)msg.c_str(), msg.length(), digest)) { urmkError("crypto_fail"); return; }

  String j = "{\"ok\":true,\"robot_id\":\"" + robotId + "\",\"nonce\":\"" + nonce;
  j += "\",\"proof\":\"" + bytesToHex(digest, 32) + "\"}";
  sendUrmk(j);
}

// ==========================================
// WIFI
// ==========================================
#if ENABLE_WIFI
void startWifiConnect() {
  if (!wifiConfigured) return;
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(wifiSsid.c_str(), wifiPass.c_str());
  lastWifiTry = millis();
}

void startNetworkServers() {
  tcpServer.begin();
  udp.begin(UDP_PORT);
  serversStarted = true;
}

void updateWifi() {
  const bool connectedNow = (WiFi.status() == WL_CONNECTED);
  if (!emotionWifiStateKnown) {
    emotionWifiWasConnected = connectedNow;
    emotionWifiStateKnown = true;
  } else if (connectedNow != emotionWifiWasConnected) {
    emotionWifiWasConnected = connectedNow;
    if (connectedNow) emotionPost(HAPPY, EMO_CONNECTIVITY, 3000UL, "WIFI TERHUBUNG");
    else emotionPost(SORRY, EMO_CONNECTIVITY, 4000UL, "WIFI TERPUTUS");
  }
  if (WiFi.status() != WL_CONNECTED && tcpClient.fd() >= 0) { tcpClient.stop(); tcpBuffer = ""; }
  if (!wifiConfigured) return;
  if (WiFi.status() == WL_CONNECTED) {
    if (!clockNtpStarted) clockStartNtp();
    if (!serversStarted) startNetworkServers();
  } else if (millis() - lastWifiTry > 15000UL) {
    WiFi.disconnect();
    startWifiConnect();
  }
}

void enableTcpKeepAlive(WiFiClient& c) {
  int fd = c.fd();
  if (fd < 0) return;
  int on = 1, idle = 5, intvl = 2, cnt = 3;
  setsockopt(fd, SOL_SOCKET, SO_KEEPALIVE, &on, sizeof(on));
  setsockopt(fd, IPPROTO_TCP, TCP_KEEPIDLE, &idle, sizeof(idle));
  setsockopt(fd, IPPROTO_TCP, TCP_KEEPINTVL, &intvl, sizeof(intvl));
  setsockopt(fd, IPPROTO_TCP, TCP_KEEPCNT, &cnt, sizeof(cnt));
}

void printWifiStatus() {
  out->println("===== WIFI =====");
  out->print("CONFIGURED : "); out->println(wifiConfigured ? "YES" : "NO");
  if (wifiConfigured) { out->print("SSID       : "); out->println(wifiSsid); }
  out->print("STATUS     : "); out->println(wifiIsConnected() ? "CONNECTED" : "NOT CONNECTED");
  if (wifiIsConnected()) {
    out->print("IP         : "); out->println(WiFi.localIP());
    out->print("RSSI       : "); out->println(WiFi.RSSI());
    out->print("TCP / UDP  : "); out->print(TCP_PORT); out->print(" / "); out->println(UDP_PORT);
  }
  out->print("APP URMK   : "); out->println(urmkAppConnected() ? "CONNECTED" : "DISCONNECTED");
  out->println("================");
}

// setwifi <ssid>|<password>
bool saveWifiCredentials(String arg) {
  int sep = arg.indexOf('|');
  if (sep < 1) return false;
  String ssid = arg.substring(0, sep);
  String pass = arg.substring(sep + 1);
  ssid.trim();
  if (ssid.length() == 0 || ssid.length() > 32 || pass.length() > 63) return false;
  if (pass.length() > 0 && pass.length() < 8) return false;
  if (robotPrefs.putString("wifi_ssid", ssid) == 0) return false;
  robotPrefs.putString("wifi_pass", pass);
  wifiSsid = ssid; wifiPass = pass; wifiConfigured = true;
  startWifiConnect();
  return true;
}

void clearWifiCredentials() {
  robotPrefs.remove("wifi_ssid");
  robotPrefs.remove("wifi_pass");
  wifiSsid = ""; wifiPass = ""; wifiConfigured = false;
  tcpClient.stop(); tcpBuffer = "";
  WiFi.disconnect(true);
}

void handleUdpDiscovery() {
  if (!serversStarted) return;
  int size = udp.parsePacket();
  if (size <= 0) return;
  char buf[32];
  int n = udp.read(buf, sizeof(buf) - 1);
  if (n < 0) n = 0;
  buf[n] = 0;
  if (strncmp(buf, "URMK?", 5) == 0) {
    currentChannel = CH_WIFI;
    String j = buildInfoJson();
    udp.beginPacket(udp.remoteIP(), udp.remotePort());
    udp.print("@URMK ");
    udp.print(j);
    udp.endPacket();
  }
}

void acceptTcp() {
  WiFiClient nc = tcpServer.available();
  if (!nc) return;
  if (tcpClientAlive()) { nc.stop(); return; }     // satu aplikasi pada satu waktu
  tcpClient = nc;
  tcpBuffer = "";
  tcpClient.setNoDelay(true);
  enableTcpKeepAlive(tcpClient);
}
#endif

// ==========================================
// TAMPILAN WAJAH
// ==========================================
void showBootScreen() {
  if (!oledReady) return;
  display.clearDisplay();
  display.setTextColor(SSD1306_WHITE);
  display.setTextSize(robotName.length() > 8 ? 1 : 2);
  int16_t x1, y1; uint16_t tw, th;
  display.getTextBounds(robotName.c_str(), 0, 0, &x1, &y1, &tw, &th);
  int tx = (SCREEN_WIDTH - (int)tw) / 2;
  if (tx < 0) tx = 0;
  display.setCursor(tx, 5);
  display.print(robotName);
  display.setTextSize(1);
  display.setCursor(33, 27); display.print("HUMANOID AI");
  display.drawLine(12, 39, 116, 39, SSD1306_WHITE);
  display.setCursor(30, 44); display.print(FIRMWARE);
  display.setCursor(25, 55); display.print("SYSTEM READY");
  display.display();
}

void eyeRect(int x, int y, int w, int h, int r) { display.fillRoundRect(x, y, w, h, r, SSD1306_WHITE); }
void pupil(int cx, int cy, int r) { display.fillCircle(cx + gazeX, cy + gazeY, r, SSD1306_BLACK); }
void thickLine(int x0, int y0, int x1, int y1) {
  display.drawLine(x0, y0, x1, y1, SSD1306_WHITE);
  display.drawLine(x0, y0 + 1, x1, y1 + 1, SSD1306_WHITE);
}

void drawFace() {
  if (!oledReady) return;
  const int LX = 20, RX = 73, EY = 8, EW = 35, EH = 30;
  display.clearDisplay();
  display.setTextColor(SSD1306_WHITE);

  switch (currentExpression) {
    case NORMAL:
      if (blinking) {
        display.drawLine(LX, EY + 15, LX + EW, EY + 15, SSD1306_WHITE);
        display.drawLine(RX, EY + 15, RX + EW, EY + 15, SSD1306_WHITE);
      } else {
        eyeRect(LX, EY, EW, EH, 11); eyeRect(RX, EY, EW, EH, 11);
        pupil(LX + 17, EY + 15, 6); pupil(RX + 17, EY + 15, 6);
      }
      display.drawLine(54, 48, 74, 48, SSD1306_WHITE);
      break;

    case HAPPY:
      thickLine(LX, EY + 26, LX + 17, EY + 6); thickLine(LX + 17, EY + 6, LX + 35, EY + 26);
      thickLine(RX, EY + 26, RX + 17, EY + 6); thickLine(RX + 17, EY + 6, RX + 35, EY + 26);
      display.drawLine(52, 44, 58, 50, SSD1306_WHITE);
      display.drawLine(58, 50, 70, 50, SSD1306_WHITE);
      display.drawLine(70, 50, 76, 44, SSD1306_WHITE);
      break;

    case SORRY:
      eyeRect(LX, EY + 10, EW, 22, 9); eyeRect(RX, EY + 10, EW, 22, 9);
      pupil(LX + 17, EY + 21, 5); pupil(RX + 17, EY + 21, 5);
      display.drawLine(LX, EY + 9, LX + EW, EY + 1, SSD1306_WHITE);
      display.drawLine(RX, EY + 1, RX + EW, EY + 9, SSD1306_WHITE);
      display.drawLine(52, 50, 58, 44, SSD1306_WHITE);
      display.drawLine(58, 44, 70, 44, SSD1306_WHITE);
      display.drawLine(70, 44, 76, 50, SSD1306_WHITE);
      break;

    case ANGRY:
      eyeRect(LX, EY + 4, EW, EH - 2, 8); eyeRect(RX, EY + 4, EW, EH - 2, 8);
      display.fillTriangle(LX - 1, EY + 3, LX + EW + 1, EY + 3, LX + EW + 1, EY + 19, SSD1306_BLACK);
      display.fillTriangle(RX - 1, EY + 3, RX + EW + 1, EY + 3, RX - 1, EY + 19, SSD1306_BLACK);
      pupil(LX + 17, EY + 24, 5); pupil(RX + 17, EY + 24, 5);
      display.drawLine(52, 48, 58, 45, SSD1306_WHITE);
      display.drawLine(58, 45, 64, 48, SSD1306_WHITE);
      display.drawLine(64, 48, 70, 45, SSD1306_WHITE);
      display.drawLine(70, 45, 76, 48, SSD1306_WHITE);
      break;

    case SURPRISED:
      eyeRect(LX, EY, EW, EH, 11); eyeRect(RX, EY + 6, EW, EH - 6, 9);
      pupil(LX + 17, EY + 15, 6); pupil(RX + 17, EY + 18, 5);
      display.drawLine(RX, EY + 1, RX + EW, EY - 3, SSD1306_WHITE);
      display.drawCircle(64, 48, 3, SSD1306_WHITE);
      break;

    case SLEEPY:
      eyeRect(LX, EY, EW, EH, 11); eyeRect(RX, EY, EW, EH, 11);
      display.fillRect(LX - 1, EY - 1, EW + 2, 17, SSD1306_BLACK);
      display.fillRect(RX - 1, EY - 1, EW + 2, 17, SSD1306_BLACK);
      display.drawLine(LX, EY + 16, LX + EW, EY + 16, SSD1306_WHITE);
      display.drawLine(RX, EY + 16, RX + EW, EY + 16, SSD1306_WHITE);
      pupil(LX + 17, EY + 24, 4); pupil(RX + 17, EY + 24, 4);
      display.setTextSize(1); display.setCursor(112, 0); display.print("zZ");
      display.drawLine(58, 48, 70, 48, SSD1306_WHITE);
      break;

    case THINKING: {
      eyeRect(LX, EY, EW, EH, 11); eyeRect(RX, EY, EW, EH, 11);
      display.fillCircle(LX + 25, EY + 8, 6, SSD1306_BLACK);
      display.fillCircle(RX + 25, EY + 8, 6, SSD1306_BLACK);
      for (int i = 0; i < 3; i++) display.fillCircle(54 + i * 10, 48, (i == thinkFrame % 3) ? 3 : 1, SSD1306_WHITE);
      break;
    }

    case BLINK:
      display.drawLine(LX, EY + 15, LX + EW, EY + 15, SSD1306_WHITE);
      display.drawLine(RX, EY + 15, RX + EW, EY + 15, SSD1306_WHITE);
      display.drawLine(55, 48, 73, 48, SSD1306_WHITE);
      break;

    case SLEEP:
      display.drawLine(LX, EY + 18, LX + EW, EY + 18, SSD1306_WHITE);
      display.drawLine(RX, EY + 18, RX + EW, EY + 18, SSD1306_WHITE);
      display.setTextSize(1); display.setCursor(92, 0); display.print("Zzz");
      display.drawLine(58, 49, 70, 49, SSD1306_WHITE);
      break;

    case THANKS:
      eyeRect(LX, EY + 4, EW, EH - 4, 11); eyeRect(RX, EY + 4, EW, EH - 4, 11);
      pupil(LX + 17, EY + 19, 5); pupil(RX + 17, EY + 19, 5);
      display.drawLine(52, 45, 58, 51, SSD1306_WHITE);
      display.drawLine(58, 51, 70, 51, SSD1306_WHITE);
      display.drawLine(70, 51, 76, 45, SSD1306_WHITE);
      display.drawPixel(16, 4, SSD1306_WHITE); display.drawPixel(111, 4, SSD1306_WHITE);
      break;
  }

  // pesan singkat di bawah
  if (millis() < msgUntil && msgText[0]) {
    display.fillRect(0, 54, 128, 10, SSD1306_WHITE);
    display.setTextColor(SSD1306_BLACK);
    display.setTextSize(1);
    int w = strlen(msgText) * 6;
    display.setCursor((128 - w) / 2 > 0 ? (128 - w) / 2 : 0, 55);
    display.print(msgText);
    display.setTextColor(SSD1306_WHITE);
  }
  display.display();
}

// ==========================================
// PERINTAH
// ==========================================
void printHelp() {
  out->println("FACE : normal mikir maaf kedip ngantuk senang kaget tidur makasih marah");
  out->println("GAZE : lookleft lookright center idle");
  out->println("INFO : identity memory status health wifi");
  out->println("URMK : urmk.hello | urmk.info | urmk.auth <nonce_hex>");
  if (currentChannel == CH_USB) {
    out->println("SERVO: servo <pos> | servo center | do <wave|nod|shake|sweep|peek|droop|think>");
    out->println("       servoch <1-32> | servolimit <min> <max> | servocenter <pos>");
    out->println("       servoon | servooff | emergencyreset | autogesture on|off | mode ai|manual");
    out->println("SSC  : sscbaud <4800..115200> (sisi ESP32) | group <n> [kali] | groupstop");
    out->println("       ssc <batch aman> contoh: ssc #1P1500T500#2P1500T500 (ikut batas servolimit)");
    out->println("RENAME: setname <nama> | setprofile <n> | setidle on|off");
    out->println("WIFI : setwifi <ssid>|<password> , clearwifi");
    out->println("LINK : pairkey , resetkey");
    out->println("IMU  : imu | imustatus | imucal (robot harus DIAM) | imuclear");
    out->println("PERSONALITY: personality on | personality off | personality status");
    out->println("SOUND: beep | talk (pola nada buzzer, bukan suara manusia)");
    out->println("GNSS : gps | gpssave <nama> | gpslist | gpslock <radius_m> | gpsunlock");
    out->println("JAM  : time | hourly on|off | prayer on|off (WIB, NTP + koordinat GNSS)");
    out->println("HEALTH: health (monitor kondisi sistem, read-only) | EMOTION: event ekspresi otomatis v1.8.1");
  } else {
    out->println("(servo & konfigurasi hanya lewat USB / PS4)");
  }
  out->println("HELP : help");
}

bool requireUsb() {
  if (currentChannel == CH_USB) return true;
  out->println("DENIED: USB ONLY");
  return false;
}

void handleCommand(String command, int channelValue, Print* replyTo) {
  Channel ch = (Channel)channelValue;
  out = replyTo;
  currentChannel = ch;
  command.trim();
  if (command.length() == 0) return;

  String lc = command; lc.toLowerCase();
  String cmd = lc, argRaw = "";
  int sp = command.indexOf(' ');
  if (sp > 0) { cmd = lc.substring(0, sp); argRaw = command.substring(sp + 1); argRaw.trim(); }
  String argLc = argRaw; argLc.toLowerCase();

  // ---- URMK (semua jalur) ----
  if (cmd == "urmk.hello" || cmd == "urmk.info") { sendUrmk(buildInfoJson()); return; }
  if (cmd == "urmk.auth") { urmkAuth(argRaw); return; }

  // ---- Wajah (semua jalur; dari WiFi hanya mengubah wajah, TIDAK menggerakkan servo) ----
  for (int i = 0; i < EXPRESSION_COUNT; i++) {
    if (cmd == EXPRESSION_NAMES[i]) {
      setExpression((Expression)i, ch == CH_USB);
      if (ch == CH_WIFI) emotionPost(THINKING, EMO_INTERACTION, 1800UL, "PERINTAH DITERIMA");
      out->print("EXPR: "); out->println(EXPRESSION_NAMES[i]);
      return;
    }
  }
  if (cmd == "lookleft")  { gazeX = -8; gazeY = 0; gazeHoldUntil = millis() + 5000; out->println("GAZE: LEFT"); return; }
  if (cmd == "lookright") { gazeX = 8;  gazeY = 0; gazeHoldUntil = millis() + 5000; out->println("GAZE: RIGHT"); return; }
  if (cmd == "center")    { gazeX = 0;  gazeY = 0; gazeHoldUntil = millis() + 5000; out->println("GAZE: CENTER"); return; }
  if (cmd == "idle")      { gazeHoldUntil = 0; out->println("GAZE: AUTO"); return; }

  // ---- Kanal percakapan khusus: teks tidak pernah dieksekusi sebagai command lain ----
  // Tersedia melalui USB dan WiFi. Maksimum teks dibatasi dan kontrol karakter dibuang.
  if (cmd == "chat") {
    String safeText = argRaw;
    safeText.replace("\r", " "); safeText.replace("\n", " ");
    if (safeText.length() > 180) safeText.remove(180);
    for (unsigned int i = 0; i < safeText.length(); i++) {
      if ((uint8_t)safeText[i] < 32 || (uint8_t)safeText[i] == 127) safeText.setCharAt(i, ' ');
    }
    safeText.trim();
    if (!safeText.length()) { out->println("CHAT: EMPTY"); return; }
    emotionPost(THINKING, EMO_INTERACTION, 2200UL, "MEMBACA PESAN...");
    out->print("@NARAYAN {\"type\":\"chat_received\",\"chars\":");
    out->print(safeText.length()); out->println("}");
    return;
  }
  if (cmd == "say") {
    String safeText = argRaw;
    safeText.replace("\r", " "); safeText.replace("\n", " ");
    if (safeText.length() > 120) safeText.remove(120);
    for (unsigned int i = 0; i < safeText.length(); i++) {
      if ((uint8_t)safeText[i] < 32 || (uint8_t)safeText[i] == 127) safeText.setCharAt(i, ' ');
    }
    safeText.trim();
    if (!safeText.length()) { out->println("SAY: EMPTY"); return; }
    // OLED saat ini memiliki baris notifikasi 21 karakter selama 1,8 detik.
    if (safeText.length() > 21) safeText.remove(21);
    setMsg(safeText.c_str());
    out->println("SAY: OLED PREVIEW SHOWN");
    return;
  }

  if (cmd == "help" || cmd == "?") { printHelp(); return; }
  if (cmd == "identity") { printRobotIdentity(); return; }
  if (cmd == "status")   { printStatus(); return; }
  if (cmd == "health")   { printHealth(); return; }
  if (cmd == "personality") {
    if (!requireUsb()) return;
    if (argLc == "on") {
      personalityEnabled = true;
      personalityLastActivity = millis();
      personalityMoodUntil = 0;
      currentExpression = NORMAL;
      moodStart = millis();
      out->println("PERSONALITY: ON");
    } else if (argLc == "off") {
      personalityEnabled = false;
      personalityMoodUntil = 0;
      currentExpression = NORMAL;
      moodStart = millis();
      out->println("PERSONALITY: OFF");
    } else {
      out->print("PERSONALITY: "); out->println(personalityEnabled ? "ON" : "OFF");
      out->print("IDLE DETIK: "); out->println((millis() - personalityLastActivity) / 1000UL);
      out->print("SHAKE COUNT: "); out->println(personalityShakeCount);
    }
    return;
  }
  if (cmd == "time") {
    struct tm ti;
    if (!getLocalClock(ti)) out->println("JAM BELUM TERSINKRON. Sambungkan Wi-Fi untuk NTP.");
    else {
      out->print("WIB: "); out->println(clockText());
      out->print("Tanggal: "); out->print(ti.tm_mday); out->print("-");
      out->print(ti.tm_mon+1); out->print("-"); out->println(ti.tm_year+1900);
      prayerRefresh(ti);
      if (todayPrayer.valid) {
        out->print("Subuh "); out->print(formatPrayerMinute(todayPrayer.fajr));
        out->print(" | Dzuhur "); out->print(formatPrayerMinute(todayPrayer.dhuhr));
        out->print(" | Ashar "); out->print(formatPrayerMinute(todayPrayer.asr));
        out->print(" | Maghrib "); out->print(formatPrayerMinute(todayPrayer.maghrib));
        out->print(" | Isya "); out->println(formatPrayerMinute(todayPrayer.isha));
      } else out->println("Waktu sholat menunggu koordinat GNSS valid.");
    }
    return;
  }
  if (cmd == "hourly") {
    if (!requireUsb()) return;
    hourlyNotifyEnabled = (argLc == "on");
    out->print("NOTIF JAM: "); out->println(hourlyNotifyEnabled ? "ON (09,12,15,18,21)" : "OFF");
    return;
  }
  if (cmd == "prayer") {
    if (!requireUsb()) return;
    prayerNotifyEnabled = (argLc == "on");
    out->print("NOTIF SHOLAT: "); out->println(prayerNotifyEnabled ? "ON" : "OFF");
    return;
  }
  if (cmd == "beep") { buzzerBeep(1200, 120); out->println("BUZZER: BEEP"); return; }
  if (cmd == "talk") { buzzerStartTalk(); out->println("BUZZER: TALK PATTERN (bukan TTS)"); return; }
  if (cmd == "gps") { gpsPrintStatus(out); return; }
  if (cmd == "gpslist") { gpsPrintLocations(out); return; }
  if (cmd == "gpssave") { if (!requireUsb()) return; gpsSaveLocation(argRaw, out); return; }
  if (cmd == "gpslock") { if (!requireUsb()) return; float r = argRaw.length() ? argRaw.toFloat() : GNSS_DEFAULT_LOCK_RADIUS_M; gpsSetLock(r, out); return; }
  if (cmd == "gpsunlock") { if (!requireUsb()) return; gpsUnlock(out); return; }
#if ENABLE_WIFI
  if (cmd == "wifi")     { printWifiStatus(); return; }
#else
  if (cmd == "wifi")     { out->println("WIFI DISABLED"); return; }
#endif

  // ---- Selebihnya: USB saja ----
  if (!requireUsb()) return;

  if (cmd == "memory") { printMemoryStatus(); return; }

  // ---- IMU MPU6050 ----
  if (cmd == "imu") { printImu(); return; }
  if (cmd == "imustatus") { printImuStatus(); return; }
  if (cmd == "imucal") {
    if (imuCalibrating) { out->println("IMU: kalibrasi sedang berjalan"); return; }
    if (!imuReady) imuBegin();
    if (!imuReady) { out->println("IMU: TIDAK TERDETEKSI (cek SDA21/SCL22, VCC 3.3V, alamat 0x68)"); return; }
    imuStartCal();
    return;
  }
  if (cmd == "imuclear") {
    gyroOffX = gyroOffY = gyroOffZ = 0;
    imuSaveOffsets();
    out->println("GYRO OFFSET DIRESET ke 0 (jalankan imucal lagi)");
    return;
  }
  if (imuCalibrating && (cmd == "servo" || cmd == "do" || cmd == "ssc" || cmd == "group")) {
    out->println("IMU SEDANG KALIBRASI - tunggu selesai");
    return;
  }

  // servo <pos> | servo center
  if (cmd == "servo") {
    if (!servoEnabled) { out->println("SERVO DISABLED (ketik: servoon)"); return; }
    stopGesture();
    if (argLc == "center") {
      if (sscMove(svCtr, 600)) out->println("SERVO: CENTER COMMAND SENT");
      else out->println("SERVO: GAGAL DIKIRIM (throttle/kalibrasi/STOP)");
      return;
    }
    int pos = argRaw.toInt();
    if (pos < 500 || pos > 2500) { out->println("ERROR: posisi 500-2500"); return; }
    if (pos < svMin || pos > svMax) { out->print("DIBATASI ke "); out->print(svMin); out->print("-"); out->println(svMax); }
    if (sscMove(pos, 500)) { out->print("SERVO COMMAND SENT: "); out->println(svPos); }
    else out->println("SERVO: GAGAL DIKIRIM (throttle/kalibrasi/STOP)");
    return;
  }

  if (cmd == "do") {
    int g = findGesture(argLc);
    if (g < 0) { out->println("GESTURE: wave nod shake sweep peek droop think"); return; }
    if (!servoEnabled) { out->println("SERVO DISABLED (ketik: servoon)"); return; }
    startGesture(g);
    out->print("DO: "); out->println(argLc);
    return;
  }

  if (cmd == "servoch") {
    int c = argRaw.toInt();
    if (c < 1 || c > 32) { out->println("ERROR: channel 1-32"); return; }
    svCh = c; saveServoConfig();
    out->print("SERVO CH = "); out->println(svCh);
    return;
  }

  if (cmd == "servolimit") {
    int sp2 = argRaw.indexOf(' ');
    if (sp2 < 1) { out->println("FORMAT: servolimit <min> <max>"); return; }
    int mn = argRaw.substring(0, sp2).toInt();
    int mx = argRaw.substring(sp2 + 1).toInt();
    if (mn < 500 || mx > 2500 || mn >= mx) { out->println("ERROR: 500 <= min < max <= 2500"); return; }
    svMin = mn; svMax = mx;
    svCtr = constrain(svCtr, svMin, svMax);
    saveServoConfig();
    out->print("LIMIT = "); out->print(svMin); out->print(" - "); out->print(svMax);
    out->print("  CENTER = "); out->println(svCtr);
    return;
  }

  if (cmd == "servocenter") {
    int p = argRaw.toInt();
    if (p < svMin || p > svMax) { out->println("ERROR: di luar batas servolimit"); return; }
    svCtr = p; saveServoConfig();
    out->print("CENTER = "); out->println(svCtr);
    return;
  }

  if (cmd == "servooff") {
    stopGesture(); servoEnabled = false;
    Serial2.print("~ST"); lastSscSend = millis();
    out->println("SERVO DISABLED (servo menahan posisi; daya tidak terputus)"); return;
  }
  if (cmd == "servoon") {
    if (emergencyStopLatched) { out->println("DITOLAK: E-STOP masih aktif. Ketik emergencyreset via USB dahulu."); return; }
    servoEnabled = true; out->println("SERVO ENABLED"); return;
  }
  if (cmd == "emergencyreset") {
    if (!requireUsb()) return;
    emergencyStopLatched = false;
    servoEnabled = false;  // reset latch tidak otomatis mengaktifkan aktuator
    stopGesture();
    out->println("E-STOP RESET. Servo tetap DISABLED; periksa mekanik lalu ketik servoon.");
    return;
  }

  if (cmd == "autogesture") {
    if (argLc == "on" || argLc == "off") {
      autoGesture = (argLc == "on");
      robotPrefs.putBool("auto_gest", autoGesture);
      out->print("AUTO GESTURE: "); out->println(autoGesture ? "ON" : "OFF");
    } else out->println("FORMAT: autogesture on|off");
    return;
  }

  if (cmd == "mode") {
    if (argLc == "ai") setMode(MODE_AI);
    else if (argLc == "manual") setMode(MODE_MANUAL);
    else { out->println("FORMAT: mode ai|manual"); return; }
    out->print("MODE: "); out->println(modeName());
    return;
  }

  if (cmd == "sscbaud") {
    long b = argRaw.toInt();
    if (b == 4800 || b == 9600 || b == 19200 || b == 38400 || b == 57600 || b == 115200) {
      sscBaud = (uint32_t)b;
      robotPrefs.putUInt("ssc_baud", sscBaud);
      sscBegin();
      out->print("SSC BAUD (sisi ESP32) = "); out->println(sscBaud);
      out->println("Catatan: baud controller diubah lewat software PC (Setting > Hardware).");
    } else out->println("ERROR: 4800 9600 19200 38400 57600 115200");
    return;
  }

  if (cmd == "group") {
    int sp2 = argRaw.indexOf(' ');
    int g = argRaw.toInt();
    int times = (sp2 > 0) ? argRaw.substring(sp2 + 1).toInt() : 1;
    if (g < 0 || g > 254 || times < 0 || times > 254) { out->println("FORMAT: group <0-254> [kali 0-254]"); return; }
    if (!servoEnabled || emergencyStopLatched) { out->println("SERVO DISABLED / E-STOP"); return; }
    if (millis() - lastSscSend < SSC_MIN_INTERVAL_MS) { out->println("SSC BUSY: coba lagi sebentar"); return; }
    Serial2.print("G"); Serial2.print(g); Serial2.print("F"); Serial2.print(times); Serial2.print("\r\n");
    sscSent++; lastSscSend = millis();
    out->print("GROUP COMMAND SENT "); out->print(g); out->print(" x"); out->println(times);
    return;
  }
  if (cmd == "groupstop") { stopGesture(); Serial2.print("~ST"); lastSscSend = millis(); out->println("GROUP STOP SENT"); return; }

  if (cmd == "ssc") {
    if (argRaw == "~ST") {
      stopGesture(); Serial2.print("~ST"); lastSscSend = millis();
      out->println("SSC STOP SENT"); return;
    }
    if (!isSafeSscBatch(argRaw)) {
      out->println("DITOLAK: format harus #chPposTdurasi berulang; posisi ikut servolimit.");
      return;
    }
    if (sscSendBatch(argRaw)) { out->print("SSC BATCH SENT: "); out->println(argRaw); }
    else out->println("SSC BATCH GAGAL: servo disabled/E-STOP/kalibrasi/throttle");
    return;
  }

  if (cmd == "setname") {
    if (saveRobotName(argRaw)) { out->print("NAME SAVED: "); out->println(robotName); }
    else out->println("ERROR: nama 1-16 karakter ASCII");
    return;
  }
  if (cmd == "setprofile") {
    if (saveDeviceProfile(argRaw)) { out->print("PROFILE SAVED: "); out->println(deviceProfile); }
    else out->println("ERROR: profil a-z 0-9 _ - (maks 16)");
    return;
  }
  if (cmd == "setidle") {
    if (argLc == "on" || argLc == "off") { saveAutoIdleSetting(argLc == "on"); out->print("AUTO IDLE: "); out->println(savedAutoIdle ? "ON" : "OFF"); }
    else out->println("FORMAT: setidle on|off");
    return;
  }

#if ENABLE_WIFI
  if (cmd == "setwifi") {
    if (saveWifiCredentials(argRaw)) out->println("WIFI SAVED, menyambung...");
    else out->println("FORMAT: setwifi <ssid>|<password> (password kosong atau 8-63 karakter)");
    return;
  }
  if (cmd == "clearwifi") { clearWifiCredentials(); out->println("WIFI CLEARED"); return; }
#endif

  if (cmd == "pairkey") {
    out->print("ROBOT ID : "); out->println(robotId);
    out->print("LINK KEY : "); out->println(linkKeyHex);
    out->println("Rahasia! Masukkan ke aplikasi URMK, jangan dibagikan.");
    return;
  }
  if (cmd == "resetkey") {
    generateLinkKey();
    out->println("LINK KEY BARU DIBUAT. Pasangkan ulang aplikasi (pairkey).");
    return;
  }

  out->println("UNKNOWN COMMAND (ketik: help)");
}

void feedLine(String& buffer, char c, int channelValue, Print* replyTo) {
  Channel ch = (Channel)channelValue;
  if (c == '\r') return;
  if (c == '\n') {
    String line = buffer;
    buffer = "";
    handleCommand(line, ch, replyTo);
    return;
  }
  if (buffer.length() < LINE_MAX_LEN) buffer += c;
  else buffer = "";
}

void processSerial() {
  while (Serial.available()) feedLine(usbBuffer, (char)Serial.read(), CH_USB, &Serial);

#if ENABLE_WIFI
  if (serversStarted) {
    acceptTcp();
    if (tcpClient.fd() >= 0) {
      if (tcpClientAlive()) {
        while (tcpClient.available()) feedLine(tcpBuffer, (char)tcpClient.read(), CH_WIFI, &tcpClient);
      } else {
        tcpClient.stop();
        tcpBuffer = "";
      }
    }
    handleUdpDiscovery();
  }
#endif
  currentChannel = CH_USB;
  out = &Serial;
}

// ==========================================
// ANIMASI WAJAH + IDLE
// ==========================================
// ==========================================
// PERSONALITY ENGINE
// ==========================================
void personalityUpdate() {
  if (!personalityEnabled || !autoIdle || imuCalibrating) return;
  const unsigned long now = millis();

  // Satu burst guncangan dihitung sekali, bukan setiap sampel MPU.
  if (imuReady && imuMotionMagnitude >= 180.0f && !personalityShakeWasHigh) {
    personalityShakeWasHigh = true;
    if (now - personalityShakeWindow > PERSONALITY_SHAKE_WINDOW_MS) {
      personalityShakeWindow = now;
      personalityShakeCount = 0;
    }
    personalityShakeCount++;
    personalityLastActivity = now;
    if (personalityShakeCount >= 2) {
      currentExpression = ANGRY;
      moodStart = now;
      personalityMoodUntil = now + PERSONALITY_ANGRY_MS;
      setMsg("JANGAN DIGUNCANG!");
      buzzerBeep(520, 260);
      personalityShakeCount = 0;
      personalityShakeWindow = now;
      return;
    }
  }
  if (imuMotionMagnitude < 100.0f) personalityShakeWasHigh = false;

  // Gerakan yang cukup jelas membangunkan robot dari tidur.
  if (imuReady && (imuMotionMagnitude > 65.0f || fabs(imuPitch) > 18.0f || fabs(imuRoll) > 18.0f)) {
    personalityLastActivity = now;
    if (currentExpression == SLEEP || currentExpression == SLEEPY) {
      currentExpression = SURPRISED;
      moodStart = now;
      personalityMoodUntil = now + 2500UL;
      setMsg("OH! SUDAH BANGUN");
      buzzerBeep(1250, 90);
    }
  }

  // Emosi marah/terkejut sementara harus selesai sebelum tahap idle berikutnya.
  if (personalityMoodUntil && now < personalityMoodUntil) return;
  if (personalityMoodUntil && now >= personalityMoodUntil) {
    personalityMoodUntil = 0;
    currentExpression = NORMAL;
    moodStart = now;
  }

  const unsigned long idleFor = now - personalityLastActivity;
  Expression desired = NORMAL;
  if (idleFor >= PERSONALITY_SLEEP_MS) desired = SLEEP;
  else if (idleFor >= PERSONALITY_SLEEPY_MS) desired = SLEEPY;
  else if (idleFor >= PERSONALITY_BORED_MS) desired = SORRY;

  // Jangan menimpa ekspresi manual yang baru dipilih; biarkan tampil sebentar.
  if (now - moodStart < 5000UL && currentExpression != NORMAL &&
      currentExpression != SLEEP && currentExpression != SLEEPY) return;

  if (currentExpression != desired) {
    currentExpression = desired;
    moodStart = now;
    if (desired == SLEEP) {
      setMsg("Z z z...");
      buzzerBeep(420, 180);
    } else if (desired == SLEEPY) {
      setMsg("AKU MENGANTUK");
      buzzerBeep(700, 90);
    } else if (desired == SORRY) {
      setMsg("ADA YANG MAU MAIN?");
    } else if (desired == NORMAL) {
      setMsg("AKU SUDAH SEGAR");
    }
  }
}

void updateAnimation() {
  unsigned long now = millis();

  if (!blinking && now - lastBlink > nextBlink) { blinking = true; blinkStart = now; }
  if (blinking && now - blinkStart > 140) {
    blinking = false;
    lastBlink = now;
    nextBlink = 2500 + random(0, 3500);
  }

  if (autoIdle && now >= gazeHoldUntil && now - lastGaze > 1800) {
    gazeX = random(-6, 7);
    gazeY = random(-3, 4);
    lastGaze = now;
  }

  thinkFrame = (now / 300) % 4;

  // gerakan kecil sesekali agar terlihat "hidup" (hanya mode AI)
  if (robotMode == MODE_AI && autoIdle && autoGesture && servoEnabled &&
      currentExpression != SLEEP && currentExpression != SLEEPY &&
      !gestureBusy() && now >= nextIdleMove) {
    startGesture(findGesture("idle"));
    nextIdleMove = now + random(12000, 25000);
  }
}

// ==========================================
// PS4 (Bluepad32) + MENU
// ==========================================
#if ENABLE_PS4

#define DEADZONE    100
#define MENU_MASK   MISC_BUTTON_HOME   // tombol OPTIONS. Bila tidak bereaksi, lihat log "MISC: 0x...."
#define SHARE_MASK  MISC_BUTTON_BACK   // tombol SHARE

#define B_X        (1 << 0)
#define B_CIRCLE   (1 << 1)
#define B_SQUARE   (1 << 2)
#define B_TRIANGLE (1 << 3)
#define B_L1       (1 << 4)
#define B_R1       (1 << 5)
#define B_UP       (1 << 6)
#define B_DOWN     (1 << 7)
#define B_MENU     (1 << 8)
#define B_SHARE    (1 << 9)

ControllerPtr myControllers[BP32_MAX_GAMEPADS];
bool hadController = false;
uint32_t prevButtons = 0;
uint16_t lastMisc = 0;
unsigned long lastManualSend = 0;

enum MenuState { MENU_CLOSED, MENU_MAIN, MENU_GESTURE, MENU_FACE, MENU_STATUS, MENU_IDENTITY, MENU_CONTROLS, MENU_VERSION, MENU_IMU, MENU_GPS, MENU_CLOCK };
MenuState menuState = MENU_CLOSED;
int menuCursor = 0;
int identityPage = 0, controlsPage = 0;

const char* mainItems[] = {"AI MODE", "MANUAL MODE", "TEST GERAKAN", "STATUS SERVO", "PILIH WAJAH", "SENSOR MPU6050", "GPS STATUS", "IDENTITAS ROBOT", "FUNGSI TOMBOL", "VERSI PROGRAM", "TES BUZZER", "JAM & SHOLAT"};
const int MAIN_COUNT = 12;

void onConnectedController(ControllerPtr ctl) {
  for (int i = 0; i < BP32_MAX_GAMEPADS; i++) {
    if (myControllers[i] == nullptr) {
      myControllers[i] = ctl;
      setPs4Indicator(true);
      hadController = true;
      prevButtons = 0;
      menuState = MENU_CLOSED;
      emotionPost(HAPPY, EMO_DEVICE, 3500UL, "PS4 TERHUBUNG");
      buzzerBeep(1500, 100);
      Serial.println("PS4 CONNECTED - LED GPIO2 ON");
      return;
    }
  }
}

void onDisconnectedController(ControllerPtr ctl) {
  for (int i = 0; i < BP32_MAX_GAMEPADS; i++) {
    if (myControllers[i] == ctl) {
      myControllers[i] = nullptr;
      bool anotherConnected = false;
      for (int j = 0; j < BP32_MAX_GAMEPADS; j++) {
        if (myControllers[j] != nullptr && myControllers[j]->isConnected()) {
          anotherConnected = true;
          break;
        }
      }
      setPs4Indicator(anotherConnected);
      Serial.println(anotherConnected ? "PS4 CONTROLLER DISCONNECTED - OTHER CONTROLLER ACTIVE" : "PS4 DISCONNECTED - LED GPIO2 OFF");
      if (!anotherConnected) { emotionPost(SORRY, EMO_DEVICE, 3500UL, "PS4 TERPUTUS"); buzzerBeep(650, 180); }
      return;
    }
  }
}

ControllerPtr getController() {
  for (int i = 0; i < BP32_MAX_GAMEPADS; i++)
    if (myControllers[i] && myControllers[i]->isConnected()) return myControllers[i];
  return nullptr;
}

uint32_t readButtons(ControllerPtr ctl) {
  uint32_t m = 0;
  if (ctl->a()) m |= B_X;
  if (ctl->b()) m |= B_CIRCLE;
  if (ctl->x()) m |= B_SQUARE;
  if (ctl->y()) m |= B_TRIANGLE;
  if (ctl->l1()) m |= B_L1;
  if (ctl->r1()) m |= B_R1;
  uint8_t d = ctl->dpad();
  if (d & DPAD_UP)   m |= B_UP;
  if (d & DPAD_DOWN) m |= B_DOWN;
  uint16_t misc = ctl->miscButtons();
  if (misc != lastMisc) { if (misc) Serial.printf("MISC: 0x%04X\n", misc); lastMisc = misc; }
  if (misc & MENU_MASK)  m |= B_MENU;
  if (misc & SHARE_MASK) m |= B_SHARE;
  return m;
}

void emergencyStopNow(const char* source) {
  stopGesture();
  servoEnabled = false;
  emergencyStopLatched = true;
  Serial2.print("~ST");
  lastSscSend = millis();
  setMsg("E-STOP AKTIF");
  Serial.print("EMERGENCY STOP LATCHED: "); Serial.println(source);
  Serial.println("Aktifkan kembali hanya setelah pemeriksaan dan perintah emergencyreset + servoon via USB.");
}

void manualServo(int x) {
  if (!servoEnabled || gestureBusy()) return;
  int target;
  if (abs(x) < DEADZONE) {
    target = svCtr;
  } else {
    int sgn = x > 0 ? 1 : -1;
    int mag = constrain(abs(x) - DEADZONE, 0, 512 - DEADZONE);
    int span = (sgn > 0) ? (svMax - svCtr) : (svCtr - svMin);
    target = svCtr + sgn * map(mag, 0, 512 - DEADZONE, 0, span);
  }
  target = constrain(target, svMin, svMax);
  if (abs(target - svPos) >= 6 && millis() - lastManualSend >= 60) {
    int t = constrain(abs(target - svPos) / 2, 100, 600);
    if (sscMove(target, t)) lastManualSend = millis();
  }
}

void closeMenu() { menuState = MENU_CLOSED; }

void menuHandle(uint32_t pressed) {
  if (pressed & (B_SQUARE | B_MENU)) {
    if (menuState == MENU_MAIN) closeMenu();
    else { menuState = MENU_MAIN; }
    return;
  }

  if (menuState == MENU_IDENTITY) {
    if (pressed & (B_UP | B_DOWN)) identityPage = (identityPage + 1) % 2;
    return;
  }
  if (menuState == MENU_CONTROLS) {
    if (pressed & (B_UP | B_DOWN)) controlsPage = (controlsPage + 1) % 2;
    return;
  }
  if (menuState == MENU_STATUS || menuState == MENU_VERSION || menuState == MENU_IMU || menuState == MENU_CLOCK) return;
  if (menuState == MENU_GPS) {
    if (pressed & B_X) {
      if (gnssLockEnabled) gpsUnlock(&Serial);
      else gpsSetLock(GNSS_DEFAULT_LOCK_RADIUS_M, &Serial);
    }
    return;
  }

  int count = (menuState == MENU_MAIN) ? MAIN_COUNT : (menuState == MENU_FACE ? EXPRESSION_COUNT : GESTURE_MENU_COUNT);
  if (pressed & B_UP)   menuCursor = (menuCursor + count - 1) % count;
  if (pressed & B_DOWN) menuCursor = (menuCursor + 1) % count;
  if (!(pressed & B_X)) return;

  if (menuState == MENU_MAIN) {
    switch (menuCursor) {
      case 0: setMode(MODE_AI);     closeMenu(); break;
      case 1: setMode(MODE_MANUAL); closeMenu(); break;
      case 2: menuState = MENU_GESTURE; menuCursor = 0; break;
      case 3: menuState = MENU_STATUS; break;
      case 4: menuState = MENU_FACE; menuCursor = 0; break;
      case 5: menuState = MENU_IMU; break;
      case 6: menuState = MENU_GPS; break;
      case 7: menuState = MENU_IDENTITY; identityPage = 0; break;
      case 8: menuState = MENU_CONTROLS; controlsPage = 0; break;
      case 9: menuState = MENU_VERSION; break;
      case 10: buzzerBeep(1300, 180); setMsg("BUZZER TEST"); closeMenu(); break;
      case 11: menuState = MENU_CLOCK; break;
    }
  } else if (menuState == MENU_GESTURE) {
    if (servoEnabled) { startGesture(menuCursor); setMsg(gestureMenuItems[menuCursor]); }
    else setMsg("SERVO STOP");
    closeMenu();
  } else if (menuState == MENU_FACE) {
    setExpression(menuCursor, true);
    setMsg(EXPRESSION_NAMES[menuCursor]);
    closeMenu();
  }
}

void processController(ControllerPtr ctl) {
  uint32_t now = readButtons(ctl);
  uint32_t pressed = now & ~prevButtons;
  prevButtons = now;

  if (pressed) {
    personalityLastActivity = millis();
    personalityMoodUntil = 0;
    if (currentExpression == SLEEP || currentExpression == SLEEPY) {
      currentExpression = HAPPY;
      moodStart = millis();
      setMsg("HALO! AKU BANGUN");
      buzzerBeep(1100, 100);
    }
  }

  if (pressed & B_SHARE) { emergencyStopNow("PS4 SHARE"); return; }

  if (menuState != MENU_CLOSED) { menuHandle(pressed); return; }
  if (pressed & B_MENU) { menuState = MENU_MAIN; menuCursor = 0; return; }

  if (robotMode == MODE_AI) {
    // Mode AI: tombol hanya mengganti ekspresi (+ gerakan terkait)
    if (pressed & B_X)        setExpression(HAPPY, true);
    if (pressed & B_CIRCLE)   setExpression(SORRY, true);
    if (pressed & B_SQUARE)   setExpression(ANGRY, true);
    if (pressed & B_TRIANGLE) setExpression(THINKING, true);
    if (pressed & B_L1)       setExpression(SLEEPY, true);
    if (pressed & B_R1)       setExpression(THINKING, true);
  } else {
    // Mode MANUAL: stik kiri = servo, tombol = gerakan
    if (pressed & B_X)        { stopGesture(); sscMove(svCtr, 500); }
    if (pressed & B_CIRCLE)   startGesture(findGesture("wave"));
    if (pressed & B_SQUARE)   startGesture(findGesture("nod"));
    if (pressed & B_TRIANGLE) startGesture(findGesture("shake"));
    if (pressed & B_L1)       startGesture(findGesture("sweep"));
    if (pressed & B_R1)       startGesture(findGesture("peek"));
    manualServo(ctl->axisX());
  }
}

// ---------- tampilan menu ----------
void drawHeader(const char* title) {
  display.clearDisplay();
  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);
  display.setCursor(0, 0);
  display.print(title);
  display.drawLine(0, 9, 127, 9, SSD1306_WHITE);
}

void drawLV(int y, const char* label, const String& value) {
  display.setCursor(0, y);
  display.print(label);
  display.setCursor(48, y);
  String v = value;
  if (v.length() > 13) v = v.substring(0, 13);
  display.print(v);
}

void drawList(const char* title, const char* const* items, int count, int cursor) {
  drawHeader(title);
  int first = cursor - 2;
  if (first > count - 5) first = count - 5;
  if (first < 0) first = 0;
  for (int i = 0; i < 5 && first + i < count; i++) {
    int y = 13 + i * 10;
    if (first + i == cursor) { display.fillRect(0, y - 1, 128, 10, SSD1306_WHITE); display.setTextColor(SSD1306_BLACK); }
    else display.setTextColor(SSD1306_WHITE);
    display.setCursor(4, y);
    display.print(items[first + i]);
  }
  display.setTextColor(SSD1306_WHITE);
  display.display();
}

void drawMenu() {
  if (!oledReady) return;
  switch (menuState) {
    case MENU_MAIN:    drawList("MENU", mainItems, MAIN_COUNT, menuCursor); break;
    case MENU_GESTURE: drawList("TEST GERAKAN", gestureMenuItems, GESTURE_MENU_COUNT, menuCursor); break;
    case MENU_FACE:    drawList("PILIH WAJAH", EXPRESSION_NAMES, EXPRESSION_COUNT, menuCursor); break;

    case MENU_STATUS:
      drawHeader("STATUS SERVO");
      drawLV(13, "MODE",   modeName());
      drawLV(22, "SERVO",  String("CH") + svCh + (servoEnabled ? " ON" : " STOP"));
      drawLV(31, "POSISI", String(svPos));
      drawLV(40, "BATAS",  String(svMin) + "-" + svMax);
      drawLV(49, "SSC",    String(sscStatusText()));
      display.display();
      break;

    case MENU_IDENTITY:
      drawHeader(identityPage == 0 ? "IDENTITAS 1/2" : "KONEKSI 2/2");
      if (identityPage == 0) {
        drawLV(13, "NAMA", robotName);
        drawLV(22, "ID",   robotId);
        drawLV(31, "FW",   String(FIRMWARE));
        drawLV(40, "PROFIL", deviceProfile);
        drawLV(49, "SSC BAUD", String(sscBaud));
      } else {
        drawLV(13, "WIFI", String(wifiStateText()));
        drawLV(22, "SSID", wifiIsConnected() ? liveSsid() : String("-"));
        drawLV(31, "IP",   wifiIsConnected() ? liveIp() : String("-"));
        drawLV(40, "RSSI", wifiIsConnected() ? String(liveRssi()) + " dBm" : String("-"));
        drawLV(49, "URMK", urmkAppConnected() ? "CONNECTED" : "DISCONNECTED");
      }
      display.display();
      break;

    case MENU_CONTROLS:
      drawHeader(controlsPage == 0 ? "TOMBOL AI 1/2" : "TOMBOL MANUAL 2/2");
      display.setCursor(0, 13);
      if (controlsPage == 0) {
        display.println("X   : happy");
        display.println("O   : sad");
        display.println("[]  : angry");
        display.println("TRI : curious");
        display.println("L1/R1: sleepy/think");
      } else {
        display.println("Stik kiri: servo");
        display.println("X: tengah  O: wave");
        display.println("[]: nod  TRI: shake");
        display.println("L1: sweep R1: peek");
        display.println("SHARE: STOP darurat");
      }
      display.display();
      break;

    case MENU_VERSION:
      drawHeader("VERSI PROGRAM");
      display.setCursor(0, 16); display.println(robotName);
      display.println(FIRMWARE);
      display.println("Servo: RTRobot SSC");
      display.print("Dev: VOLIOFUN");
      display.display();
      break;

    case MENU_IMU:
      drawHeader("MPU6050 LIVE");
      if (!imuReady) {
        display.setCursor(0, 20); display.println("SENSOR TIDAK ADA");
        display.println("Cek SDA21 SCL22");
        display.println("VCC 3.3V / ADDR 68");
      } else {
        drawLV(13, "PITCH", String(imuPitch, 1) + " deg");
        drawLV(23, "ROLL", String(imuRoll, 1) + " deg");
        drawLV(33, "GYRO", String(imuMotionMagnitude, 0) + " dps");
        drawLV(43, "EVENT", String(imuEventText));
        display.setCursor(0, 55); display.print("X=tilt / shake auto");
      }
      display.display();
      break;

    case MENU_CLOCK: {
      struct tm ti;
      bool haveTime = getLocalClock(ti);
      char head[22];
      if (haveTime) snprintf(head, sizeof(head), "JAM WIB %02d:%02d", ti.tm_hour, ti.tm_min);
      else snprintf(head, sizeof(head), "JAM WIB BELUM SYNC");
      drawHeader(head);
      if (haveTime) prayerRefresh(ti);
      if (!haveTime) {
        display.setCursor(0, 23); display.println("MENUNGGU NTP WIFI");
        display.println("Sambungkan Wi-Fi");
      } else if (!todayPrayer.valid) {
        display.setCursor(0, 23); display.println("WAKTU SHOLAT: -");
        display.println("TUNGGU GPS VALID");
        display.print("SAT: "); display.println(gnssSatellites);
      } else {
        drawLV(12, "SUBUH", formatPrayerMinute(todayPrayer.fajr));
        drawLV(22, "DZUHUR", formatPrayerMinute(todayPrayer.dhuhr));
        drawLV(32, "ASHAR", formatPrayerMinute(todayPrayer.asr));
        drawLV(42, "MAGHRIB", formatPrayerMinute(todayPrayer.maghrib));
        drawLV(52, "ISYA", formatPrayerMinute(todayPrayer.isha));
      }
      display.display();
      break;
    }

    case MENU_GPS:
      drawHeader("GNSS TEL0157 LIVE");
      if (!gnssReady) {
        display.setCursor(0,18); display.println("GNSS TIDAK TERDETEKSI");
        display.println("Cek I2C 0x20 / switch");
      } else {
        drawLV(13, "FIX*", gnssDataValid ? "DATA VALID" : "MENUNGGU");
        drawLV(23, "SAT", String(gnssSatellites));
        drawLV(33, "LAT", String(gnssLatitude,5));
        drawLV(43, "LON", String(gnssLongitude,5));
        drawLV(53, "LOCK", gnssLockEnabled ? (String("ON ")+String(gnssLockRadiusM,0)+"m") : "OFF");
      }
      display.display();
      break;

    default: break;
  }
}
#endif  // ENABLE_PS4

// ==========================================
// SETUP & LOOP
// ==========================================
void setup() {
  Serial.setRxBufferSize(1024);   // baris panjang dari aplikasi PC (harus sebelum begin)
  Serial.begin(115200);
  delay(300);

  pinMode(BUZZER_PIN, OUTPUT);
  noTone(BUZZER_PIN);
  buzzerReady = true;

  rgbInit();

  Wire.begin(OLED_SDA, OLED_SCL);
  Wire.setClock(400000);          // OLED lebih cepat -> loop tidak lama tertahan
  oledReady = display.begin(SSD1306_SWITCHCAPVCC, OLED_ADDRESS);
  if (!oledReady) Serial.println("OLED TIDAK DITEMUKAN (program tetap jalan)");

  loadRobotIdentity();
  imuLoadOffsets();
  imuBegin();
  if (!imuReady) Serial.println("IMU MPU6050 TIDAK DITEMUKAN (program tetap jalan)");
  gpsInit();
  sscBegin();
  randomSeed(esp_random());

#if ENABLE_PS4
  pinMode(PS4_LED_PIN, OUTPUT);
  digitalWrite(PS4_LED_PIN, PS4_LED_INACTIVE);
  ps4LedReady = true;
  setPs4Indicator(false);
  BP32.setup(&onConnectedController, &onDisconnectedController);
#endif

#if ENABLE_WIFI
  if (wifiConfigured) startWifiConnect();
#endif

  showBootScreen();
  delay(1800);

  currentExpression = HAPPY;
  moodStart = millis();
  emotionPost(SURPRISED, EMO_INTERACTION, 2800UL, "SELAMAT DATANG!");
  personalityLastActivity = millis();
  personalityMoodUntil = 0;
  lastBlink = millis();
  nextIdleMove = millis() + 15000;

  // posisi awal: tengah (SSC juga default 1500)
  sscMove(svCtr, 800);

  Serial.println();
  Serial.println("NARAYAN HUMANOID CORE v1.8.2 RGB STATUS READY");
  Serial.print("ROBOT: "); Serial.print(robotName); Serial.print("  ID: "); Serial.println(robotId);
  Serial.print("SSC  : baud "); Serial.print(sscBaud); Serial.print(", servo ch "); Serial.print(svCh);
  Serial.print(", batas "); Serial.print(svMin); Serial.print("-"); Serial.println(svMax);
  Serial.println("Ketik 'help' untuk daftar perintah.");
}

void loop() {
  processSerial();
#if ENABLE_WIFI
  updateWifi();
#endif
  sscPoll();
  rgbUpdate();
  imuUpdateCal();
  imuUpdateMotion();
  personalityUpdate();
  gpsUpdate();
  emotionGpsUpdate();
  emotionUpdate();
  clockPrayerUpdate();
  buzzerUpdate();
  updateGesture();
  updateAnimation();

#if ENABLE_PS4
  BP32.update();
  ControllerPtr ctl = getController();
  if (ctl != nullptr) {
    hadController = true;
    if (ctl->hasData()) processController(ctl);
  } else if (hadController) {
    // PS4 putus: kembali ke mode AI, matikan indikator, dan kunci output servo.
    hadController = false;
    prevButtons = 0;
    menuState = MENU_CLOSED;
    setPs4Indicator(false);
    if (robotMode != MODE_AI) setMode(MODE_AI);
    emergencyStopNow("PS4 DISCONNECTED");
    setMsg("PS4 TERPUTUS");
  }
#endif

  if (millis() - lastDisplay >= 100) {
    lastDisplay = millis();
#if ENABLE_PS4
    if (menuState != MENU_CLOSED) drawMenu();
    else
#endif
    drawFace();
  }
}
