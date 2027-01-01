"""
Membuat ulang semua gambar di docs/gambar (butuh Windows + Microsoft Edge):

    python docs/buat_gambar.py                        semuanya
    python docs/buat_gambar.py fitur-batas-belanja    yang ini saja (tidak berlaku untuk banner dan web)

Isi pesannya diambil dari bot yang sebenarnya (lewat Discord tiruan di tests/), lalu digambar mirip Discord.
Nama, foto (docs/aika.webp), dan daftar menunya asli. Semua orang, rekening, dan QRIS di gambar adalah contoh.
"""

import asyncio
import base64
import html
import itertools
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

AKAR = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(AKAR / "tests"), str(AKAR)]
sys.stdout.reconfigure(encoding="utf-8")

import aiohttp  # noqa: E402

import tagihan  # noqa: E402
import titipan  # noqa: E402
import web  # noqa: E402
from pengaturan import baca_katalog, baca_menu, baca_pilihan  # noqa: E402
from palsu import Dunia, Gambar, Interaksi, kolom_form, tombol_di  # noqa: E402

HASIL = AKAR / "docs" / "gambar"
EDGE = "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
PORT_WEB, PORT_EDGE = 18099, 19333
ORANG = {1: "Andi", 2: "Budi", 3: "Citra", 4: "Dewi", 5: "Eka", 6: "Fajar", 7: "Gita", 9: "Admin"}
WARNA = ["#5865f2", "#eb459e", "#3ba55c", "#faa61a", "#9b59b6", "#e67e22", "#1abc9c", "#747f8d"]
HARI = "2026-12-23"
CHANNEL = {1: "titip-makan", 2: "rekap-titipan", 3: "invoice"}
BOT = "Aika"
FOTO = "data:image/webp;base64," + base64.b64encode((AKAR / "docs" / "aika.webp").read_bytes()).decode()
SKALA = 2


# ================= gambar mirip Discord =================

def md(teks) -> str:
    """Bagian Markdown Discord yang dipakai bot ini."""
    t = html.escape(str(teks or ""), quote=False)
    t = re.sub(r"\\([*_~`|>\\])", lambda m: f"&#{ord(m[1])};", t)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"&lt;@(\d+)&gt;", lambda m: f'<span class="sebut">@{ORANG.get(int(m[1]), "?")}</span>', t)
    t = re.sub(r"&lt;#(\d+)&gt;", lambda m: f'<span class="sebut">#{CHANNEL.get(int(m[1]), "?")}</span>', t)
    t = re.sub(r"\[([^\]]+)\]\((https?:[^)]+)\)", r'<a>\1</a>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![\w])_(.+?)_(?![\w])", r"<i>\1</i>", t)
    baris = []
    for b in t.split("\n"):
        if b.startswith("-# "):
            b = f'<small>{b[3:]}</small>'
        elif b.startswith("### "):
            b = f'<strong class="kepala">{b[4:]}</strong>'
        elif b.startswith("&gt; "):
            b = f'<span class="kutip">{b[5:]}</span>'
        baris.append(f"<div>{b or '&nbsp;'}</div>")
    return "".join(baris)


def qr_contoh() -> str:
    """Mirip QR, tapi sengaja tidak bisa di-scan."""
    acak, n, isi = random.Random(7), 25, []
    pojok = [(0, 0), (n - 7, 0), (0, n - 7)]
    for x, y in itertools.product(range(n), repeat=2):
        if not any(a - 1 <= x <= a + 7 and b - 1 <= y <= b + 7 for a, b in pojok) and acak.random() < .48:
            isi.append(f'<rect x="{x}" y="{y}" width="1" height="1"/>')
    for a, b in pojok:
        isi.append(f'<path d="M{a} {b}h7v7h-7zM{a+1} {b+1}v5h5v-5z" fill-rule="evenodd"/><rect x="{a+2}" y="{b+2}" width="3" height="3"/>')
    return (f'<div class="qr"><b>QRIS</b><svg viewBox="0 0 {n} {n}" shape-rendering="crispEdges">{"".join(isi)}</svg>'
            '<span>CONTOH</span></div>')


BUKTI = ('<div class="bukti"><i>✓</i><b>Transfer berhasil</b><strong>{}</strong><p>Ke {}</p><em>contoh</em></div>')


def tombol(k: dict) -> str:
    gaya = {1: "biru", 2: "abu", 3: "hijau", 4: "merah", 5: "abu"}[k["style"]]
    emoji = (k.get("emoji") or {}).get("name", "")
    return (f'<span class="tombol {gaya}{" mati" if k.get("disabled") else ""}">{emoji} {html.escape(k["label"])}'
            + (' <u>↗</u>' if k["style"] == 5 else "") + "</span>")


def daftar_pilihan(k: dict, buka: int, pilih: tuple) -> str:
    h = f'<div class="pilih">{html.escape(k["placeholder"])}<u>⌄</u></div>'
    if buka:
        h += '<div class="opsi">'
        for o in k["options"][:buka]:
            kena = o["value"] in pilih
            h += (f'<div class="{"kena" if kena else ""}"><span class="e">{(o.get("emoji") or {}).get("name", "")}</span><span>'
                  f'{html.escape(o["label"])}' + (f'<small>{html.escape(o["description"])}</small>' if o.get("description") else "")
                  + f'</span><i class="{"ya" if kena else ""}"></i></div>')
        h += "</div>"
    return h


def embed(e) -> str:
    d = e.to_dict()
    h = f'<div class="embed" style="border-color:#{d.get("color", 0x1e1f22):06x}">'
    if d.get("title"):
        h += f'<div class="jud">{md(d["title"])}</div>'
    if d.get("description"):
        h += md(d["description"])
    if d.get("fields"):
        h += '<div class="bidang">' + "".join(
            f'<div class="{"" if f.get("inline", True) else "penuh"}"><b>{md(f["name"])}</b>{md(f["value"])}</div>' for f in d["fields"]) + "</div>"
    if d.get("footer"):
        h += f'<div class="kaki">{html.escape(d["footer"]["text"])}</div>'
    return h + "</div>"


def kartu(k: dict, berkas: dict[str, str]) -> str:
    """Satu komponen kartu (Components V2) beserta isinya."""
    dalam = "".join(kartu(x, berkas) for x in k.get("components", []))
    match k["type"]:
        case 17:
            return f'<div class="kartu" style="border-color:#{k.get("accent_color") or 0x1e1f22:06x}">{dalam}</div>'
        case 1:
            return f'<div class="deret">{dalam}</div>'
        case 2:
            return tombol(k)
        case 9:
            return f'<div class="bagian"><div>{dalam}</div>{kartu(k["accessory"], berkas)}</div>'
        case 10:
            return f'<div>{md(k["content"])}</div>'
        case 12:
            return "".join(f'<img class="header" src="{berkas[x["media"]["url"]]}">' for x in k["items"])
        case 14:
            return "<hr>"
    raise ValueError(k["type"])


def pesan(isi: dict, jam="09.00", siapa: int | None = None, pribadi=False, buka=0, pilih=(), bukti=(), gambar=True) -> str:
    """siapa=None berarti dari bot. buka = tampilkan sekian pilihan pertama dari menu yang diklik."""
    nama = ORANG[siapa] if siapa else BOT
    foto = (f'<span class="foto" style="background:{WARNA[siapa % 8]}">{nama[0]}</span>' if siapa else f'<img class="foto" src="{FOTO}">')
    h = (f'<div class="pesan{" pribadi" if pribadi else ""}">{foto}<div class="badan"><div class="nama"><b>{nama}</b>'
         + ("" if siapa else '<span class="app">APP</span>') + f"<time>{jam}</time></div>")
    if isi.get("content"):
        h += f'<div class="teks">{md(isi["content"])}</div>'
    if isi.get("embed"):
        h += embed(isi["embed"])
    if bukti:
        h += BUKTI.format(*bukti)
    if isi.get("view") and isi["view"].has_components_v2():
        berkas = {}
        for f in isi.get("files") or isi.get("attachments") or []:
            f.fp.seek(0)
            berkas[f"attachment://{f.filename}"] = f"data:image/{Path(f.filename).suffix[1:]};base64,{base64.b64encode(f.fp.read()).decode()}"
        return h + "".join(kartu(k, berkas) for k in isi["view"].to_components()) + "</div></div>"
    if not bukti and gambar and (isi.get("files") or isi.get("attachments")):
        h += qr_contoh()
    for b in isi["view"].to_components() if isi.get("view") else []:
        k = b["components"]
        h += daftar_pilihan(k[0], buka, pilih) if k[0]["type"] == 3 else f'<div class="deret">{"".join(map(tombol, k))}</div>'
    if pribadi:
        h += '<div class="hanya">👁 Hanya kamu yang bisa melihat pesan ini</div>'
    return h + "</div></div>"


def form(f, *nilai, buka=0) -> str:
    """buka = tampilkan sekian pilihan pertama dari menu di form."""
    h = f'<div class="form"><div class="jf">{html.escape(f.title)}<u>✕</u></div>'
    h += "".join(f'<div class="teks">{md(x["content"])}</div>' for x in f.to_components() if x["type"] == 10)
    luar = [x.to_component_dict() for x in f.children if x.to_component_dict()["type"] != 10]
    for x, l, v in itertools.zip_longest(kolom_form(f), luar, nilai):
        k = x.to_component_dict()
        v = v if v is not None else k.get("value")
        h += f'<label>{html.escape(l["label"])}{" <s>*</s>" if k.get("required") else ""}</label>'
        if l.get("description"):
            h += f'<div class="ket">{html.escape(l["description"])}</div>'
        if k["type"] == 19:
            h += '<div class="kolom kosong">📎 Pilih gambar dari galeri</div>'
            continue
        if k["type"] == 3:
            h += daftar_pilihan({**k, "placeholder": next((o["label"] for o in k["options"] if o["value"] == v), k.get("placeholder", ""))}, buka,
                                tuple(v) if isinstance(v, list) else (v,))
            continue
        h += (
              f'<div class="kolom{" besar" if k["style"] == 2 else ""}{"" if v else " kosong"}">{html.escape(v or k.get("placeholder") or "")}</div>')
    return h + '<div class="kirim"><span class="tombol polos">Batal</span><span class="tombol biru">Kirim</span></div></div>'


def perintah(teks: str, **isian) -> str:
    """Kotak ketik Discord yang berisi perintah dan isiannya."""
    return (f'<div class="ketik"><b>{html.escape(teks)}</b>'
            + "".join(f"<span><i>{k}</i>{html.escape(v)}</span>" for k, v in isian.items()) + "</div>")


def layar(judul: str, *isi: str, lebar=560) -> str:
    return f'<section style="width:{lebar}px"><h4>{html.escape(judul)}</h4><div class="isi">{"".join(isi)}</div></section>'


def dm(siapa: int, *isi: str, **k) -> str:
    return layar(f"✉  DM {BOT} ke {ORANG[siapa]}", *isi, **k)


def kanal(nama: str, *isi: str, **k) -> str:
    return layar(f"#  {nama}", *isi, **k)


GAYA = """
*{box-sizing:border-box}body{margin:0;background:#1e1f22;font:15px/1.4 "gg sans","Noto Sans","Segoe UI",sans-serif;color:#dbdee1}
#kanvas{display:inline-flex;gap:18px;padding:18px;align-items:flex-start;background:#1e1f22}
section{background:#313338;border-radius:10px;overflow:hidden;flex:none}h4{margin:0;padding:11px 16px;border-bottom:1px solid #26272b;color:#f2f3f5;font-size:15px}
.isi{padding:14px 16px 16px;display:grid;gap:16px}.pesan{display:flex;gap:13px;min-width:0}.badan{min-width:0;flex:1}
.pribadi{background:rgba(88,101,242,.09);border-left:2px solid #5865f2;margin:0 -16px;padding:8px 16px 8px 14px}
.foto{width:38px;height:38px;border-radius:50%;flex:none;display:grid;place-items:center;font-weight:700;color:#fff}
.nama{display:flex;align-items:center;gap:6px;color:#f2f3f5}.nama b{font-weight:600}time{font-size:12px;color:#949ba4}.app{background:#5865f2;color:#fff;font-size:10px;font-weight:700;border-radius:3px;padding:1px 4px}
.sebut{background:rgba(88,101,242,.3);color:#c9cdfb;border-radius:3px;padding:0 2px;font-weight:500}code{background:#1e1f22;border-radius:4px;padding:1px 5px;font:13px Consolas,monospace}
small{color:#949ba4;font-size:12.5px}.kutip{display:block;border-left:4px solid #4e5058;padding-left:10px}
.embed{background:#2b2d31;border-left:4px solid;border-radius:4px;padding:11px 14px 13px;margin-top:6px;font-size:14px}.jud{font-weight:700;color:#f2f3f5;font-size:16px;margin-bottom:6px}
.bidang{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:10px}.penuh{grid-column:1/-1}.kaki{font-size:12px;color:#b5bac1;margin-top:10px}
.deret{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}.tombol{border-radius:4px;padding:7px 14px;color:#fff;font-weight:500;font-size:14px}.tombol u,.jf u,.pilih u{text-decoration:none}
.biru{background:#5865f2}.abu{background:#4e5058}.hijau{background:#248046}.merah{background:#da373c}.mati{opacity:.45}.polos{color:#dbdee1}
.pilih{display:flex;justify-content:space-between;background:#1e1f22;border:1px solid #1a1b1e;border-radius:5px;padding:9px 12px;margin-top:8px;color:#949ba4}
.opsi{background:#2b2d31;border:1px solid #1e1f22;border-radius:5px;margin-top:3px;overflow:hidden}.opsi>div{display:flex;align-items:center;gap:10px;padding:7px 12px}.opsi>.kena{background:#404249}.opsi small{display:block}.opsi span:nth-child(2){flex:1}
.opsi i{width:17px;height:17px;border:2px solid #80848e;border-radius:4px}.opsi i.ya{background:#5865f2;border-color:#5865f2}
.hanya{font-size:12px;color:#949ba4;margin-top:7px}.ketik{display:flex;flex-wrap:wrap;align-items:center;gap:8px;background:#383a40;border-radius:8px;padding:10px 14px;color:#f2f3f5}.ketik span{background:#2b2d31;border-radius:4px;overflow:hidden;padding-right:8px}.ketik i{background:#1e1f22;color:#b5bac1;font-style:normal;padding:2px 7px;margin-right:7px;display:inline-block}
.form{background:#313338;border:1px solid #1e1f22;border-radius:8px;padding:16px;box-shadow:0 8px 24px rgba(0,0,0,.45)}.jf{display:flex;justify-content:space-between;font-size:18px;font-weight:700;color:#f2f3f5;margin-bottom:6px}
label{display:block;font-size:12.5px;font-weight:700;color:#b5bac1;margin:12px 0 6px}label s{color:#f23f42;text-decoration:none}.kolom{background:#1e1f22;border-radius:4px;padding:9px 11px;white-space:pre-wrap}.besar{min-height:120px}.kosong{color:#6d7178}
.ket{font-size:12.5px;color:#949ba4;margin:-4px 0 6px}a{color:#00a8fc}.kepala{color:#f2f3f5;font-size:17px}
.kartu{background:#2b2d31;border:1px solid #3a3c42;border-left:4px solid;border-radius:8px;padding:14px 16px;margin-top:6px;font-size:14.5px}.kartu hr{border:0;border-top:1px solid #3f4147;margin:12px 0}
#kanvas .header{width:100%;border-radius:8px;margin-bottom:10px}.bagian{display:flex;justify-content:space-between;gap:14px;align-items:flex-start}.bagian>div{min-width:0}.bagian .tombol{flex:none}
.kirim{display:flex;justify-content:flex-end;gap:8px;margin-top:16px}
.qr{position:relative;width:170px;background:#fff;color:#111;border-radius:8px;padding:9px 13px 13px;margin-top:8px;text-align:center}.qr svg{display:block;width:100%}.qr span{position:absolute;left:0;right:0;top:50%;margin:auto;width:92px;background:#c42f22;color:#fff;font-weight:800;border-radius:4px;transform:rotate(-14deg)}
.bukti{width:210px;background:#fff;color:#1d2b24;border-radius:10px;padding:15px;margin-top:8px;text-align:center}.bukti i{display:grid;place-items:center;width:36px;height:36px;margin:0 auto 6px;border-radius:50%;background:#248046;color:#fff;font-style:normal;font-weight:800}.bukti b,.bukti strong{display:block}.bukti strong{font-size:22px}.bukti p{margin:2px 0;color:#5b6a62}.bukti em{font-size:12px;color:#5b6a62}
#kanvas .foto{border-radius:50%;object-fit:cover}#kanvas .web{display:block;border-radius:14px}
"""


# ================= satu hari contoh =================

class Contoh(Dunia):
    def __init__(self, **atur):
        super().__init__(**{"menu": baca_menu(AKAR / "menu.txt"), "katalog": baca_katalog(AKAR / "katalog.json"),
                            "pilihan": baca_pilihan(AKAR / "pilihan.json"), **atur})

    def orang(self, uid):
        o = super().orang(uid)
        o.display_name = ORANG[uid]
        return o

    def pesan_web(self, uid: int, menu: str, lauk: dict[str, int], detail="", catatan=""):
        """Seperti pesan lewat web: harga diambil dari katalog."""
        harga = {n: h for grup in self.atur.katalog[menu].values() for n, h in grup}
        self.db.catat_nama(uid, ORANG[uid])
        assert self.db.simpan_pesanan(HARI, uid, {"menu": menu, "detail": detail, "catatan": catatan, "item": [
            {"nama": n, "qty": q, "harga": harga[n]} for n, q in lauk.items()]}, "x")

    async def ketik(self, uid: int, nama: str, **isi) -> Interaksi:
        i = Interaksi(self, uid)
        await self.bot.tree.get_command(nama).callback(i, **isi)
        return i


def gabung(i: Interaksi) -> dict:
    """Balasan terakhir setelah semua editnya."""
    return {k: v for j in i.jawaban for k, v in j.items()}


def isi_harga(f, *harga: str) -> str:
    return "\n".join(b.rsplit("=", 1)[0] + f"= {h}" for b, h in zip(f.isi.default.split("\n"), harga, strict=True))


async def adegan_bayar() -> dict[str, str]:
    """Dewi punya tagihan tiga hari ke dua orang. Citra berutang ke Fajar, dan ditagih ke Dewi."""
    d, hari = Contoh(channel_nitip=CHANNEL[1], channel_rekap=CHANNEL[1], channel_tagihan="invoice", ping_here=False), []
    d.umum.name, d.bot.alamat_web = CHANNEL[1], "http://contoh"
    try:
        for uid, bank, nomor in ((3, "BCA", "0000 1234 5678"), (6, "DANA", "0000 8765 4321")):
            d.db.catat_nama(uid, ORANG[uid])
            d.db.simpan_rekening(uid, bank, nomor, f"{ORANG[uid]} Contoh")
        for tgl, pembeli, titip, harga in (
                (21, 3, [(4, "Mie Ayam Jamur Masto", "Mie ayam jamur")], ["16k"]),
                (22, 6, [(4, "Bakso Rudal Tetelan", "Bakso urat"), (3, "Bakso Rudal Tetelan", "Bakso kecil, teh manis")], ["16k", "21k"]),
                (23, 3, [(4, "Geprek Bunkan", "Nasi Geprek Dada")], ["16k"])):
            d.jam(9, 0, tgl)
            await d.detak()
            hari.append(d.bot.hari_ini())
            for x in titip:
                await d.nitip(*x)
            await d.klik(pembeli, f"ambil:{hari[-1]}", "*")
            d.jam(11, 40)
            await d.detak()
            f = (await d.klik(pembeli, f"harga:{hari[-1]}")).form
            await d.isi(pembeli, f, isi_harga(f, *harga))
            await d.klik(pembeli, f"kirim:{hari[-1]}")
        bayar, utang = await d.ketik(4, "bayar"), await d.ketik(3, "utang")
        popup = (await d.klik(4, "transfer:3")).form
        giliran = await d.ketik(4, "giliran")
        d.jam(9, 0, 24)
        await d.detak()
        lagi = await d.klik(4, f"ulang:{d.bot.hari_ini()}")
        return {
            "perintah-bayar": kanal("titip-makan", perintah("/bayar"), pesan(gabung(bayar), "13.00", pribadi=True), lebar=520)
            + layar("Klik Transfer ke Citra", form(popup, [hari[0], hari[2]], buka=2), lebar=380),
            "perintah-utang": kanal("titip-makan", perintah("/utang"), pesan(gabung(utang), "13.00", pribadi=True), lebar=520),
            "perintah-giliran": kanal("titip-makan", perintah("/giliran"), pesan(gabung(giliran), "13.00", pribadi=True), lebar=520),
            "fitur-kayak-kemarin": kanal("titip-makan", pesan(gabung(lagi), "09.05", pribadi=True), lebar=480)}
    finally:
        d.bubar()


async def adegan_admin() -> dict[str, str]:
    g: dict[str, str] = {}
    d = Contoh(channel_nitip=CHANNEL[1], channel_rekap=CHANNEL[1], ping_here=False, folder_desain=AKAR / "desain",
               libur={"2026-12-25": "Hari Raya Natal", "2027-01-01": "Tahun Baru"})
    d.umum.name = CHANNEL[1]
    d.admin.add(9)
    try:
        await d.detak()
        d.db.catat_nama(3, ORANG[3])
        d.db.simpan_rekening(3, "BCA", "0000 1234 5678", "Citra Contoh")
        await d.nitip(1, "Bakso Rudal Tetelan", "Bakso urat, teh manis")
        await d.nitip(4, "Geprek Bunkan", "Nasi Geprek Sayap")
        await d.klik(3, f"ambil:{HARI}", "*")
        d.jam(11, 10)
        i = await d.ketik(9, "nitip-tutup")
        g["perintah-nitip-tutup"] = kanal("titip-makan", perintah("/nitip-tutup"), pesan(gabung(i), "11.10", pribadi=True),
                                          *(pesan(p.isi, "11.10") for p in list(d.umum.pesan.values())[1:]), lebar=560)
        tambah = await d.ketik(9, "libur", tanggal="2026-12-24", keterangan="Cuti bersama Natal")
        daftar = await d.ketik(9, "libur")
        g["perintah-libur"] = kanal("titip-makan", perintah("/libur", tanggal="2026-12-24", keterangan="Cuti bersama Natal"),
                                    pesan(gabung(tambah), "13.05", pribadi=True), perintah("/libur"),
                                    pesan(gabung(daftar), "13.06", pribadi=True), lebar=560)
        d.atur.folder_menu.mkdir()  # salinan: menu yang asli tidak ikut berubah
        for berkas in ("menu.txt", "katalog.json", "pilihan.json"):
            shutil.copy(AKAR / berkas, d.atur.folder_menu)
        pilih = await d.ketik(9, "menu")
        await d.klik(9, "menu", "Geprek Jo")
        f = (await d.klik(9, "menuubah:Geprek Jo")).form
        teks = f.isi.default.replace("11000", "12k", 1) + "\nEs teh = 5000"
        g["perintah-menu"] = layar("1. Ketik /menu, pilih tempatnya", pesan(gabung(pilih), "14.00", pribadi=True, buka=5, pilih=("Geprek Jo",)), lebar=420) \
            + layar("2. Ubah, tambah, atau hapus barisnya", form(f, teks), lebar=440) \
            + layar("3. Langsung kepakai", pesan(gabung(await d.isi(9, f, teks)), "14.01", pribadi=True), lebar=420)
        d.jam(10, 0, 26)  # Sabtu: tidak buka sendiri
        await d.detak()
        i = await d.ketik(9, "nitip-buka")
        g["perintah-nitip-buka"] = kanal("titip-makan", perintah("/nitip-buka"), pesan(gabung(i), "10.00", pribadi=True),
                                         pesan(d.umum.akhir, "10.00"), lebar=640)
    finally:
        d.bubar()
    return g


async def adegan_batas() -> dict[str, str]:
    """Pembeli memasang batas belanja, dan yang nitip terakhir tidak muat."""
    d = Contoh(channel_nitip="titip-makan", channel_rekap="rekap-titipan", ping_here=False, folder_desain=AKAR / "kosong")
    d.umum.name, d.rekap.name = CHANNEL[1], CHANNEL[2]
    try:
        await d.detak()
        d.db.catat_nama(3, ORANG[3])
        d.db.simpan_rekening(3, "BCA", "0000 1234 5678", "Citra Contoh")
        f = (await d.klik(3, f"batas:{HARI}")).form
        await d.isi(3, f, "80k")
        await d.klik(3, f"ambil:{HARI}", ["m:Geprek Bunkan"])
        for u, lauk in ((1, {"Nasi Geprek Dada": 1, "Es Teh Manis": 1}), (2, {"Nasi Geprek Dada": 1}), (4, {"Nasi Geprek Sayap": 1, "Tempe Goreng": 1}),
                        (3, {"Nasi Geprek Dada": 1})):
            d.pesan_web(u, "Geprek Bunkan", lauk)
        balas = await d.isi(5, (await d.klik(5, f"nitip:{HARI}:Geprek Bunkan")).form, ["Nasi Geprek Dada"], ["Sate Kulit"], "Bawang", "Dipisah", "")
        return {"fitur-batas-belanja": layar("1. Pembeli isi batasnya", form(f, "80k"), lebar=400)
                + layar("2. Titipannya dihitung terus", pesan(d.umum.akhir), lebar=620)
                + layar("3. Yang nggak muat dikasih tahu", pesan(gabung(balas), "09.40", pribadi=True), lebar=400)}
    finally:
        d.bubar()


async def adegan_discord() -> dict[str, str]:
    g: dict[str, str] = {**await adegan_bayar(), **await adegan_admin(), **await adegan_batas()}
    d = Contoh(channel_nitip="titip-makan", channel_rekap="rekap-titipan", channel_tagihan="invoice", ping_here=False, mode_tes=True,
               folder_desain=AKAR / "desain")
    d.umum.name, d.rekap.name, d.invoice.name = CHANNEL.values()
    d.admin.add(9)
    d.bot.alamat_web = "http://contoh"
    try:
        g["fitur-pesan-standby"] = kanal("titip-makan", pesan(titipan.isi_panel(d.bot)), lebar=700)
        await d.detak()
        d.jam(9, 20)
        buka = await d.klik(2, f"nitip:{HARI}")
        padang = "Nasi Padang Belakang Alfamart"
        f = (await d.klik(2, f"tempat:{HARI}", padang)).form
        jadi = await d.isi(2, f, ["Rendang"], "kuah dipisah")
        g["fitur-nitip"] = layar("1. Pilih tempatnya", pesan(gabung(buka), "09.20", pribadi=True, buka=7, pilih=(padang,)), lebar=440) \
            + layar("2. Pilih menunya, lalu Kirim", form(f, ["Rendang"], "kuah dipisah", buka=6),
                    pesan(gabung(jadi), "09.20", pribadi=True), lebar=440)

        d.db.catat_nama(7, ORANG[7])
        kotak = []
        for judul, tempat, nilai in (("Pembeli cuma ke Geprek Bunkan", ["Geprek Bunkan"], (["Nasi Geprek Dada"], None, "Bawang", "Dipisah")),
                                     ("Pembeli ke Geprek Bunkan dan Nescafe", ["Geprek Bunkan", "Nescafe"], (["Nasi Geprek Dada"], "Bawang", "Dipisah", ["Latte"]))):
            d.db.ambil_menu(HARI, 7, tempat)
            kotak.append(layar(judul, form((await d.klik(6, f"nitip:{HARI}")).form, *nilai, "tanpa timun"), lebar=440))
        g["fitur-nitip-pembeli"] = "".join(kotak)
        d.db.lepas(HARI, 7)

        d.pesan_web(1, "Geprek Bunkan", {"Nasi Geprek Dada": 1, "Es Teh Manis": 1})
        punya = await d.klik(1, f"nitip:{HARI}")
        f = (await d.klik(1, tombol_di(gabung(punya))["Atur jumlah"])).form
        g["fitur-jumlah-porsi"] = layar("1. Klik Atur jumlah", pesan(gabung(punya), "09.22", pribadi=True), lebar=440) \
            + layar("2. Pilih jumlahnya", form(f, "1", "2"), pesan(gabung(await d.isi(1, f, "1", "2")), "09.22", pribadi=True), lebar=440)
        await d.isi(1, f, "1", "1")
        d.pesan_web(4, "Geprek Bunkan", {"Nasi Geprek Sayap": 1, "Tempe Goreng": 1}, catatan="sambel dipisah")
        d.pesan_web(3, "Geprek Bunkan", {"Nasi Uduk Serundeng": 1, "Sate Kulit": 2})
        await d.nitip(5, "Nasi Padang Belakang Alfamart", "Ayam bakar paha atas")

        rek = (await d.ketik(3, "rekening")).form
        nomor = ("BCA", "0000 1234 5678", "Citra Contoh")
        simpan = await d.isi(3, rek, *nomor)
        g["perintah-rekening"] = kanal("titip-makan", perintah("/rekening"), form(rek, *nomor), pesan(gabung(simpan), pribadi=True), lebar=480)
        q = Interaksi(d, 3)
        await tagihan.atur_qris(q, Gambar())
        g["perintah-qris"] = kanal("titip-makan", perintah("/qris", gambar="qris-citra.png"), pesan(gabung(q), pribadi=True), lebar=520)

        tawar = await d.klik(3, f"beli:{HARI}")
        ambil = await d.klik(3, f"ambil:{HARI}", ["m:Geprek Bunkan"])
        g["fitur-aku-yang-beli"] = layar("1. Pilih yang mau dibeliin", pesan(gabung(tawar), "09.30", pribadi=True, buka=5, pilih=("m:Geprek Bunkan",)), lebar=460) \
            + layar("2. Pilih cara belinya", pesan(gabung(ambil), "09.30", pribadi=True), lebar=440)
        await d.isi(6, (await d.klik(6, f"beli:{HARI}")).form, "DANA", "0000 8765 4321", "Fajar Contoh")
        await d.klik(6, f"ambil:{HARI}", ["*"])
        await d.klik(6, f"cara:{HARI}", "gofood")
        g["fitur-pesan-harian"] = kanal("titip-makan", pesan(d.umum.akhir), lebar=700)
        rekap = await d.ketik(1, "rekap")
        g["perintah-rekap"] = kanal("titip-makan", perintah("/rekap"), pesan(rekap.jawaban[0], "10.00", pribadi=True), lebar=600)

        d.jam(11, 40)
        await d.detak()
        g["fitur-rekap"] = kanal("rekap-titipan", *(pesan(p.isi, "11.40") for p in d.rekap.pesan.values()), lebar=600)
        g["fitur-daftar-belanja"] = dm(3, pesan(d.dm(3).akhir, "11.40"), lebar=460)

        lepas = await d.klik(6, f"lepas:{HARI}:6")
        await d.klik(6, f"lepas2:{HARI}:6", ["5"])
        lowong = d.rekap.akhir
        g["fitur-lepas-titipan"] = layar("1. Pilih yang dilepas", pesan(gabung(lepas), "11.45", pribadi=True, buka=5, pilih=("5",)), lebar=440) \
            + kanal("rekap-titipan", pesan(lowong, "11.45"), lebar=480)
        await d.klik(6, f"orang:{HARI}", ["5"])

        f = (await d.klik(3, f"harga:{HARI}:3")).form
        teks = isi_harga(f, "21000", "19k", "16.000")
        cek = await d.isi(3, f, teks)
        g["fitur-isi-harga"] = layar("1. Klik Isi harga", form(f, teks), lebar=480) \
            + layar("2. Cek total, lalu Kirim tagihan", pesan(gabung(cek), "12.40", pribadi=True), lebar=440)
        await d.klik(3, f"kirim:{HARI}:3")
        f = (await d.klik(6, f"harga:{HARI}:6")).form
        await d.isi(6, f, isi_harga(f, "18k", "16k"))
        await d.klik(6, f"kirim:{HARI}:6")

        kartu_citra = next(p for p in d.invoice.pesan.values() if "Citra" in p.isi["embed"].title)
        invoice_awal = dict(kartu_citra.isi)
        tagih = d.dm(1).akhir
        upload = (await d.klik(1, tombol_di(tagih)["Sudah transfer"], di_dm=True)).form
        g["fitur-tagihan"] = dm(1, pesan(tagih, "12.41"), lebar=460) + layar("Klik Sudah transfer", form(upload), lebar=420)
        terus = await d.isi(1, upload, [Gambar()])
        minta = d.dm(3).akhir
        await d.klik(3, tombol_di(minta)["Terima"], di_dm=True)
        g["fitur-terima"] = dm(3, pesan({**minta, "files": None}, "12.50", bukti=("Rp21.000", "Citra · BCA")), lebar=460) \
            + dm(1, pesan(gabung(terus), "12.50", pribadi=True), pesan(d.dm(1).akhir, "12.52"), lebar=440)

        tunai = await d.klik(2, tombol_di(d.dm(2).akhir)["Bayar tunai"], di_dm=True)
        minta = d.dm(6).akhir
        await d.klik(6, tombol_di(minta)["Tolak"], di_dm=True)
        g["fitur-tunai-dan-tolak"] = dm(6, pesan(minta, "12.55"), lebar=440) \
            + dm(2, pesan(gabung(tunai), "12.55", pribadi=True), pesan(d.dm(2).akhir, "12.57"), lebar=460)

        tanya = await d.kirim_gambar(5, Gambar())
        g["fitur-bukti-lewat-dm"] = dm(5, pesan({}, "12.58", siapa=5, bukti=("Rp16.000", "Fajar · DANA")), pesan(tanya, "12.58"), lebar=480)
        g["fitur-siapa-belum-bayar"] = kanal("titip-makan", pesan(gabung(await d.klik(9, "belum")), "13.00", pribadi=True), lebar=440)

        ingat = await d.ketik(3, "ingatkan")
        g["perintah-ingatkan"] = kanal("titip-makan", perintah("/ingatkan"), pesan(gabung(ingat), "13.00", pribadi=True), lebar=400) \
            + dm(4, pesan(d.dm(4).akhir, "13.00", gambar=False), lebar=500)
        tandai = await d.klik(3, f"lunasi:{HARI}")
        g["fitur-tandai-lunas"] = kanal("invoice", pesan(gabung(tandai), "13.02", pribadi=True, buka=3, pilih=("4",)), lebar=460)
        await d.klik(3, f"lunasi2:{HARI}", ["4"])
        g["fitur-invoice"] = kanal("invoice", pesan(invoice_awal, "12.41"), lebar=480) + kanal("invoice", pesan(kartu_citra.isi, "12.41"), lebar=420)

        d.jam(16, 0, 25)
        await d.detak()
        assert await tagihan.rekap_bulanan(d.bot, "2026-12", coba=True)
        g["fitur-pengingat-jumat"] = dm(2, pesan(d.dm(2).akhir, "Jumat 16.00"), lebar=520)
        g["fitur-rekap-bulanan"] = kanal("rekap-titipan", pesan(d.rekap.akhir, "1 Januari 09.00"), lebar=560)

        d.jam(13, 0, 23)
        ulang = await d.ketik(9, "tes-ulang", aksi="ulang")
        g["perintah-tes-ulang"] = kanal("titip-makan", perintah("/tes-ulang", aksi="Mulai hari ini dari kosong"),
                                        pesan(gabung(ulang), "13.10", pribadi=True), lebar=600)
    finally:
        d.bubar()
    return g


# ================= browser =================

class Peramban:
    def __init__(self, ws):
        self.ws, self.no = ws, itertools.count(1)

    async def perintah(self, m: str, **a) -> dict:
        n = next(self.no)
        await self.ws.send_json({"id": n, "method": m, "params": a})
        while True:
            j = await self.ws.receive_json(timeout=20)
            if j.get("method") == "Runtime.exceptionThrown":
                raise RuntimeError(str(j["params"])[:400])
            if j.get("id") == n:
                if "error" in j:
                    raise RuntimeError(f"{m}: {j['error']}")
                return j["result"]

    async def js(self, kode: str):
        h = await self.perintah("Runtime.evaluate", expression=kode, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in h:
            raise RuntimeError(f"{kode}: {h['exceptionDetails'].get('exception', {}).get('description')}")
        return h["result"].get("value")

    async def ukur(self, w: int, h: int, skala: float = SKALA):
        await self.perintah("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=skala, mobile=w < 700)

    async def foto(self, **a) -> bytes:
        return base64.b64decode((await self.perintah("Page.captureScreenshot", format="png", **a))["data"])

    async def gambar(self, nama: str, isi: str):
        await self.ukur(1500, 900)
        utuh = f'<!doctype html><meta charset="utf-8"><style>{GAYA}</style><div id="kanvas">{isi}</div>'
        await self.js(f"document.documentElement.innerHTML = {json.dumps(utuh)}")
        await self.js("Promise.all([...document.images].map(x => x.decode()))")
        w, h = await self.js("(r => [Math.ceil(r.width), Math.ceil(r.height)])(document.getElementById('kanvas').getBoundingClientRect())")
        (HASIL / f"{nama}.png").write_bytes(await self.foto(clip={"x": 0, "y": 0, "width": w, "height": h, "scale": 1}, captureBeyondViewport=True))
        print(f"{nama}.png {w}x{h}")


async def adegan_web(b: Peramban) -> tuple[list[bytes], bytes, bytes]:
    d = Contoh(web_port=PORT_WEB, ping_here=False)
    d.bot.loop = asyncio.get_running_loop()
    jalan = await web.jalankan(d.bot)
    assert jalan, "port web terpakai"
    try:
        await d.detak()
        d.pesan_web(4, "Geprek Bunkan", {"Nasi Geprek Sayap": 1, "Tempe Goreng": 1})
        d.pesan_web(3, "Geprek Bunkan", {"Nasi Uduk Serundeng": 1, "Sate Kulit": 2})
        await d.nitip(2, "Nasi Padang Belakang Alfamart", "Rendang")
        d.db.catat_nama(1, ORANG[1])
        url = f"http://127.0.0.1:{PORT_WEB}/?t={d.bot.kunci_web.buat(1, HARI)}"
        tutup = web.keadaan(d.bot, 1, HARI)["tutup_ms"]
        jamnya = await b.perintah("Page.addScriptToEvaluateOnNewDocument", source=f"Date.now = () => {tutup - 95 * 60000}")

        async def buka(w, h):
            await b.ukur(w, h)
            await b.perintah("Page.navigate", url=url)
            await asyncio.sleep(.9)

        async def klik(*tombol):
            for t in tombol:
                await b.js(f"document.querySelector({t!r}).click()")
            await b.js("document.activeElement.blur()")
            await asyncio.sleep(.5)

        await buka(1280, 720)
        laptop = await b.foto()
        await buka(390, 844)
        hp = [await b.foto()]
        await klik("[data-i='0'].kata", "[data-t='Geprek Bunkan']")
        await klik("[data-m='Nasi geprek|Nasi Geprek Dada']", "[data-m='Ala carte|Es Teh Manis']")
        hp.append(await b.foto())
        await klik("[data-a='simpan']")
        await asyncio.sleep(1)
        assert d.db.pesanan(HARI, 1), "pesanan dari web tidak tersimpan"
        await b.js("document.getElementById('toast').remove(); document.activeElement.blur()")
        hp.append(await b.foto())
        await b.perintah("Page.removeScriptToEvaluateOnNewDocument", identifier=jamnya["identifier"])

        d.db.simpan_rekening(3, "BCA", "0000 1234 5678", "Citra Contoh")
        await d.klik(3, f"ambil:{HARI}", "*")
        d.jam(11, 40)
        await d.detak()
        f = (await d.klik(3, f"harga:{HARI}")).form
        await d.isi(3, f, isi_harga(f, "19k", "16k", "18k", "21k"))
        await d.klik(3, f"kirim:{HARI}")
        jamnya = await b.perintah("Page.addScriptToEvaluateOnNewDocument", source=f"Date.now = () => {tutup + 60 * 60000}")
        await buka(1280, 720)
        await klik("[data-i='2'].kata")
        tagih = await b.foto()
        await b.perintah("Page.removeScriptToEvaluateOnNewDocument", identifier=jamnya["identifier"])
        return hp, laptop, tagih
    finally:
        await jalan.cleanup()
        d.bubar()


async def main():
    HASIL.mkdir(parents=True, exist_ok=True)
    adegan, hanya = await adegan_discord(), sys.argv[1:]
    if salah := [n for n in hanya if n not in adegan]:
        raise SystemExit(f"Tidak ada gambar {', '.join(salah)}. Pilihannya: {', '.join(sorted(adegan))}")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profil:
        edge = subprocess.Popen([EDGE, "--headless=new", f"--remote-debugging-port={PORT_EDGE}", f"--user-data-dir={profil}",
                                 "--no-first-run", "--hide-scrollbars", "--disable-extensions", "--allow-file-access-from-files", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            async with aiohttp.ClientSession() as c:
                for _ in range(60):
                    try:
                        async with c.get(f"http://127.0.0.1:{PORT_EDGE}/json") as x:
                            tab = next(t for t in await x.json() if t["type"] == "page")
                        break
                    except (aiohttp.ClientError, StopIteration):
                        await asyncio.sleep(.25)
                async with c.ws_connect(tab["webSocketDebuggerUrl"], max_msg_size=0) as ws:
                    b = Peramban(ws)
                    for x in ("Page", "Runtime"):
                        await b.perintah(x + ".enable")
                    await b.perintah("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "light"}])
                    if hanya:
                        for nama in hanya:
                            await b.gambar(nama, adegan[nama])
                        return
                    hp, laptop, tagih = await adegan_web(b)
                    await b.perintah("Page.navigate", url="about:blank")
                    await asyncio.sleep(.3)
                    for nama, isi in sorted(adegan.items()):
                        await b.gambar(nama, isi)

                    def img(data: bytes, w: int) -> str:
                        return f'<img class="web" width="{w}" src="data:image/png;base64,{base64.b64encode(data).decode()}">'
                    await b.ukur(1280, 520)
                    await b.perintah("Page.navigate", url=(AKAR / "docs" / "banner.html").as_uri())
                    await asyncio.sleep(.5)
                    await b.js("document.fonts.ready.then(() => 1)")
                    await b.perintah("Emulation.setDefaultBackgroundColorOverride", color={"r": 0, "g": 0, "b": 0, "a": 0})
                    (HASIL / "banner.png").write_bytes(await b.foto())
                    await b.perintah("Emulation.setDefaultBackgroundColorOverride")
                    await b.perintah("Page.navigate", url="about:blank")
                    await asyncio.sleep(.3)
                    await b.gambar("web-hp", "".join(img(x, 390) for x in hp))
                    await b.gambar("web-laptop", img(laptop, 1280))
                    await b.gambar("web-tagihan", img(tagih, 1280))
        finally:
            edge.terminate()
            edge.wait(10)


if __name__ == "__main__":
    asyncio.run(main())
