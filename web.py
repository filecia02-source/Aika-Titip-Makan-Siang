"""
Halaman web pilih menu. Tiap orang dapat link pribadi dari tombol di Discord, berlaku hari itu saja.
Harga selalu diambil dari katalog.json di server; harga yang dikirim browser diabaikan.
"""

import base64
import hashlib
import hmac
import json
import logging
import secrets
import socket
import time
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path

from aiohttp import web

import titipan
from pengaturan import FOLDER, tanggal_cantik

log = logging.getLogger("nitip")
KEPALA = {
    "Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY", "X-Robots-Tag": "noindex",
    "Content-Security-Policy": "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                               "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
}
PESAN_LINK = "Link sudah tidak berlaku. Klik 🍱 Nitip lagi di Discord."


def ip_lokal() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))  # UDP: tidak ada data yang dikirim
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


class Kunci:
    """Membuat dan memeriksa tanda tangan link."""

    def __init__(self, berkas: Path):
        if not berkas.exists():
            berkas.parent.mkdir(parents=True, exist_ok=True)
            berkas.write_text(secrets.token_hex(32), encoding="utf-8")
        self.rahasia = berkas.read_text(encoding="utf-8").strip().encode()
        if len(self.rahasia) < 32:
            raise SystemExit(f"{berkas} rusak. Hapus file itu lalu jalankan bot lagi.")

    def _tanda(self, isi: str) -> str:
        return hmac.new(self.rahasia, isi.encode(), hashlib.sha256).hexdigest()[:32]

    def buat(self, uid: int, tgl: str) -> str:
        isi = f"{uid}.{tgl}"
        return base64.urlsafe_b64encode(f"{isi}.{self._tanda(isi)}".encode()).decode().rstrip("=")

    def baca(self, token) -> tuple[int, str] | None:
        try:
            uid, tgl, tanda = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode("ascii").split(".")
            if hmac.compare_digest(tanda, self._tanda(f"{uid}.{tgl}")):
                return int(uid), tgl
        except (ValueError, TypeError):
            pass
        return None


class Pembatas:
    """Paling banyak `maks` permintaan per `detik` untuk tiap kunci."""

    def __init__(self, maks: int, detik: int = 60):
        self.maks, self.detik, self.catatan = maks, detik, defaultdict(deque)

    def boleh(self, kunci) -> bool:
        kini = time.monotonic()
        if len(self.catatan) > 5000:
            self.catatan = defaultdict(deque, {k: v for k, v in self.catatan.items() if v and kini - v[-1] < self.detik})
        antre = self.catatan[kunci]
        while antre and kini - antre[0] > self.detik:
            antre.popleft()
        if len(antre) >= self.maks:
            return False
        antre.append(kini)
        return True


def keadaan(bot, uid: int, tgl: str) -> dict:
    a, h = bot.atur, bot.db.hari(tgl) or {}
    daftar, pembeli = bot.db.pesanan_hari(tgl), bot.db.semua_pembeli(tgl)
    nama_pembeli = {b["user_id"]: b["nama"] for b in pembeli}

    def baris(p):
        siapa = f" · 🛵 {nama_pembeli[p['pembeli_id']]}" if p["pembeli_id"] in nama_pembeli and len(pembeli) > 1 else ""
        return {"nama": p["nama"], "menu": p["menu"], "text": f"{titipan.isi_pesanan(p)} · {titipan.teks_harga(p)}{siapa}",
                "status": p["status"] if p["ditagih"] else None, "me": p["user_id"] == uid}

    saya = next((p for p in daftar if p["user_id"] == uid), None)
    batas = datetime.combine(datetime.fromisoformat(tgl).date(), a.jam_tutup, a.zona)
    return {
        "nama": (bot.db.orang(uid) or {}).get("nama", "kamu"), "tanggal": tanggal_cantik(tgl),
        "jam_makan": f"{a.jam_makan:%H:%M}", "jam_tutup": f"{a.jam_tutup:%H:%M}",
        "tutup_ms": None if h.get("manual") else int(batas.timestamp() * 1000), "open": bool(h.get("buka")),
        "runner": ", ".join(nama_pembeli.values()) or None,
        "cara": titipan.CARA.get(pembeli[0]["cara"], ("", ""))[1] if len(pembeli) == 1 else "",
        "menus": [{"emoji": e, "nama": n} for e, n in a.menu] + [{"emoji": "✏️", "nama": "Lain-lain"}],
        "katalog": a.katalog, "list": [baris(p) for p in daftar],
        "order": {**baris(saya), "items": saya["item"], "detail": saya["detail"], "resto": saya["resto"],
                  "catatan": saya["catatan"], "harga": saya["harga"],
                  "pembeli": nama_pembeli.get(saya["pembeli_id"])} if saya else None,
    }


def periksa_pesanan(bot, mentah) -> tuple[dict | None, str]:
    """Return (pesanan bersih, '') atau (None, alasan)."""
    if not isinstance(mentah, dict):
        return None, "Data tidak valid."
    menu = mentah.get("menu")
    if menu != "Lain-lain" and menu not in [n for _, n in bot.atur.menu]:
        return None, "Menu itu sudah tidak ada. Muat ulang halaman ya."
    harga = {n: h for kelompok in bot.atur.katalog.get(menu, {}).values() for n, h in kelompok}
    jumlah: dict[str, int] = {}
    item = mentah.get("items") or []
    if not isinstance(item, list) or len(item) > 60:
        return None, "Data tidak valid."
    for x in item:
        nama, qty = (x.get("nama"), x.get("qty")) if isinstance(x, dict) else (None, None)
        if not isinstance(nama, str) or nama not in harga:
            return None, "Daftar lauknya sudah berubah. Muat ulang halaman ya."
        if type(qty) is not int or not 1 <= qty <= 20:
            return None, "Jumlah per lauk harus 1 sampai 20."
        jumlah[nama] = qty
    isi = {"menu": menu, "item": [{"nama": n, "qty": q, "harga": harga[n]} for n, q in jumlah.items()],
           "detail": titipan.rapi(mentah.get("detail"), 200), "resto": titipan.rapi(mentah.get("resto"), 80),
           "catatan": titipan.rapi(mentah.get("catatan"), 150)}
    if not isi["item"] and not isi["detail"]:
        if menu == "Lain-lain":
            return None, "Tulis dulu mau nitip apa ya."
        if harga:
            return None, "Pilih minimal satu lauk dulu."
    return isi, ""


def buat_app(bot) -> web.Application:
    # Batas longgar untuk orang yang benar, ketat untuk yang menebak-nebak link.
    per_orang, salah = Pembatas(60), Pembatas(30)
    latar: set = set()

    def siapa(r: web.Request, token) -> tuple[int, str]:
        info = bot.kunci_web.baca(token)
        if not info or info[1] != bot.hari_ini():
            if not salah.boleh(r.remote):
                raise Tolak(429, "Terlalu banyak percobaan. Tunggu semenit ya.")
            raise Tolak(403, PESAN_LINK)
        if not per_orang.boleh(info[0]):
            raise Tolak(429, "Pelan-pelan ya, coba lagi semenit lagi.")
        return info

    async def halaman(r: web.Request):
        try:
            uid, tgl = siapa(r, r.query.get("t", ""))
        except Tolak as e:
            return web.Response(text=HALAMAN_TOLAK, content_type="text/html", status=e.status, headers=KEPALA)
        isi = json.dumps(keadaan(bot, uid, tgl), ensure_ascii=False).replace("<", "\\u003c")
        html = (FOLDER / "page.html").read_text(encoding="utf-8").replace("__STATE__", isi)
        return web.Response(text=html, content_type="text/html", headers=KEPALA)

    def jawab(isi: dict, status: int = 200):
        return web.json_response(isi, status=status, headers=KEPALA)

    async def api_keadaan(r: web.Request):
        try:
            return jawab({"ok": True, "state": keadaan(bot, *siapa(r, r.query.get("t", "")))})
        except Tolak as e:
            return jawab({"ok": False, "msg": e.pesan}, e.status)

    async def api_pesan(r: web.Request):
        try:
            badan = await r.json()
            if not isinstance(badan, dict):
                raise ValueError
        except ValueError:
            return jawab({"ok": False, "msg": "Data tidak valid."}, 400)
        try:
            uid, tgl = siapa(r, badan.get("t"))
        except Tolak as e:
            return jawab({"ok": False, "msg": e.pesan}, e.status)
        if badan.get("order") is None:
            ok = bot.db.hapus_pesanan(tgl, uid)
            pesan = "Titipan kamu dibatalkan 🗑️" if ok else "Titipan sudah ditutup, atau memang belum ada."
        else:
            isi, pesan = periksa_pesanan(bot, badan["order"])
            if not isi:
                return jawab({"ok": False, "msg": pesan}, 400)
            lama = bot.db.pesanan(tgl, uid)
            ok = bot.db.simpan_pesanan(tgl, uid, isi, bot.sekarang().isoformat())
            pesan = ("Titipan kamu diubah ✅" if lama else "Sip, titipan kamu dicatat 🙏") if ok else "Yah, titipan sudah ditutup."
        if ok:  # jangan bikin orang menunggu Discord
            tugas = bot.loop.create_task(titipan.segarkan_harian(bot, tgl))
            latar.add(tugas)
            tugas.add_done_callback(latar.discard)
        return jawab({"ok": ok, "msg": pesan, "state": keadaan(bot, uid, tgl)})

    app = web.Application(client_max_size=64 * 1024)
    app.router.add_get("/", halaman)
    app.router.add_get("/api/state", api_keadaan)
    app.router.add_post("/api/order", api_pesan)
    return app


class Tolak(Exception):
    def __init__(self, status: int, pesan: str):
        self.status, self.pesan = status, pesan


async def jalankan(bot) -> web.AppRunner | None:
    """Kalau web gagal nyala, bot tetap jalan tanpa tombol web."""
    penjalan = web.AppRunner(buat_app(bot), access_log=None)
    await penjalan.setup()
    try:
        await web.TCPSite(penjalan, bot.atur.web_host, bot.atur.web_port).start()
    except OSError as e:
        await penjalan.cleanup()
        log.error("Web gagal nyala di port %s (%s). Ganti WEB_PORT di .env. Bot tetap jalan tanpa web.",
                  bot.atur.web_port, e)
        return None
    bot.alamat_web = bot.atur.web_url or f"http://{ip_lokal()}:{bot.atur.web_port}"
    log.info("Web menu jalan di %s", bot.alamat_web)
    return penjalan


HALAMAN_TOLAK = """<!doctype html><html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Titip Makan Siang</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;font:16px/1.5 system-ui,sans-serif;
background:#0a4f3c;color:#14261f;padding:24px;box-sizing:border-box}
.c{background:#fff;border-top:6px solid #f4b41a;border-radius:4px 4px 12px 12px;padding:26px 24px;max-width:360px}
h1{font-size:21px;line-height:1.25;margin:0 0 8px}p{margin:0}</style></head>
<body><div class="c"><h1>Link ini sudah tidak berlaku</h1>
<p>Buka Discord, lalu klik tombol <b>Nitip</b> lagi untuk dapat link baru.</p></div></body></html>"""
