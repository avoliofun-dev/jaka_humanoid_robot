# NARAYAN HUMANOID — Dokumentasi Proyek & Peta Jalan

Versi dokumen 1.0 · 8 Desember 2026
Pengembang: VOLIOFUN (Narendra)

Dokumen ini merangkum proyek dari awal (menghubungkan ESP32 dengan RTRobot SSC) sampai cara menjalankannya, 
lalu menyusun tahap pengembangan berikutnya hingga robot bisa **berjalan, mengobrol, dan bernalar** seperti kecerdasan buatan.

---

## Daftar isi

1. [Ringkasan & arsitektur](#1-ringkasan--arsitektur)
2. [Isi proyek (daftar file)](#2-isi-proyek-daftar-file)
3. [Perangkat keras & wiring](#3-perangkat-keras--wiring)
4. [Protokol RTRobot SSC (yang sudah terbukti)](#4-protokol-rtrobot-ssc-yang-sudah-terbukti)
5. [Firmware ESP32](#5-firmware-esp32)
6. [Aplikasi PC](#6-aplikasi-pc)
7. [Brain (otak AI)](#7-brain-otak-ai)
8. [Cara menjalankan dari nol](#8-cara-menjalankan-dari-nol)
9. [Pemecahan masalah](#9-pemecahan-masalah)
10. [Keselamatan](#10-keselamatan)
11. [Riwayat pengembangan & pelajaran](#11-riwayat-pengembangan--pelajaran)
12. [Status pengujian (jujur)](#12-status-pengujian-jujur)
13. [Peta jalan sampai robot berjalan, mengobrol, dan bernalar](#13-peta-jalan-sampai-robot-berjalan-mengobrol-dan-bernalar)
14. [Lampiran](#14-lampiran)

---

## 1. Ringkasan & arsitektur

Prinsip utama: **ESP32 adalah tubuh, PC adalah otak.** Model bahasa (LLM) berjalan di PC, 
jadi tidak ada API key di firmware dan robot tetap ringan.

```
                     ┌──────────────────────── PC ────────────────────────┐
  suara / teks ───►  │  narayan_humanoid_brain.py   (LLM: Claude/Ollama)   │
                     │  narayan_humanoid_app.py     (panel kontrol)        │
                     └───────────────┬───────────────────┬─────────────────┘
                                     │ USB serial 115200 │ WiFi TCP 7788 / UDP 7789
                                     │ (semua perintah)  │ (info, verifikasi, wajah)
                     ┌───────────────▼───────────────────▼─────────────────┐
                     │  ESP32 DevKit  —  firmware NARAYAN_HUMANOID_v1_1    │
                     │  • wajah OLED 7 ekspresi   • identitas + Link Key   │
                     │  • gerakan (gesture)       • PS4 (Bluepad32)        │
                     └───────────────┬─────────────────────────────────────┘
                                     │ UART2: GPIO16 (RX) / GPIO17 (TX), 115200 8N1
                     ┌───────────────▼─────────────────────────────────────┐
                     │  RTRobot 32 Servo Controller (SSC) VER 3.2          │
                     │  perintah ASCII  #1P1500T500D0\r\n  → balas "OK"    │
                     └───────────────┬─────────────────────────────────────┘
                                     │ PWM + daya servo (terminal biru)
                                  [ servo 1..32 ]
```

Aturan jalur komunikasi (dipaksa oleh firmware):

| Jalur | Boleh | Tidak boleh |
|---|---|---|
| **USB** | semua perintah: servo, gerakan, konfigurasi, WiFi, Link Key | — |
| **WiFi** | info robot, verifikasi identitas, ganti wajah | menggerakkan servo, mengubah konfigurasi |
| **PS4** | ekspresi, gerakan, menu, STOP darurat | konfigurasi |

---

## 2. Isi proyek (daftar file)

| File | Fungsi | Status |
|---|---|---|
| `NARAYAN_HUMANOID_v1_1.ino` | **Firmware yang direkomendasikan.** Perintah `ssc` diperpanjang (440 karakter),
 buffer RX 1024 byte, I2C OLED 400 kHz | dibuat, belum dikompilasi |
| `NARAYAN_HUMANOID_v1_0.ino` | Firmware dasar. Sudah **berhasil dikompilasi** (90% flash pada partisi default) | dikompilasi |
| `narayan_humanoid_app.py` | Aplikasi desktop (Tkinter): kontrol, panel 32 servo, action group, status, konfigurasi, 
konsol | logika diuji, jendela belum |
| `narayan_humanoid_brain.py` | Otak AI: LLM di PC → wajah + gerakan robot | diuji dengan simulasi & robot palsu |
| `NARAYAN_HUMANOID_PROYEK.md` | Dokumen ini | — |

Referensi yang kamu berikan (bukan bagian kode kita): `RTRobot-Servo-Motor-Controller-User-Instruction.pdf` 
(manual Ver 3.4), `ServoController.exe` (software PC resmi), `NARAYAN_VOLIOFUN_INTEGRATED_v1_4.ino` (robot beroda), `
narayan_brain.py` (otak versi robot beroda).

Bahan yang tersimpan di komputer (otomatis): `~/.narayan_humanoid.json` (Link Key, hanya bila dicentang di aplikasi), 
`~/.narayan_humanoid_memori.json` (ingatan percakapan, hanya bila `--memori`).

---

## 3. Perangkat keras & wiring

### Komponen

| Komponen | Keterangan |
|---|---|
| ESP32 DevKit | CH340, USB-C, ESP32 klasik (bukan S3/C3: Bluepad32 butuh Bluetooth Classic) |
| RTRobot 32 Servo Controller | PCB "VER 3.2", manual Ver 3.4; CPU 32-bit, 1 µs, 16 MB flash, mendukung servo 9g–55g |
| OLED SSD1306 128×64 I2C | alamat 0x3C |
| Servo | saat ini **1 buah** di channel 1 |
| Controller PS4 | opsional (Bluepad32) |
| Catu daya servo | 4.2–7.2 V, arus cukup untuk servo yang dipakai |

### Wiring

| ESP32 | Tujuan | Catatan |
|---|---|---|
| GPIO16 (RX2) | **TX** SSC | disilang |
| GPIO17 (TX2) | **RX** SSC | disilang |
| GND | GND SSC | **wajib common** |
| GPIO21 (SDA) | OLED SDA | |
| GPIO22 (SCL) | OLED SCL | |
| 3V3 / GND | OLED VCC / GND | |

Header UART SSC ada di pojok kiri atas board, berlabel **GND 5V TX RX**.

### Daya (penting)

- Daya servo masuk lewat **terminal biru** SSC (4.2–7.2 V). **Jangan** dari pin ESP32.
- Daya CPU SSC dari USB-C **atau** pin 5V, **tidak boleh keduanya sekaligus**.
- LED merah = daya CPU; LED hijau = daya servo.
- Pad VCC/GND/VDD di belakang board (terlihat bekas solder di fotomu) berkaitan dengan jumper daya. Manual: 
jangan memakai antarmuka VDD untuk daya servo.
- Servo kecil bisa lewat USB, tapi servo besar atau banyak servo butuh catu daya terpisah dengan arus memadai.

---

## 4. Protokol RTRobot SSC (yang sudah terbukti)

Dari manual dan hasil uji di robot kita:

| Hal | Nilai |
|---|---|
| Baud UART | **115200** pada unit kita (default manual 9600; bisa diubah lewat software PC: 4800–115200) |
| Format | 8 data bit, tanpa paritas, 1 stop bit |
| Port USB controller | selalu 115200 |
| Channel | **1–32** (bukan 0–31) |
| Satu servo | `#1P1500T1000D800\r\n` |
| Beberapa servo | `#1P1500#2P1200T1000D800\r\n` |
| `P` | posisi 500–2500 µs (1500 = tengah) |
| `T` | waktu gerak 100–9999 ms |
| `D` | jeda sebelum instruksi berikutnya 100–9999 ms |
| Jalankan action group | `G1F3\r\n` (group 1, 3 kali) |
| Hentikan action group | `~ST` |
| Balasan | controller membalas `OK` setelah instruksi selesai |

Hal yang **belum diketahui** (tidak ada di manual): protokol *Download / Read / Erase* action group ke flash controller,
 *hardware settings* (nilai awal servo, deviasi, buzzer, auto-run), dan *flash password*. Detail ada di bagian peta jalan.

---

## 5. Firmware ESP32

### 5.1 Fitur

- **Wajah OLED**: normal, happy, sad, angry, curious, sleepy, think; berkedip dan melirik otomatis.
- **Identitas permanen (NVS)**: nama, ID unik dari chip (`NR-XXXXXXXXXXXX`), profil, pengaturan idle,
 **Link Key 16 byte** (dibuat acak saat boot pertama).
- **Protokol `@URMK`**: `urmk.hello`, `urmk.info`, `urmk.auth <nonce>` (bukti identitas HMAC-SHA256 dengan nonce acak). 
Penemuan otomatis lewat UDP `URMK?` ke port 7789.
- **Driver SSC** non-blocking, membaca balasan `OK`, status `LINK OK` / `NO REPLY`.
- **Gerakan servo** bernama: `wave`, `nod`, `shake`, `sweep`, `peek`, `droop`, `think`, `idle`. 
Berupa urutan selisih posisi dari titik tengah, selalu dipotong ke batas servo.
- **Ekspresi → gerakan** (hanya dari USB/PS4, tidak dari WiFi): happy→wave, sad/sleepy→droop, angry→shake, curious→peek, think→think.
- **Gerakan idle** kecil sesekali di mode AI agar robot terlihat hidup.
- **Mode**: `AI` (default) dan `MANUAL` (stik PS4 menggerakkan servo).
- **PS4 (Bluepad32)** dengan menu OPTIONS dan STOP darurat (SHARE).

### 5.2 Nilai default

| Pengaturan | Default |
|---|---|
| Channel servo | 1 |
| Batas servo (`servolimit`) | **1000–2000** (sengaja sempit; lebarkan setelah mekanik dikenal) |
| Posisi tengah | 1500 |
| Baud SSC | 115200 |
| Auto gesture / auto idle | ON |
| Port TCP / UDP | 7788 / 7789 |

### 5.3 Perintah serial (USB, 115200; ketik `help`)

| Kelompok | Perintah |
|---|---|
| Wajah | `normal happy sad angry curious sleepy think` · `lookleft lookright center idle` |
| Info | `help` `identity` `memory` `status` `wifi` |
| Servo | `servo <500-2500>` · `servo center` · `do <wave\|nod\|shake\|sweep\|peek\|droop\|think>` |
| Konfigurasi servo | `servoch <1-32>` · `servolimit <min> <max>` · `servocenter <pos>` · `servoon` · `servooff` ·
 `autogesture on\|off` · `mode ai\|manual` |
| SSC | `sscbaud <4800…115200>` (sisi ESP32) · `group <n> [kali]` · `groupstop` · `ssc <teks mentah>` |
| Identitas | `setname` · `setprofile` · `setidle on\|off` |
| WiFi | `setwifi <ssid>\|<password>` · `clearwifi` |
| Kunci | `pairkey` (tampilkan Link Key) · `resetkey` (buat baru) |
| URMK | `urmk.hello` · `urmk.info` · `urmk.auth <nonce_hex>` |

Catatan penting:
- `ssc <teks>` meneruskan teks **apa adanya** ke SSC, jadi **tidak** terkena `servolimit`. Aplikasi PC yang membatasi posisi. Mulai v1.1, 
`ssc` ikut mati saat `servooff`.
- **STOP tidak melepas torsi.** SSC tidak punya perintah itu. `servooff` hanya berhenti mengirim perintah baru; servo menahan posisi.
 Untuk memutus tenaga, putus daya terminal biru.

### 5.4 Kontrol PS4

| Mode | Tombol |
|---|---|
| **AI** | X = happy · O = sad · □ = angry · △ = curious · L1 = sleepy · R1 = think |
| **MANUAL** | stik kiri (kiri/kanan) = servo · X = ke tengah · O = wave · □ = nod · △ = shake · L1 = sweep · R1 = peek |
| Semua mode | **OPTIONS** = buka/tutup menu · **SHARE** = STOP darurat (tekan lagi untuk aktif) |

Menu: AI MODE, MANUAL MODE, TEST GERAKAN, STATUS SERVO, IDENTITAS ROBOT (2 halaman), FUNGSI TOMBOL, 
VERSI PROGRAM. Navigasi dengan D-pad atas/bawah, pilih dengan X, kembali dengan □.

Bila tombol OPTIONS/SHARE tidak bereaksi, lihat log `MISC: 0x....` di serial monitor, 
lalu ubah `MENU_MASK` / `SHARE_MASK` di firmware. Bila PS4 putus, robot kembali ke mode AI dan servo tidak digerakkan tiba-tiba.

### 5.5 Pengaturan Arduino IDE

- Board: **ESP32 Dev Module** dari paket board **esp32_bluepad32** (diperlukan Bluepad32).
- **Partition Scheme: "Huge APP (3MB No OTA/1MB SPIFFS)"**. Dengan partisi default ukuran sudah 90%.
- Library: Adafruit GFX, Adafruit SSD1306. Tanpa PS4: set `#define ENABLE_PS4 0`.
- Aturan Arduino IDE yang pernah menggigit kita: enum yang dipakai sebagai parameter fungsi harus dideklarasikan 
**sebelum fungsi pertama** (lihat bagian riwayat).

---

## 6. Aplikasi PC

`narayan_humanoid_app.py` (Python 3.8+, `pip install pyserial`; Tkinter sudah ikut Python di Windows).

| Tab | Isi |
|---|---|
| **Kontrol** | ekspresi, arah pandang, mode AI/MANUAL, gerakan, slider servo, **STOP SERVO**, jalankan action group SSC |
| **Panel SSC & Action Group** | panel 32 servo (alias, ON/OFF, slider, batas min/max global), slider **All Channel**, 
Speed/Delay, daftar instruksi (Add/Edit/Delete/Clear/Naik/Turun/Coba), Run/Stop/Loop, Import/Export, simpan/muat panel |
| **Status & Identitas** | status realtime, verifikasi identitas dengan Link Key |
| **Konfigurasi (USB)** | channel, batas, tengah, baud SSC, nama, profil, WiFi robot, Link Key baru |
| **Konsol** | perintah mentah ke ESP32, atau teks langsung ke SSC |

Perilaku penting:
- Hanya **S1** yang aktif di panel (robot baru punya 1 servo). Aktifkan servo lain dengan mencentang.
- Semua posisi **dipotong ke batas min/max** panel (default 1000–2000) sebelum dikirim.
- Saat panel dipakai, aplikasi otomatis mengirim `mode manual` agar gerakan idle/ekspresi tidak menimpa (bisa dimatikan).
- Lewat WiFi, kontrol servo dan konfigurasi dinonaktifkan (sesuai firmware).
- **Run** action group dijalankan dari PC (online), bukan dari flash controller. Tombol Download/Read/Erase 
sengaja dinonaktifkan (protokol belum diketahui).
- Format file Export adalah format kita sendiri (`[G0] alias` lalu satu instruksi per baris), belum dipastikan
 kompatibel dengan Export software RTRobot.
- Firmware v1.0: perintah dipecah ≤ 90 karakter (tidak serempak). Firmware v1.1: serempak sampai 32 servo.

Jadikan `.exe`: `pip install pyinstaller` lalu `pyinstaller --onefile --noconsole narayan_humanoid_app.py`.

---

## 7. Brain (otak AI)

`narayan_humanoid_brain.py`: LLM di PC memutuskan **apa yang diucapkan, ekspresi, dan gerakan**.

```
teks Anda → LLM → {"ucap":"Halo!","ekspresi":"happy","gerakan":"wave"}
                      → robot: think → happy → do wave  →  idle
```

### 7.1 Tiga otak

| Opsi | Kebutuhan | Catatan |
|---|---|---|
| `--otak claude` | `pip install anthropic`, env `ANTHROPIC_API_KEY` | model default `claude-sonnet-5-5` (ubah dengan `--model`);
 berbayar; penalaran terkuat |
| `--otak ollama` | Ollama berjalan, `ollama pull <model>` | gratis & offline; default `qwen2.5:1.5b`.
 Model kecil sering melanggar format JSON; **disarankan `qwen2.5:3b` atau lebih besar** |
| `--otak offline` | tidak ada | aturan kata kunci; untuk uji robot dan cadangan |

### 7.2 Jalur ke robot

| Opsi | Kemampuan |
|---|---|
| `--usb COM6` | wajah **dan** gerakan servo. Kabel USB dianggap tepercaya. Brain mengirim `mode ai` saat mulai |
| `--robot 192.168.1.50 --link-key <32hex>` | **hanya wajah.** Identitas diverifikasi HMAC **sebelum** perintah apa pun |
| `--simulasi` | robot tiruan, mencetak perintah ke layar |

Link Key diambil lewat USB (`pairkey`) atau aplikasi PC; juga dibaca dari env `NARAYAN_LINK_KEY` atau `~/.narayan_humanoid.json`.

### 7.3 Keselamatan di brain

- **Daftar putih.** LLM hanya boleh memilih ekspresi, arah pandang, dan gerakan bernama. `ssc`, `servo <pos>`, `
setwifi`, `pairkey`, dan sebagainya **tidak mungkin** dikirim oleh LLM (diuji). Keluaran yang aneh dibuang atau diganti `normal` / `none`.
- Perintah sistem (`/stop`, `/aktif`) hanya dari pengguna, tidak dari LLM.
- Besar gerakan ditentukan firmware dan `servolimit`, bukan oleh LLM.
- Perbaikan dari versi roda: riwayat percakapan dipangkas **dalam pasangan** dan selalu dimulai dari pesan `user`.
 Versi roda memangkas dengan `[-20:]`, yang pada putaran ke-11 menghasilkan riwayat diawali `assistant` dan membuat API Claude menolak.

### 7.4 Perintah di dalam percakapan

`/status` · `/stop` · `/aktif` · `/ekspresi <nama>` · `/gerak <nama>` (USB) · `/lupa` · `/help` · `keluar`

Opsi lain: `--suara` (pyttsx3), `--memori` (simpan riwayat), `--tanpa-gerak` (hanya wajah), `--daftar-port`.

---

## 8. Cara menjalankan dari nol

### Langkah A — Siapkan software

1. **Driver CH340** (bila Windows tidak mengenali ESP32).
2. **Arduino IDE** + paket board **esp32_bluepad32** + library Adafruit GFX & SSD1306.
3. **Python 3.8+**, lalu:
   ```
   pip install pyserial anthropic pyttsx3
   ```
4. (Opsional, otak lokal) **Ollama**: `ollama pull qwen2.5:3b`.

### Langkah B — Rangkai perangkat keras

Ikuti bagian 3. Pastikan GND common dan daya servo dari terminal biru.

### Langkah C — Upload firmware

1. Buka `NARAYAN_HUMANOID_v1_1.ino`.
2. Tools → Board: ESP32 Dev Module (esp32_bluepad32); **Partition Scheme: Huge APP**.
3. Pilih port COM, **tutup Serial Monitor dan program lain yang memakai port**, lalu Upload.
4. Bila gagal "port doesn't exist": lihat bagian 9.

### Langkah D — Tes pertama (Serial Monitor, 115200, "Newline")

```
status              → SSC harus LINK OK setelah servo digerakkan
servo center
servolimit 1000 2000     (sesuaikan dengan mekanik asli)
do wave
happy
```

### Langkah E — Aplikasi PC

```
python narayan_humanoid_app.py
```
Pilih COM → **Hubungkan** → tab Status (cek `SSC = LINK OK`) → tab Panel (atur batas, gerakkan S1, rekam dengan Add, Run).

### Langkah F — Brain

```
python narayan_humanoid_brain.py --daftar-port
python narayan_humanoid_brain.py --simulasi --otak offline           # uji tanpa robot
python narayan_humanoid_brain.py --usb COM6 --otak offline           # robot nyata, tanpa LLM
python narayan_humanoid_brain.py --usb COM6 --otak ollama --model qwen2.5:3b
python narayan_humanoid_brain.py --usb COM6 --otak claude --memori
```
Tutup aplikasi PC dan Serial Monitor lebih dulu: **satu port COM hanya bisa dipakai satu program**.

### Langkah G — WiFi (opsional)

```
setwifi NamaWiFi|passwordnya       (via USB)
wifi                               → catat IP
pairkey                            → catat Link Key (rahasia)
```
Lalu:
```
python narayan_humanoid_brain.py --robot 192.168.1.50 --link-key <32hex> --otak ollama
```
WiFi 2.4 GHz; ESP32 dan PC harus satu jaringan. Lewat WiFi hanya wajah yang bergerak.

---

## 9. Pemecahan masalah

| Gejala | Penyebab & solusi |
|---|---|
| Upload: *"Could not open COM6, the port doesn't exist"* | Port hilang/dipakai. Tutup Serial Monitor & program lain;
 cabut-colok kabel dan pilih port lagi; cek Device Manager; ganti kabel (banyak USB-C hanya untuk charging); tahan tombol 
**BOOT** saat "Connecting…"; lepas kabel TX/RX ke SSC saat upload |
| Kompilasi: *'RobotMode' was not declared* | Aturan prototipe Arduino: deklarasikan enum sebelum fungsi pertama (sudah diperbaiki di v1.0/v1.1) |
| Ukuran sketch 90% | Pilih partisi **Huge APP** |
| Tidak ada balasan "OK" dari SSC | Baud salah (coba 115200 lalu 9600; cek *Setting → Hardware → UART Baud Rate* 
di software resmi, perubahan butuh **Apply** + restart controller); TX/RX tertukar; GND tidak common; LED merah mati;
 sketch pencari otomatis ada di riwayat |
| "OK" ada tapi servo diam | Terminal biru belum diberi daya (LED hijau mati); kabel servo salah pin (kuning=sinyal,
 putih=+, hitam=GND); channel salah (1–32) |
| Servo diam saat memakai app/brain | Mode AI + gerakan idle menimpa: pakai `mode manual`; atau servo di-`servooff` |
| `DENIED: USB ONLY` | Perintah servo/konfigurasi dikirim lewat WiFi. Pakai USB |
| Brain: *Identitas GAGAL diverifikasi* | Link Key salah / sudah `resetkey`. Ambil ulang dengan `pairkey` |
| Brain: otak Ollama sering "..." atau salah format | Model terlalu kecil; pakai `qwen2.5:3b` atau lebih besar |
| OPTIONS/SHARE PS4 tidak bereaksi | Cek `MISC: 0x....` di serial, ubah `MENU_MASK`/`SHARE_MASK` |
| ESP32 reset saat port dibuka | Normal pada beberapa board; aplikasi/brain menunggu ±2 detik |

---

## 10. Keselamatan

**Aturan tetap**
1. Daya servo **tidak boleh** dari ESP32. Gunakan catu daya terpisah dengan arus cukup dan **saklar fisik**
 (E-stop) pada jalur daya servo. Perangkat lunak tidak bisa memutus tenaga.
2. Atur `servolimit` sesuai mekanik **sebelum** mencoba gerakan.
3. Uji di meja dengan robot tertopang; jauhkan jari dari sendi.
4. LLM tidak pernah mengirim posisi mentah; jangan menambahkan jalur yang membiarkan itu terjadi.
5. Jalur WiFi tidak terenkripsi; Link Key hanya membuktikan identitas, bukan menyembunyikan data.
 Siapa pun dengan akses USB ke robot bisa membaca Link Key.
6. Servo yang menahan beban panas; jangan tinggalkan robot menyala tanpa pengawasan.

**Saat robot berdiri dan berjalan** (fase lanjut): wajib ada tali pengaman/gantungan, deteksi jatuh dengan IMU,
 dan prosedur `servooff` + pose aman otomatis.

---

## 11. Riwayat pengembangan & pelajaran

| # | Peristiwa | Pelajaran |
|---|---|---|
| 1 | Pertanyaan awal: menghubungkan ESP32 dengan SSC. Jawaban pertama **menebak** protokol ala SSC-32 (`#000P1500T1000!`, 
channel 0–31) | Jangan percaya dugaan; verifikasi dengan manual dan uji |
| 2 | `ServoController.exe` ditelusuri: aplikasi Qt, daftar baud 4800–115200, tetapi protokol tidak terbaca 
| Protokol tidak ada di string program; perlu manual atau penyadapan |
| 3 | Sketch pencari otomatis (semua baud/pin) → balasan `OK` pada **115200**, RX=16/TX=17 | Baud unit kita beda dari default manual (9600) |
| 4 | Manual Ver 3.4 mengonfirmasi format: `#1P1500T1000D800\r\n`, channel 1–32, balasan `OK` | Koreksi: terminator `\r\n`, bukan `!` |
| 5 | **Servo pertama bergerak dari kode sendiri** setelah bertahun-tahun mencoba | Catat parameter penting (baud, pin, format, GND common, daya) |
| 6 | Firmware humanoid v1.0 dibuat dari firmware robot beroda (wajah, URMK, PS4) + driver SSC + gesture | Bagian roda/relay/navigasi RSSI dibuang |
| 7 | Error kompilasi *'RobotMode' was not declared* | Prototipe otomatis Arduino IDE: enum untuk parameter fungsi harus di atas fungsi pertama |
| 8 | Error upload *COM6 doesn't exist* | Masalah port/kabel/driver, bukan kode |
| 9 | Aplikasi PC v1.0, lalu v1.1 (panel 32 servo, action group) | Fitur disusun dari tabel teks `ServoController.exe` dan manual |
| 10 | `ServoController_1.exe` ternyata **identik** (hash sama) dengan yang pertama | Selalu cek hash sebelum mengira ada versi baru |
| 11 | Firmware v1.1: `ssc` 440 karakter, buffer RX 1024, I2C 400 kHz | Tanpa buffer besar, baris 260 karakter bisa terpotong
 saat OLED sedang menggambar (±90 ms) |
| 12 | Brain humanoid | Perbaikan bug pemangkasan riwayat; daftar putih ketat |

Pertanyaan sampingan yang sudah dijawab: menjalankan `qwen2.5:1.5b` lewat Ollama (lokal, offline setelah model terunduh).

---

## 12. Status pengujian (jujur)

| Bagian | Sudah diuji | Belum diuji |
|---|---|---|
| Komunikasi ESP32 ↔ SSC | **Ya, di robot nyata**: balasan `OK`, servo bergerak (sketch uji) | — |
| Firmware v1.0 | **Berhasil dikompilasi** (90% flash, partisi default) | perilaku penuh di robot (OLED, gesture, PS4, WiFi) |
| Firmware v1.1 | — | kompilasi dan upload |
| Aplikasi PC | logika instruksi, pemecahan baris, Run/Loop/Stop, import/export, simpan/muat panel, verifikasi HMAC (dengan Tkinter tiruan
 dan robot palsu) | tampilan jendela asli, dengan robot nyata |
| Brain | mode simulasi, robot palsu TCP (verifikasi HMAC benar/salah/tanpa key), pemisahan WiFi (tanpa `do`), parser, pemangkasan riwayat,
 daftar putih | USB nyata, otak Claude, otak Ollama, suara |
| Panel 32 servo | logika | satu per satu servo di robot, beban nyata |

Pekerjaan terbuka yang diketahui: protokol Download/Read/Erase dan hardware settings SSC; kompatibilitas file Export dengan software resmi;
 pemetaan tombol OPTIONS/SHARE pada PS4 milikmu.

---

## 13. Peta jalan sampai robot berjalan, mengobrol, dan bernalar

Tujuan akhir: robot humanoid yang **berjalan sendiri, bercakap dengan suara, memahami lingkungan, dan bernalar** 
untuk memutuskan apa yang dilakukan. Penjelasan jujur dulu:

> **"Bernalar seperti AI"** di proyek ini berarti: LLM (Claude atau model lokal) di PC menerima *konteks* 
(ucapan, penglihatan, memori, status tubuh), memilih *aksi dari daftar yang aman*, dan robot mengeksekusinya. 
Kecerdasannya datang dari LLM + **memori + persepsi + alat (tools)**, bukan dari ESP32. Konsekuensinya:
 ada latensi (±1–5 detik per giliran), biaya (bila API), 
dan LLM bisa keliru, sehingga lapisan keselamatan di firmware tetap wajib.

Lapisan kendali yang kita tuju:

| Lapisan | Tempat | Kecepatan | Tugas |
|---|---|---|---|
| Refleks | firmware ESP32 / SSC | ms | batas servo, STOP, deteksi jatuh, wajah idle |
| Gerak | firmware + library pose | puluhan ms | gerakan bernama, gait, keseimbangan |
| Deliberasi | PC (LLM) | detik | percakapan, perencanaan, memilih aksi |

Estimasi waktu sengaja tidak diberikan sebagai janji (bergantung jam kerja, anggaran, dan mekanik). 
Urutannya yang penting; tiap fase punya **kriteria selesai** yang bisa diperiksa.

### Fase 0 — Fondasi ✅ (sebagian besar selesai)
- Komunikasi ESP32 ↔ SSC, firmware, aplikasi PC, brain, dokumentasi.
- **Selesai bila:** servo bergerak lewat firmware v1.1 dan aplikasi (lihat Fase 1).

### Fase 1 — Validasi ujung ke ujung (1 servo)
Tugas:
1. Upload v1.1, jalankan Langkah D–F bagian 8.
2. Kalibrasi `servolimit` dan `servocenter` pada mekanik asli.
3. Uji tiap gerakan dan ekspresi; sesuaikan amplitudo (`G_*` di firmware) agar tidak membentur.
4. Uji brain berurutan: `offline` → `ollama` → `claude`; uji WiFi + verifikasi.
5. Buat log percakapan dan perbaiki prompt (bahasa, panjang jawaban, pemilihan gerakan).

**Selesai bila:** percakapan 30 menit tanpa putus/crash, semua gerakan aman di batas, STOP bekerja, 
dan perubahan konfigurasi bertahan setelah restart.

### Fase 2 — Suara (bicara dan mendengar)
Tugas:
1. **Text-to-speech** bahasa Indonesia yang enak didengar (mulai `pyttsx3`; evaluasi mesin TTS lokal yang lebih natural).
2. **Speech-to-text** (mis. Whisper lokal) dengan *push-to-talk*, lalu *wake word* ("Hei Narayan").
3. Sinkronkan: wajah "berpikir" saat menunggu, bicara + gerakan bersamaan, mulut/wajah mengikuti ucapan.
4. Mikrofon dan speaker di PC dulu; pemindahan ke tubuh (I2S + amplifier) dipertimbangkan belakangan karena berat dan menambah beban ESP32.

**Selesai bila:** kamu bisa mengobrol hanya dengan suara, tanpa keyboard, dengan jeda wajar dan tanpa robot "mendengar dirinya sendiri".

### Fase 3 — Tubuh atas bertambah (kepala + lengan)
Tugas:
1. Tambah servo bertahap (kepala pan/tilt, lalu lengan 2–3 DOF).
2. **Anggaran daya**: hitung arus stall per servo; catu daya cukup; saklar E-stop fisik; pertimbangkan BEC dan kapasitor.
3. **Refactor firmware**: dari satu `svCh` menjadi **tabel sendi bernama** (channel, min, max, tengah, arah, kecepatan maks) di NVS.
4. **Library pose/gerakan** (JSON) yang terdiri dari urutan pose per sendi; gerakan lama (`wave`, `nod`, …) menjadi kombinasi sendi.
5. Aplikasi PC: tampilkan sendi bernama, bukan hanya S1…S32; kalibrasi per sendi.
6. Brain: daftar gerakan diperluas (tetap **daftar putih**, LLM memilih nama, bukan angka).
7. (Opsional) Selidiki protokol Download/Read/Erase dengan menyadap software resmi, agar gerakan bisa disimpan di flash SSC.

**Selesai bila:** robot melakukan gerakan ekspresif multi-sendi yang mulus dan aman, dipilih LLM dari library; 
tidak ada sendi yang melewati batas dalam uji 1 jam.

### Fase 4 — Persepsi (melihat dan merasakan)
Tugas:
1. **Kamera** (webcam di PC dulu): deteksi wajah → tatapan mengikuti orang (kontak mata lewat `lookleft/lookright`/servo kepala).
2. **IMU** (mis. MPU6050/6500) di I2C (bus yang sama dengan OLED, alamat berbeda) untuk kemiringan dan deteksi jatuh.
3. Sensor jarak (ultrasonik/ToF), pemantau tegangan baterai.
4. **Telemetri** JSON periodik dari ESP32 ke PC (sudah ada dasarnya di `urmk.info`).
5. Ubah peristiwa sensor menjadi teks konteks untuk LLM ("ada orang di depan, jarak 80 cm").

**Selesai bila:** robot menoleh ke orang yang mendekat, tahu saat dimiringkan, dan peringatan baterai rendah masuk ke percakapan.

### Fase 5 — Penalaran dan agen (bagian "kecerdasan")
Tugas:
1. **Tool calling**: beri LLM alat bernama dengan skema ketat, misalnya `ekspresi(nama)`, `gerakan(nama)`, `lihat()`,
 `status_tubuh()`, `ingat(kunci, nilai)`, `cari_ingatan(kata)`. Eksekutor di PC memvalidasi setiap argumen terhadap daftar putih.
2. **Memori jangka panjang** (mulai SQLite + pencarian kata kunci, lalu embedding): preferensi pengguna, fakta, kejadian.
3. **Persona dan tujuan**: perilaku konsisten, mood sederhana (state machine) yang memengaruhi ekspresi.
4. **Perencanaan bertahap**: LLM memecah permintaan ("tolong sapa tamu lalu perkenalkan dirimu") menjadi aksi berurutan yang divalidasi.
5. **Multimodal**: kirim gambar kamera ke model yang mendukung penglihatan agar bisa menjawab "apa yang kamu lihat?".
6. **Lapisan keselamatan**: batas laju aksi, konfirmasi untuk aksi besar, log semua aksi, mode "hanya bicara" bila ragu.
7. **Evaluasi**: kumpulan dialog uji (regresi) untuk membandingkan model (Claude vs Qwen lokal) dan prompt.

**Selesai bila:** robot mengingat informasi antar sesi, menyelesaikan permintaan beberapa langkah dengan benar, 
menolak atau mengabaikan aksi di luar daftar, dan lolos kumpulan dialog uji dengan skor yang kamu tetapkan.

### Fase 6 — Berdiri
Tugas:
1. **Mekanik**: rancangan kaki minimal sekitar 5–6 DOF per kaki (pinggul, lutut, pergelangan), telapak cukup lebar,
 pusat massa rendah; servo dengan torsi memadai (cek kemampuan SSC: 9g–55g) — bila servo lebih besar, perlu driver/arus yang sesuai.
2. **Pengujian bertumpu**: robot digantung/ditopang; kalibrasi nol tiap sendi; offset dilakukan di tabel sendi kita
 (bukan bergantung hardware settings SSC yang protokolnya belum diketahui).
3. **Berdiri statis**: pose berdiri, pergeseran berat badan ke kiri/kanan.
4. **IMU sebagai pengaman**: bila kemiringan melewati ambang → `servooff` + pose aman; jatuh terdeteksi dan dicatat.
5. Tali pengaman/gantungan wajib selama fase ini.

**Selesai bila:** robot berdiri stabil minimal 5 menit di permukaan datar, bisa menggeser berat badan, dan tidak ada servo yang terlalu panas.

### Fase 6A (opsional, jalan pintas mobilitas) — Base beroda
Kamu sudah punya firmware **VOLIO** (motor + navigasi RSSI + PS4). Tubuh atas humanoid bisa dipasang di base beroda agar robot bisa
 **berpindah tempat** sebelum kaki siap. Ini memisahkan masalah mobilitas dari masalah keseimbangan bipedal. Konsekuensi:
 menyatukan dua firmware (pin berbeda, ESP32 kedua, atau Serial2 untuk SSC + pin motor), dan anggaran daya.

### Fase 7 — Berjalan
Bertahap dari mudah ke sulit, selalu dengan tali pengaman:
1. **Langkah di tempat** (angkat satu kaki, taruh kembali).
2. **Gait open-loop** dari urutan keyframe (geser berat badan → angkat → maju → turun), kecepatan sangat lambat. 
Parameter `T` pada SSC membuat tiap perpindahan pose mulus.
3. **Generator gait terparameter** (panjang langkah, tinggi, periode), memakai kinematika balik sederhana.
4. **Umpan balik IMU** (kendali tertutup): koreksi pergelangan/pinggul untuk menjaga keseimbangan; deteksi gagal langkah.
5. Belok, berhenti, mulai dari berdiri; menghindari rintangan dasar dengan sensor jarak.
6. Pengaman: ambang kemiringan, batas arus/suhu, pose aman otomatis, E-stop fisik.

**Selesai bila:** robot berjalan lurus ≥ 3 meter dan berbelok di permukaan datar tanpa jatuh pada ≥ 9 dari 10 percobaan,
 dan berhenti aman bila diperintah atau bila tilt melewati ambang. (Berjalan dua kaki adalah bagian tersulit proyek; 
wajar bila iterasinya banyak.)

### Fase 8 — Integrasi menjadi robot yang "hidup"
Tugas:
1. Perilaku proaktif: menyapa saat ada orang, menoleh ke sumber suara, istirahat/mengantuk saat sepi.
2. Gabungkan percakapan, persepsi, memori, dan gerak dalam satu alur; kelola interupsi ("berhenti!") dengan prioritas tertinggi.
3. Pengelolaan daya dan panas; mode hemat; kembali ke posisi aman saat baterai rendah.
4. Logging, metrik, rekam kegagalan; uji regresi otomatis sebelum setiap perubahan firmware.
5. Dokumentasi, kontrol versi (git), cadangan Link Key dan konfigurasi.
6. Audit keselamatan akhir (daftar putih, batas, E-stop, privasi data kamera/suara).

**Selesai bila:** robot beroperasi 1 jam bebas pengawasan dekat (dengan pengaman) untuk skenario "menyambut tamu,
 mengobrol, menjawab pertanyaan, berpindah tempat" tanpa intervensi manual.

### Ringkasan fase

| Fase | Fokus | Hasil utama |
|---|---|---|
| 0 | Fondasi | komunikasi, firmware, app, brain |
| 1 | Validasi 1 servo | bukti ujung ke ujung, kalibrasi, prompt |
| 2 | Suara | bicara dan mendengar |
| 3 | Kepala + lengan | tabel sendi, library pose, daya |
| 4 | Persepsi | kamera, IMU, telemetri |
| 5 | Penalaran & agen | tool calling, memori, perencanaan |
| 6 / 6A | Berdiri / base roda | keseimbangan statis / mobilitas lebih awal |
| 7 | Berjalan | gait terbuka → tertutup (IMU) |
| 8 | Integrasi | perilaku hidup, keandalan, audit |

Fase 2 sampai 5 bisa berjalan paralel dengan fase mekanik (6 dan 7) karena sebagian besar adalah perangkat lunak di PC. 
Dahulukan **kecerdasan** (2, 4, 5) bila ingin hasil terlihat cepat, dan **mekanik** (3, 6, 7) bila ingin robot cepat bergerak.

### Risiko utama dan mitigasi

| Risiko | Mitigasi |
|---|---|
| Brownout/reset ESP32 saat servo menarik arus | catu daya terpisah untuk servo, kapasitor, jalur GND tebal |
| Servo panas/rusak | batas arus, batas sudut, tidak menahan beban lama, pemantauan suhu |
| Latensi LLM terasa lambat | refleks lokal di firmware; wajah "berpikir"; model lokal untuk respons cepat, cloud untuk penalaran berat |
| LLM keliru/berhalusinasi | daftar putih, validasi argumen, aksi besar butuh konfirmasi |
| Memori ESP32 penuh (WiFi + Bluetooth + OLED) | pertahankan logika berat di PC; partisi Huge APP; kurangi fitur bila perlu |
| Jatuh merusak mekanik | tali pengaman, deteksi tilt, pose aman, uji bertahap |
| Ketergantungan pada protokol SSC yang tak terdokumentasi | sadap lalu-lintas software resmi; atau ganti ke driver lain bila perlu |

---

## 14. Lampiran

### A. Perintah cepat SSC (lewat konsol aplikasi: `ssc <teks>`)

```
ssc #1P1500T500                  servo 1 ke tengah dalam 0,5 dtk
ssc #1P1200#2P1800T1000D0        dua servo serempak
ssc G1F3                         jalankan action group 1 tiga kali (bila sudah tersimpan di flash)
ssc ~ST                          hentikan action group
```

### B. Contoh sesi brain (mode simulasi)

```
Anda   : halo narayan
Narayan: Halo! Senang bertemu denganmu.  [happy, wave]
   [robot-sim] >> think
   [robot-sim] >> happy
   [robot-sim] >> do wave
```

### C. Format file Export action group (milik kita)

```
# NARAYAN SSC action groups v1
[G0] salam
#1P1500T500D0
#1P1900T400D0
#1P1500T500D0

[G1] angguk
#1P1700T300D0
#1P1400T300D0
```

### D. Daftar periksa sebelum menyalakan robot

- [ ] Saklar E-stop daya servo terjangkau tangan
- [ ] GND ESP32 dan SSC tersambung
- [ ] Daya servo dari terminal biru, tegangan 4.2–7.2 V sesuai servo
- [ ] `servolimit` sudah diatur untuk mekanik ini
- [ ] Robot tertopang, jari jauh dari sendi
- [ ] Hanya satu program memakai port COM
- [ ] Link Key tersimpan aman, tidak dibagikan

### E. Hal yang perlu keputusanmu berikutnya

1. Jenis dan jumlah servo untuk kepala/lengan (menentukan anggaran daya Fase 3).
2. Otak utama: Claude (kualitas tinggi, berbayar, perlu internet) atau model lokal (gratis, offline, penalaran lebih lemah).
3. Perlu base roda (Fase 6A) atau langsung menuju kaki?
4. Mikrofon dan speaker di PC atau di tubuh robot?

---
*Dokumen ini hidup: perbarui bagian 11 (riwayat) dan 12 (status pengujian) setiap kali ada perubahan atau hasil uji baru.*
