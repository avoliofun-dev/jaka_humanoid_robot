#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
NARAYAN ROBOT FLEET CONTROL v1.5.1 · RESPONSIVE LAYOUT
Aplikasi desktop untuk firmware NARAYAN_HUMANOID_v1_0.ino

Fitur v1.1 (tetap dipertahankan): Panel SSC 32 channel, All Channel, Speed/Delay, editor
  action group (Add/Edit/Delete/Clear/Run/Loop/Import/Export), simpan/muat panel,
  tema gelap, auto refresh port. Perlu firmware NARAYAN_HUMANOID_v1_1.ino.

Fitur
  - Koneksi USB (serial 115200) atau WiFi (TCP 7788, pencarian otomatis UDP 7789)
  - Kontrol wajah, lirikan, mode AI/MANUAL, gerakan servo, slider servo, STOP
  - Status realtime (@URMK info) + verifikasi identitas robot (HMAC-SHA256)
  - Konfigurasi (USB saja): channel, batas servo, tengah, baud SSC, nama, WiFi
  - Konsol: kirim perintah mentah ke ESP32 atau ke SSC
  - v1.2: AI Chat lokal + riwayat + Ollama; v1.3: sinkronisasi daftar ekspresi firmware v1.8.x

Kebutuhan:  Python 3.8+   dan   pip install pyserial
Jalankan :  python NARAYAN_HUMANOID_DESKTOP_v1.4.1_DIAGNOSTIC_FEEDBACK.py

Catatan keamanan:
  - Lewat WiFi firmware HANYA mengizinkan info, verifikasi, dan ganti wajah.
    Gerakan servo dan konfigurasi hanya lewat USB (disengaja, di firmware).
  - Link Key adalah rahasia. Aplikasi hanya menyimpannya di komputer ini bila
    kamu mencentang "Simpan key".
"""

import hashlib
import hmac
import json
import queue
import re
import secrets
import socket
import threading
import time
import urllib.request
import urllib.error
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

try:
    import serial
    import serial.tools.list_ports
    HAVE_SERIAL = True
except ImportError:  # aplikasi tetap bisa jalan untuk WiFi
    HAVE_SERIAL = False

APP_TITLE = "NARAYAN Robot Fleet Control v1.5.1"
FLEET_FILE = Path.home() / ".narayan_robot_fleet.json"
CONFIG_FILE = Path.home() / ".narayan_humanoid.json"
CHAT_HISTORY_FILE = Path.home() / ".narayan_chat_history.json"
OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
TCP_PORT = 7788
UDP_PORT = 7789
TARGET_FIRMWARE_FAMILY = "NARAYAN HUMANOID CORE v1.8.x"
APP_SYNC_STAGE = 2
APP_VERSION = "1.5.1"

# Nama perintah harus sama persis dengan EXPRESSION_NAMES pada firmware NARAYAN v1.8.x.
EXPRESSIONS = [
    ("Normal", "normal"), ("Berpikir", "mikir"), ("Maaf", "maaf"), ("Kedip", "kedip"),
    ("Ngantuk", "ngantuk"), ("Senang", "senang"), ("Kaget", "kaget"),
    ("Tidur", "tidur"), ("Makasih", "makasih"), ("Marah", "marah"),
]
GAZES = [("Kiri", "lookleft"), ("Tengah", "center"), ("Kanan", "lookright"), ("Otomatis", "idle")]
GESTURES = [
    ("Melambai", "wave"), ("Mengangguk", "nod"), ("Menggeleng", "shake"), ("Menyapu", "sweep"),
    ("Mengintip", "peek"), ("Menunduk", "droop"), ("Berpikir", "think"),
]
SSC_BAUDS = ["4800", "9600", "19200", "38400", "57600", "115200"]

PANEL_SPEEDS = ["100", "200", "300", "500", "800", "1000", "1500", "2000", "3000", "5000"]
PANEL_DELAYS = ["0", "100", "200", "300", "500", "800", "1000", "2000"]

# ----------------------------------------------------------------------
# Fungsi murni untuk instruksi SSC (mudah diuji tanpa GUI)
# ----------------------------------------------------------------------
INSTR_RE = re.compile(r"(?:#\d{1,2}P\d{3,4})+(?:T\d{1,4})?(?:D\d{1,4})?")
GROUP_RE = re.compile(r"G\d{1,3}F\d{1,3}")


def valid_instruction(text):
    t = text.strip()
    if INSTR_RE.fullmatch(t):
        # channel harus 1..32 dan posisi 500..2500
        for ch, pos in re.findall(r"#(\d{1,2})P(\d{3,4})", t):
            if not (1 <= int(ch) <= 32 and 500 <= int(pos) <= 2500):
                return False
        return True
    return bool(GROUP_RE.fullmatch(t)) or t == "~ST"


def clamp_instruction(text, lo, hi):
    return re.sub(r"P(\d{3,4})", lambda m: "P%d" % min(max(int(m.group(1)), lo), hi), text)


def instruction_duration_ms(text):
    t = re.search(r"T(\d{1,4})", text)
    d = re.search(r"D(\d{1,4})", text)
    if not t and not d:
        return 300          # G..F.. / ~ST: lama tidak diketahui, beri jeda pendek
    return (int(t.group(1)) if t else 0) + (int(d.group(1)) if d else 0)


def build_instruction(pos_by_ch, t_ms, d_ms):
    body = "".join("#%dP%d" % (ch, pos_by_ch[ch]) for ch in sorted(pos_by_ch))
    return "%sT%dD%d" % (body, t_ms, d_ms)


def chunk_instruction(text, limit):
    """Pecah instruksi multi-servo menjadi beberapa baris <= limit karakter."""
    if len(text) <= limit:
        return [text]
    pairs = re.findall(r"#\d{1,2}P\d{3,4}", text)
    m = re.search(r"((?:T\d{1,4})?(?:D\d{1,4})?)$", text)
    tail = m.group(1) if m else ""
    if not pairs:
        return [text]
    out, cur = [], ""
    for pr in pairs:
        if cur and len(cur) + len(pr) + len(tail) > limit:
            out.append(cur + tail)
            cur = ""
        cur += pr
    if cur:
        out.append(cur + tail)
    return out


def parse_groups(text):
    """Baca file teks: baris '[G<n>] alias' lalu satu instruksi per baris."""
    groups, alias, skipped, cur = {}, {}, 0, 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = re.match(r"^\[G(\d{1,3})\]\s*(.*)$", line)
        if m:
            cur = int(m.group(1))
            if cur > 254:
                skipped += 1
                cur = 0
                continue
            alias[cur] = m.group(2).strip()
            groups.setdefault(cur, [])
            continue
        if line.startswith("#") and not re.match(r"^#\d", line):
            continue        # komentar
        if valid_instruction(line):
            groups.setdefault(cur, []).append(line)
        else:
            skipped += 1
    return groups, alias, skipped


def dump_groups(groups, alias):
    lines = ["# NARAYAN SSC action groups v1",
             "# Format: [G<n>] <alias>, lalu satu instruksi per baris", ""]
    for g in sorted(groups):
        if not groups[g]:
            continue
        lines.append(("[G%d] %s" % (g, alias.get(g, ""))).rstrip())
        lines.extend(groups[g])
        lines.append("")
    return "\n".join(lines)



# ======================================================================
# OTAK OFFLINE NARAYAN
# Menggunakan Ollama lokal jika tersedia; fallback aturan lokal tanpa internet.
# ======================================================================
class OfflineBrain:
    SYSTEM_PROMPT = (
        "Kamu adalah NARAYAN, robot humanoid eksperimental yang ramah, sopan, "
        "tenang, dan berbicara dalam Bahasa Indonesia. Jawab sebagai robot, "
        "bukan sebagai ChatGPT. Jawaban ringkas dan jelas. Jangan mengaku "
        "melihat, mendengar, atau menggerakkan perangkat jika belum ada data. "
        "Jangan mengarang status sensor atau kondisi perangkat keras."
    )

    def __init__(self, model="qwen2.5:3b"):
        self.model = model

    def ollama_available(self):
        try:
            req = urllib.request.Request("http://127.0.0.1:11434/api/tags", method="GET")
            with urllib.request.urlopen(req, timeout=1.5) as response:
                return response.status == 200
        except Exception:
            return False

    def _ollama_reply(self, messages, robot_info=None):
        info = robot_info or {}
        context = (
            "\n\nKONTEKS ROBOT (laporan URMK terakhir yang diterima aplikasi; "
            "bukan pembacaan sensor live per pesan): " +
            json.dumps({k: info.get(k) for k in ("name", "robot_id", "fw", "robot_mode", "expression", "uptime_s", "heap", "wifi") if k in info}, ensure_ascii=False)
            + ". Jika data kosong/tidak ada, katakan belum tersedia. Jangan mengarang sensor detail."
        )
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": self.SYSTEM_PROMPT + context}] + messages[-12:],
            "stream": False,
            "options": {"temperature": 0.7, "num_ctx": 2048}
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(OLLAMA_URL, data=data, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=90) as response:
            result = json.loads(response.read().decode("utf-8"))
        return result.get("message", {}).get("content", "").strip()

    def _local_reply(self, text, robot_info=None):
        q = text.lower().strip()
        name = (robot_info or {}).get("name") or "Narayan"
        if any(x in q for x in ("halo", "hai", "hello", "selamat pagi", "selamat siang", "selamat malam")):
            return f"Halo! Saya {name}. Sistem percakapan lokal saya aktif. Apa yang ingin kamu bicarakan?"
        if any(x in q for x in ("siapa kamu", "namamu", "nama kamu", "perkenalkan")):
            return f"Saya {name}, robot humanoid eksperimental. Saya dirancang untuk berinteraksi dan membantu melalui sistem kontrol saya."
        if any(x in q for x in ("apa kabar", "bagaimana kabarmu", "kabarmu")):
            return "Sistem saya siap menerima pesan. Terima kasih sudah bertanya. Bagaimana keadaanmu hari ini?"
        if any(x in q for x in ("status", "terhubung", "koneksi")):
            if robot_info:
                return (f"Data terakhir dari robot: nama {robot_info.get('name', '-')}, "
                        f"firmware {robot_info.get('fw', '-')}, mode {robot_info.get('robot_mode', '-')}. "
                        "Informasi ini berasal dari laporan status terakhir, bukan pembacaan langsung saat ini.")
            return "Saya belum menerima data status robot. Hubungkan perangkat lalu segarkan tab Status & Identitas."
        if any(x in q for x in ("bisa apa", "kemampuan", "fitur kamu", "yang bisa kamu lakukan")):
            return ("Saya dapat berbincang secara offline, menjelaskan fungsi dasar robot, dan membantu "
                    "memandu penggunaan panel kontrol. Integrasi perintah gerak melalui percakapan "
                    "belum diaktifkan pada tahap ini demi keselamatan servo.")
        if any(x in q for x in ("terima kasih", "makasih", "thanks")):
            return "Sama-sama. Saya siap membantu kapan pun sistem saya digunakan."
        if any(x in q for x in ("selamat tinggal", "dadah", "sampai jumpa")):
            return "Sampai jumpa. Saya akan tetap menunggu perintah berikutnya."
        if "bantuan" in q or q in ("help", "perintah"):
            return ("Kamu bisa bertanya tentang identitas saya, kemampuan, status koneksi, atau "
                    "berbincang santai. Untuk sekarang, percakapan menggunakan otak offline lokal "
                    "dan belum menggerakkan servo secara otomatis.")
        return ("Pesan diterima. Otak offline dasar saya belum memahami kalimat itu. "
                "Coba tanyakan nama saya, kemampuan saya, status koneksi, atau gunakan Ollama "
                "lokal agar percakapan lebih bebas.")

    def reply(self, messages, robot_info=None, use_ollama=True):
        if use_ollama:
            try:
                answer = self._ollama_reply(messages, robot_info)
                if answer:
                    return answer, "Ollama lokal · offline"
            except Exception as exc:
                fallback_note = str(exc)
            else:
                fallback_note = "Respons model kosong"
        else:
            fallback_note = "Ollama lokal tidak dipakai"
        return self._local_reply(messages[-1]["content"], robot_info), f"Mode aturan lokal · {fallback_note[:90]}"


# ======================================================================
# LINK: USB serial atau TCP, dengan thread pembaca
# ======================================================================
class Link:
    def __init__(self, ui_queue, connection_id="default"):
        self.q = ui_queue
        self.connection_id = connection_id
        self.kind = None          # "usb" / "wifi"
        self.ser = None
        self.sock = None
        self._stop = threading.Event()
        self._thread = None
        self._lock = threading.Lock()

    @property
    def connected(self):
        return self.kind is not None

    def open_usb(self, port, baud):
        if not HAVE_SERIAL:
            raise RuntimeError("pyserial belum terpasang. Jalankan: pip install pyserial")
        ser = serial.Serial()
        ser.port = port
        ser.baudrate = baud
        ser.timeout = 0.2
        ser.dtr = False   # kurangi reset otomatis ESP32 saat membuka port
        ser.rts = False
        ser.open()
        self.ser = ser
        self.kind = "usb"
        self._start()

    def open_tcp(self, host, port):
        s = socket.create_connection((host, port), timeout=4)
        s.settimeout(0.2)
        self.sock = s
        self.kind = "wifi"
        self._start()

    def _start(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._reader, daemon=True)
        self._thread.start()

    def _reader(self):
        buf = b""
        reason = "Koneksi ditutup"
        try:
            while not self._stop.is_set():
                if self.kind == "usb":
                    data = self.ser.read(256)
                else:
                    try:
                        data = self.sock.recv(1024)
                        if data == b"":
                            reason = "Robot menutup koneksi"
                            break
                    except socket.timeout:
                        data = b""
                if not data:
                    continue
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    text = line.decode("utf-8", errors="replace").strip("\r ")
                    if text:
                        self.q.put(("line", self.connection_id, text))
                if len(buf) > 4096:
                    buf = b""
        except Exception as e:  # noqa: BLE001
            reason = f"Koneksi terputus: {e}"
        finally:
            was = self.kind
            self._cleanup()
            if was is not None and not self._stop.is_set():
                self.q.put(("closed", self.connection_id, reason))

    def send(self, text):
        data = (text.strip() + "\n").encode("utf-8")
        with self._lock:
            if self.kind == "usb":
                self.ser.write(data)
            elif self.kind == "wifi":
                self.sock.sendall(data)
            else:
                raise RuntimeError("Belum terhubung")

    def _cleanup(self):
        try:
            if self.ser:
                self.ser.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if self.sock:
                self.sock.close()
        except Exception:  # noqa: BLE001
            pass
        self.ser = None
        self.sock = None
        self.kind = None

    def close(self):
        self._stop.set()
        self._cleanup()


# ======================================================================
# APLIKASI
# ======================================================================
class App(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, padding=6)
        self.master = master
        master.title(APP_TITLE)
        # Ukuran awal menyesuaikan resolusi layar; tetap nyaman di laptop.
        try:
            sw, sh = master.winfo_screenwidth(), master.winfo_screenheight()
            ww = min(1180, max(850, sw - 80))
            wh = min(820, max(600, sh - 100))
            master.geometry(f"{ww}x{wh}")
            master.minsize(min(820, max(760, sw - 40)), min(580, max(520, sh - 60)))
        except tk.TclError:
            master.geometry("1100x760")
            master.minsize(820, 580)
        try:
            ttk.Style().theme_use("clam")
        except tk.TclError:
            pass
        self.pack(fill="both", expand=True)

        self.q = queue.Queue()
        self.connections = {}          # {connection_id: Link}; setiap robot punya link independen
        self.active_connection_id = None
        self._empty_link = Link(self.q, "__none__")
        self.robot_registry = self._load_fleet()
        self.auto_connect_var = tk.BooleanVar(value=all(r.get("auto_connect", True) for r in self.robot_registry.values()) if self.robot_registry else True)
        self._auto_connect_busy = set()
        self._last_discovery = 0.0
        self.usb_only = []           # widget yang dinonaktifkan saat lewat WiFi
        self.info = {}
        self.pending_nonce = None
        self.keys = self._load_keys()
        self.brain = OfflineBrain()
        self.chat_messages = self._load_chat_history()
        self.chat_busy = False
        self._last_slider_send = 0.0
        self.slider_min, self.slider_max = 500, 2500
        # panel SSC / action group
        self.line_limit = 90         # panjang maks perintah 'ssc' (firmware v1.0 = 100)
        self.groups = {}             # {nomor_group: [instruksi,...]}
        self.group_alias = {}
        self.pn = {}                 # {channel: dict widget/state}
        self._panel_ready = False
        self._bulk = False
        self._loading_alias = False
        self._all_last = 0.0
        self.ag_running = False
        self.ag_index = 0
        self.ag_group = 0
        self._ag_after = None

        self._build_connection()
        self._build_color_legend()
        self._build_tabs()
        self.apply_theme()
        self.refresh_ports()
        self._set_connected_ui(False)

        master.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(40, self.poll_queue)
        self.after(2000, self.auto_refresh)
        self.after(1200, self.startup_auto_connect)

    @property
    def link(self):
        """Kompatibilitas untuk panel NARAYAN lama: mengarah ke robot yang dipilih."""
        return self.connections.get(self.active_connection_id, self._empty_link)

    def _load_fleet(self):
        try:
            data = json.loads(FLEET_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_fleet(self):
        try:
            FLEET_FILE.write_text(json.dumps(self.robot_registry, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:
            self.log(f"Gagal menyimpan daftar robot: {exc}", "err")

    def _connection_key(self, transport, address, robot_id=""):
        if robot_id:
            return f"{transport}:{robot_id}"
        return f"{transport}:{address}"

    def _register_robot(self, transport, address, info=None, port_obj=None):
        info = info or {}
        rid = str(info.get("robot_id") or "").strip()
        key = self._connection_key(transport, address, rid)
        rec = self.robot_registry.get(key, {})
        rec.update({
            "connection_id": key,
            "robot_id": rid or rec.get("robot_id", ""),
            "name": info.get("name") or rec.get("name") or ("NARAYAN" if not rid else rid),
            "type": info.get("robot_type") or rec.get("type") or "NARAYAN",
            "transport": transport,
            "address": address,
            "port": int(info.get("tcp_port", TCP_PORT)) if transport == "wifi" else None,
            "auto_connect": rec.get("auto_connect", True),
            "last_seen": time.strftime("%Y-%m-%d %H:%M:%S"),
        })
        if port_obj is not None:
            rec["usb_serial"] = getattr(port_obj, "serial_number", None)
            rec["usb_vid"] = getattr(port_obj, "vid", None)
            rec["usb_pid"] = getattr(port_obj, "pid", None)
            rec["usb_location"] = getattr(port_obj, "location", None)
        self.robot_registry[key] = rec
        self._save_fleet()
        self.refresh_fleet_view()
        return key

    def refresh_fleet_view(self):
        if not hasattr(self, "fleet_tree"):
            return
        for item in self.fleet_tree.get_children():
            self.fleet_tree.delete(item)
        for key, rec in sorted(self.robot_registry.items(), key=lambda kv: kv[1].get("name", kv[0]).lower()):
            online = key in self.connections and self.connections[key].connected
            status = "ONLINE" if online else "OFFLINE"
            self.fleet_tree.insert("", "end", iid=key, values=(
                rec.get("name", "Robot"), rec.get("type", "Robot"),
                rec.get("transport", "?" ).upper(), rec.get("address", "-"), status))
        for ip, info in getattr(self, "discovered_robots", {}).items():
            rid = str(info.get("robot_id") or "")
            registered = any(rid and r.get("robot_id") == rid for r in self.robot_registry.values())
            if not registered:
                iid = f"candidate|{ip}"
                self.fleet_tree.insert("", "end", iid=iid, values=(
                    info.get("name", "Robot baru"), info.get("robot_type", "Belum dikenali"),
                    "WIFI", ip, "BELUM TERDAFTAR"))
        self.fleet_count_var.set(f"{sum(1 for k in self.connections if self.connections[k].connected)} online / {len(self.robot_registry)} terdaftar")

    def _build_fleet_tab(self):
        top = ttk.Frame(self.tab_fleet)
        top.pack(fill="x", pady=(0, 6))
        ttk.Label(top, text="Semua robot terdaftar akan dicari dan dihubungkan otomatis saat aplikasi dibuka.",
                  wraplength=620).pack(side="left", fill="x", expand=True)
        ttk.Checkbutton(top, text="Auto Connect", variable=self.auto_connect_var,
                        command=self._save_auto_connect).pack(side="right")
        cols = ("name", "type", "transport", "address", "status")
        self.fleet_tree = ttk.Treeview(self.tab_fleet, columns=cols, show="headings", height=8)
        for col, title, width in [("name", "Nama Robot", 170), ("type", "Jenis", 120),
                                  ("transport", "Koneksi", 90), ("address", "Alamat / Port", 220),
                                  ("status", "Status", 90)]:
            self.fleet_tree.heading(col, text=title)
            self.fleet_tree.column(col, width=width, anchor="w")
        self.fleet_tree.pack(fill="both", expand=True)
        self.fleet_tree.bind("<<TreeviewSelect>>", self._fleet_select)
        actions = ttk.Frame(self.tab_fleet)
        actions.pack(fill="x", pady=8)
        fleet_actions = [
            ("Cari Semua Robot", self.discover),
            ("Tambah Robot Manual", self.add_robot_manual),
            ("Daftarkan Kandidat", self.register_selected_candidate),
            ("Hubungkan Robot Dipilih", self.connect_selected_robot),
            ("Putuskan Robot Dipilih", self.disconnect_selected_robot),
            ("Hapus dari Daftar", self.remove_selected_robot),
        ]
        for i, (label, command) in enumerate(fleet_actions):
            ttk.Button(actions, text=label, command=command).grid(
                row=i // 3, column=i % 3, sticky="ew", padx=3, pady=3)
        for col in range(3):
            actions.columnconfigure(col, weight=1)
        self.fleet_count_var = tk.StringVar(value="0 online")
        ttk.Label(self.tab_fleet, textvariable=self.fleet_count_var,
                  font=("Segoe UI", 9, "bold")).pack(anchor="e", padx=5, pady=(0, 4))
        self.refresh_fleet_view()

    def _save_auto_connect(self):
        for rec in self.robot_registry.values():
            rec["auto_connect"] = bool(self.auto_connect_var.get())
        self._save_fleet()

    def _fleet_select(self, _event=None):
        sel = self.fleet_tree.selection()
        if not sel:
            return
        key = sel[0]
        if key.startswith("candidate|"):
            return
        if key in self.connections:
            self.active_connection_id = key
            self._set_connected_ui(self.link.connected)
            self.status_var.set(f"Robot aktif: {self.robot_registry.get(key, {}).get('name', key)}")

    def add_robot_manual(self):
        win = tk.Toplevel(self.master)
        win.title("Daftarkan Robot")
        win.transient(self.master)
        win.grab_set()
        win.resizable(False, False)
        frame = ttk.Frame(win, padding=12)
        frame.pack(fill="both", expand=True)
        name_var = tk.StringVar(value="Robot Baru")
        type_var = tk.StringVar(value="NARAYAN")
        transport_var = tk.StringVar(value="WiFi")
        address_var = tk.StringVar()
        port_var = tk.StringVar(value=str(TCP_PORT))
        baud_var = tk.StringVar(value="115200")
        fields = [("Nama robot", name_var), ("Jenis robot", type_var),
                  ("Transport", transport_var), ("Alamat IP / Port USB", address_var)]
        for row, (label, var) in enumerate(fields):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", padx=4, pady=4)
            if var is type_var:
                ttk.Combobox(frame, textvariable=var, state="readonly",
                             values=["NARAYAN", "VOLIO RC", "AGV", "Robot Lain"], width=27).grid(row=row, column=1, sticky="ew", padx=4, pady=4)
            elif var is transport_var:
                ttk.Combobox(frame, textvariable=var, state="readonly",
                             values=["WiFi", "USB"], width=27).grid(row=row, column=1, sticky="ew", padx=4, pady=4)
            else:
                ttk.Entry(frame, textvariable=var, width=30).grid(row=row, column=1, sticky="ew", padx=4, pady=4)
        ttk.Label(frame, text="TCP port (WiFi)").grid(row=4, column=0, sticky="w", padx=4, pady=4)
        ttk.Entry(frame, textvariable=port_var, width=30).grid(row=4, column=1, sticky="ew", padx=4, pady=4)
        ttk.Label(frame, text="Baud (USB)").grid(row=5, column=0, sticky="w", padx=4, pady=4)
        ttk.Combobox(frame, textvariable=baud_var, values=["115200", "9600", "57600"], width=27).grid(row=5, column=1, sticky="ew", padx=4, pady=4)
        def save():
            name = name_var.get().strip()
            address = address_var.get().strip()
            transport = "wifi" if transport_var.get() == "WiFi" else "usb"
            if not name or not address:
                messagebox.showwarning(APP_TITLE, "Nama dan alamat/port wajib diisi.", parent=win)
                return
            try:
                tcp_port = int(port_var.get())
                baud = int(baud_var.get())
            except ValueError:
                messagebox.showwarning(APP_TITLE, "Port dan baud harus berupa angka.", parent=win)
                return
            port_obj = None
            if transport == "usb":
                port_obj = next((x for x in serial.tools.list_ports.comports() if x.device == address), None) if HAVE_SERIAL else None
            info = {"name": name, "robot_type": type_var.get()}
            key = self._register_robot(transport, address, info, port_obj)
            self.robot_registry[key].update({"name": name, "type": type_var.get(), "port": tcp_port if transport == "wifi" else None,
                                             "baud": baud, "protocol": "urmk" if type_var.get() == "NARAYAN" else "generic",
                                             "auto_connect": bool(self.auto_connect_var.get())})
            self._save_fleet()
            self.refresh_fleet_view()
            win.destroy()
            self.log(f"{name} berhasil didaftarkan. Protokol: {self.robot_registry[key]['protocol']}.", "ok")
            if self.auto_connect_var.get():
                try:
                    self._connect_record(key, self.robot_registry[key])
                except Exception as exc:
                    self.log(f"Robot terdaftar, tetapi koneksi awal gagal: {exc}", "err")
        buttons = ttk.Frame(frame)
        buttons.grid(row=6, column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(buttons, text="Batal", command=win.destroy).pack(side="right", padx=4)
        ttk.Button(buttons, text="Simpan & Hubungkan", command=save).pack(side="right", padx=4)

    def register_selected_candidate(self):
        sel = self.fleet_tree.selection()
        if not sel:
            messagebox.showinfo(APP_TITLE, "Pilih robot kandidat yang belum terdaftar.")
            return
        iid = sel[0]
        if not iid.startswith("candidate|"):
            messagebox.showinfo(APP_TITLE, "Robot ini sudah terdaftar.")
            return
        ip = iid.split("|", 1)[1]
        info = getattr(self, "discovered_robots", {}).get(ip, {})
        if not info:
            return
        rid = str(info.get("robot_id") or "").strip()
        if not rid:
            messagebox.showwarning(APP_TITLE, "Robot belum memberikan robot_id. Registrasi dibatalkan demi mencegah identitas ganda.")
            return
        key = self._register_robot("wifi", ip, info)
        self.robot_registry[key]["auto_connect"] = bool(self.auto_connect_var.get())
        self._save_fleet()
        self.refresh_fleet_view()
        self.log(f"Robot {info.get('name', rid)} berhasil didaftarkan. Auto Connect akan mengikuti pengaturan.", "ok")
        if self.auto_connect_var.get():
            try:
                self._connect_record(key, self.robot_registry[key])
            except Exception as exc:
                self.log(f"Robot sudah terdaftar, tetapi koneksi gagal: {exc}", "err")

    def connect_selected_robot(self):
        sel = self.fleet_tree.selection()
        if not sel:
            messagebox.showinfo(APP_TITLE, "Pilih robot pada daftar terlebih dahulu.")
            return
        key = sel[0]
        if key.startswith("candidate|"):
            self.register_selected_candidate()
            return
        rec = self.robot_registry.get(key, {})
        try:
            self._connect_record(key, rec)
        except Exception as exc:
            self.log(f"Gagal menghubungkan {rec.get('name')}: {exc}", "err")

    def disconnect_selected_robot(self):
        sel = self.fleet_tree.selection()
        if not sel:
            return
        key = sel[0]
        link = self.connections.pop(key, None)
        if link:
            link.close()
        if self.active_connection_id == key:
            self.active_connection_id = next(iter(self.connections), None)
        self.refresh_fleet_view()
        self._set_connected_ui(self.link.connected)

    def remove_selected_robot(self):
        sel = self.fleet_tree.selection()
        if not sel:
            return
        key = sel[0]
        if key.startswith("candidate|"):
            messagebox.showinfo(APP_TITLE, "Kandidat belum terdaftar; gunakan tombol Daftarkan Kandidat.")
            return
        if key in self.connections and self.connections[key].connected:
            messagebox.showwarning(APP_TITLE, "Putuskan robot sebelum menghapusnya dari daftar.")
            return
        self.robot_registry.pop(key, None)
        self._save_fleet()
        self.refresh_fleet_view()

    def _connect_record(self, key, rec):
        if key in self.connections and self.connections[key].connected:
            self.active_connection_id = key
            return
        link = Link(self.q, key)
        if rec.get("transport") == "usb":
            port = rec.get("address", "")
            if HAVE_SERIAL:
                ports = list(serial.tools.list_ports.comports())
                serial_id = rec.get("usb_serial")
                if serial_id:
                    match = next((p for p in ports if p.serial_number == serial_id), None)
                    if match:
                        port = match.device
            link.open_usb(port, int(rec.get("baud", 115200)))
        else:
            link.open_tcp(rec.get("address", ""), int(rec.get("port") or TCP_PORT))
        self.connections[key] = link
        self.active_connection_id = key
        self.refresh_fleet_view()
        self.log(f"Auto/Manual connect berhasil: {rec.get('name', key)}", "ok")
        if rec.get("protocol", "urmk" if rec.get("type", "NARAYAN") == "NARAYAN" else "generic") == "urmk":
            self.after(350 if rec.get("transport") == "wifi" else 1800,
                       lambda k=key: self._send_to(k, "urmk.info"))

    def _send_to(self, key, command):
        link = self.connections.get(key)
        if link and link.connected:
            try:
                link.send(command)
            except Exception as exc:
                self.log(f"Gagal mengirim ke {key}: {exc}", "err")

    def startup_auto_connect(self):
        if not self.auto_connect_var.get():
            return
        self._scan_usb_for_registered()
        self._connect_registered_generic_wifi()
        self.discover(silent=True)

    def _connect_registered_generic_wifi(self):
        """Koneksi langsung untuk robot non-URMK yang memakai IP/port terdaftar."""
        now = time.time()
        for key, rec in list(self.robot_registry.items()):
            if rec.get("transport") != "wifi" or rec.get("type", "NARAYAN") == "NARAYAN":
                continue
            if not rec.get("auto_connect", True):
                continue
            if key in self.connections and self.connections[key].connected:
                continue
            if now - float(rec.get("_last_connect_attempt", 0)) < 8:
                continue
            rec["_last_connect_attempt"] = now
            try:
                self._connect_record(key, rec)
            except Exception as exc:
                self.log(f"Auto Connect WiFi {rec.get('name')}: {exc}", "err")

    def _scan_usb_for_registered(self):
        if not HAVE_SERIAL:
            return
        try:
            ports = list(serial.tools.list_ports.comports())
        except Exception:
            return
        for key, rec in list(self.robot_registry.items()):
            if rec.get("transport") != "usb" or not rec.get("auto_connect", True):
                continue
            if key in self.connections and self.connections[key].connected:
                continue
            serial_id = rec.get("usb_serial")
            match = next((p for p in ports if serial_id and p.serial_number == serial_id), None)
            if match is None and not serial_id:
                match = next((p for p in ports if p.device == rec.get("address")), None)
            if match:
                rec["address"] = match.device
                try:
                    self._connect_record(key, rec)
                except Exception as exc:
                    self.log(f"Auto Connect USB {rec.get('name')}: {exc}", "err")

    # ------------------------------------------------------------------
    # Penyimpanan key lokal (opsional)
    # ------------------------------------------------------------------
    def _load_keys(self):
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}

    def _save_key(self, robot_id, key):
        self.keys[robot_id] = key
        try:
            CONFIG_FILE.write_text(json.dumps(self.keys, indent=2), encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            self.log(f"Gagal menyimpan key: {e}", "err")

    # ------------------------------------------------------------------
    # UI: koneksi
    # ------------------------------------------------------------------
    def _build_connection(self):
        box = ttk.LabelFrame(self, text="Koneksi", padding=6)
        box.pack(fill="x")

        self.mode_var = tk.StringVar(value="usb")
        ttk.Radiobutton(box, text="USB", variable=self.mode_var, value="usb",
                        command=self._mode_changed).grid(row=0, column=0, padx=4)
        ttk.Radiobutton(box, text="WiFi", variable=self.mode_var, value="wifi",
                        command=self._mode_changed).grid(row=1, column=0, padx=4)

        # USB
        self.port_var = tk.StringVar()
        self.port_cb = ttk.Combobox(box, textvariable=self.port_var, width=34, state="readonly")
        self.port_cb.grid(row=0, column=1, padx=4, pady=2, sticky="w")
        ttk.Button(box, text="Segarkan", command=self.refresh_ports).grid(row=0, column=2, padx=2)
        ttk.Label(box, text="Baud").grid(row=0, column=3, padx=(10, 2))
        self.baud_var = tk.StringVar(value="115200")
        ttk.Combobox(box, textvariable=self.baud_var, width=8, state="readonly",
                     values=["115200", "9600"]).grid(row=0, column=4)

        # WiFi
        self.host_var = tk.StringVar()
        self.host_entry = ttk.Entry(box, textvariable=self.host_var, width=36)
        self.host_entry.grid(row=1, column=1, padx=4, pady=2, sticky="w")
        self.find_btn = ttk.Button(box, text="Cari robot", command=self.discover)
        self.find_btn.grid(row=1, column=2, padx=2)
        ttk.Label(box, text="Port").grid(row=1, column=3, padx=(10, 2))
        self.tcp_port_var = tk.StringVar(value=str(TCP_PORT))
        ttk.Entry(box, textvariable=self.tcp_port_var, width=8).grid(row=1, column=4)

        self.connect_btn = ttk.Button(box, text="Hubungkan", command=self.toggle_connect, width=14)
        self.connect_btn.grid(row=0, column=5, rowspan=2, padx=12)
        self.status_var = tk.StringVar(value="Belum terhubung")
        ttk.Label(box, textvariable=self.status_var, font=("Segoe UI", 10, "bold")).grid(
            row=0, column=6, rowspan=2, padx=6, sticky="w")
        self._mode_changed()

    def _build_color_legend(self):
        """Legenda warna ringkas agar fungsi tombol mudah dikenali."""
        bar = ttk.Frame(self, padding=(4, 3))
        bar.pack(fill="x", pady=(2, 1))
        ttk.Label(bar, text="PANDUAN WARNA:", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(2, 8))
        items = [
            ("Ekspresi / arah", "#0f766e"),
            ("Gerakan / servo", "#b45309"),
            ("Pemeriksaan", "#15803d"),
            ("Konsol", "#475569"),
            ("AI Chat", "#7c3aed"),
            ("STOP / bahaya", "#b91c1c"),
        ]
        for label, color in items:
            chip = tk.Label(bar, text=" " + label + " ", bg=color, fg="white",
                            font=("Segoe UI", 8, "bold"), padx=5, pady=2)
            chip.pack(side="left", padx=3)

    def _mode_changed(self):
        usb = self.mode_var.get() == "usb"
        self.port_cb.configure(state="readonly" if usb else "disabled")
        self.host_entry.configure(state="disabled" if usb else "normal")
        self.find_btn.configure(state="disabled" if usb else "normal")

    def refresh_ports(self):
        if not HAVE_SERIAL:
            self.port_cb["values"] = ["(pyserial belum terpasang)"]
            return
        ports = [f"{p.device} - {p.description}" for p in serial.tools.list_ports.comports()]
        if list(self.port_cb["values"]) != ports:
            self.port_cb["values"] = ports
        cur = self.port_var.get()
        if ports and cur not in ports:
            keep = [p for p in ports if p.split(" - ")[0] == cur.split(" - ")[0]]
            self.port_var.set(keep[0] if keep else ports[0])
        elif not ports:
            self.port_var.set("")

    # ------------------------------------------------------------------
    # UI: tab
    # ------------------------------------------------------------------
    def _make_scroll_tab(self, notebook, title):
        """Buat tab dengan area konten yang dapat digulir vertikal."""
        outer = ttk.Frame(notebook)
        canvas = tk.Canvas(outer, highlightthickness=0, borderwidth=0)
        scrollbar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        content = ttk.Frame(canvas, padding=8)
        window_id = canvas.create_window((0, 0), window=content, anchor="nw")

        def _content_changed(_event=None):
            canvas.configure(scrollregion=canvas.bbox("all"))

        def _canvas_resized(event):
            canvas.itemconfigure(window_id, width=event.width)
            _content_changed()

        content.bind("<Configure>", _content_changed)
        canvas.bind("<Configure>", _canvas_resized)

        # Wheel hanya aktif saat pointer berada di tab terkait.
        def _wheel(event):
            if getattr(event, "num", None) == 4:
                canvas.yview_scroll(-3, "units")
            elif getattr(event, "num", None) == 5:
                canvas.yview_scroll(3, "units")
            elif getattr(event, "delta", 0):
                step = -1 * int(event.delta / 120)
                if step == 0:
                    step = -1 if event.delta > 0 else 1
                canvas.yview_scroll(step * 3, "units")

        def _bind_wheel(_event=None):
            canvas.bind_all("<MouseWheel>", _wheel)
            canvas.bind_all("<Button-4>", _wheel)
            canvas.bind_all("<Button-5>", _wheel)

        def _unbind_wheel(_event=None):
            canvas.unbind_all("<MouseWheel>")
            canvas.unbind_all("<Button-4>")
            canvas.unbind_all("<Button-5>")

        canvas.bind("<Enter>", _bind_wheel)
        canvas.bind("<Leave>", _unbind_wheel)
        content.bind("<Enter>", _bind_wheel, add="+")
        content.bind("<Leave>", _unbind_wheel, add="+")
        notebook.add(outer, text=title)
        return content

    def _build_tabs(self):
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, pady=6)
        self.tab_ctrl = self._make_scroll_tab(nb, "Kontrol")
        self.tab_panel = self._make_scroll_tab(nb, "Panel SSC & Action Group")
        self.tab_status = self._make_scroll_tab(nb, "Status & Identitas")
        self.tab_cfg = self._make_scroll_tab(nb, "Konfigurasi (USB)")
        self.tab_console = self._make_scroll_tab(nb, "Konsol")
        self.tab_chat = self._make_scroll_tab(nb, "NARAYAN AI Chat")
        self.tab_fleet = self._make_scroll_tab(nb, "Robot Fleet")
        self._build_control()
        self._build_panel()
        self._build_status()
        self._build_config()
        self._build_console()
        self._build_chat()
        self._build_fleet_tab()

    def _usb(self, widget):
        self.usb_only.append(widget)
        return widget

    def _build_control(self):
        t = self.tab_ctrl

        f = ttk.LabelFrame(t, text="Ekspresi wajah (aman lewat WiFi; servo ikut bergerak hanya via USB)", padding=6)
        f.pack(fill="x", pady=4)
        for i, (label, cmd) in enumerate(EXPRESSIONS):
            ttk.Button(f, text=label, width=13, command=lambda c=cmd: self.send(c)).grid(
                row=i // 4, column=i % 4, padx=3, pady=3)

        f = ttk.LabelFrame(t, text="Arah pandang", padding=6)
        f.pack(fill="x", pady=4)
        for i, (label, cmd) in enumerate(GAZES):
            ttk.Button(f, text=label, width=13, command=lambda c=cmd: self.send(c)).grid(
                row=0, column=i, padx=3, pady=3)

        f = ttk.LabelFrame(t, text="Mode robot", padding=6)
        f.pack(fill="x", pady=4)
        self._usb(ttk.Button(f, text="Mode AI", width=13, command=lambda: self.send("mode ai"))).grid(
            row=0, column=0, padx=3, pady=3)
        self._usb(ttk.Button(f, text="Mode MANUAL", width=13, command=lambda: self.send("mode manual"))).grid(
            row=0, column=1, padx=3, pady=3)

        f = ttk.LabelFrame(t, text="Gerakan servo (USB)", padding=6)
        f.pack(fill="x", pady=4)
        for i, (label, cmd) in enumerate(GESTURES):
            self._usb(ttk.Button(f, text=label, width=13, command=lambda c=cmd: self.send(f"do {c}"))).grid(
                row=i // 4, column=i % 4, padx=3, pady=3)

        f = ttk.LabelFrame(t, text="Servo manual (USB)", padding=6)
        f.pack(fill="x", pady=4)
        self.slider_var = tk.IntVar(value=1500)
        self.slider = self._usb(ttk.Scale(f, from_=500, to=2500, orient="horizontal",
                                          command=self.on_slider, length=520))
        self.slider.set(1500)
        self.slider.grid(row=0, column=0, columnspan=4, padx=4, pady=4, sticky="we")
        self.slider.bind("<ButtonRelease-1>", lambda e: self.send_slider(force=True))
        self.slider_lbl = ttk.Label(f, text="1500 us", width=10)
        self.slider_lbl.grid(row=0, column=4, padx=6)
        self.live_var = tk.BooleanVar(value=True)
        self._usb(ttk.Checkbutton(f, text="Kirim saat digeser", variable=self.live_var)).grid(row=1, column=0, sticky="w")
        self._usb(ttk.Button(f, text="Ke tengah", command=lambda: self.send("servo center"))).grid(row=1, column=1, padx=3)
        self.limit_lbl = ttk.Label(f, text="Batas: -")
        self.limit_lbl.grid(row=1, column=2, columnspan=3, sticky="w", padx=10)

        f = ttk.LabelFrame(t, text="Keselamatan (USB)", padding=6)
        f.pack(fill="x", pady=4)
        stop = tk.Button(f, text="STOP SERVO", bg="#c0392b", fg="white", font=("Segoe UI", 11, "bold"),
                         width=16, command=self.emergency_stop)
        stop.grid(row=0, column=0, padx=4, pady=4)
        self.usb_only.append(stop)
        self._usb(ttk.Button(f, text="Aktifkan servo", command=lambda: self.send("servoon"))).grid(row=0, column=1, padx=4)
        self._usb(ttk.Button(f, text="Hentikan action group", command=lambda: self.send("groupstop"))).grid(row=0, column=2, padx=4)
        ttk.Label(f, text="Catatan: STOP menghentikan perintah baru, servo menahan posisi. "
                          "Untuk memutus tenaga, lepas daya terminal biru SSC.",
                  foreground="#555").grid(row=1, column=0, columnspan=4, sticky="w", padx=4, pady=(4, 0))

        f = ttk.LabelFrame(t, text="Action group SSC (USB)", padding=6)
        f.pack(fill="x", pady=4)
        ttk.Label(f, text="Group").grid(row=0, column=0)
        self.grp_var = tk.StringVar(value="1")
        self._usb(ttk.Entry(f, textvariable=self.grp_var, width=6)).grid(row=0, column=1, padx=4)
        ttk.Label(f, text="Ulang").grid(row=0, column=2)
        self.grp_times = tk.StringVar(value="1")
        self._usb(ttk.Entry(f, textvariable=self.grp_times, width=6)).grid(row=0, column=3, padx=4)
        self._usb(ttk.Button(f, text="Jalankan", command=self.run_group)).grid(row=0, column=4, padx=6)

    # ------------------------------------------------------------------
    # NARAYAN AI CHAT - pemrosesan model berjalan di thread terpisah
    # ------------------------------------------------------------------
    def _load_chat_history(self):
        try:
            data = json.loads(CHAT_HISTORY_FILE.read_text(encoding="utf-8"))
            return data[-80:] if isinstance(data, list) else []
        except Exception:
            return []

    def _save_chat_history(self):
        try:
            CHAT_HISTORY_FILE.write_text(
                json.dumps(self.chat_messages[-80:], ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            self.log(f"Riwayat chat gagal disimpan: {exc}", "err")

    def _build_chat(self):
        t = self.tab_chat
        t.columnconfigure(0, weight=1)
        t.rowconfigure(1, weight=1)
        header = ttk.LabelFrame(t, text="NARAYAN · AI Chat + Robot Bridge", padding=8)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.chat_status_var = tk.StringVar(value="Siap · mode offline")
        ttk.Label(header, textvariable=self.chat_status_var, font=("Segoe UI", 9, "bold")).pack(side="left")
        self.chat_model_var = tk.StringVar(value="qwen2.5:3b")
        ttk.Label(header, text="Model lokal:").pack(side="left", padx=(18, 4))
        ttk.Entry(header, textvariable=self.chat_model_var, width=18).pack(side="left")
        self.chat_ollama_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(header, text="Gunakan Ollama lokal", variable=self.chat_ollama_var).pack(side="left", padx=8)
        ttk.Button(header, text="Tes AI lokal", command=self.chat_check_ollama).pack(side="left", padx=4)
        ttk.Button(header, text="Bersihkan chat", command=self.chat_clear).pack(side="right")

        body = ttk.Frame(t)
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.chat_view = tk.Text(body, wrap="word", state="disabled", font=("Segoe UI", 10),
                                 padx=12, pady=10, relief="solid", borderwidth=1)
        self.chat_view.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(body, orient="vertical", command=self.chat_view.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.chat_view.configure(yscrollcommand=scroll.set)
        self.chat_view.tag_configure("user", foreground="#1f5fbf", spacing1=8, spacing3=8)
        self.chat_view.tag_configure("robot", foreground="#16804a", spacing1=8, spacing3=8)
        self.chat_view.tag_configure("meta", foreground="#777777", font=("Segoe UI", 8, "italic"))

        bottom = ttk.Frame(t)
        bottom.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        bottom.columnconfigure(0, weight=1)
        self.chat_input_var = tk.StringVar()
        self.chat_entry = ttk.Entry(bottom, textvariable=self.chat_input_var, font=("Segoe UI", 10))
        self.chat_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6), ipady=7)
        self.chat_entry.bind("<Return>", lambda _e: self.chat_send())
        self.chat_send_btn = ttk.Button(bottom, text="Kirim", command=self.chat_send)
        self.chat_send_btn.grid(row=0, column=1)
        ttk.Label(t, text="Tahap 2: pesan diteruskan ke ESP32 (USB/WiFi), AI diproses di komputer, "
                          "lalu ringkasan jawaban dikirim kembali ke OLED. Servo tidak dikendalikan oleh chat.",
                  foreground="#777777", wraplength=900).grid(row=3, column=0, sticky="w", pady=(6, 0))
        self._chat_render_history()

    def _chat_render_history(self):
        self.chat_view.configure(state="normal")
        self.chat_view.delete("1.0", "end")
        for item in self.chat_messages:
            role = item.get("role")
            content = item.get("content", "")
            if role == "user":
                self.chat_view.insert("end", "KAMU\n", "user")
                self.chat_view.insert("end", content + "\n\n", "user")
            elif role == "assistant":
                self.chat_view.insert("end", "NARAYAN\n", "robot")
                self.chat_view.insert("end", content + "\n\n", "robot")
        self.chat_view.configure(state="disabled")
        self.chat_view.see("end")

    def _chat_append(self, role, content):
        self.chat_view.configure(state="normal")
        if role == "user":
            self.chat_view.insert("end", "KAMU\n", "user")
            self.chat_view.insert("end", content + "\n\n", "user")
        else:
            self.chat_view.insert("end", "NARAYAN\n", "robot")
            self.chat_view.insert("end", content + "\n\n", "robot")
        self.chat_view.configure(state="disabled")
        self.chat_view.see("end")

    def chat_send(self):
        text = self.chat_input_var.get().strip()
        if not text or self.chat_busy:
            return
        self.chat_input_var.set("")
        # Chat adalah kanal teks khusus, bukan perintah bebas/servo.
        clean_text = " ".join(ch for ch in text.replace("\r", " ").replace("\n", " ") if ch >= " " and ch != "\x7f")
        clean_text = re.sub(r"\s+", " ", clean_text).strip()[:180]
        if not clean_text:
            return
        if self.link.connected:
            self.send("chat " + clean_text, echo=False)
            self.log("CHAT -> ESP32: " + clean_text[:70], "tx")
        else:
            self.log("Chat diproses desktop saja: robot belum terhubung.", "err")
        self.chat_messages.append({"role": "user", "content": clean_text})
        self._chat_append("user", text)
        self._save_chat_history()
        self.chat_busy = True
        self.chat_send_btn.configure(state="disabled")
        self.chat_status_var.set("Narayan sedang berpikir...")
        history = [m.copy() for m in self.chat_messages if m.get("role") in ("user", "assistant")][-12:]
        use_ollama = self.chat_ollama_var.get()
        model = self.chat_model_var.get().strip() or "qwen2.5:3b"
        self.brain.model = model
        robot_context = dict(self.info) if isinstance(self.info, dict) else {}
        threading.Thread(target=self._chat_worker, args=(history, use_ollama, robot_context), daemon=True).start()

    def _chat_worker(self, history, use_ollama, robot_context=None):
        answer, mode = self.brain.reply(history, robot_context, use_ollama)
        self.q.put(("chat_reply", answer, mode))

    def _chat_receive(self, answer, mode):
        self.chat_busy = False
        self.chat_send_btn.configure(state="normal")
        self.chat_status_var.set(mode)
        self.chat_messages.append({"role": "assistant", "content": answer})
        self._chat_append("assistant", answer)
        if self.link.connected:
            # Firmware menampilkan cuplikan pendek pada baris notifikasi OLED.
            oled_text = " ".join(answer.replace("\r", " ").replace("\n", " ").split())[:120]
            if oled_text:
                self.send("say " + oled_text, echo=False)
                self.log("JAWABAN -> OLED (cuplikan): " + oled_text[:45], "tx")
        self._save_chat_history()

    def chat_check_ollama(self):
        self.chat_status_var.set("Memeriksa Ollama lokal...")
        def worker():
            ok = self.brain.ollama_available()
            self.q.put(("log", "Ollama lokal tersedia." if ok else
                        "Ollama tidak terdeteksi. Pasang Ollama dan model lokal, atau gunakan mode aturan lokal.",
                        "ok" if ok else "err"))
            self.q.put(("chat_status", "Ollama lokal siap. Pastikan nama model yang dipilih sudah diunduh." if ok else
                        "Ollama belum aktif · memakai mode aturan lokal"))
        threading.Thread(target=worker, daemon=True).start()

    def chat_clear(self):
        if not messagebox.askyesno(APP_TITLE, "Hapus seluruh riwayat percakapan Narayan di komputer ini?"):
            return
        self.chat_messages = []
        self._save_chat_history()
        self._chat_render_history()

    def _build_status(self):
        t = self.tab_status
        f = ttk.LabelFrame(t, text="Status robot", padding=8)
        f.pack(fill="x")
        self.sv = {}
        rows = [("Nama", "name"), ("Robot ID", "robot_id"), ("Firmware", "fw"), ("Profil", "profile"),
                ("Mode", "mode"), ("Ekspresi", "expression"), ("Uptime", "uptime"), ("Heap bebas", "heap"),
                ("Servo", "servo"), ("SSC", "ssc"), ("WiFi", "wifi")]
        for i, (label, key) in enumerate(rows):
            ttk.Label(f, text=label + ":", width=12).grid(row=i, column=0, sticky="w", pady=1)
            self.sv[key] = tk.StringVar(value="-")
            ttk.Label(f, textvariable=self.sv[key], font=("Consolas", 10)).grid(row=i, column=1, sticky="w")
        b = ttk.Frame(f)
        b.grid(row=len(rows), column=0, columnspan=2, sticky="w", pady=6)
        ttk.Button(b, text="Segarkan", command=lambda: self.send("urmk.info")).pack(side="left", padx=2)
        self.auto_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(b, text="Segarkan otomatis (2 dtk)", variable=self.auto_var).pack(side="left", padx=10)

        diag = ttk.LabelFrame(t, text="Pemeriksaan modul NARAYAN (perintah read-only)", padding=8)
        diag.pack(fill="x", pady=(0, 8))
        diag_commands = [
            ("HEALTH", "health"), ("GNSS / GPS", "gps"), ("IMU", "imustatus"),
            ("WiFi", "wifi"), ("Jam WIB", "time"), ("PERSONALITY", "personality status"),
            ("Daftar lokasi", "gpslist"),
        ]
        for i, (label, command) in enumerate(diag_commands):
            ttk.Button(diag, text=label, command=lambda c=command: self.send(c)).grid(
                row=i // 4, column=i % 4, padx=3, pady=3, sticky="ew")
        for col in range(4):
            diag.columnconfigure(col, weight=1)
        ttk.Label(diag, text="Setiap tombol akan mencatat status pengiriman di Konsol (>> = terkirim). "
                             "Balasan ESP32 muncul sebagai RX. Jika [TIDAK TERKIRIM], hubungkan robot dahulu. "
                             "Perintah konfigurasi/servo tetap dibatasi firmware.",
                  foreground="#666", wraplength=900).grid(
            row=2, column=0, columnspan=4, sticky="w", padx=3, pady=(4, 0))

        f = ttk.LabelFrame(t, text="Verifikasi identitas (HMAC-SHA256)", padding=8)
        f.pack(fill="x", pady=8)
        ttk.Label(f, text="Link Key (32 hex)").grid(row=0, column=0, sticky="w")
        self.key_var = tk.StringVar()
        ttk.Entry(f, textvariable=self.key_var, width=40, show="*").grid(row=0, column=1, padx=6)
        self.save_key_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text="Simpan key di komputer ini", variable=self.save_key_var).grid(
            row=0, column=2, padx=6)
        b = ttk.Frame(f)
        b.grid(row=1, column=0, columnspan=3, sticky="w", pady=6)
        self._usb(ttk.Button(b, text="Ambil key dari robot (USB)", command=lambda: self.send("pairkey"))).pack(side="left", padx=2)
        ttk.Button(b, text="Verifikasi robot", command=self.verify_robot).pack(side="left", padx=8)
        self.verify_var = tk.StringVar(value="Belum diverifikasi")
        self.verify_lbl = ttk.Label(f, textvariable=self.verify_var, font=("Segoe UI", 10, "bold"))
        self.verify_lbl.grid(row=2, column=0, columnspan=3, sticky="w")

    def _build_config(self):
        t = self.tab_cfg
        ttk.Label(t, text="Semua pengaturan di tab ini hanya diterima firmware lewat USB. "
                          "Perubahan disimpan permanen di memori robot (NVS).",
                  foreground="#555").pack(anchor="w", pady=(0, 6))

        f = ttk.LabelFrame(t, text="Servo", padding=8)
        f.pack(fill="x", pady=4)
        ttk.Label(f, text="Channel SSC (1-32)").grid(row=0, column=0, sticky="w")
        self.cfg_ch = tk.StringVar(value="1")
        self._usb(ttk.Entry(f, textvariable=self.cfg_ch, width=8)).grid(row=0, column=1, padx=4)
        self._usb(ttk.Button(f, text="Terapkan", command=lambda: self.send(f"servoch {self.cfg_ch.get().strip()}"))).grid(row=0, column=2, padx=4)

        ttk.Label(f, text="Batas min / max (us)").grid(row=1, column=0, sticky="w", pady=4)
        self.cfg_min, self.cfg_max = tk.StringVar(value="1000"), tk.StringVar(value="2000")
        self._usb(ttk.Entry(f, textvariable=self.cfg_min, width=8)).grid(row=1, column=1, padx=4)
        self._usb(ttk.Entry(f, textvariable=self.cfg_max, width=8)).grid(row=1, column=2, padx=4)
        self._usb(ttk.Button(f, text="Terapkan batas", command=self.apply_limit)).grid(row=1, column=3, padx=4)

        ttk.Label(f, text="Posisi tengah (us)").grid(row=2, column=0, sticky="w")
        self.cfg_ctr = tk.StringVar(value="1500")
        self._usb(ttk.Entry(f, textvariable=self.cfg_ctr, width=8)).grid(row=2, column=1, padx=4)
        self._usb(ttk.Button(f, text="Terapkan", command=lambda: self.send(f"servocenter {self.cfg_ctr.get().strip()}"))).grid(row=2, column=2, padx=4)
        self._usb(ttk.Button(f, text="Pakai posisi slider", command=self.center_from_slider)).grid(row=2, column=3, padx=4)

        ttk.Label(f, text="Baud SSC (sisi ESP32)").grid(row=3, column=0, sticky="w", pady=4)
        self.cfg_baud = tk.StringVar(value="115200")
        self._usb(ttk.Combobox(f, textvariable=self.cfg_baud, values=SSC_BAUDS, width=8, state="readonly")).grid(row=3, column=1, padx=4)
        self._usb(ttk.Button(f, text="Terapkan", command=lambda: self.send(f"sscbaud {self.cfg_baud.get()}"))).grid(row=3, column=2, padx=4)
        ttk.Label(f, text="(baud controller sendiri diubah lewat software PC RTRobot)", foreground="#555").grid(
            row=3, column=3, columnspan=3, sticky="w")

        b = ttk.Frame(f)
        b.grid(row=4, column=0, columnspan=6, sticky="w", pady=4)
        self._usb(ttk.Button(b, text="Auto gesture ON", command=lambda: self.send("autogesture on"))).pack(side="left", padx=2)
        self._usb(ttk.Button(b, text="Auto gesture OFF", command=lambda: self.send("autogesture off"))).pack(side="left", padx=2)
        self._usb(ttk.Button(b, text="Auto idle ON", command=lambda: self.send("setidle on"))).pack(side="left", padx=10)
        self._usb(ttk.Button(b, text="Auto idle OFF", command=lambda: self.send("setidle off"))).pack(side="left", padx=2)

        f = ttk.LabelFrame(t, text="Identitas", padding=8)
        f.pack(fill="x", pady=4)
        ttk.Label(f, text="Nama robot").grid(row=0, column=0, sticky="w")
        self.cfg_name = tk.StringVar()
        self._usb(ttk.Entry(f, textvariable=self.cfg_name, width=20)).grid(row=0, column=1, padx=4)
        self._usb(ttk.Button(f, text="Simpan", command=lambda: self.send(f"setname {self.cfg_name.get().strip()}"))).grid(row=0, column=2, padx=4)
        ttk.Label(f, text="Profil").grid(row=1, column=0, sticky="w", pady=4)
        self.cfg_profile = tk.StringVar()
        self._usb(ttk.Entry(f, textvariable=self.cfg_profile, width=20)).grid(row=1, column=1, padx=4)
        self._usb(ttk.Button(f, text="Simpan", command=lambda: self.send(f"setprofile {self.cfg_profile.get().strip()}"))).grid(row=1, column=2, padx=4)
        self._usb(ttk.Button(f, text="Lihat memori", command=lambda: self.send("memory"))).grid(row=0, column=3, padx=12)
        self._usb(ttk.Button(f, text="Buat Link Key baru", command=self.reset_key)).grid(row=1, column=3, padx=12)

        f = ttk.LabelFrame(t, text="WiFi robot", padding=8)
        f.pack(fill="x", pady=4)
        ttk.Label(f, text="SSID").grid(row=0, column=0, sticky="w")
        self.cfg_ssid = tk.StringVar()
        self._usb(ttk.Entry(f, textvariable=self.cfg_ssid, width=24)).grid(row=0, column=1, padx=4)
        ttk.Label(f, text="Password").grid(row=1, column=0, sticky="w", pady=4)
        self.cfg_wpass = tk.StringVar()
        self._usb(ttk.Entry(f, textvariable=self.cfg_wpass, width=24, show="*")).grid(row=1, column=1, padx=4)
        self._usb(ttk.Button(f, text="Simpan & sambung", command=self.set_wifi)).grid(row=0, column=2, padx=8)
        self._usb(ttk.Button(f, text="Hapus WiFi", command=lambda: self.send("clearwifi"))).grid(row=1, column=2, padx=8)
        self._usb(ttk.Button(f, text="Status WiFi", command=lambda: self.send("wifi"))).grid(row=0, column=3, padx=8)

    def _build_console(self):
        t = self.tab_console
        ttk.Label(t, text="Kirim perintah ke ESP32 (ketik 'help' untuk daftar).").pack(anchor="w")
        row = ttk.Frame(t)
        row.pack(fill="x", pady=4)
        self.cmd_var = tk.StringVar()
        e = ttk.Entry(row, textvariable=self.cmd_var)
        e.pack(side="left", fill="x", expand=True)
        e.bind("<Return>", lambda ev: self.send_console())
        ttk.Button(row, text="Kirim", command=self.send_console).pack(side="left", padx=4)

        ttk.Label(t, text="Kirim perintah SSC melalui ESP32 (USB): contoh  #1P1500T500").pack(anchor="w", pady=(10, 0))
        row = ttk.Frame(t)
        row.pack(fill="x", pady=4)
        self.ssc_var = tk.StringVar()
        e2 = self._usb(ttk.Entry(row, textvariable=self.ssc_var))
        e2.pack(side="left", fill="x", expand=True)
        e2.bind("<Return>", lambda ev: self.send_ssc())
        self._usb(ttk.Button(row, text="Kirim ke SSC", command=self.send_ssc)).pack(side="left", padx=4)

        row = ttk.Frame(t)
        row.pack(fill="x", pady=10)
        for label, cmd in [("help", "help"), ("status", "status"), ("identity", "identity"), ("memory", "memory")]:
            ttk.Button(row, text=label, command=lambda c=cmd: self.send(c)).pack(side="left", padx=3)

        ttk.Separator(t, orient="horizontal").pack(fill="x", pady=(8, 5))
        self._build_log(t)

    def _build_log(self, parent):
        f = ttk.LabelFrame(parent, text="Log komunikasi ESP32 / SSC (TX = keluar, RX = masuk)", padding=4)
        f.pack(fill="both", expand=True, pady=(2, 0))
        self.log_txt = tk.Text(f, height=8, wrap="word", state="disabled", font=("Consolas", 9))
        sb = ttk.Scrollbar(f, command=self.log_txt.yview)
        self.log_txt.configure(yscrollcommand=sb.set)
        self.log_txt.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.log_txt.tag_configure("tx", foreground="#1f5fbf")
        self.log_txt.tag_configure("rx", foreground="#222222")
        self.log_txt.tag_configure("err", foreground="#c0392b")
        self.log_txt.tag_configure("ok", foreground="#1e8449")
        row = ttk.Frame(self)
        row.pack(fill="x")
        self.quiet_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(row, text="Sembunyikan balasan posisi servo", variable=self.quiet_var).pack(side="left")
        self.autoport_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(row, text="Auto refresh port COM", variable=self.autoport_var).pack(side="left", padx=12)
        self.dark_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text="Mode gelap", variable=self.dark_var, command=self.apply_theme).pack(side="left", padx=4)
        ttk.Button(row, text="Bersihkan log", command=self.clear_log).pack(side="right")

    # ------------------------------------------------------------------
    # Log
    # ------------------------------------------------------------------
    def log(self, text, tag="rx"):
        self.log_txt.configure(state="normal")
        self.log_txt.insert("end", time.strftime("%H:%M:%S ") + text + "\n", tag)
        lines = int(self.log_txt.index("end-1c").split(".")[0])
        if lines > 800:
            self.log_txt.delete("1.0", f"{lines - 800}.0")
        self.log_txt.see("end")
        self.log_txt.configure(state="disabled")

    def clear_log(self):
        self.log_txt.configure(state="normal")
        self.log_txt.delete("1.0", "end")
        self.log_txt.configure(state="disabled")

    # ------------------------------------------------------------------
    # Koneksi
    # ------------------------------------------------------------------
    def toggle_connect(self):
        if self.link.connected:
            key = self.active_connection_id
            self.link.close()
            if key:
                self.connections.pop(key, None)
            self.active_connection_id = next(iter(self.connections), None)
            self._set_connected_ui(self.link.connected)
            self.status_var.set("Robot aktif diputuskan")
            self.log("Koneksi robot aktif ditutup; koneksi robot lain tetap berjalan.", "err")
            self.refresh_fleet_view()
            return
        try:
            if self.mode_var.get() == "usb":
                sel = self.port_var.get()
                if not sel or sel.startswith("("):
                    messagebox.showwarning(APP_TITLE, "Pilih port COM dulu (klik Segarkan).")
                    return
                port = sel.split(" - ")[0].strip()
                port_obj = next((p for p in serial.tools.list_ports.comports() if p.device == port), None) if HAVE_SERIAL else None
                link = Link(self.q, self._connection_key("usb", port))
                link.open_usb(port, int(self.baud_var.get()))
                key = self._register_robot("usb", port, {"name": "NARAYAN", "robot_type": "NARAYAN"}, port_obj)
                # Kunci koneksi tetap stabil meskipun metadata robot baru diterima.
                link.connection_id = key
                self.log(f"USB terbuka: {port} @ {self.baud_var.get()}", "ok")
                self.status_var.set(f"USB {port}")
            else:
                host = self.host_var.get().strip()
                if not host:
                    messagebox.showwarning(APP_TITLE, "Isi alamat IP robot, atau klik 'Cari robot'.")
                    return
                link = Link(self.q, self._connection_key("wifi", host))
                link.open_tcp(host, int(self.tcp_port_var.get()))
                key = self._register_robot("wifi", host, {"name": "Robot WiFi", "robot_type": "NARAYAN"})
                link.connection_id = key
                self.log(f"WiFi terhubung: {host}", "ok")
                self.status_var.set(f"WiFi {host}")
            self.connections[key] = link
            self.active_connection_id = key
        except Exception as e:
            messagebox.showerror(APP_TITLE, f"Gagal terhubung:\n{e}")
            self.log(f"Gagal terhubung: {e}", "err")
            return
        self._set_connected_ui(True)
        self.refresh_fleet_view()
        self.after(1800 if self.link.kind == "usb" else 200, lambda k=key: self._send_to(k, "urmk.info"))

    def _set_connected_ui(self, connected):
        self.connect_btn.configure(text="Putuskan" if connected else "Hubungkan")
        usb_ok = connected and self.link.kind == "usb"
        for w in self.usb_only:
            try:
                if isinstance(w, tk.Button):
                    w.configure(state="normal" if usb_ok else "disabled")
                else:
                    w.state(["!disabled"] if usb_ok else ["disabled"])
            except tk.TclError:
                pass
        if connected and self.link.kind == "wifi":
            self.log("Mode WiFi: gerakan servo & konfigurasi dinonaktifkan (hanya USB, sesuai firmware).", "ok")

    # ------------------------------------------------------------------
    # Kirim
    # ------------------------------------------------------------------
    def send(self, cmd, echo=True):
        active_type = self.robot_registry.get(self.active_connection_id, {}).get("type", "NARAYAN")
        if active_type != "NARAYAN":
            self.status_var.set(f"Workspace {active_type} belum diaktifkan")
            self.log(f"Perintah NARAYAN diblokir untuk robot jenis {active_type}; adapter kontrol khusus belum dipasang.", "err")
            return False
        # Jangan diam-diam membatalkan tombol saat koneksi belum aktif.
        # Tampilkan alasan di Konsol agar pengguna tahu apakah perintah terkirim.
        if not self.link.connected:
            self.status_var.set("Belum terhubung - perintah tidak dikirim")
            self.log(f"[TIDAK TERKIRIM] {cmd} — hubungkan NARAYAN melalui USB atau WiFi terlebih dahulu.", "err")
            return False
        try:
            self.link.send(cmd)
            if echo:
                self.log(">> " + cmd, "tx")
            return True
        except Exception as e:  # noqa: BLE001
            self.status_var.set("Gagal mengirim perintah")
            self.log(f"[GAGAL KIRIM] {cmd}: {e}", "err")
            return False

    def send_console(self):
        cmd = self.cmd_var.get().strip()
        if cmd:
            self.send(cmd)
            self.cmd_var.set("")

    def send_ssc(self):
        txt = self.ssc_var.get().strip()
        if txt:
            self.send(f"ssc {txt}")
            self.ssc_var.set("")

    def emergency_stop(self):
        self.send("servooff")
        self.send("groupstop")

    def run_group(self):
        g, n = self.grp_var.get().strip(), self.grp_times.get().strip() or "1"
        if g.isdigit() and n.isdigit():
            self.send(f"group {g} {n}")
        else:
            messagebox.showwarning(APP_TITLE, "Group dan jumlah ulang harus angka.")

    # ------------------------------------------------------------------
    # Slider servo
    # ------------------------------------------------------------------
    def on_slider(self, _v):
        # Tk memanggil callback ini juga saat slider.set() dipakai ketika UI masih dibangun
        if not hasattr(self, "live_var") or not hasattr(self, "limit_lbl"):
            return
        v = int(round(float(self.slider.get())))
        self.slider_lbl.configure(text=f"{v} us")
        if self.live_var.get():
            self.send_slider()

    def send_slider(self, force=False):
        now = time.time()
        if not force and now - self._last_slider_send < 0.09:
            return
        self._last_slider_send = now
        v = int(round(float(self.slider.get())))
        self.send(f"servo {v}", echo=force)

    def center_from_slider(self):
        v = int(round(float(self.slider.get())))
        self.cfg_ctr.set(str(v))
        self.send(f"servocenter {v}")

    # ------------------------------------------------------------------
    # Konfigurasi
    # ------------------------------------------------------------------
    def apply_limit(self):
        a, b = self.cfg_min.get().strip(), self.cfg_max.get().strip()
        if not (a.isdigit() and b.isdigit()):
            messagebox.showwarning(APP_TITLE, "Batas harus angka (500-2500).")
            return
        if int(a) < 500 or int(b) > 2500 or int(a) >= int(b):
            messagebox.showwarning(APP_TITLE, "Syarat: 500 <= min < max <= 2500.")
            return
        if messagebox.askyesno(APP_TITLE, f"Batas {a}-{b} us akan dipakai semua gerakan.\n"
                                          "Pastikan mekanik robot aman pada rentang ini. Lanjutkan?"):
            self.send(f"servolimit {a} {b}")
            self.after(500, lambda: self.send("urmk.info", echo=False))

    def reset_key(self):
        if messagebox.askyesno(APP_TITLE, "Link Key baru akan dibuat. Pairing lama tidak berlaku lagi. Lanjutkan?"):
            self.send("resetkey")

    def set_wifi(self):
        ssid, pw = self.cfg_ssid.get().strip(), self.cfg_wpass.get()
        if not ssid:
            messagebox.showwarning(APP_TITLE, "Isi SSID.")
            return
        if pw and not (8 <= len(pw) <= 63):
            messagebox.showwarning(APP_TITLE, "Password harus kosong atau 8-63 karakter.")
            return
        if "|" in ssid:
            messagebox.showwarning(APP_TITLE, "SSID tidak boleh mengandung karakter '|'.")
            return
        self.send(f"setwifi {ssid}|{pw}")

    # ------------------------------------------------------------------
    # Verifikasi identitas
    # ------------------------------------------------------------------
    def verify_robot(self):
        key = self.key_var.get().strip()
        if not re.fullmatch(r"[0-9a-fA-F]{32}", key):
            messagebox.showwarning(APP_TITLE, "Link Key harus 32 karakter hex. "
                                              "Sambung lewat USB lalu klik 'Ambil key dari robot'.")
            return
        if not self.link.connected:
            self.verify_var.set("Belum terhubung")
            return
        self.pending_nonce = secrets.token_hex(16)
        self.verify_var.set("Memverifikasi...")
        self.send(f"urmk.auth {self.pending_nonce}", echo=False)

    def _check_proof(self, d):
        nonce = self.pending_nonce
        self.pending_nonce = None
        if nonce is None or d.get("nonce") != nonce:
            return
        try:
            key = bytes.fromhex(self.key_var.get().strip())
            rid = d.get("robot_id", "")
            msg = f"URMK1|{rid}|{nonce}".encode()
            expect = hmac.new(key, msg, hashlib.sha256).hexdigest()
            ok = hmac.compare_digest(expect, str(d.get("proof", "")))
        except Exception:  # noqa: BLE001
            ok = False
        if ok:
            self.verify_var.set(f"TERVERIFIKASI: {d.get('robot_id')}")
            self.verify_lbl.configure(foreground="#1e8449")
            self.log("Identitas robot terverifikasi", "ok")
            if self.save_key_var.get():
                self._save_key(d.get("robot_id", ""), self.key_var.get().strip())
        else:
            self.verify_var.set("GAGAL: key salah atau robot palsu")
            self.verify_lbl.configure(foreground="#c0392b")
            self.log("Verifikasi identitas GAGAL", "err")

    # ------------------------------------------------------------------
    # Pencarian robot (UDP)
    # ------------------------------------------------------------------
    def discover(self, silent=False):
        self._silent_discovery = silent
        if not silent:
            self.status_var.set("Mencari robot...")
        threading.Thread(target=self._discover_thread, daemon=True).start()

    def _discover_thread(self):
        found = {}
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.settimeout(0.4)
            s.sendto(b"URMK?", ("255.255.255.255", UDP_PORT))
            end = time.time() + 2.0
            while time.time() < end:
                try:
                    data, addr = s.recvfrom(2048)
                except socket.timeout:
                    continue
                text = data.decode("utf-8", errors="replace").strip()
                if text.startswith("@URMK "):
                    try:
                        d = json.loads(text[6:])
                        found[addr[0]] = d
                    except json.JSONDecodeError:
                        pass
            s.close()
        except Exception as e:  # noqa: BLE001
            self.q.put(("log", f"Pencarian gagal: {e}", "err"))
        self.q.put(("found", found))

    # ------------------------------------------------------------------
    # Penanganan data masuk
    # ------------------------------------------------------------------
    def poll_queue(self):
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                if kind == "line":
                    connection_id, line = item[1], item[2]
                    self._handle_robot_line(connection_id, line)
                elif kind == "closed":
                    connection_id, reason = item[1], item[2]
                    self.connections.pop(connection_id, None)
                    if self.active_connection_id == connection_id:
                        self.active_connection_id = next(iter(self.connections), None)
                        self._set_connected_ui(self.link.connected)
                        self.status_var.set("Koneksi robot aktif terputus" if not self.link.connected else "Beralih ke robot lain")
                    self.log(f"[{self.robot_registry.get(connection_id, {}).get('name', connection_id)}] {reason}", "err")
                    self.refresh_fleet_view()
                elif kind == "found":
                    self.handle_found(item[1])
                elif kind == "log":
                    self.log(item[1], item[2])
                elif kind == "chat_reply":
                    self._chat_receive(item[1], item[2])
                elif kind == "chat_status":
                    self.chat_status_var.set(item[1])
        except queue.Empty:
            pass
        self.after(40, self.poll_queue)

    def handle_found(self, found):
        if not found:
            if not getattr(self, "_silent_discovery", False):
                self.status_var.set("Robot WiFi tidak ditemukan")
                self.log("Tidak ada robot WiFi yang membalas pencarian.", "err")
            self.refresh_fleet_view()
            return
        for ip, d in found.items():
            rid = str(d.get("robot_id") or "").strip()
            # Cocokkan robot terdaftar berdasarkan robot_id, bukan hanya IP.
            existing = next((k for k, r in self.robot_registry.items() if rid and r.get("robot_id") == rid), None)
            key = existing or self._connection_key("wifi", ip, rid)
            if existing:
                rec = self.robot_registry[existing]
                rec["address"] = ip
                rec["last_seen"] = time.strftime("%Y-%m-%d %H:%M:%S")
                rec["name"] = d.get("name") or rec.get("name")
                self._save_fleet()
            self.log(f"Ditemukan {d.get('name')} ({rid or 'tanpa ID'}) di {ip}", "ok")
            if key in self.robot_registry and self.auto_connect_var.get() and self.robot_registry[key].get("auto_connect", True):
                try:
                    self._connect_record(key, self.robot_registry[key])
                except Exception as exc:
                    self.log(f"Auto Connect {self.robot_registry[key].get('name')}: {exc}", "err")
        # Robot baru hanya ditampilkan sebagai kandidat; tidak otomatis didaftarkan.
        self.discovered_robots = found
        self.refresh_fleet_view()
        if not getattr(self, "_silent_discovery", False):
            self.status_var.set(f"Ditemukan {len(found)} robot WiFi")

    def _handle_robot_line(self, connection_id, line):
        # Data semua robot masuk ke registry; panel kontrol hanya mengikuti robot aktif.
        if line.startswith("@URMK "):
            try:
                data = json.loads(line[6:])
                rid = str(data.get("robot_id") or "")
                rec = self.robot_registry.get(connection_id, {})
                if rid:
                    rec["robot_id"] = rid
                    rec["name"] = data.get("name") or rec.get("name") or rid
                    rec["type"] = data.get("robot_type") or rec.get("type") or "NARAYAN"
                    rec["last_seen"] = time.strftime("%Y-%m-%d %H:%M:%S")
                    self.robot_registry[connection_id] = rec
                    self._save_fleet()
                    self.refresh_fleet_view()
            except Exception:
                pass
        if connection_id == self.active_connection_id:
            self.handle_line(line)
        else:
            if line.startswith("@URMK "):
                try:
                    data = json.loads(line[6:])
                    self.robot_registry.setdefault(connection_id, {}).update({"last_status": data, "last_seen": time.strftime("%Y-%m-%d %H:%M:%S")})
                except Exception:
                    pass

    def handle_line(self, line):
        if line.startswith("@NARAYAN "):
            try:
                event = json.loads(line[len("@NARAYAN "):])
                if event.get("type") == "chat_received":
                    self.log("<< ESP32 menerima pesan chat (" + str(event.get("chars", 0)) + " karakter).", "ok")
                else:
                    self.log("<< Event robot: " + json.dumps(event, ensure_ascii=False), "rx")
            except json.JSONDecodeError:
                self.log(line, "rx")
            return
        if line.startswith("@URMK "):
            try:
                d = json.loads(line[6:])
            except json.JSONDecodeError:
                self.log(line, "rx")
                return
            if "proof" in d:
                self._check_proof(d)
            elif d.get("ok") is False:
                self.log(f"URMK error: {d.get('err')}", "err")
                if self.pending_nonce:
                    self.pending_nonce = None
                    self.verify_var.set(f"Gagal: {d.get('err')}")
            else:
                self.log("<< @URMK status/identitas diterima", "ok")
                self.update_info(d)
            return

        m = re.search(r"LINK KEY\s*:\s*([0-9a-fA-F]{32})", line)
        if m:
            self.key_var.set(m.group(1))
            self.log("LINK KEY diterima (disembunyikan di log)", "ok")
            return
        if self.quiet_var.get() and re.fullmatch(r"SERVO: \d+", line):
            return
        tag = "err" if line.startswith(("DENIED", "ERROR", "UNKNOWN")) else "rx"
        self.log("<< " + line, tag)

    def update_info(self, d):
        self.info = d
        g = d.get
        s = d.get("servo", {}) or {}
        w = d.get("wifi", {}) or {}
        self.sv["name"].set(g("name", "-"))
        self.sv["robot_id"].set(g("robot_id", "-"))
        self.sv["fw"].set(g("fw", "-"))
        mfw = re.search(r"v(\d+)\.(\d+)", str(g("fw", "")))
        new_limit = 400 if (mfw and (int(mfw.group(1)), int(mfw.group(2))) >= (1, 1)) else 90
        if new_limit != self.line_limit or not self.panel_msg.get():
            self.line_limit = new_limit
            self.panel_msg.set("Firmware v1.1+: gerak serempak banyak servo aktif." if new_limit > 90 else
                               "Firmware lama (v1.0): perintah dipecah <=90 karakter. "
                               "Upload NARAYAN_HUMANOID_v1_1.ino untuk gerak serempak.")
        self.sv["profile"].set(g("profile", "-"))
        self.sv["mode"].set(g("robot_mode", "-"))
        self.sv["expression"].set(g("expression", "-"))
        up = int(g("uptime_s", 0) or 0)
        self.sv["uptime"].set(f"{up // 3600}j {(up % 3600) // 60}m {up % 60}d")
        self.sv["heap"].set(f"{g('heap', '-')} byte")
        if s:
            en = "AKTIF" if s.get("enabled") else "STOP"
            self.sv["servo"].set(f"CH{s.get('ch')}  pos {s.get('pos')}  batas {s.get('min')}-{s.get('max')}  [{en}]")
            self.sv["ssc"].set(f"{s.get('ssc')}  (baud {s.get('baud')})")
            self.limit_lbl.configure(text=f"Batas: {s.get('min')} - {s.get('max')} us")
            try:
                self.slider.configure(from_=int(s["min"]), to=int(s["max"]))
            except (KeyError, ValueError, tk.TclError):
                pass
            self.cfg_ch.set(str(s.get("ch", "")))
            self.cfg_min.set(str(s.get("min", "")))
            self.cfg_max.set(str(s.get("max", "")))
            self.cfg_baud.set(str(s.get("baud", "115200")))
        if w:
            if w.get("connected"):
                self.sv["wifi"].set(f"Tersambung  {w.get('ip')}  ({w.get('rssi')} dBm)")
            else:
                self.sv["wifi"].set("Dikonfigurasi, belum tersambung" if w.get("configured") else "Belum disetel")
        if not self.cfg_name.get():
            self.cfg_name.set(g("name", ""))
        if not self.cfg_profile.get():
            self.cfg_profile.set(g("profile", ""))
        rid = g("robot_id", "")
        if rid in self.keys and not self.key_var.get():
            self.key_var.set(self.keys[rid])

    def auto_refresh(self):
        for key, link in list(self.connections.items()):
            rec = self.robot_registry.get(key, {})
            if link.connected and self.auto_var.get() and rec.get("type", "NARAYAN") == "NARAYAN":
                self._send_to(key, "urmk.info")
        if self.autoport_var.get() and HAVE_SERIAL:
            self.refresh_ports()
        if self.auto_connect_var.get():
            self._scan_usb_for_registered()
            self._connect_registered_generic_wifi()
            if time.time() - self._last_discovery > 8:
                self._last_discovery = time.time()
                self.discover(silent=True)
        self.refresh_fleet_view()
        self.after(4000, self.auto_refresh)
        self.after(1200, self.startup_auto_connect)

    # ------------------------------------------------------------------
    # PANEL SSC (32 channel) + ACTION GROUP  (fitur ala software RTRobot)
    # ------------------------------------------------------------------
    def _int(self, var, default, lo=None, hi=None):
        try:
            v = int(str(var.get()).strip())
        except (ValueError, tk.TclError):
            v = default
        if lo is not None:
            v = max(lo, v)
        if hi is not None:
            v = min(hi, v)
        return v

    def p_limits(self):
        lo = self._int(self.pmin_var, 1000, 500, 2499)
        hi = self._int(self.pmax_var, 2000, lo + 1, 2500)
        return lo, hi

    def _build_panel(self):
        t = self.tab_panel
        t.columnconfigure(0, weight=3)
        t.columnconfigure(1, weight=2, minsize=280)
        t.rowconfigure(0, weight=1)

        # ---------- kiri: panel 32 servo ----------
        left = ttk.LabelFrame(t, text="Panel servo SSC (32 channel)", padding=6)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(2, weight=1)

        top = ttk.Frame(left)
        top.grid(row=0, column=0, sticky="we")
        ttk.Label(top, text="Batas min").pack(side="left")
        self.pmin_var = tk.StringVar(value="1000")
        ttk.Spinbox(top, from_=500, to=2499, increment=50, width=6, textvariable=self.pmin_var).pack(side="left", padx=3)
        ttk.Label(top, text="max").pack(side="left")
        self.pmax_var = tk.StringVar(value="2000")
        ttk.Spinbox(top, from_=501, to=2500, increment=50, width=6, textvariable=self.pmax_var).pack(side="left", padx=3)
        ttk.Button(top, text="Semua ON", command=lambda: self.panel_enable_all(True)).pack(side="left", padx=(12, 2))
        ttk.Button(top, text="Semua OFF", command=lambda: self.panel_enable_all(False)).pack(side="left", padx=2)
        ttk.Button(top, text="Simpan panel", command=self.panel_save).pack(side="left", padx=(12, 2))
        ttk.Button(top, text="Muat panel", command=self.panel_load).pack(side="left", padx=2)

        allrow = ttk.Frame(left)
        allrow.grid(row=1, column=0, sticky="we", pady=4)
        ttk.Label(allrow, text="All Channel:").pack(side="left")
        self.all_scale = ttk.Scale(allrow, from_=500, to=2500, orient="horizontal", length=380,
                                   value=1500, command=self.on_all_scale)
        self.all_scale.pack(side="left", padx=6)
        self.all_scale.bind("<ButtonRelease-1>", lambda e: self.panel_commit_all())
        self.all_lbl = ttk.Label(allrow, text="1500", width=6)
        self.all_lbl.pack(side="left")
        self.panel_live = tk.BooleanVar(value=True)
        ttk.Checkbutton(allrow, text="Kirim saat digeser", variable=self.panel_live).pack(side="left", padx=10)

        wrap = ttk.Frame(left)
        wrap.grid(row=2, column=0, sticky="nsew")
        wrap.rowconfigure(0, weight=1)
        wrap.columnconfigure(0, weight=1)
        self.pcanvas = tk.Canvas(wrap, highlightthickness=0, height=260)
        vs = ttk.Scrollbar(wrap, orient="vertical", command=self.pcanvas.yview)
        self.pcanvas.configure(yscrollcommand=vs.set)
        self.pcanvas.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        inner = ttk.Frame(self.pcanvas)
        self.pcanvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: self.pcanvas.configure(scrollregion=self.pcanvas.bbox("all")))
        self.pcanvas.bind("<Enter>", lambda e: self.pcanvas.bind_all("<MouseWheel>", self._pwheel))
        self.pcanvas.bind("<Leave>", lambda e: self.pcanvas.unbind_all("<MouseWheel>"))

        for n in range(1, 33):
            r, c0 = (n - 1) % 16, ((n - 1) // 16) * 5
            en = tk.BooleanVar(value=(n == 1))     # hanya S1 aktif secara default (robot baru punya 1 servo)
            alias = tk.StringVar()
            ttk.Checkbutton(inner, text=f"S{n}", variable=en, width=5).grid(row=r, column=c0, padx=2, pady=1, sticky="w")
            ttk.Entry(inner, textvariable=alias, width=9).grid(row=r, column=c0 + 1, padx=2)
            sc = ttk.Scale(inner, from_=500, to=2500, orient="horizontal", length=115, value=1500,
                           command=lambda v, ch=n: self.on_panel_scale(ch, v))
            sc.grid(row=r, column=c0 + 2, padx=2)
            sc.bind("<ButtonRelease-1>", lambda e, ch=n: self.panel_commit(ch))
            lbl = ttk.Label(inner, text="1500", width=5)
            lbl.grid(row=r, column=c0 + 3)
            if c0 == 0:
                ttk.Label(inner, text="    ").grid(row=r, column=c0 + 4)
            self.pn[n] = {"en": en, "alias": alias, "scale": sc, "lbl": lbl, "pos": 1500, "last": 0.0}

        self.panel_msg = tk.StringVar(value="")
        ttk.Label(left, textvariable=self.panel_msg, foreground="#555", wraplength=520).grid(
            row=3, column=0, sticky="w", pady=(4, 0))

        # ---------- kanan: action group ----------
        right = ttk.LabelFrame(t, text="Action group (online)", padding=5)
        right.grid(row=0, column=1, sticky="nsew")

        r1 = ttk.Frame(right)
        r1.pack(fill="x")
        ttk.Label(r1, text="Speed(ms)").grid(row=0, column=0, sticky="w")
        self.speed_var = tk.StringVar(value="500")
        ttk.Combobox(r1, textvariable=self.speed_var, values=PANEL_SPEEDS, width=7).grid(row=0, column=1, padx=4)
        ttk.Label(r1, text="Delay(ms)").grid(row=0, column=2, sticky="w", padx=(8, 0))
        self.delay_var = tk.StringVar(value="0")
        ttk.Combobox(r1, textvariable=self.delay_var, values=PANEL_DELAYS, width=7).grid(row=0, column=3, padx=4)

        r2 = ttk.Frame(right)
        r2.pack(fill="x", pady=4)
        ttk.Label(r2, text="Group").grid(row=0, column=0, sticky="w")
        self.group_var = tk.StringVar(value="0")
        sp = ttk.Spinbox(r2, from_=0, to=254, width=5, textvariable=self.group_var, command=self.ag_group_changed)
        sp.grid(row=0, column=1, padx=4)
        sp.bind("<Return>", lambda e: self.ag_group_changed())
        sp.bind("<FocusOut>", lambda e: self.ag_group_changed())
        ttk.Label(r2, text="Alias").grid(row=0, column=2, padx=(8, 0))
        self.alias_var = tk.StringVar()
        ttk.Entry(r2, textvariable=self.alias_var, width=14).grid(row=0, column=3, padx=4)
        self.alias_var.trace_add("write", lambda *a: self._alias_edited())

        lw = ttk.Frame(right)
        lw.pack(fill="both", expand=True)
        self.lb = tk.Listbox(lw, height=10, width=34, exportselection=False, font=("Consolas", 9))
        lsb = ttk.Scrollbar(lw, command=self.lb.yview)
        self.lb.configure(yscrollcommand=lsb.set)
        self.lb.pack(side="left", fill="both", expand=True)
        lsb.pack(side="right", fill="y")
        self.lb.bind("<Double-Button-1>", lambda e: self.ag_edit())
        self.ag_total = tk.StringVar(value="Total: 0 instruksi")
        ttk.Label(right, textvariable=self.ag_total).pack(anchor="w", pady=2)

        b1 = ttk.Frame(right)
        b1.pack(fill="x", pady=2)
        for i, (label, fn) in enumerate([("Add", self.ag_add), ("Edit", self.ag_edit), ("Delete", self.ag_delete),
                                         ("Clear", self.ag_clear), ("Naik", lambda: self.ag_move(-1)),
                                         ("Turun", lambda: self.ag_move(1)), ("Coba", self.ag_try)]):
            bt = ttk.Button(b1, text=label, width=7, command=fn)
            bt.grid(row=i // 4, column=i % 4, padx=2, pady=2)
            if label == "Coba":          # hanya "Coba" yang mengirim ke robot; sisanya editor offline
                self.usb_only.append(bt)

        b2 = ttk.Frame(right)
        b2.pack(fill="x", pady=4)
        self.btn_run = ttk.Button(b2, text="Run", width=9, command=self.ag_run)
        self.btn_run.grid(row=0, column=0, padx=2)
        self.btn_stop = ttk.Button(b2, text="Stop", width=9, command=lambda: self.ag_stop(done=False))
        self.btn_stop.grid(row=0, column=1, padx=2)
        self.usb_only.extend([self.btn_run, self.btn_stop])
        self.loop_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(b2, text="Loop", variable=self.loop_var).grid(row=0, column=2, padx=6)
        self.ag_prog = ttk.Progressbar(right, maximum=100)
        self.ag_prog.pack(fill="x", pady=2)

        b3 = ttk.Frame(right)
        b3.pack(fill="x", pady=4)
        ttk.Button(b3, text="Import", width=9, command=self.ag_import).grid(row=0, column=0, padx=2)
        ttk.Button(b3, text="Export", width=9, command=self.ag_export).grid(row=0, column=1, padx=2)

        self.auto_manual_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(right, text="Otomatis mode MANUAL saat panel dipakai\n(agar gerakan idle/ekspresi tidak menimpa)",
                        variable=self.auto_manual_var).pack(anchor="w", pady=4)

        b4 = ttk.Frame(right)
        b4.pack(fill="x")
        for i, label in enumerate(["Download", "Read", "Erase"]):
            w = ttk.Button(b4, text=label, width=9)
            w.grid(row=0, column=i, padx=2)
            w.state(["disabled"])        # sengaja tidak masuk daftar usb_only: tidak pernah aktif
        ttk.Label(right, wraplength=280, foreground="#a04000",
                  text="Download/Read/Erase ke flash controller belum tersedia: protokolnya tidak ada di "
                       "manual. Action group di sini dijalankan dari PC (online) dan bisa diexport/import.").pack(
            anchor="w", pady=(4, 0))

        self._panel_ready = True
        self.ag_refresh()

    def _pwheel(self, e):
        self.pcanvas.yview_scroll(int(-e.delta / 120), "units")

    # ---------- panel: kirim ----------
    def ensure_manual(self):
        if not self.auto_manual_var.get():
            return
        if self.info.get("robot_mode") != "MANUAL":
            self.send("mode manual", echo=False)
            self.info["robot_mode"] = "MANUAL"     # perkiraan sampai info berikutnya

    def send_instruction(self, ins, clamp=True):
        if not self.link.connected or self.link.kind != "usb":
            self.panel_msg.set("Hubungkan lewat USB dulu (servo hanya bisa digerakkan via USB).")
            return False
        if clamp:
            lo, hi = self.p_limits()
            ins = clamp_instruction(ins, lo, hi)
        ok = True
        for part in chunk_instruction(ins, self.line_limit):
            ok = self.send("ssc " + part, echo=False) and ok
        return ok

    def panel_send(self, pairs, t_ms=None, d_ms=0):
        lo, hi = self.p_limits()
        t = t_ms if t_ms is not None else self._int(self.speed_var, 500, 100, 9999)
        ins = build_instruction({ch: min(max(p, lo), hi) for ch, p in pairs}, t, d_ms)
        if not self.link.connected or self.link.kind != "usb":
            self.panel_msg.set("Hubungkan lewat USB dulu (servo hanya bisa digerakkan via USB).")
            return False
        self.ensure_manual()
        return self.send_instruction(ins, clamp=False)

    def on_panel_scale(self, ch, v):
        if not self._panel_ready or self._bulk:
            return
        d = self.pn[ch]
        p = int(round(float(v)))
        d["pos"] = p
        lo, hi = self.p_limits()
        d["lbl"].configure(text=str(min(max(p, lo), hi)))
        if not d["en"].get() or not self.panel_live.get():
            return
        now = time.time()
        if now - d["last"] < 0.08:
            return
        d["last"] = now
        self.panel_send([(ch, p)])

    def panel_commit(self, ch):
        d = self.pn[ch]
        if d["en"].get():
            self.panel_send([(ch, d["pos"])])

    def _enabled_channels(self):
        return [ch for ch in range(1, 33) if self.pn[ch]["en"].get()]

    def on_all_scale(self, v):
        if not self._panel_ready or self._bulk:
            return
        p = int(round(float(v)))
        self.all_lbl.configure(text=str(p))
        chans = self._enabled_channels()
        self._bulk = True
        try:
            lo, hi = self.p_limits()
            for ch in chans:
                self.pn[ch]["pos"] = p
                self.pn[ch]["scale"].set(p)
                self.pn[ch]["lbl"].configure(text=str(min(max(p, lo), hi)))
        finally:
            self._bulk = False
        if chans and self.panel_live.get():
            now = time.time()
            if now - self._all_last >= 0.10:
                self._all_last = now
                self.panel_send([(ch, p) for ch in chans])

    def panel_commit_all(self):
        chans = self._enabled_channels()
        if chans:
            p = int(round(float(self.all_scale.get())))
            self.panel_send([(ch, p) for ch in chans])

    def panel_enable_all(self, state):
        for ch in range(1, 33):
            self.pn[ch]["en"].set(state)

    # ---------- panel: simpan / muat ----------
    def panel_save(self):
        path = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("Panel JSON", "*.json")],
                                            title="Simpan panel")
        if not path:
            return
        data = {"version": 1, "min": self.pmin_var.get(), "max": self.pmax_var.get(),
                "speed": self.speed_var.get(), "delay": self.delay_var.get(),
                "servos": {str(ch): {"alias": self.pn[ch]["alias"].get(), "en": bool(self.pn[ch]["en"].get()),
                                     "pos": self.pn[ch]["pos"]} for ch in range(1, 33)}}
        try:
            Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            self.log(f"Panel disimpan: {path}", "ok")
        except OSError as e:
            messagebox.showerror(APP_TITLE, f"Gagal menyimpan: {e}")

    def panel_load(self):
        path = filedialog.askopenfilename(filetypes=[("Panel JSON", "*.json"), ("Semua", "*.*")], title="Muat panel")
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            self.pmin_var.set(str(data.get("min", self.pmin_var.get())))
            self.pmax_var.set(str(data.get("max", self.pmax_var.get())))
            self.speed_var.set(str(data.get("speed", self.speed_var.get())))
            self.delay_var.set(str(data.get("delay", self.delay_var.get())))
            self._bulk = True
            try:
                for k, v in (data.get("servos") or {}).items():
                    ch = int(k)
                    if ch in self.pn:
                        self.pn[ch]["alias"].set(str(v.get("alias", "")))
                        self.pn[ch]["en"].set(bool(v.get("en", False)))
                        pos = min(max(int(v.get("pos", 1500)), 500), 2500)
                        self.pn[ch]["pos"] = pos
                        self.pn[ch]["scale"].set(pos)
                        self.pn[ch]["lbl"].configure(text=str(pos))
            finally:
                self._bulk = False
            self.log(f"Panel dimuat: {path} (tidak mengirim apa pun ke robot)", "ok")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"Gagal memuat panel: {e}")

    # ---------- action group: daftar ----------
    def cur_group(self):
        return self._int(self.group_var, 0, 0, 254)

    def ag_refresh(self, select=None):
        g = self.cur_group()
        items = self.groups.get(g, [])
        self.lb.delete(0, "end")
        for i, ins in enumerate(items):
            self.lb.insert("end", f"{i + 1:>3}  {ins}")
        if select is not None and 0 <= select < len(items):
            self.lb.selection_set(select)
            self.lb.see(select)
        self.ag_total.set(f"Total: {len(items)} instruksi")
        self._loading_alias = True
        self.alias_var.set(self.group_alias.get(g, ""))
        self._loading_alias = False

    def ag_group_changed(self):
        if self._panel_ready and not self.ag_running:
            self.ag_refresh()

    def _alias_edited(self):
        if self._loading_alias or not self._panel_ready:
            return
        self.group_alias[self.cur_group()] = self.alias_var.get()

    def _selected(self):
        sel = self.lb.curselection()
        return sel[0] if sel else None

    def ag_add(self):
        chans = self._enabled_channels()
        if not chans:
            messagebox.showwarning(APP_TITLE, "Aktifkan minimal satu servo (centang S1..S32) di panel.")
            return
        lo, hi = self.p_limits()
        pos = {ch: min(max(self.pn[ch]["pos"], lo), hi) for ch in chans}
        ins = build_instruction(pos, self._int(self.speed_var, 500, 100, 9999), self._int(self.delay_var, 0, 0, 9999))
        g = self.cur_group()
        self.groups.setdefault(g, []).append(ins)
        self.ag_refresh(select=len(self.groups[g]) - 1)

    def ag_edit(self):
        i = self._selected()
        if i is None:
            return
        g = self.cur_group()
        cur = self.groups[g][i]
        new = simpledialog.askstring(APP_TITLE, "Edit instruksi:", initialvalue=cur, parent=self.master)
        if new is None:
            return
        new = new.strip()
        if not valid_instruction(new):
            messagebox.showwarning(APP_TITLE, "Instruksi tidak valid.\nContoh: #1P1500#2P1200T1000D0  atau  G1F3")
            return
        self.groups[g][i] = new
        self.ag_refresh(select=i)

    def ag_delete(self):
        i = self._selected()
        if i is None:
            return
        g = self.cur_group()
        del self.groups[g][i]
        self.ag_refresh(select=min(i, len(self.groups[g]) - 1))

    def ag_clear(self):
        g = self.cur_group()
        if self.groups.get(g) and messagebox.askyesno(APP_TITLE, f"Hapus semua instruksi di group {g}?"):
            self.groups[g] = []
            self.ag_refresh()

    def ag_move(self, delta):
        i = self._selected()
        if i is None:
            return
        g = self.cur_group()
        j = i + delta
        items = self.groups[g]
        if 0 <= j < len(items):
            items[i], items[j] = items[j], items[i]
            self.ag_refresh(select=j)

    def ag_try(self):
        i = self._selected()
        if i is None:
            return
        self.ensure_manual()
        self.send_instruction(self.groups[self.cur_group()][i])

    # ---------- action group: jalankan dari PC ----------
    def ag_run(self):
        g = self.cur_group()
        if not self.groups.get(g):
            messagebox.showinfo(APP_TITLE, "Group ini kosong. Gunakan Add untuk merekam posisi panel.")
            return
        if not self.link.connected or self.link.kind != "usb":
            messagebox.showwarning(APP_TITLE, "Hubungkan lewat USB dulu.")
            return
        self.ag_stop(done=True, quiet=True)
        self.ag_running = True
        self.ag_group = g
        self.ag_index = 0
        self.ensure_manual()
        self.log(f"Run group {g} ({len(self.groups[g])} instruksi){' [loop]' if self.loop_var.get() else ''}", "ok")
        self._ag_step()

    def _ag_step(self):
        if not self.ag_running:
            return
        items = self.groups.get(self.ag_group, [])
        if self.ag_index >= len(items):
            if self.loop_var.get() and items:
                self.ag_index = 0
            else:
                self.ag_stop(done=True)
                return
        ins = items[self.ag_index]
        self.lb.selection_clear(0, "end")
        self.lb.selection_set(self.ag_index)
        self.lb.see(self.ag_index)
        self.ag_total.set(f"Index: {self.ag_index + 1} / {len(items)}")
        self.ag_prog.configure(value=(self.ag_index + 1) * 100.0 / len(items))
        if not self.send_instruction(ins):
            self.ag_stop(done=False, quiet=True)
            self.log("Run dihentikan: gagal mengirim", "err")
            return
        wait = max(instruction_duration_ms(ins), 100) + 30
        self.ag_index += 1
        self._ag_after = self.after(wait, self._ag_step)

    def ag_stop(self, done=False, quiet=False):
        if self._ag_after is not None:
            try:
                self.after_cancel(self._ag_after)
            except Exception:  # noqa: BLE001
                pass
            self._ag_after = None
        was = self.ag_running
        self.ag_running = False
        if not done and was and self.link.connected:
            self.send("groupstop", echo=False)
        if was and not quiet:
            self.log("Run selesai" if done else "Run dihentikan (servo menyelesaikan gerakan terakhir)", "ok")
        if self._panel_ready:
            self.ag_prog.configure(value=0)
            self.ag_refresh()

    # ---------- action group: import / export ----------
    def ag_import(self):
        path = filedialog.askopenfilename(filetypes=[("Teks", "*.txt"), ("Semua", "*.*")], title="Import action group")
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            messagebox.showerror(APP_TITLE, f"Gagal membaca: {e}")
            return
        groups, alias, skipped = parse_groups(text)
        if not groups:
            messagebox.showwarning(APP_TITLE, "Tidak ada instruksi valid di file ini.")
            return
        if any(self.groups.values()) and not messagebox.askyesno(
                APP_TITLE, "Import akan MENGGANTI semua group yang ada sekarang. Lanjutkan?"):
            return
        self.groups, self.group_alias = groups, alias
        total = sum(len(v) for v in groups.values())
        self.ag_refresh()
        self.log(f"Import: {len(groups)} group, {total} instruksi, {skipped} baris dilewati", "ok")

    def ag_export(self):
        if not any(self.groups.values()):
            messagebox.showinfo(APP_TITLE, "Belum ada instruksi untuk diexport.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Teks", "*.txt")],
                                            title="Export action group")
        if not path:
            return
        try:
            Path(path).write_text(dump_groups(self.groups, self.group_alias), encoding="utf-8")
            self.log(f"Export: {path}", "ok")
        except OSError as e:
            messagebox.showerror(APP_TITLE, f"Gagal menyimpan: {e}")

    # ---------- tema ----------
    def _apply_button_color_styles(self, dark=False):
        """Kelompokkan tombol berdasarkan fungsi/panel, bukan satu warna untuk semua."""
        st = ttk.Style()
        frame_bg = "#172033" if dark else "#eef3f9"
        palette = {
            "Face": ("#115e59", "#0f766e"),
            "Motion": ("#92400e", "#b45309"),
            "Diag": ("#166534", "#15803d"),
            "Console": ("#334155", "#475569"),
            "AI": ("#6d28d9", "#7c3aed"),
            "Config": ("#1d4ed8", "#2563eb"),
            "Danger": ("#991b1b", "#b91c1c"),
            "Primary": ("#1e40af", "#2563eb"),
            "Neutral": ("#475569", "#64748b"),
        }
        for name, (normal, active) in palette.items():
            if dark:
                normal = {"Face":"#0f766e", "Motion":"#a16207", "Diag":"#166534",
                          "Console":"#334155", "AI":"#6d28d9", "Config":"#1d4ed8",
                          "Danger":"#991b1b", "Primary":"#1e40af", "Neutral":"#475569"}[name]
            style_name = name + ".TButton"
            st.configure(style_name, background=normal, foreground="#ffffff",
                         padding=(9, 5), font=("Segoe UI", 9, "bold"), borderwidth=1)
            st.map(style_name,
                   background=[("disabled", "#9ca3af"), ("pressed", active), ("active", active)],
                   foreground=[("disabled", "#e5e7eb")])
            frame_style = name + ".TLabelframe"
            st.configure(frame_style, background=frame_bg, bordercolor=normal, relief="solid")
            st.configure(frame_style + ".Label", background=frame_bg, foreground=active,
                         font=("Segoe UI", 9, "bold"))

        def walk(parent):
            for child in parent.winfo_children():
                if isinstance(child, ttk.LabelFrame):
                    title = str(child.cget("text")).lower()
                    if "pemeriksaan" in title or "status robot" in title:
                        child.configure(style="Diag.TLabelframe")
                    elif "ekspresi" in title or "arah pandang" in title:
                        child.configure(style="Face.TLabelframe")
                    elif "ai chat" in title:
                        child.configure(style="AI.TLabelframe")
                    elif "konsol" in title:
                        child.configure(style="Console.TLabelframe")
                    elif "servo" in title or "action group" in title or "gerakan" in title:
                        child.configure(style="Motion.TLabelframe")
                    elif "konfigurasi" in title or "identitas" in title or "wifi robot" in title:
                        child.configure(style="Config.TLabelframe")
                if isinstance(child, ttk.Button):
                    label = str(child.cget("text")).lower()
                    ancestor = child.master
                    panel = ""
                    while ancestor is not None and ancestor is not self:
                        try:
                            if isinstance(ancestor, ttk.LabelFrame):
                                panel = str(ancestor.cget("text")).lower()
                                break
                        except tk.TclError:
                            pass
                        ancestor = getattr(ancestor, "master", None)
                    ancestors = self._ancestors(child)
                    if "stop" in label or "emergency" in label:
                        group = "Danger"
                    elif self.tab_chat in ancestors:
                        group = "AI"
                    elif "pemeriksaan modul" in panel or label in ("health", "gnss / gps", "imu", "wifi", "jam wib", "personality", "daftar lokasi"):
                        group = "Diag"
                    elif "ekspresi wajah" in panel or "arah pandang" in panel:
                        group = "Face"
                    elif self.tab_cfg in ancestors:
                        group = "Config"
                    elif "konsol" in panel or label in ("help", "status", "identity", "memory"):
                        group = "Console"
                    elif label in ("hubungkan", "putuskan", "cari robot", "segarkan"):
                        group = "Primary"
                    elif self.tab_panel in ancestors or any(k in panel for k in ("servo", "action group", "gerakan")) or "ssc" in label or "servo" in label or "jalankan" in label:
                        group = "Motion"
                    else:
                        group = "Neutral"
                    child.configure(style=group + ".TButton")
                walk(child)
        walk(self)

    def _ancestors(self, widget):
        result = []
        parent = widget.master
        while parent is not None:
            result.append(parent)
            parent = getattr(parent, "master", None)
        return result

    def apply_theme(self):
        dark = self.dark_var.get()
        bg, fg, fld, btn, dis = ( ("#172033", "#e5edf7", "#0f172a", "#263449", "#64748b") if dark
                                  else ("#eef3f9", "#172033", "#ffffff", "#dbe5f1", "#94a3b8") )
        st = ttk.Style()
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure(".", background=bg, foreground=fg, fieldbackground=fld)
        for w in ("TFrame", "TLabel", "TLabelframe", "TCheckbutton", "TRadiobutton", "TNotebook"):
            st.configure(w, background=bg, foreground=fg)
        st.configure("TLabelframe", background=bg, bordercolor="#94a3b8", relief="solid")
        st.configure("TLabelframe.Label", background=bg, foreground="#38bdf8" if dark else "#1d4ed8",
                     font=("Segoe UI", 9, "bold"))
        st.configure("TEntry", fieldbackground=fld, foreground=fg, insertcolor=fg)
        st.configure("TSpinbox", fieldbackground=fld, foreground=fg, background=bg)
        st.configure("TCombobox", fieldbackground=fld, foreground=fg, background=bg)
        st.configure("TButton", background=btn, foreground=fg, padding=(8, 4), font=("Segoe UI", 9))
        st.configure("TNotebook.Tab", background=btn, foreground=fg, padding=(12, 7), font=("Segoe UI", 9, "bold"))
        st.map("TNotebook.Tab", background=[("selected", "#1d4ed8" if not dark else "#2563eb")],
               foreground=[("selected", "#ffffff")])
        st.map("TButton", foreground=[("disabled", dis)], background=[("active", "#64748b")])
        st.map("TCheckbutton", foreground=[("disabled", dis)], background=[("active", bg)])
        st.map("TRadiobutton", foreground=[("disabled", dis)], background=[("active", bg)])
        st.map("TEntry", foreground=[("disabled", dis)], fieldbackground=[("disabled", bg)])
        st.map("TCombobox", foreground=[("disabled", dis)], fieldbackground=[("readonly", fld)])
        self.master.configure(bg=bg)
        self.log_txt.configure(bg=fld, fg=fg, insertbackground=fg)
        if hasattr(self, "chat_view"):
            self.chat_view.configure(bg=fld, fg=fg, insertbackground=fg)
        self.lb.configure(bg=fld, fg=fg, selectbackground="#2e6da4")
        self.pcanvas.configure(bg=bg)
        self.log_txt.tag_configure("tx", foreground="#60a5fa" if dark else "#1d4ed8")
        self.log_txt.tag_configure("rx", foreground="#e2e8f0" if dark else "#334155")
        self.log_txt.tag_configure("err", foreground="#f87171" if dark else "#b91c1c")
        self.log_txt.tag_configure("ok", foreground="#4ade80" if dark else "#15803d")
        self._apply_button_color_styles(dark)

    # ------------------------------------------------------------------
    def on_close(self):
        try:
            for link in list(self.connections.values()):
                link.close()
            self.connections.clear()
        finally:
            self.master.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
