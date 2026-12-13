NARAYAN HUMANOID DESKTOP v1.3 — SYNC STAGE 1

Isi:
- NARAYAN_HUMANOID_DESKTOP_v1.3_SYNC_STAGE1.py

Perubahan tahap 1:
1. Mempertahankan fitur v1.2: USB, WiFi TCP, UDP discovery, URMK/HMAC,
   kontrol servo, panel 32 channel, action group, konsol, AI Chat, riwayat,
   dan Ollama lokal.
2. Menyesuaikan 10 perintah ekspresi agar sama dengan firmware v1.8.x:
   normal, mikir, maaf, kedip, ngantuk, senang, kaget, tidur, makasih, marah.
3. Menambah tombol pemeriksaan read-only: health, gps, imustatus, wifi,
   time, personality status, gpslist. Hasil tampil di Konsol.
4. Tetap menjaga aturan firmware: gerakan servo dan konfigurasi melalui USB;
   WiFi mengikuti pembatasan keamanan firmware.

Menjalankan di Windows:
1. Install Python 3.8 atau lebih baru.
2. Buka CMD pada folder file.
3. Jalankan: py -m pip install pyserial
4. Jalankan: py NARAYAN_HUMANOID_DESKTOP_v1.3_SYNC_STAGE1.py

Catatan:
- Jika hanya menggunakan WiFi, pyserial tidak wajib untuk koneksi WiFi.
- Chat masih diproses di desktop; protokol chat dua arah ke ESP32 belum
  ditambahkan pada tahap 1.
- Uji sintaks Python berhasil. Belum diuji GUI pada komputer pengguna atau
  koneksi fisik ke robot.
