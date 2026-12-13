# NARAYAN Humanoid Control v1.2 — AI Chat

## Yang ditambahkan
- Tab **NARAYAN AI Chat** pada aplikasi Tkinter.
- Percakapan teks berbahasa Indonesia dengan persona robot Narayan.
- Riwayat chat disimpan lokal di `~/.narayan_chat_history.json`.
- Integrasi opsional dengan **Ollama lokal** (`127.0.0.1:11434`) agar model bahasa berjalan di komputer tanpa mengirim percakapan ke layanan cloud.
- Fallback aturan lokal jika Ollama tidak terpasang/aktif. Fallback ini hanya memahami beberapa intent dasar; bukan model bahasa generatif.
- Pemrosesan jawaban dijalankan pada thread terpisah agar GUI tidak macet.

## Menjalankan aplikasi
```bash
pip install pyserial
python narayan_humanoid_app_v1_2.py
```
`pyserial` diperlukan untuk koneksi USB. Koneksi WiFi menggunakan modul standar Python.

## Mengaktifkan AI offline generatif (opsional)
1. Pasang Ollama untuk sistem operasi komputer.
2. Unduh model lokal, contoh:
   ```bash
   ollama pull qwen2.5:3b
   ```
3. Pastikan layanan Ollama berjalan.
4. Buka tab **NARAYAN AI Chat**, centang **Gunakan Ollama lokal**, isi nama model `qwen2.5:3b`, lalu kirim pesan.
5. Tombol **Tes AI lokal** memeriksa apakah server Ollama lokal merespons.

Model harus sudah diunduh sebelum dipakai. Kinerja bergantung pada RAM, CPU/GPU, dan ukuran model. Setelah model tersedia, inferensi chat berlangsung lokal.

## Batasan penting v1.2
- Chat pada versi ini diproses oleh aplikasi desktop. File firmware ESP32 yang cocok dengan aplikasi ini belum disertakan, sehingga belum ada protokol chat dua arah yang dapat dipastikan kompatibel dengan firmware.
- Pesan chat belum dikirim ke ESP32 dan balasan belum berasal dari robot secara fisik.
- Chat tidak menjalankan servo, action group, atau perintah gerak. Ini disengaja untuk menjaga keselamatan mekanik humanoid.
- Status robot yang digunakan sebagai konteks hanya data terakhir yang diterima aplikasi; bukan pembacaan langsung setiap kali chat.
- Semua tab dan fungsi v1.1 dipertahankan pada file aplikasi hasil pengembangan.

## Tahapan pengembangan selanjutnya
### Tahap 1 — Desktop AI Chat (v1.2, implementasi awal)
Selesai pada file ini: UI chat, Ollama lokal opsional, fallback dasar, riwayat lokal, thread non-blocking.

### Tahap 2 — Protokol chat ESP32
Perlu memeriksa file firmware `.ino` yang benar-benar digunakan. Setelah itu tentukan format pesan, misalnya frame JSON dengan tipe `chat`, `chat_reply`, dan ID pesan; implementasikan parser di firmware dan aplikasi. Jangan mengirim teks bebas sebagai perintah servo.

### Tahap 3 — Konteks robot
Berikan AI data identitas, mode, sensor, dan status hanya dari laporan firmware yang tervalidasi. AI harus menyatakan jika data tidak tersedia.

### Tahap 4 — Perintah terkontrol
Tambahkan daftar intent/aksi yang diizinkan, konfirmasi pengguna untuk gerakan berisiko, batas servo, timeout, dan jalur STOP prioritas tinggi. Jangan membolehkan model menghasilkan perintah SSC mentah.

### Tahap 5 — Suara dan memori
Baru setelah chat teks stabil, tambahkan speech-to-text, text-to-speech, dan memori percakapan terstruktur.

## Validasi yang dilakukan
- `python -m py_compile narayan_humanoid_app_v1_2.py` berhasil.
- Fungsi fallback offline diuji untuk salam, identitas, kemampuan, status, dan ucapan terima kasih.
- Belum dilakukan uji GUI pada komputer pengguna, uji koneksi fisik, atau uji firmware/servo.
