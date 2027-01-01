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
from pengaturan import BULAN, FOLDER, tanggal_cantik

log = logging.getLogger("nitip")
KEPALA = {
    "Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY", "X-Robots-Tag": "noindex",
    "Content-Security-Policy": "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                               "img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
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


def tagihan_saya(bot, uid: int, tgl: str) -> dict:
    """Utang, piutang, dan riwayat milik uid saja. Rekening yang ikut hanya milik orang yang masih harus dia bayar."""
    db = bot.db

    def satu(p):
        t = tanggal_cantik(p["tgl"])
        return {"isi": titipan.isi_pesanan(p), "harga": p["harga"], "status": p["status"],
                "tanggal": t if p["tgl"][:4] == tgl[:4] else f"{t} {p['tgl'][:4]}"}

    def nama(orang):
        return (db.orang(orang) or {}).get("nama", "?")

    def kelompok(daftar, kunci):
        hasil: dict[int, list] = {}
        for p in titipan.gabung(daftar):
            hasil.setdefault(p[kunci], []).append(satu(p))
        return hasil

    bayar = []
    for pid, isi in kelompok(db.utang(uid), "pembeli_id").items():
        o = db.orang(pid) or {}
        bayar.append({"id": str(pid), "ke": o.get("nama", "?"), "bank": o.get("bank"), "nomor": o.get("nomor"),
                      "nama": o.get("pemilik"), "qris": bool(o.get("qris")), "tagihan": isi})

    riwayat = db.riwayat(uid)
    th, bl = int(tgl[:4]), int(tgl[5:7])
    belanja = []
    for mundur in range(5, -1, -1):
        y, b = divmod(th * 12 + bl - 1 - mundur, 12)
        belanja.append({"bulan": BULAN[b][:3], "total": sum(p["harga"] for p in riwayat if p["tgl"][:7] == f"{y}-{b + 1:02}")})

    # Setoran hari ini: milik orang yang memegang titipanku, atau punyaku sendiri kalau aku yang beli.
    milik = [p for p in db.pesanan_orang(tgl, uid) if p["ditagih"]]
    saya = next((p for p in milik if p["pembeli_id"] != uid), next(iter(milik), None))
    pemegang = saya["pembeli_id"] if saya else uid
    setoran = [p for p in db.pesanan_hari(tgl, pemegang) if p["ditagih"] and p["user_id"] != pemegang]
    return {
        "nomor": nomor_invoice(saya) if saya and pemegang != uid else None,
        "ke": nama(pemegang), "harus": sum(p["harga"] for p in setoran),
        "masuk": sum(p["harga"] for p in setoran if p["status"] == "lunas"),
        "sisa": titipan.orang_unik([p for p in setoran if p["status"] != "lunas"]),
        "bayar": bayar, "piutang": [{"nama": nama(u), "tagihan": isi} for u, isi in kelompok(db.piutang(uid), "user_id").items()],
        "belanja": belanja if any(b["total"] for b in belanja) else [],
        "riwayat": [{**satu(p), "ke": nama(p["pembeli_id"]), "bulan": f"{BULAN[int(p['tgl'][5:7]) - 1]} {p['tgl'][:4]}"}
                    for p in titipan.gabung([p for p in riwayat if p["pembeli_id"] != uid])[:10]],
    }


def nomor_invoice(p: dict) -> str:
    return f"TM-{p['tgl'][2:].replace('-', '')}-{p['id']}"


def keadaan(bot, uid: int, tgl: str) -> dict:
    a, h = bot.atur, bot.db.hari(tgl) or {}
    daftar, pembeli = bot.db.pesanan_hari(tgl), bot.db.semua_pembeli(tgl)
    nama_pembeli, penuh = {b["user_id"]: b["nama"] for b in pembeli}, {p["id"] for p in bot.db.penuh(tgl)}

    def baris(p):
        isi, harga = titipan.isi_pesanan(p), titipan.teks_harga(p)
        siapa = f" · 🛵 {nama_pembeli[p['pembeli_id']]}" if p["pembeli_id"] in nama_pembeli and len(pembeli) > 1 else (
            " · ⚠️ belum ada yang beli" if p["id"] in penuh else "")
        return {"nama": p["nama"], "menu": p["menu"], "text": f"{isi} · {harga}{siapa}",
                "isi": isi + siapa, "harga_teks": harga, "items": p["item"], "detail": p["detail"],
                "status": p["status"] if p["ditagih"] else None, "me": p["user_id"] == uid}

    boleh, batas_tempat = titipan.tempat_boleh(bot, tgl)
    saya = [{**baris(p), "catatan": p["catatan"], "harga": p["harga"], "pembeli": nama_pembeli.get(p["pembeli_id"]),
             "nomor": nomor_invoice(p) if p["ditagih"] and p["pembeli_id"] != uid else None}
            for p in daftar if p["user_id"] == uid]
    lalu = titipan.pesanan_lalu(bot, tgl, uid) if h.get("buka") and not saya else None
    batas = datetime.combine(datetime.fromisoformat(tgl).date(), a.jam_tutup, a.zona)
    return {
        "nama": (bot.db.orang(uid) or {}).get("nama", "kamu"), "tanggal": tanggal_cantik(tgl),
        "jam_makan": f"{a.jam_makan:%H:%M}", "jam_tutup": f"{a.jam_tutup:%H:%M}",
        "tutup_ms": None if h.get("manual") else int(batas.timestamp() * 1000), "open": bool(h.get("buka")),
        "runner": ", ".join(nama_pembeli.values()) or None,
        "cara": titipan.CARA.get(pembeli[0]["cara"], ("", ""))[1] if len(pembeli) == 1 else "",
        # Kalau pembelinya sudah menentukan tempat, hanya tempat itu yang dikirim.
        "menus": [{"emoji": e, "nama": n} for e, n in titipan.semua_tempat(bot) if n in boleh], "batas": batas_tempat,
        "katalog": a.katalog, "pilihan": a.pilihan, "tagihan": tagihan_saya(bot, uid, tgl), "list": [baris(p) for p in daftar],
        "lalu": {"kapan": lalu["kapan"], "isi": titipan.isi_semua(lalu["semua"]), "harga": sum(map(titipan.perkiraan, lalu["semua"]))}
        if lalu and lalu["semua"] else None,
        "giliran": [{"nama": g["nama"], "beli": g["beli"], "nitip": g["nitip"], "me": g["user_id"] == uid} for g in titipan.giliran(bot, tgl)[:15]],
        "orang": titipan.orang_unik(daftar), "orders": saya, "order": saya[0] if saya else None,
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
           "detail": titipan.rapi(mentah.get("detail"), 200), "catatan": titipan.rapi(mentah.get("catatan"), 250)}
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
        order = badan.get("order")
        if order is None or isinstance(order, dict) and order.get("batal") is True:
            menu = order.get("menu") if order else None
            if order and not isinstance(menu, str):
                return jawab({"ok": False, "msg": "Data tidak valid."}, 400)
            ok = bot.db.hapus_pesanan(tgl, uid, menu)
            pesan = "Titipan kamu dibatalkan 🗑️" if ok else "Titipan sudah ditutup, atau memang belum ada."
        elif isinstance(order, dict) and order.get("ulang") is True:
            lalu = titipan.pesanan_lalu(bot, tgl, uid)
            ok = False
            if not bot.db.hari(tgl)["buka"]:
                pesan = "Yah, titipan sudah ditutup."
            elif bot.db.pesanan(tgl, uid):
                pesan = "Kamu udah nitip hari ini."
            elif not lalu or not lalu["semua"]:
                pesan = titipan.alasan_ulang(bot, tgl, lalu)
            else:
                ok = bot.db.simpan_pesanan(tgl, uid, lalu["semua"], bot.sekarang().isoformat())
                pesan = f"Kucatat, kayak {lalu['kapan']}." + (f" Yang udah nggak ada: {', '.join(lalu['hilang'])}." if lalu["hilang"] else "")
        else:
            isi, pesan = periksa_pesanan(bot, order)
            if not isi:
                return jawab({"ok": False, "msg": pesan}, 400)
            boleh, batas = titipan.tempat_boleh(bot, tgl)
            if isi["menu"] not in boleh and bot.db.hari(tgl)["buka"]:
                return jawab({"ok": False, "msg": f"Hari ini belinya di {', '.join(boleh)}. Yang tadi belum kucatat.",
                              "state": keadaan(bot, uid, tgl)})
            lama = bot.db.pesanan_orang(tgl, uid)
            # Dari tempat-tempat pilihan pembeli boleh pesan semuanya. Kalau tidak dibatasi, yang baru menggantikan yang lama.
            tambah = batas and lama and isi["menu"] not in [p["menu"] for p in lama] and any(p["menu"] in boleh for p in lama)
            ok = bot.db.simpan_pesanan(tgl, uid, isi, bot.sekarang().isoformat(), boleh if batas else ())
            pesan = ("Titipan kamu ditambah ✅" if tambah else "Titipan kamu diubah ✅" if lama else "Sip, titipan kamu dicatat 🙏") if ok else "Yah, titipan sudah ditutup."
        if ok:  # jangan bikin orang menunggu Discord
            if kurang := [p for p in bot.db.penuh(tgl) if p["user_id"] == uid]:
                pesan += " " + titipan.alasan_penuh(bot, kurang[0], lambda u: (bot.db.orang(u) or {}).get("nama", "pembelinya"))
            tugas = bot.loop.create_task(titipan.titipan_berubah(bot, tgl, uid))
            latar.add(tugas)
            tugas.add_done_callback(latar.discard)
        return jawab({"ok": ok, "msg": pesan, "state": keadaan(bot, uid, tgl)})

    async def qris(r: web.Request):
        """Gambar QRIS, hanya untuk orang yang masih punya tagihan ke pemiliknya."""
        try:
            uid, _ = siapa(r, r.query.get("t", ""))
        except Tolak as e:
            return web.Response(status=e.status, headers=KEPALA)
        pemilik = r.match_info["uid"]
        gambar = bot.db.qris(int(pemilik)) if pemilik in {str(p["pembeli_id"]) for p in bot.db.utang(uid)} else None
        if not gambar:
            return web.Response(status=404, headers=KEPALA)
        return web.Response(body=gambar[1], content_type={"jpg": "image/jpeg"}.get(gambar[0], f"image/{gambar[0]}"), headers=KEPALA)

    app = web.Application(client_max_size=64 * 1024)
    app.router.add_get("/", halaman)
    app.router.add_static("/aset", FOLDER / "aset")
    app.router.add_get(r"/qris/{uid:\d{1,20}}", qris)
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
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Kyou titip makan</title>
<style>@font-face{font-family:Baskerville;src:url(aset/baskerville-700.woff2) format("woff2");font-weight:700}
@font-face{font-family:Alegreya;src:url(aset/alegreya-700.woff2) format("woff2");font-weight:700}
body{margin:0;min-height:100vh;display:grid;place-items:center;font:700 19px/1.4 Alegreya,"Segoe UI",sans-serif;
background:linear-gradient(120deg,#ffdc66,#ffb23a);color:#2b1b0b;padding:24px;box-sizing:border-box}
.c{background:#fffdf5;border-radius:16px 60px 60px 40px;box-shadow:0 6px 0 #ee6c14;padding:30px 34px 32px;max-width:400px;box-sizing:border-box}
img{display:block;width:190px;height:auto;margin:0 0 18px -8px}h1{font:700 27px/1.2 Baskerville,Georgia,serif;margin:0 0 10px}p{margin:0}</style></head>
<body><div class="c"><img src="aset/logo-aika.webp" width="1200" height="572" alt="Kyou titip makan"><h1>Link ini sudah nggak berlaku</h1>
<p>Buka Discord, lalu klik tombol Nitip lagi untuk dapat link baru.</p></div></body></html>"""
