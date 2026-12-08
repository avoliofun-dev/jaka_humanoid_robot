#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Narayan Humanoid Brain  v1.0  -  otak AI untuk robot NARAYAN HUMANOID (ESP32 + RTRobot SSC)

Arsitektur: ESP32 = tubuh (wajah OLED + servo lewat SSC), PC = otak (LLM).
Tidak ada API key di firmware.

  teks Anda -> PC -> LLM -> {"ucap": "...", "ekspresi": "happy", "gerakan": "wave"}
                              |
                              +-> ESP32 (USB serial atau WiFi TCP 7788) -> wajah + servo

Berdiri sendiri (tidak butuh modul tambahan). Cocok dengan firmware
NARAYAN_HUMANOID_v1_1.ino (v1.0 juga bisa untuk wajah dan gerakan).

KESELAMATAN (disengaja):
  - LLM TIDAK PERNAH mengirim posisi servo mentah. Ia hanya boleh memilih dari daftar
    putih: ekspresi wajah dan gerakan bernama (wave, nod, shake, ...). Apa pun di luar
    daftar dibuang. Besar gerakan ditentukan firmware dan batas servolimit.
  - Gerakan servo hanya lewat USB (aturan firmware). Lewat WiFi otak hanya mengatur wajah.
  - Lewat WiFi, identitas robot diverifikasi (HMAC-SHA256 dengan Link Key) sebelum
    perintah apa pun dikirim.
  - Perintah /stop mengirim 'servooff' (berhenti mengirim perintah baru; servo menahan
    posisi, daya tidak terputus).

Pasang:
  pip install pyserial                       (USB)
  pip install anthropic                      (otak claude)
  pip install pyttsx3                        (opsional: suara)

Pakai:
  python narayan_humanoid_brain.py --daftar-port
  python narayan_humanoid_brain.py --usb COM6 --otak ollama --model qwen2.5:3b
  python narayan_humanoid_brain.py --robot 192.168.1.50 --link-key <32 hex> --otak claude
  python narayan_humanoid_brain.py --simulasi --otak offline          (tanpa robot, tanpa API)

Otak claude butuh:  setx ANTHROPIC_API_KEY sk-ant-...   (Windows)  /  export ... (Linux, Mac)
Link Key bisa diambil lewat USB dengan perintah 'pairkey', atau lewat aplikasi PC
(tab Status & Identitas). Disimpan di ~/.narayan_humanoid.json bila Anda mencentang
"Simpan key" di aplikasi.
"""
import argparse
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import socket
import sys
import threading
import time
from pathlib import Path

try:
    import serial
    import serial.tools.list_ports
    HAVE_SERIAL = True
except ImportError:
    HAVE_SERIAL = False

MODEL_CLAUDE = "claude-sonnet-5-5"
MODEL_OLLAMA = "qwen2.5:1.5b"
TCP_PORT = 7788
KEY_FILE = Path.home() / ".narayan_humanoid.json"
MEMORI_FILE = Path.home() / ".narayan_humanoid_memori.json"
MAX_HISTORY = 20

# ---- DAFTAR PUTIH: satu-satunya hal yang boleh dikirim LLM ke robot ----
EKSPRESI = ["normal", "happy", "sad", "angry", "curious", "sleepy", "think"]
GAZE = ["lookleft", "lookright", "center", "idle"]
GERAKAN = ["wave", "nod", "shake", "sweep", "peek", "droop", "think"]
ALLOWED = set(EKSPRESI) | set(GAZE) | {"do " + g for g in GERAKAN}
# perintah sistem untuk pengguna (bukan LLM)
SISTEM = {"servooff", "servoon", "status", "mode ai", "idle"}

SYSTEM_PROMPT = """Kamu adalah Narayan, robot humanoid kecil yang ramah, ceria, dan penasaran.
Kamu punya wajah di layar OLED dan satu servo yang bisa menggerakkan tubuhmu (melambai, mengangguk, dst).
Jawab dalam bahasa Indonesia, singkat (maksimal 2 kalimat), natural.
Balas HANYA dengan satu objek JSON tanpa teks lain:
{"ucap": "kalimat jawabanmu", "ekspresi": "<salah satu>", "gerakan": "<salah satu>"}

Pilihan ekspresi: normal, happy, sad, angry, curious, sleepy, think.
Pilihan gerakan : wave (melambai, untuk menyapa/pamit), nod (mengangguk, setuju/ya),
                  shake (menggeleng, tidak/menolak), sweep (menyapu, menunjukkan sesuatu),
                  peek (mengintip, penasaran), droop (menunduk, sedih/lelah),
                  think (berpikir), none (tidak bergerak).
Pilih ekspresi dan gerakan yang cocok dengan isi jawabanmu. Jika ragu, pakai "none"."""


# ======================================================================
# KONEKSI KE ROBOT
# ======================================================================
class LinkError(Exception):
    pass


def parse_urmk(line):
    if not line.startswith("@URMK "):
        return None
    try:
        return json.loads(line[6:])
    except json.JSONDecodeError:
        return None


class RobotLink:
    """Satu koneksi: kind 'usb' (target = nama port) atau 'wifi' (target = ip[:port])."""

    def __init__(self, kind, target):
        self.kind, self.target = kind, target
        self.q = queue.Queue()
        self.lock = threading.RLock()
        self._stop = threading.Event()
        self.ser = None
        self.sock = None
        self.dead = False
        self.open()

    # ---------- buka / tutup ----------
    def open(self):
        self.close()
        self._stop.clear()
        self.dead = False
        self.q = queue.Queue()
        try:
            if self.kind == "usb":
                if not HAVE_SERIAL:
                    raise LinkError("pyserial belum terpasang: pip install pyserial")
                s = serial.Serial()
                s.port, s.baudrate, s.timeout = self.target, 115200, 0.2
                s.dtr = False      # kurangi reset otomatis ESP32
                s.rts = False
                s.open()
                self.ser = s
            else:
                host, _, port = self.target.partition(":")
                self.sock = socket.create_connection((host, int(port or TCP_PORT)), timeout=5)
                self.sock.settimeout(0.2)
        except LinkError:
            raise
        except Exception as e:  # noqa: BLE001
            raise LinkError("Gagal membuka %s: %s" % (self.target, e))
        threading.Thread(target=self._reader, daemon=True).start()
        if self.kind == "usb":
            time.sleep(2.2)    # ESP32 bisa reset saat port dibuka
            self.drain()

    def close(self):
        self._stop.set()
        for obj in (self.ser, self.sock):
            try:
                if obj:
                    obj.close()
            except Exception:  # noqa: BLE001
                pass
        self.ser = self.sock = None

    def _reader(self):
        buf = b""
        while not self._stop.is_set():
            try:
                if self.kind == "usb":
                    data = self.ser.read(256)
                else:
                    try:
                        data = self.sock.recv(1024)
                        if data == b"":
                            self.q.put(None)
                            return
                    except socket.timeout:
                        data = b""
            except Exception:  # noqa: BLE001
                if not self._stop.is_set():
                    self.q.put(None)
                return
            if not data:
                continue
            buf += data
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                t = line.decode("utf-8", errors="replace").strip()
                if t:
                    self.q.put(t)
            if len(buf) > 4096:
                buf = b""

    # ---------- util ----------
    def _write(self, text):
        data = (text.strip() + "\n").encode("utf-8")
        if self.kind == "usb":
            self.ser.write(data)
        else:
            self.sock.sendall(data)

    def drain(self):
        try:
            while True:
                item = self.q.get_nowait()
                if item is None:
                    self.dead = True
        except queue.Empty:
            pass

    def _wait(self, pred, until):
        while time.time() < until:
            try:
                item = self.q.get(timeout=max(0.01, until - time.time()))
            except queue.Empty:
                return None
            if item is None:
                self.dead = True
                raise LinkError("koneksi terputus")
            d = parse_urmk(item)
            if d is not None and pred(d):
                return d
        return None

    # ---------- API ----------
    def info(self, timeout=8.0):
        with self.lock:
            end = time.time() + timeout
            while time.time() < end:
                self.drain()
                if self.dead:
                    raise LinkError("koneksi terputus")
                self._write("urmk.info")
                d = self._wait(lambda x: x.get("ok") and "robot_id" in x and "device" in x,
                               min(end, time.time() + 2.5))
                if d:
                    return d
            raise LinkError("Robot tidak membalas 'urmk.info'. Cek baud/port, firmware, dan wiring.")

    def prove(self, key_hex, robot_id):
        """Verifikasi identitas: robot harus bisa menghitung HMAC dengan Link Key yang sama."""
        try:
            key = bytes.fromhex(key_hex)
        except ValueError:
            raise LinkError("Link Key harus 32 karakter hex.")
        nonce = secrets.token_hex(16)
        with self.lock:
            self.drain()
            self._write("urmk.auth " + nonce)
            d = self._wait(lambda x: x.get("nonce") == nonce or x.get("ok") is False, time.time() + 4.0)
        if not d or d.get("ok") is False or "proof" not in d:
            return False
        expect = hmac.new(key, ("URMK1|%s|%s" % (d.get("robot_id", ""), nonce)).encode(),
                          hashlib.sha256).hexdigest()
        return d.get("robot_id") == robot_id and hmac.compare_digest(expect, str(d.get("proof", "")))

    def command(self, cmd, wait=0.35):
        with self.lock:
            if self.dead:
                raise LinkError("koneksi terputus")
            self.drain()
            self._write(cmd)
            out, end = [], time.time() + wait
            while time.time() < end:
                try:
                    item = self.q.get(timeout=max(0.01, end - time.time()))
                except queue.Empty:
                    break
                if item is None:
                    self.dead = True
                    raise LinkError("koneksi terputus")
                out.append(item)
            return out


class SimLink:
    """Robot tiruan untuk uji tanpa hardware (--simulasi)."""
    kind = "sim"
    target = "simulasi"

    def info(self, timeout=0):
        return {"ok": True, "robot_id": "NR-SIMULASI", "name": "NARAYAN-SIM", "device": "narayan-humanoid-esp32",
                "fw": "HUMANOID sim", "robot_mode": "AI",
                "servo": {"enabled": True, "ssc": "SIM", "pos": 1500, "min": 1000, "max": 2000}}

    def prove(self, key_hex, robot_id):
        return True

    def command(self, cmd, wait=0):
        print("   [robot-sim] >> %s" % cmd)
        return []

    def close(self):
        pass


class Robot:
    """Pembungkus: sambung ulang otomatis + daftar putih perintah."""

    def __init__(self, kind, target, bisa_gerak=True):
        self.kind, self.target = kind, target
        self.link = None
        self.info = None
        self.link_key = None
        self.verify = True
        self.bisa_gerak = bisa_gerak and kind in ("usb", "sim")
        self.connect()

    def connect(self):
        if self.link:
            self.link.close()
        self.link = SimLink() if self.kind == "sim" else RobotLink(self.kind, self.target)
        self.info = self.link.info(10.0)
        if self.link_key and self.verify:
            self._verifikasi()

    def _verifikasi(self):
        if not self.link.prove(self.link_key, self.info["robot_id"]):
            raise LinkError("Identitas robot GAGAL diverifikasi (Link Key tidak cocok).")

    def set_key(self, key, verify=True):
        self.link_key, self.verify = key, verify
        if key and verify:
            self._verifikasi()

    def _kirim(self, cmd, daftar):
        if cmd not in daftar:
            return []
        for percobaan in (1, 2):
            try:
                return self.link.command(cmd)
            except Exception as e:  # noqa: BLE001
                if percobaan == 2:
                    print("[robot] gagal kirim '%s': %s" % (cmd, e))
                    return []
                try:
                    self.connect()
                except Exception as e2:  # noqa: BLE001
                    print("[robot] gagal sambung ulang: %s" % e2)
                    return []
        return []

    def kirim(self, cmd):
        """Perintah dari otak (LLM): hanya yang ada di daftar putih."""
        if cmd.startswith("do ") and not self.bisa_gerak:
            return []
        return self._kirim(cmd, ALLOWED)

    def kirim_sistem(self, cmd):
        """Perintah dari pengguna (/stop, /aktif, ...): bukan dari LLM."""
        return self._kirim(cmd, SISTEM)


# ======================================================================
# OTAK
# ======================================================================
def parse_balasan(teks):
    """Ambil (ucap, ekspresi, gerakan) dari balasan model; toleran terhadap pagar ```json."""
    bersih = re.sub(r"```(?:json)?", "", teks).strip()
    m = re.search(r"\{.*\}", bersih, re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
        if not isinstance(d, dict):
            d = {}
    except json.JSONDecodeError:
        d = {}
    ucap = str(d.get("ucap") or ("" if d else bersih) or "...")[:300]
    ekspresi = str(d.get("ekspresi", "normal")).lower().strip()
    gerakan = str(d.get("gerakan", "none")).lower().strip()
    return (ucap,
            ekspresi if ekspresi in EKSPRESI else "normal",
            gerakan if gerakan in GERAKAN else "none")


def pangkas(history):
    """Batasi riwayat dan pastikan selalu dimulai dari pesan 'user' (syarat API)."""
    while len(history) > MAX_HISTORY or (history and history[0]["role"] != "user"):
        history.pop(0)


class OtakClaude:
    def __init__(self, model):
        import anthropic  # ditunda agar mode lain tidak butuh paket ini
        self.client = anthropic.Anthropic()   # ANTHROPIC_API_KEY dari environment
        self.model = model
        self.history = []

    def jawab(self, teks):
        self.history.append({"role": "user", "content": teks})
        pangkas(self.history)
        try:
            r = self.client.messages.create(model=self.model, max_tokens=300, system=SYSTEM_PROMPT,
                                            messages=self.history)
            mentah = "".join(b.text for b in r.content if b.type == "text")
        except Exception as e:  # noqa: BLE001
            self.history.pop()
            return "Maaf, otakku sedang tidak terhubung.", "sad", "droop", str(e)
        self.history.append({"role": "assistant", "content": mentah})
        return parse_balasan(mentah) + (None,)


class OtakOllama:
    """Model lokal lewat Ollama (http://localhost:11434): gratis, offline, tanpa API key."""

    def __init__(self, model, url="http://localhost:11434"):
        self.model, self.url = model, url.rstrip("/")
        self.history = []
        self._cek()

    def _cek(self):
        import urllib.request
        try:
            with urllib.request.urlopen(self.url + "/api/tags", timeout=4) as r:
                nama = [m["name"] for m in json.loads(r.read().decode("utf-8")).get("models", [])]
        except Exception:  # noqa: BLE001
            sys.exit("Ollama tidak berjalan di %s. Pasang dari https://ollama.com lalu: ollama pull %s"
                     % (self.url, self.model))
        if not any(n == self.model or n.split(":")[0] == self.model for n in nama):
            sys.exit("Model '%s' belum diunduh. Jalankan: ollama pull %s" % (self.model, self.model))

    def jawab(self, teks):
        import urllib.request
        self.history.append({"role": "user", "content": teks})
        pangkas(self.history)
        payload = {"model": self.model, "stream": False, "format": "json",
                   "messages": [{"role": "system", "content": SYSTEM_PROMPT}] + self.history,
                   "options": {"temperature": 0.7, "num_predict": 160}}
        try:
            req = urllib.request.Request(self.url + "/api/chat", json.dumps(payload).encode("utf-8"),
                                         {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=180) as r:
                mentah = json.loads(r.read().decode("utf-8"))["message"]["content"]
        except Exception as e:  # noqa: BLE001
            self.history.pop()
            return "Maaf, otakku sedang tidak terhubung.", "sad", "droop", str(e)
        self.history.append({"role": "assistant", "content": mentah})
        return parse_balasan(mentah) + (None,)


class OtakOffline:
    """Aturan kata kunci: cadangan bila internet/LLM mati, dan untuk uji robot."""
    ATURAN = [
        (("halo", "hai", "hi ", "selamat pagi", "selamat siang", "selamat sore"), "happy", "wave", "Halo! Senang bertemu denganmu."),
        (("dadah", "sampai jumpa", "bye"), "happy", "wave", "Sampai jumpa lagi ya!"),
        (("sedih", "kecewa", "gagal"), "sad", "droop", "Aku ikut sedih. Semoga cepat membaik."),
        (("marah", "kesal", "benci"), "angry", "shake", "Wah, tarik napas dulu ya."),
        (("ya?", "setuju", "betul", "benar"), "happy", "nod", "Iya, aku setuju!"),
        (("jangan", "tidak boleh", "salah"), "curious", "shake", "Hmm, kayaknya bukan begitu."),
        (("kenapa", "mengapa", "apa", "bagaimana", "siapa"), "curious", "peek", "Hmm, pertanyaan menarik!"),
        (("ngantuk", "tidur", "malam"), "sleepy", "droop", "Aku mulai mengantuk..."),
    ]

    def jawab(self, teks):
        t = teks.lower() + " "
        for kata, eks, ger, ucap in self.ATURAN:
            if any(k in t for k in kata):
                return ucap, eks, ger, None
        return "Aku mendengarkan.", "normal", "none", None


# ======================================================================
# UTILITAS
# ======================================================================
def buat_tts():
    try:
        import pyttsx3
        mesin = pyttsx3.init()
        return lambda teks: (mesin.say(teks), mesin.runAndWait())
    except Exception:  # noqa: BLE001
        return None


def muat_key(args, robot_id):
    for k in (args.link_key, os.environ.get("NARAYAN_LINK_KEY")):
        if k:
            return normalisasi_key(k)
    try:
        data = json.loads(KEY_FILE.read_text(encoding="utf-8"))
        return normalisasi_key(data[robot_id]) if robot_id in data else None
    except Exception:  # noqa: BLE001
        return None


def normalisasi_key(k):
    k = re.sub(r"[\s:-]", "", k).lower()
    if not re.fullmatch(r"[0-9a-f]{32}", k):
        sys.exit("Link Key harus 32 karakter hex.")
    return k


def daftar_port():
    if not HAVE_SERIAL:
        sys.exit("pyserial belum terpasang: pip install pyserial")
    ada = False
    for p in serial.tools.list_ports.comports():
        ada = True
        print("%-10s %s" % (p.device, p.description))
    if not ada:
        print("(tidak ada port serial terdeteksi)")


def muat_memori(path):
    try:
        h = json.loads(Path(path).read_text(encoding="utf-8"))
        return [m for m in h if isinstance(m, dict) and m.get("role") in ("user", "assistant")
                and isinstance(m.get("content"), str)]
    except Exception:  # noqa: BLE001
        return []


def simpan_memori(path, history):
    try:
        Path(path).write_text(json.dumps(history[-MAX_HISTORY:], ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as e:
        print("[memori] gagal menyimpan: %s" % e)


def tampilkan_status(robot):
    try:
        d = robot.link.info(4.0)
    except Exception as e:  # noqa: BLE001
        print("Status gagal: %s" % e)
        return
    s = d.get("servo") or {}
    print("  Robot   : %s (%s)  fw %s  mode %s" % (d.get("name"), d.get("robot_id"), d.get("fw"), d.get("robot_mode")))
    print("  Ekspresi: %s" % d.get("expression"))
    print("  Servo   : %s  pos %s  batas %s-%s  SSC %s" % (
        "AKTIF" if s.get("enabled") else "STOP", s.get("pos"), s.get("min"), s.get("max"), s.get("ssc")))


BANTUAN = """Perintah:
  /status           status robot       /stop    berhenti mengirim perintah servo (USB)
  /aktif            aktifkan servo     /lupa    hapus ingatan percakapan
  /ekspresi <nama>  ubah wajah: """ + ", ".join(EKSPRESI) + """
  /gerak <nama>     gerakan (USB): """ + ", ".join(GERAKAN) + """
  /help             bantuan            keluar   berhenti"""


def perintah_pengguna(teks, robot, otak):
    p = teks.split()
    cmd, arg = p[0].lower(), (p[1].lower() if len(p) > 1 else "")
    if cmd == "/help":
        print(BANTUAN)
    elif cmd == "/status":
        tampilkan_status(robot)
    elif cmd == "/stop":
        robot.kirim_sistem("servooff")
        print("Servo dihentikan (menahan posisi). Putus daya terminal biru SSC untuk benar-benar mati.")
    elif cmd == "/aktif":
        robot.kirim_sistem("servoon")
        print("Servo diaktifkan.")
    elif cmd == "/lupa":
        otak.history.clear() if hasattr(otak, "history") else None
        print("Ingatan percakapan dihapus.")
    elif cmd == "/ekspresi":
        if arg in EKSPRESI:
            robot.kirim(arg)
            print("OK")
        else:
            print("Pilihan: " + ", ".join(EKSPRESI))
    elif cmd == "/gerak":
        if arg in GERAKAN and robot.bisa_gerak:
            robot.kirim("do " + arg)
            print("OK")
        else:
            print("Gerakan hanya lewat USB. Pilihan: " + ", ".join(GERAKAN))
    else:
        print("Perintah tidak dikenal. Ketik /help")


# ======================================================================
# UTAMA
# ======================================================================
def main():
    ap = argparse.ArgumentParser(description="Narayan Humanoid Brain - otak AI untuk robot humanoid ESP32 + SSC")
    jalur = ap.add_mutually_exclusive_group()
    jalur.add_argument("--usb", help="port serial robot, mis. COM6 (Linux: /dev/ttyUSB0)")
    jalur.add_argument("--robot", help="WiFi: IP robot, mis. 192.168.1.50 (atau ip:port)")
    jalur.add_argument("--simulasi", action="store_true", help="robot tiruan, tanpa hardware")
    ap.add_argument("--daftar-port", action="store_true", help="tampilkan port serial lalu keluar")
    ap.add_argument("--link-key", help="Link Key 32 hex (atau env NARAYAN_LINK_KEY)")
    ap.add_argument("--otak", choices=["claude", "ollama", "offline"], default="claude",
                    help="claude = API berbayar, ollama = model lokal gratis, offline = kata kunci")
    ap.add_argument("--model", default=None, help="nama model (default: %s untuk ollama, %s untuk claude)"
                    % (MODEL_OLLAMA, MODEL_CLAUDE))
    ap.add_argument("--ollama-url", default="http://localhost:11434")
    ap.add_argument("--suara", action="store_true", help="ucapkan jawaban (butuh pyttsx3)")
    ap.add_argument("--memori", nargs="?", const=str(MEMORI_FILE), default=None,
                    help="simpan/muat riwayat percakapan (default %s)" % MEMORI_FILE)
    ap.add_argument("--tanpa-gerak", action="store_true", help="hanya wajah, servo tidak digerakkan")
    ap.add_argument("--tanpa-verifikasi", action="store_true", help="LEWATI verifikasi identitas WiFi (tidak disarankan)")
    args = ap.parse_args()

    if args.daftar_port:
        daftar_port()
        return
    if not (args.usb or args.robot or args.simulasi):
        ap.error("pilih salah satu: --usb COMx, --robot IP, atau --simulasi")

    kind, target = ("usb", args.usb) if args.usb else ("wifi", args.robot) if args.robot else ("sim", "simulasi")

    # 1. Sambung + baca identitas (+ verifikasi untuk WiFi)
    print("Menyambung ke %s ..." % target)
    try:
        robot = Robot(kind, target, bisa_gerak=not args.tanpa_gerak)
        if kind == "wifi" and not args.tanpa_verifikasi:
            key = muat_key(args, robot.info["robot_id"])
            if key is None:
                sys.exit("Link Key untuk %s tidak ditemukan. Ambil lewat USB ('pairkey') atau aplikasi PC, "
                         "lalu beri --link-key. (Atau --tanpa-verifikasi, tidak disarankan.)" % robot.info["robot_id"])
            robot.set_key(key)
    except LinkError as e:
        sys.exit("Gagal: %s" % e)
    ver = {"usb": "kabel USB (tepercaya)", "sim": "simulasi"}.get(kind, "TIDAK diverifikasi" if args.tanpa_verifikasi else "terverifikasi")
    print("Terhubung: %s (%s) via %s - identitas %s" % (robot.info["name"], robot.info["robot_id"], kind, ver))
    if kind == "wifi":
        print("Catatan: lewat WiFi hanya wajah yang bisa diatur (servo hanya via USB).")
    if robot.bisa_gerak and kind == "usb":
        robot.kirim_sistem("mode ai")

    # 2. Pilih otak
    if args.otak == "offline":
        otak = OtakOffline()
    elif args.otak == "ollama":
        otak = OtakOllama(args.model or MODEL_OLLAMA, args.ollama_url)
    else:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            sys.exit("ANTHROPIC_API_KEY belum diset. Pakai --otak ollama (gratis) atau --otak offline.")
        otak = OtakClaude(args.model or MODEL_CLAUDE)
    if args.memori and hasattr(otak, "history"):
        otak.history = muat_memori(args.memori)
        pangkas(otak.history)
        print("Ingatan dimuat: %d pesan" % len(otak.history))
    bicara = buat_tts() if args.suara else None
    if args.suara and not bicara:
        print("(pyttsx3 tidak tersedia, suara dimatikan)")

    timer = [None]

    def kembali_idle(detik):
        if timer[0]:
            timer[0].cancel()
        timer[0] = threading.Timer(detik, lambda: robot.kirim("idle"))
        timer[0].daemon = True
        timer[0].start()

    print("Ketik pesan. '/help' untuk perintah, 'keluar' untuk berhenti.\n")
    try:
        while True:
            teks = input("Anda   : ").strip()
            if not teks:
                continue
            if teks.lower() in ("keluar", "exit", "quit"):
                break
            if teks.startswith("/"):
                perintah_pengguna(teks, robot, otak)
                continue
            if timer[0]:
                timer[0].cancel()
            robot.kirim("think")                       # wajah "berpikir" selama menunggu LLM
            ucap, eks, ger, err = otak.jawab(teks)
            if err:
                print("[otak] %s" % err)
            print("Narayan: %s  [%s%s]" % (ucap, eks, "" if ger == "none" else ", " + ger))
            robot.kirim(eks)
            if ger != "none":
                robot.kirim("do " + ger)
            if args.memori and hasattr(otak, "history"):
                simpan_memori(args.memori, otak.history)
            if bicara:
                bicara(ucap)
            kembali_idle(min(10.0, 2.0 + len(ucap) / 12.0))
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        try:
            robot.kirim("idle")
            robot.link.close()
        except Exception:  # noqa: BLE001
            pass
        print("\nSelesai.")


if __name__ == "__main__":
    main()
