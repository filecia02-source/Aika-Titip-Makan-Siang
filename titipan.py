"""Titipan harian: pesan bertombol, pilih menu, pilih pembeli, tutup, dan daftar belanja."""

import contextlib
import io
import logging
from collections import Counter
from datetime import date, timedelta

import discord

from database import SISA, nilai
from harga import baca_harga, rupiah
from pengaturan import tanggal_cantik

log = logging.getLogger("nitip")
AWALAN = "t:"  # awalan custom_id semua tombol bot ini
CARA = {"jalan": ("🚶", "jalan beli"), "gofood": ("🟢", "pesan lewat GoFood")}
IKON = {"belum": "⏳", "menunggu": "🔎", "lunas": "✅"}
Gaya = discord.ButtonStyle
MAKS_BAGIAN = 6  # menu yang dapat bagian sendiri di kartu harian; Discord membatasi 40 komponen per pesan
HARI_GILIRAN = 30  # giliran beli dihitung dari sekian hari terakhir
MAKS_PORSI = 20  # sama dengan di web
MAKS_HEADER = 8_000_000  # byte
SUDAH_TUTUP = "Udah tutup. …Tapi tetap makan ya."


# ================= alat bantu =================

def tombol(label: str, emoji: str | None, aksi: str, gaya=Gaya.secondary, mati: bool = False) -> discord.ui.Button:
    return discord.ui.Button(label=label[:80], emoji=emoji, style=gaya, custom_id=AWALAN + aksi, disabled=mati)


def pilihan(petunjuk: str, aksi: str, opsi: list, maks: int = 1) -> discord.ui.Select:
    return discord.ui.Select(placeholder=petunjuk, options=opsi[:25], custom_id=AWALAN + aksi,
                             min_values=1, max_values=min(maks, len(opsi), 25))


def wadah(*isi) -> discord.ui.View:
    """
    View yang hanya dipakai untuk menggambar tombol. Kliknya ditangani di bot.py lewat custom_id,
    jadi tombol lama tetap jalan setelah bot di-restart.
    """
    v = discord.ui.View(timeout=None)
    for x in isi:
        v.add_item(x)
    v.stop()
    return v


def jadi_kartu(*isi, header: list[discord.File] = ()) -> dict:
    """
    Isi edit() untuk pesan bergaya kartu (Components V2). Pesan seperti ini tidak boleh punya content dan embed,
    jadi keduanya dikosongkan. Header selalu ikut dikirim ulang supaya gambarnya bisa diganti kapan saja.
    """
    v = discord.ui.LayoutView(timeout=None)
    for x in isi:
        v.add_item(x)
    v.stop()
    return {"content": None, "embed": None, "attachments": list(header), "view": v}


def rapi(teks, maks: int) -> str:
    return " ".join(str(teks or "").split())[:maks]


def aman(teks: str) -> str:
    return discord.utils.escape_mentions(discord.utils.escape_markdown(teks))


def potong(baris: list[str], maks: int = 3000) -> str:
    """Gabungkan baris tanpa melewati batas panjang pesan Discord."""
    hasil, panjang = [], 0
    for i, b in enumerate(baris):
        if panjang + len(b) + 1 > maks:
            hasil.append(f"_…dan {len(baris) - i} lagi_")
            break
        hasil.append(b)
        panjang += len(b) + 1
    return "\n".join(hasil)


def bagi(baris: list[str], maks: int = 3800) -> list[str]:
    """Seperti potong(), tapi tidak membuang apa pun: sisanya jadi potongan berikutnya."""
    hasil = [""]
    for b in baris:
        if hasil[-1] and len(hasil[-1]) + len(b) + 1 > maks:
            hasil.append("")
        hasil[-1] += ("\n" if hasil[-1] else "") + b
    return hasil


async def balas(i: discord.Interaction, teks: str, view: discord.ui.View | None = None, files: list | None = None,
                embed: discord.Embed | None = None):
    """Jawab yang hanya terlihat oleh yang klik, baik interaksinya sudah dijawab atau belum."""
    tambahan = {k: v for k, v in (("view", view), ("files", files), ("embed", embed)) if v}
    if i.response.is_done():
        await i.followup.send(teks[:2000], ephemeral=True, **tambahan)
    else:
        await i.response.send_message(teks[:2000], ephemeral=True, **tambahan)


def admin(user) -> bool:
    izin = getattr(user, "guild_permissions", None)
    return bool(izin and izin.manage_messages)


# ================= teks =================

def perkiraan(p: dict) -> int:
    return sum(x["qty"] * x["harga"] for x in p["item"])


def rincian(p: dict) -> str:
    """Lauk dan yang diketik sendiri, tanpa nama menunya."""
    return ", ".join([f"{x['qty']}x {x['nama']}" if x["qty"] > 1 else x["nama"] for x in p["item"]]
                     + ([p["detail"]] if p["detail"] else []))


def ringkas_harga(grup: dict[str, list]) -> str | None:
    """Keterangan di bawah nama tempat, maksimal 100 huruf (batas Discord)."""
    semua = [x for daftar in grup.values() for x in daftar]
    if not semua:
        return None
    teks = ", ".join(f"{n} {h / 1000:g}k" for n, h in semua)
    harga = [h for _, h in semua]
    return teks if len(teks) <= 100 else f"{len(semua)} menu, {rupiah(min(harga))} sampai {rupiah(max(harga))}"


def gabung(daftar: list[dict], per_status: bool = True) -> list[dict]:
    """Satu orang bisa punya beberapa pesanan sehari. Yang dibayar ke pembeli yang sama dijadikan satu tagihan."""
    grup: dict[tuple, list] = {}
    for p in daftar:
        grup.setdefault((p["tgl"], p["user_id"], p["pembeli_id"], p["status"] if per_status else ""), []).append(p)
    return [g[0] if len(g) == 1 else {**g[0], "harga": sum(p["harga"] for p in g), "gabung": g} for g in grup.values()]


def isi_semua(daftar: list[dict]) -> str:
    return " + ".join(map(isi_pesanan, daftar))


def orang_unik(daftar: list[dict]) -> int:
    return len({p["user_id"] for p in daftar})


def isi_pesanan(p: dict) -> str:
    """Isi pesanan tanpa harga dan catatan, belum di-escape."""
    if "gabung" in p:
        return isi_semua(p["gabung"])
    isi = rincian(p)
    if p["menu"] != "Lain-lain" or not isi:
        isi = p["menu"] + (f": {isi}" if isi else "")
    return isi + (f" @ {p['resto']}" if p["resto"] else "")


def teks_harga(p: dict) -> str:
    if p["harga"] is not None:
        return rupiah(p["harga"])
    if not p["item"]:
        return "harga menyusul"
    return f"±{rupiah(perkiraan(p))}" + (" + harga menyusul" if p["detail"] else "")


def satu_baris(p: dict, isi: str) -> str:
    catatan = f" _({aman(p['catatan'])})_" if p["catatan"] else ""
    status = f" {IKON[p['status']]}" if p["ditagih"] else ""
    return f"<@{p['user_id']}>{' — ' if isi else ''}{aman(isi)} · {teks_harga(p)}{catatan}{status}"


def baris_pesanan(daftar: list[dict], mulai: int = 1) -> list[str]:
    return [f"{no}. {satu_baris(p, isi_pesanan(p))}" for no, p in enumerate(daftar, mulai)]


def per_pembeli(daftar: list[dict], pembeli: list[dict]) -> list[tuple[int | None, list[dict]]]:
    """[(pembeli_id, titipannya)], yang belum ada pembelinya paling akhir."""
    kelompok = [(u, [p for p in daftar if p["pembeli_id"] == u]) for u in [*(b["user_id"] for b in pembeli), None]]
    return [(u, isi) for u, isi in kelompok if isi]


def baris_kelompok(daftar: list[dict], pembeli: list[dict]) -> list[str]:
    """Daftar titipan. Kalau pembelinya lebih dari satu, atau ada yang tidak kebagian pembeli, dikelompokkan per pembeli."""
    if len(pembeli) < 2 and (not pembeli or all(p["pembeli_id"] for p in daftar)):
        return baris_pesanan(daftar)
    hasil, no = [], 1
    for uid, isi in per_pembeli(daftar, pembeli):
        hasil += [f"**Dibeliin <@{uid}>**" if uid else "**Belum ada yang beli**", *baris_pesanan(isi, no)]
        no += len(isi)
    return hasil


def hitung_menu(daftar: list[dict]) -> str:
    return " · ".join(f"{aman(m)} ×{n}" for m, n in Counter(p["menu"] for p in daftar).most_common())


def giliran(bot, tgl: str) -> list[dict]:
    """Siapa yang paling jarang beli belakangan ini, paling atas. Kosong kalau belum ada yang pernah beli."""
    return bot.db.giliran((date.fromisoformat(tgl) - timedelta(days=HARI_GILIRAN)).isoformat())


def giliran_hari_ini(bot, tgl: str, daftar: list[dict]) -> int | None:
    """Saran pembeli dari orang yang nitip hari ini. None kalau yang nitip baru satu, atau belum ada riwayat untuk dibandingkan."""
    urut, orang = [g["user_id"] for g in giliran(bot, tgl)], list(dict.fromkeys(p["user_id"] for p in daftar))
    # Yang belum punya riwayat (baru pertama kali nitip) paling belakang.
    return min(orang, key=lambda u: urut.index(u) if u in urut else len(urut)) if urut and len(orang) > 1 else None


def teks_pembeli(h: dict, pembeli: list[dict], daftar: list[dict], saran: int | None = None) -> str:
    if not pembeli:
        return "🛵 Yang beli: _belum ada, klik **Aku yang beli**_" + (f"\n-# Paling jarang beli: <@{saran}>" if saran and h["buka"] else "")
    baris = []
    for b in pembeli:
        emoji, cara = CARA.get(b["cara"], CARA["jalan"])
        n = sum(1 for p in daftar if p["pembeli_id"] == b["user_id"])
        apa = ""
        if h["buka"] and b["klaim"]:
            apa = " · " + ", ".join("semua sisanya" if m == SISA else aman(m) for m in b["klaim"])
        baris.append(f"🛵 <@{b['user_id']}> {emoji} _{cara}_{apa} ({n} titipan)")
        if h["buka"] and b["batas"] is not None:
            baris.append(f"-# 💰 {teks_batas(b['batas'], sum(nilai(p) for p in daftar if p['pembeli_id'] == b['user_id']))}")
    kosong = [p for p in daftar if not p["pembeli_id"]]
    if kosong:
        baris.append(f"⚠️ Belum ada yang beli: {hitung_menu(kosong)}")
    return "\n".join(baris)


def teks_batas(batas: int, pakai: int) -> str:
    sisa = batas - pakai
    return f"Kepakai ±{rupiah(pakai)} dari {rupiah(batas)}, " + (f"sisa {rupiah(sisa)}" if sisa > 0 else "udah penuh")


def alasan_penuh(bot, p: dict, sebut=lambda uid: f"<@{uid}>") -> str:
    """Kenapa pesanan ini belum ada yang beli. Disebut pembeli yang sisa uangnya paling banyak."""
    sisa = {u: bot.db.sisa_batas(p["tgl"], u) or 0 for u in bot.db.calon_pembeli(p["tgl"], p["menu"])}
    if not sisa:  # pembelinya sudah batal
        return "Belum ada yang beli."
    u = max(sisa, key=sisa.get)
    return f"Uang belanja {sebut(u)} " + (f"tinggal {rupiah(sisa[u])}" if sisa[u] > 0 else "udah penuh") + ", jadi yang ini belum ada yang beli."


def daftar_belanja(daftar: list[dict]) -> list[str]:
    """Jumlahkan yang sama: 'Ayam goreng ×3'. Yang diketik bebas ditulis per orang."""
    hasil = []
    for menu in dict.fromkeys(p["menu"] for p in daftar):
        grup = [p for p in daftar if p["menu"] == menu]
        hasil.append(f"**{aman(menu)}** ({len(grup)} orang)")
        jumlah = Counter()
        for p in grup:
            for x in p["item"]:
                jumlah[x["nama"]] += x["qty"]
        hasil += [f"• {aman(nama)} ×{n}" for nama, n in jumlah.items()]
        for p in grup:
            lain = [t for t in (p["detail"], p["resto"] and f"di {p['resto']}", p["catatan"] and f"catatan: {p['catatan']}") if t]
            if lain or not p["item"]:
                hasil.append(f"• {aman(p['nama'])}: {aman('; '.join(lain) or menu)}")
    return hasil


# ================= tampilan =================

KAKI = "✅ lunas   🔎 menunggu konfirmasi   ⏳ belum bayar"


def judul_harian(h: dict) -> str:
    return f"🍱 Titip Makan Siang — {tanggal_cantik(h['tgl'])}"


def warna_harian(h: dict) -> discord.Color:
    return discord.Color.orange() if h["buka"] else discord.Color.dark_grey()


def status_harian(bot, h: dict, daftar: list[dict]) -> str:
    ditagih = sum(1 for p in daftar if p["ditagih"])
    if ditagih:
        return "🧾 **Tagihan sudah dikirim.**" if ditagih == len(daftar) else "🧾 **Sebagian tagihan sudah dikirim.**"
    if not h["buka"]:
        return "🔒 **Titipan sudah ditutup.**"
    if h["manual"]:
        return "Titipan dibuka manual, ditutup oleh admin."
    return f"Makan jam **{bot.atur.jam_makan:%H:%M}** · Nitip paling lambat **{bot.atur.jam_tutup:%H:%M}**"


def embed_harian(bot, h: dict) -> discord.Embed:
    """Untuk /rekap. Pesan harian di channel memakai kartu_harian()."""
    daftar, pembeli = bot.db.pesanan_hari(h["tgl"]), bot.db.semua_pembeli(h["tgl"])
    atas = f"{status_harian(bot, h, daftar)}\n{teks_pembeli(h, pembeli, daftar)}\n\n**Titipan ({len(daftar)}):**\n"
    bawah = f"\n\n**Ringkasan:** {hitung_menu(daftar)}" if daftar else ""
    isi = potong(baris_kelompok(daftar, pembeli), max(500, 3950 - len(atas) - len(bawah))) or "_Belum ada yang nitip._"
    e = discord.Embed(title=judul_harian(h), description=(atas + isi + bawah)[:4096], color=warna_harian(h))
    if any(p["ditagih"] for p in daftar):
        e.set_footer(text=KAKI)
    return e


def gambar_header(bot) -> list[discord.File]:
    """desain/header.png (atau jpg, gif, webp). Dibaca setiap kali dipakai, jadi menggantinya tidak perlu restart."""
    for p in sorted(bot.atur.folder_desain.glob("header.*")):
        if p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".gif", ".webp"):
            continue
        try:
            isi = p.read_bytes()
        except OSError as e:  # misalnya sedang disimpan dari aplikasi desain
            log.warning("Header %s tidak bisa dibaca: %s", p.name, e)
            continue
        if 0 < len(isi) <= MAKS_HEADER:
            return [discord.File(io.BytesIO(isi), f"header{p.suffix.lower()}")]
        log.warning("Header %s dilewati: ukurannya harus di bawah 8 MB dan tidak kosong", p.name)
    return []


def kartu_harian(bot, h: dict) -> dict:
    """Pesan harian: header, siapa yang beli, lalu satu bagian per menu dengan tombol Pesen."""
    ui, t = discord.ui, h["tgl"]
    daftar, pembeli = bot.db.pesanan_hari(t), bot.db.semua_pembeli(t)
    ikon = {nama: emoji for emoji, nama in bot.atur.menu} | {"Lain-lain": "✏️"}
    header = gambar_header(bot)
    kotak = ui.Container(accent_colour=warna_harian(h))
    if header:
        kotak.add_item(ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{header[0].filename}", description="Titip makan siang")))
    atas = f"### {judul_harian(h)}\n{status_harian(bot, h, daftar)}\n{potong(teks_pembeli(h, pembeli, daftar, giliran_hari_ini(bot, t, daftar)).splitlines(), 1000)}"
    kotak.add_item(ui.TextDisplay(atas)).add_item(ui.Separator())

    # Menu yang sudah dipilih pembeli ikut tampil walau belum ada yang nitip.
    klaim, boleh = [m for b in pembeli for m in b["klaim"] if m != SISA] if h["buka"] else [], tempat_boleh(bot, t)[0]
    penuh = {p["id"] for p in bot.db.penuh(t)}
    menu = list(dict.fromkeys([*(p["menu"] for p in daftar), *klaim]))
    bagian = [(m, [p for p in daftar if p["menu"] == m]) for m in menu[:MAKS_BAGIAN]]
    lain = [p for p in daftar if p["menu"] in menu[MAKS_BAGIAN:]]
    sisa, kelompok = 3600 - len(atas), len(bagian) + bool(lain)  # Discord: 4000 huruf untuk seluruh pesan
    for m, isi in bagian:
        kepala = f"### {ikon.get(m, '🍽️')} {aman(m)}\n-# {f'{len(isi)} orang' if isi else 'Belum ada yang nitip'}"
        teks = kepala + "\n" + potong([satu_baris(p, rincian(p) + (f" @ {p['resto']}" if p["resto"] else ""))
                                       + (" ⚠️ _belum ada yang beli_" if p["id"] in penuh else "") for p in isi],
                                      max(50, sisa // kelompok - len(kepala)))
        sisa, kelompok = sisa - len(teks), kelompok - 1
        kotak.add_item(ui.Section(teks.strip(), accessory=tombol("Pesen", None, f"nitip:{t}:{m}", Gaya.success))
                       if h["buka"] and m in boleh else ui.TextDisplay(teks.strip()))
        kotak.add_item(ui.Separator())
    if lain:
        kotak.add_item(ui.TextDisplay("### 🍽️ Menu lain\n" + potong([satu_baris(p, isi_pesanan(p)) for p in lain], max(50, sisa - 20))))
        kotak.add_item(ui.Separator())

    if daftar:
        total = sum(map(nilai, daftar))
        pasti = all(p["harga"] is not None for p in daftar)
        bawah = f"**{orang_unik(daftar)} orang**" + (f" · **{'' if pasti else '±'}{rupiah(total)}**" if total else "")
        if any(p["ditagih"] for p in daftar):
            bawah += f"\n-# {KAKI}"
    else:
        bawah = "_Belum ada yang nitip. Klik **Nitip** buat jadi yang pertama._" if h["buka"] else "_Tidak ada yang nitip._"
    beres = bool(daftar) and all(p["ditagih"] for p in daftar)
    kotak.add_item(ui.TextDisplay(bawah)).add_item(ui.ActionRow(
        tombol("Nitip / Ubah", "🍱", f"nitip:{t}", Gaya.success, not h["buka"]),
        tombol("Kayak kemarin", "🔁", f"ulang:{t}", mati=not h["buka"]),
        tombol("Aku yang beli", "🛵", f"beli:{t}", Gaya.primary, beres),
        tombol("Tagihanku", "💵", "utang"),
        tombol("Siapa belum bayar", "💸", "belum")))
    ping = "@here " if bot.atur.ping_here else ""
    sapa = [ui.TextDisplay(f"{ping}Titipan buka~ Jangan skip makan siang ya.")] if h["buka"] else []
    return jadi_kartu(*sapa, kotak, header=header)


async def segarkan_harian(bot, tgl: str) -> None:
    # Kalau banyak yang nitip bersamaan, cukup satu yang antre: dia akan membaca data paling baru.
    if tgl in bot.antre_harian:
        return
    bot.antre_harian.add(tgl)
    async with bot.kunci_pesan:
        bot.antre_harian.discard(tgl)
        h = bot.db.hari(tgl)
        if not h or not h["message_id"]:
            return
        try:
            await bot.pesan(h["channel_id"], h["message_id"]).edit(**kartu_harian(bot, h))
        except discord.NotFound:
            pass  # pesannya dihapus orang
        except discord.HTTPException as e:
            log.warning("Pesan harian %s gagal diperbarui: %s", tgl, e)


async def kabari_penuh(bot, tgl: str, tahu: int | None = None) -> None:
    """
    DM sekali ke yang titipannya tidak muat di batas belanja pembelinya, dan sekali lagi kalau akhirnya ada yang beli.
    tahu = orang yang barusan klik: dia sudah dijawab langsung, jadi tidak perlu DM.
    """
    penuh = {p["id"] for p in bot.db.penuh(tgl)}
    for p in bot.db.pesanan_hari(tgl):
        kunci, uid = f"tunggu:{tgl}:{p['user_id']}:{p['menu']}", p["user_id"]
        if p["pembeli_id"] and bot.db.ada_tanda(kunci):
            bot.db.hapus_tanda(kunci)
            if uid not in (tahu, p["pembeli_id"]):
                await bot.kirim_dm(uid, content=f"Udah ada yang beli~ **{aman(isi_pesanan(p))}** dibeliin <@{p['pembeli_id']}>. Tunggu aja ya.")
        elif p["id"] in penuh and bot.db.pasang_tanda(kunci) and uid != tahu:
            await bot.kirim_dm(uid, content=(
                f"Titipanmu: **{aman(isi_pesanan(p))}**\n{alasan_penuh(bot, p)}\n"
                "Klik **Nitip / Ubah** di channel buat kurangin atau ganti. Kalau mau nunggu pembeli lain, biarin aja~ Nanti kukabarin."))


async def titipan_berubah(bot, tgl: str, tahu: int | None = None) -> None:
    await segarkan_harian(bot, tgl)
    await kabari_penuh(bot, tgl, tahu)


# ================= pesan standby =================

def belum_buka(bot) -> str:
    return f"Belum buka. Biasanya jam **{bot.atur.jam_buka:%H:%M}** di hari kerja. Sabar ya~"


def isi_panel(bot) -> dict:
    """Pesan tetap di channel nitip. Tombolnya tanpa tanggal, jadi selalu berlaku untuk hari ini."""
    a = bot.atur
    teks = (f"**Titip makan siang** 🍱\nMau nitip, beliin, atau bayar, dari sini aja~\n"
            f"• **Nitip**: pilih menu, tulis pesananmu. Buka tiap hari{' kerja' if a.libur_weekend else ''} "
            f"jam {a.jam_buka:%H:%M} sampai {a.jam_tutup:%H:%M}.\n"
            "• **Aku yang beli**: pilih titipan yang mau kamu beliin.\n"
            "• **Tagihanku**: lihat dan bayar tagihanmu, atau cek siapa yang belum bayar ke kamu. Bisa juga lewat `/bayar`.\n"
            "• **Siapa belum bayar**: yang belum lunas, semuanya ada di sini.\n"
            "• **Rekeningku**: isi sekali aja, dipakai di semua tagihan. QRIS dipasang lewat `/qris`.")
    return {"content": teks, "view": wadah(
        tombol("Nitip", "🍱", "nitip:", Gaya.success), tombol("Aku yang beli", "🛵", "beli:", Gaya.primary),
        tombol("Tagihanku", "💵", "utang"), tombol("Siapa belum bayar", "💸", "belum"), tombol("Rekeningku", "💳", "rekening"))}


async def pasang_panel(bot) -> None:
    """Satu pesan standby di channel nitip. Yang sudah ada cukup diperbarui, kecuali perlu dipindah ke paling bawah."""
    if bot.panel_siap:
        return
    lama, saluran = bot.db.panel(), bot.saluran(bot.atur.channel_nitip)
    if saluran is None:
        raise RuntimeError(f"Channel {bot.atur.channel_nitip} tidak ketemu")
    buang = {cid: mid for cid, mid in lama.items() if cid != saluran.id}  # dari channel lain
    mid, baru = lama.get(saluran.id), bot.panel_turun or bool(buang)
    if mid and not baru:
        try:
            await bot.pesan(saluran.id, mid).edit(**isi_panel(bot))
        except discord.NotFound:
            mid = None  # dihapus orang: kirim lagi
    if baru or not mid:
        bot.db.simpan_panel(saluran.id, (await saluran.send(**isi_panel(bot), silent=True)).id)
        if mid:
            buang[saluran.id] = mid
    for cid, m in buang.items():
        try:
            await bot.pesan(cid, m).delete()
        except discord.HTTPException as e:
            log.warning("Pesan standby lama di %s tidak bisa dihapus: %s", cid, e)
        if cid != saluran.id:
            bot.db.hapus_panel(cid)
    bot.panel_siap, bot.panel_turun = True, False
    await segarkan_harian(bot, bot.hari_ini())  # bot baru nyala, mungkin versi baru: tombol di pesan hari ini ikut diperbarui


# ================= buka & tutup =================

async def buka(bot, tgl: str, saluran, manual: bool = False, otomatis: bool = False) -> bool:
    """Kirim pesan titipan. Kalau sudah ada, pesan lama diganti yang baru. False kalau sudah ada yang ditagih."""
    async with bot.kunci:
        lama = bot.db.hari(tgl)
        if otomatis and lama and (lama["message_id"] or not lama["buka"]):
            return True
        if not bot.db.buka_hari(tgl, manual):
            return False
        h = bot.db.hari(tgl)
        # nonce: kalau jawaban Discord hilang lalu bot mencoba lagi, @here tidak terkirim dua kali
        tambahan = {"nonce": f"buka-{tgl}"} if otomatis else {}
        isi = kartu_harian(bot, h)
        # Nama orang di kartu ikut memanggil orangnya kalau tidak dimatikan di sini.
        pesan = await saluran.send(view=isi["view"], files=isi["attachments"], **tambahan, allowed_mentions=discord.AllowedMentions(
            everyone=bot.atur.ping_here, users=False, roles=False))
        bot.db.simpan_pesan_harian(tgl, pesan.channel.id, pesan.id)
    if lama and lama["message_id"] and lama["message_id"] != pesan.id:
        try:
            await bot.pesan(lama["channel_id"], lama["message_id"]).delete()
        except discord.HTTPException:
            pass
    return True


async def tutup(bot, tgl: str) -> None:
    async with bot.kunci:
        ditutup = bot.db.tutup_hari(tgl)
    if ditutup:
        await segarkan_harian(bot, tgl)
    await kirim_rekap(bot, tgl)


async def kirim_rekap(bot, tgl: str) -> None:
    """
    Satu rekap per pembeli di channel, plus DM daftar belanja. Yang belum ada pembelinya dikirim terpisah.
    Pembeli yang tidak kebagian titipan dikabari lewat DM, supaya tidak menunggu daftar belanja yang tidak akan datang.
    """
    async with bot.kunci:
        h = bot.db.hari(tgl)
        if not h or h["buka"] or h["rekap_terkirim"]:
            return
        daftar = bot.db.pesanan_hari(tgl)
        if not h["message_id"]:  # tidak pernah sempat dibuka
            bot.db.tandai_rekap(tgl)
            return
        saluran = bot.saluran(bot.atur.channel_rekap)
        if saluran is None:
            raise RuntimeError(f"Channel {bot.atur.channel_rekap} tidak ketemu")
        pembeli = bot.db.semua_pembeli(tgl)
        kelompok = per_pembeli(daftar, pembeli)
        if not daftar:
            await saluran.send(f"🍽️ {tanggal_cantik(tgl)}: titipan kosong. Semoga udah pada makan.")
        for uid, isi in kelompok:
            # Ditandai per pembeli: kalau yang kedua gagal terkirim, yang pertama tidak dikirim ulang.
            kunci = f"rekap:{tgl}:{uid or 'kosong'}"
            if bot.db.ada_tanda(kunci):
                continue
            await kirim_rekap_satu(bot, saluran, tgl, uid, isi)
            bot.db.pasang_tanda(kunci)
        bot.db.tandai_rekap(tgl, list(dict.fromkeys([*(u for u, _ in kelompok if u), *(b["user_id"] for b in pembeli if b["klaim"])])))
        bot.panel_siap, bot.panel_turun = False, True  # jadwal memasangnya lagi di bawah rekap
    await susulkan_belanja(bot)


async def susulkan_belanja(bot) -> None:
    """DM daftar belanja yang belum terkirim. Dipanggil setelah rekap, dan oleh jadwal kalau bot mati sebelum sempat mengirim."""
    async with bot.kunci_dm:
        for tgl, uid in bot.db.daftar_tanda("belanja:"):
            b = bot.db.pembeli(tgl, int(uid))
            if bot.db.pesanan_hari(tgl, int(uid)):
                await kirim_belanja(bot, tgl, int(uid))
            elif b and b["klaim"]:
                menu = ", ".join("semua sisanya" if m == SISA else aman(m) for m in b["klaim"])
                await bot.kirim_dm(int(uid), content=(
                    f"Titipan {tanggal_cantik(tgl)} udah tutup. Nggak ada titipan buat kamu "
                    f"(pilihanmu: **{menu}**), jadi nggak usah beli apa-apa. Istirahat aja~"))
            bot.db.hapus_tanda(f"belanja:{tgl}:{uid}")


def sapa_pembeli(jumlah: int) -> str:
    return f"{jumlah} titipan, kamu yang beli. Pelan-pelan aja~ 🛵 Setelah beli, klik **Isi harga**."


async def kirim_rekap_satu(bot, saluran, tgl: str, uid: int | None, daftar: list[dict]) -> None:
    if uid:
        sapa = f"<@{uid}> {sapa_pembeli(len(daftar))}"
        judul, warna, view = "📋 Rekap Titipan", discord.Color.blurple(), view_pembeli(tgl, uid)
    else:
        sapa = f"⚠️ {len(daftar)} titipan belum ada yang beli. Ada yang bisa? Jangan sampai ada yang nggak makan. 🛵"
        judul, warna = "🙋 Belum ada yang beli", discord.Color.red()
        view = wadah(tombol("Aku yang beli", "🛵", f"beli:{tgl}", Gaya.primary))
    potongan = bagi(baris_pesanan(daftar))
    for no, isi in enumerate(potongan):
        akhir = no == len(potongan) - 1
        await saluran.send(sapa if no == 0 else None, **({"view": view} if akhir else {}),
                           embed=discord.Embed(title=f"{judul} — {tanggal_cantik(tgl)}", color=warna, description=isi),
                           allowed_mentions=discord.AllowedMentions(users=True))


async def kabari_tanpa_pembeli(bot, tgl: str, menit: int) -> None:
    """Menjelang tutup, di channel nitip. Yang dipanggil cuma orang yang titipannya belum ada pembelinya."""
    saluran = bot.saluran(bot.atur.channel_nitip)
    if saluran is None:
        raise RuntimeError(f"Channel {bot.atur.channel_nitip} tidak ketemu")
    kosong = [p for p in bot.db.pesanan_hari(tgl) if not p["pembeli_id"]]
    orang = list(dict.fromkeys(p["user_id"] for p in kosong))
    sebut = potong([f"<@{u}>" for u in orang], 1000).replace("\n", " ")
    saran = giliran_hari_ini(bot, tgl, kosong)
    await saluran.send(f"{sebut}\n🛵 {menit} menit lagi tutup, tapi **{len(kosong)} titipan** belum ada yang beli: {potong([hitung_menu(kosong)], 700)}\n"
                       + (f"Paling jarang beli: <@{saran}>. Bisa hari ini? " if saran else "Ada yang bisa? ") + "Jangan sampai ada yang nggak makan.",
                       allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[discord.Object(u) for u in orang]), nonce=f"pembeli-{tgl}",
                       view=wadah(tombol("Aku yang beli", "🛵", f"beli:{tgl}", Gaya.primary)))


async def kabari_kosong(bot, tgl: str) -> None:
    """Setelah tutup ada titipan yang dilepas pembelinya: umumkan, supaya tidak ada yang kelaparan."""
    kosong = [p for p in bot.db.pesanan_hari(tgl) if not p["pembeli_id"]]
    saluran = bot.saluran(bot.atur.channel_rekap)
    if kosong and saluran and not bot.db.hari(tgl)["buka"]:
        try:
            await kirim_rekap_satu(bot, saluran, tgl, None, kosong)
        except discord.HTTPException as e:
            log.error("Kabar titipan tanpa pembeli %s gagal dikirim: %s", tgl, e)


def view_pembeli(tgl: str, uid: int) -> discord.ui.View:
    return wadah(tombol("Isi harga", "🧾", f"harga:{tgl}:{uid}", Gaya.success),
                 tombol("Lepas titipan", "↩️", f"lepas:{tgl}:{uid}"))


async def kirim_belanja(bot, tgl: str, uid: int) -> bool:
    """DM daftar belanja ke pembeli. Kalau DM-nya tertutup, tombol di channel rekap tetap bisa dipakai."""
    daftar = [p for p in bot.db.pesanan_hari(tgl, uid) if not p["ditagih"]]
    if not daftar:
        return True
    potongan = bagi(daftar_belanja(daftar))
    for no, isi in enumerate(potongan):
        e = discord.Embed(title=f"🛒 Daftar belanja — {tanggal_cantik(tgl)}", color=discord.Color.green(), description=isi)
        akhir = no == len(potongan) - 1
        if akhir:
            menyusul = any("menyusul" in teks_harga(p) for p in daftar)
            e.set_footer(text=f"{len(daftar)} titipan · perkiraan {rupiah(sum(map(perkiraan, daftar)))}"
                              + (", belum termasuk yang harganya menyusul" if menyusul else ""))
        if not await bot.kirim_dm(uid, embed=e, view=view_pembeli(tgl, uid) if akhir else None, content=(
                sapa_pembeli(len(daftar)) if no == 0 else None)):
            return False
    return True


# ================= form =================

class Form(discord.ui.Modal):
    async def on_error(self, i: discord.Interaction, e: Exception):
        log.error("Form %s gagal", type(self).__name__, exc_info=e)
        await balas(i, "Ada error, coba lagi ya.")


def bagi_menu(grup: dict[str, list]) -> list[tuple[list[str], list]]:
    """Menu satu tempat -> [(kategori, isinya)]. Satu pilihan Discord maksimal 25 baris, jadi yang panjang dibagi per kategori."""
    hasil = []
    for kategori, daftar in grup.items():
        for n in range(0, len(daftar), 25):
            if not hasil or len(hasil[-1][1]) + len(daftar[n:n + 25]) > 25:
                hasil.append(([], []))
            hasil[-1][0].append(kategori)
            hasil[-1][1].extend(daftar[n:n + 25])
    return hasil


def pisah_catatan(opsi: list[dict], teks: str) -> tuple[dict[str, str], str]:
    """'Jenis sambel: Bawang; tanpa timun' -> ({'Jenis sambel': 'Bawang'}, 'tanpa timun'). Ditulis sama seperti di web."""
    pilih, sisa = {}, []
    for bagian in filter(None, teks.split("; ")):
        nama, _, nilai = bagian.partition(": ")
        if nama not in pilih and any(o["nama"] == nama and nilai in o["pilihan"] for o in opsi):
            pilih[nama] = nilai
        else:
            sisa.append(bagian)
    return pilih, "; ".join(sisa)


def satukan_catatan(per_tempat: dict[str, str]) -> str:
    """Satu kolom catatan untuk beberapa tempat. Kalau isinya beda, tiap bagian diawali nama tempatnya."""
    if len(set(per_tempat.values())) == 1:
        return next(iter(per_tempat.values()))
    return "; ".join(f"{t}: {c}" for t, c in per_tempat.items() if c)


def bagi_catatan(tempat: list[str], teks: str) -> dict[str, str]:
    """Kebalikan satukan_catatan(). Nama tempat boleh disingkat ('Bunkan: pedas'). Yang tanpa nama tempat berlaku untuk semuanya."""
    hasil, untuk = {t: [] for t in tempat}, tempat
    for bagian in filter(None, map(str.strip, teks.split(";"))):
        depan, titik_dua, sisa = bagian.partition(":")
        kata = set(depan.lower().split())
        cocok = [t for t in tempat if t.lower() == depan.strip().lower()] or [
            t for t in tempat if kata and len(depan.strip()) > 3 and kata <= set(t.lower().split())]
        if titik_dua and len(cocok) == 1:
            untuk, bagian = cocok, sisa.strip()
        for t in untuk if bagian else ():
            hasil[t].append(bagian)
    return {t: "; ".join(x) for t, x in hasil.items()}


def berlaku(opsi: dict, nama: list[str]) -> bool:
    """Pilihan seperti jenis sambel kadang hanya untuk menu tertentu."""
    return not opsi["hanya"] or any(h.lower() in n.lower() for h in opsi["hanya"] for n in nama)


def susun_form(bot, tempat: list[str]) -> list[tuple] | None:
    """
    Kolom popup untuk tempat-tempat ini, selain catatan: ("menu", tempat, kategori, isinya), ("opsi", tempat, pilihan),
    atau ("ketik", tempat). None kalau tidak muat, karena popup Discord maksimal 5 kolom.
    """
    def kolom(pisah: bool, opsi: bool) -> list[tuple]:
        hasil = []
        for t in tempat:
            grup = bot.atur.katalog.get(t, {})
            sendiri = pisah and len(grup) == 2 and all(len(x) <= 25 for x in grup.values())
            bagian = [([k], x) for k, x in grup.items()] if sendiri else bagi_menu(grup)
            hasil += [("menu", t, *b) for b in bagian] or [("ketik", t)]
            hasil += [("opsi", t, o) for o in bot.atur.pilihan.get(t, [])] if opsi else []
        return hasil
    muat = next((k for k in (kolom(True, True), kolom(False, True)) if len(k) <= 4), None)
    return muat or (kolom(False, False)[:3] if len(tempat) == 1 else None)


class FormNitip(Form):
    """
    Popup pesan: menu dan pilihannya (misalnya jenis sambel) dari satu tempat, atau beberapa tempat sekaligus kalau muat.
    Isi popup Discord tidak bisa berubah setelah terbuka, jadi tempatnya sudah pasti sebelum ini.
    sisakan = tempat lain yang pesanannya tidak diganti. ganti = jawabannya menggantikan pesan pilihan tempat.
    """

    def __init__(self, bot, tgl: str, tempat: list[str], lama: list[dict], link: str | None,
                 sisakan: list[str] = (), ganti: bool = False):
        super().__init__(title=f"🍱 {' + '.join(tempat)}"[:45])
        ui = discord.ui
        self.tgl, self.tempat, self.sisakan, self.ganti = tgl, tempat, sisakan, ganti
        susunan, banyak = susun_form(bot, tempat), len(tempat) > 1
        self.harga = {t: {n: h for k in susunan if k[0] == "menu" and k[1] == t for n, h in k[3]} for t in tempat}
        punya = {p["menu"]: p for p in lama if p["menu"] in tempat}
        self.lama = {t: {x["nama"]: x for x in punya[t]["item"]} if t in punya else {} for t in tempat}
        hilang = [p for p in lama if p["menu"] not in tempat and p["menu"] not in sisakan]
        menu = [k for k in susunan if k[0] == "menu"]

        if len(susunan) < 4:
            atas = []
            if lama:
                atas.append(f"Titipanmu sekarang: **{aman(isi_semua(lama))}**" + (", nanti diganti yang ini." if hilang else ""))
            if link and menu:
                atas.append(f"Mau lebih dari 1 porsi? Atur jumlahnya setelah ini, atau [buka menu lengkap]({link}).")
            if atas:
                self.add_item(ui.TextDisplay("\n".join(atas)))

        self.pilih, self.opsi, self.ketik, catatan = [], [], {}, dict.fromkeys(tempat, "")
        dipilih = {}
        for t, p in punya.items():
            dipilih[t], sisa = pisah_catatan(bot.atur.pilihan.get(t, []) if any(k[0] == "opsi" for k in susunan) else [], p["catatan"])
            # Yang dulu diketik ikut ke catatan kalau tidak ada kolomnya, supaya tetap bisa diubah.
            catatan[t] = "; ".join(filter(None, [sisa, p["detail"] if self.harga[t] else ""]))
        for jenis, t, *isi in susunan:
            if jenis == "menu":
                kategori, daftar = isi
                satu = len(menu) == 1 and not banyak
                s = ui.Select(placeholder="Pilih menunya…", required=satu, max_values=len(daftar), options=[
                    discord.SelectOption(label=n, value=n, default=n in self.lama[t] or satu and len(daftar) == 1, description=rupiah(h) + (
                        f" · {self.lama[t][n]['qty']} porsi" if self.lama[t].get(n, {}).get("qty", 1) > 1 else ""))
                    for n, h in daftar])
                self.pilih.append((t, s))
                utuh = sum(k[1] == t for k in menu) == 1
                nama = "Pilih menunya" if satu else t if utuh else ", ".join(kategori)
                self.add_item(ui.Label(text=nama[:45], component=s, description="Boleh pilih lebih dari satu." if len(daftar) > 1 else None))
            elif jenis == "opsi":
                o = isi[0]
                s = ui.Select(placeholder="Pilih…", required=False, options=[
                    discord.SelectOption(label=x, value=x, default=dipilih.get(t, {}).get(o["nama"]) == x) for x in o["pilihan"][:25]])
                self.opsi.append((t, o, s))
                dobel = sum(k[0] == "opsi" and k[2]["nama"] == o["nama"] for k in susunan) > 1
                self.add_item(ui.Label(text=(f"{o['nama']} ({t})" if dobel else o["nama"])[:45], component=s, description=(
                    f"Khusus menu {' dan '.join(o['hanya'])}."[:100] if o["hanya"] else None)))
            else:
                s = self.ketik[t] = ui.TextInput(required=t == "Lain-lain" and not banyak, max_length=200, placeholder="contoh: siomay depan kantor, 1 porsi",
                                                 default=punya[t]["detail"] or None if t in punya else None)
                self.add_item(ui.Label(text=f"{t}: mau nitip apa?"[-45:] if banyak else "Mau nitip apa?", component=s))
        maks = 1000 if banyak else 250
        self.catatan = ui.TextInput(required=False, max_length=maks, default=rapi(satukan_catatan(catatan), maks) or None, placeholder=(
            f"Beda tiap tempat? {tempat[0][:25]}: pedas; {tempat[1][:25]}: tanpa es" if banyak else "contoh: pedas, tanpa sayur"))
        self.add_item(ui.Label(text="Catatan (opsional)", component=self.catatan, description=(
            f"Titipanmu di {', '.join(p['menu'] for p in hilang)} nanti diganti yang ini."[:100] if hilang and len(susunan) == 4 else None)))

    async def on_submit(self, i: discord.Interaction):
        semua, catatan = [], rapi(self.catatan.value, 1000)
        catatan = bagi_catatan(self.tempat, catatan) if len(self.tempat) > 1 else {self.tempat[0]: catatan}
        for t in self.tempat:
            nama = [n for x, s in self.pilih if x == t for n in s.values]
            detail = rapi(self.ketik[t].value, 200) if t in self.ketik else ""
            if not nama and not detail and (self.harga[t] or len(self.tempat) > 1):
                continue
            opsi = [f"{o['nama']}: {s.values[0]}" for x, o, s in self.opsi if x == t and s.values and berlaku(o, nama)]
            semua.append({"menu": t, "detail": detail, "catatan": rapi("; ".join(filter(None, [*opsi, catatan[t]])), 250), "item": [
                {"nama": n, "qty": self.lama[t].get(n, {}).get("qty", 1), "harga": self.harga[t][n]} for n in nama]
                + [x for n, x in self.lama[t].items() if n not in self.harga[t]]})  # yang tidak muat di popup tidak ikut hilang
        if not semua:
            return await balas(i, "Pilih minimal satu menu dulu ya." + (
                " Kalau tidak ada di daftar, pakai **Lain-lain**." if "Lain-lain" in tempat_boleh(i.client, self.tgl)[0] else ""))
        await simpan_form(i, self.tgl, semua, self.sisakan, self.ganti)


def semua_item(milik: list[dict]) -> list[tuple[str, dict]]:
    return [(p["menu"], x) for p in milik for x in p["item"]]


def tombol_porsi(tgl: str, milik: list[dict]) -> list[discord.ui.Button]:
    """Satu popup muat 5 menu, jadi pesanan yang panjang dapat beberapa tombol."""
    n = len(semua_item(milik))
    return [tombol("Atur jumlah" + (f" ({a + 1}-{min(a + 5, n)})" if n > 5 else ""), "🔢", f"porsi:{tgl}:{a}") for a in range(0, min(n, 20), 5)]


def isi_tercatat(bot, tgl: str, uid: int, awalan: str) -> tuple[str, discord.ui.View | None]:
    """Pesanannya sekarang, dengan tombol jumlah porsi."""
    milik, penuh = bot.db.pesanan_orang(tgl, uid), {p["id"] for p in bot.db.penuh(tgl)}
    teks = awalan + "".join(
        f"\n> {aman(isi_pesanan(p))} · {teks_harga(p)}" + (f"\n> Catatan: {aman(p['catatan'])}" if p["catatan"] else "")
        + (f"\n> ⚠️ {alasan_penuh(bot, p)}" if p["id"] in penuh else "") for p in milik)
    if any(p["id"] in penuh for p in milik):
        teks += "\nKurangin pesanannya, atau tunggu ada yang bisa beliin. Nanti kukabarin~"
    isi, link = tombol_porsi(tgl, milik), bot.link_web(uid, tgl)
    if isi and link:
        isi.append(discord.ui.Button(label="Buka di web", emoji="🌐", url=link))
    return teks, wadah(*isi) if isi else None


class FormPorsi(Form):
    def __init__(self, tgl: str, milik: list[dict], mulai: int):
        super().__init__(title="🔢 Mau berapa porsi?")
        self.tgl, self.kolom = tgl, []
        for menu, x in semua_item(milik)[mulai:mulai + 5]:
            s = discord.ui.Select(options=[discord.SelectOption(label=f"{n} porsi", value=str(n), description=rupiah(n * x["harga"]),
                                                                default=n == x["qty"]) for n in range(1, MAKS_PORSI + 1)])
            self.kolom.append((menu, x["nama"], s))
            self.add_item(discord.ui.Label(text=x["nama"][:45], component=s, description=menu if len(milik) > 1 else None))

    async def on_submit(self, i: discord.Interaction):
        bot, uid = i.client, i.user.id
        if not bot.db.ubah_jumlah(self.tgl, uid, {(m, n): int(s.values[0]) for m, n, s in self.kolom if s.values}):
            return await i.response.edit_message(content=SUDAH_TUTUP, view=None)
        teks, view = isi_tercatat(bot, self.tgl, uid, "Oke, jumlahnya kuubah~")
        await i.response.edit_message(content=teks, view=view)
        await titipan_berubah(bot, self.tgl, uid)


async def aksi_porsi(i: discord.Interaction, isi: str):
    """isi = tanggal:urutan menu pertama di popupnya."""
    bot, (tgl, _, mulai) = i.client, isi.partition(":")
    milik, h = bot.db.pesanan_orang(tgl, i.user.id), bot.db.hari(tgl)
    if not h or not h["buka"]:
        return await i.response.edit_message(content=SUDAH_TUTUP, view=None)
    if len(semua_item(milik)) <= int(mulai):  # pesanannya sudah diubah atau dibatalkan
        teks, view = isi_tempat(bot, tgl, i.user.id)
        return await i.response.edit_message(content=teks, view=view)
    await i.response.send_modal(FormPorsi(tgl, milik, int(mulai)))


async def simpan_form(i, tgl: str, semua: list[dict], sisakan: list[str], ganti: bool):
    bot, uid = i.client, i.user.id
    bot.db.catat_nama(uid, i.user.display_name)
    lama = bot.db.pesanan_orang(tgl, uid)
    if any(isi["menu"] == "Lain-lain" and not isi["detail"] for isi in semua):
        return await balas(i, "Kalau pilih **Lain-lain**, tulis dulu mau nitip apa ya ✍️")
    boleh, _ = tempat_boleh(bot, tgl)
    if any(isi["menu"] not in boleh for isi in semua):  # pembelinya ganti tempat selagi popup ini terbuka
        return await balas(i, f"{belinya_di(boleh)} Klik **Nitip** lagi ya, yang tadi belum kucatat.")
    if not bot.db.simpan_pesanan(tgl, uid, semua, bot.sekarang().isoformat(), sisakan):
        return await balas(i, SUDAH_TUTUP)
    teks, view = isi_tercatat(bot, tgl, uid, f"Hm. {'Kuubah' if lama else 'Kucatat'}~ Nanti makannya jangan ditunda.")
    if ganti:
        await i.response.edit_message(content=teks, view=view)
    else:
        await balas(i, teks, view)
    await titipan_berubah(bot, tgl, uid)


class FormRekening(Form):
    """Diisi sekali, dipakai di semua tagihan. Kalau lanjut_tgl ada, setelah ini lanjut jadi pembeli."""

    def __init__(self, lama: dict | None, lanjut_tgl: str | None = None):
        super().__init__(title="💳 Rekening buat ditransfer")
        self.lanjut_tgl = lanjut_tgl
        lama = lama or {}
        self.bank = discord.ui.TextInput(
            label="Bank / e-wallet (atau ketik: Tunai)", max_length=30, required=bool(lanjut_tgl),
            default=lama.get("bank"), placeholder="contoh: BCA, DANA, GoPay" if lanjut_tgl else "kosongkan semua untuk menghapus")
        self.nomor = discord.ui.TextInput(label="Nomor rekening / HP", max_length=30, required=False,
                                          default=lama.get("nomor"), placeholder="kosongkan kalau tunai saja")
        self.pemilik = discord.ui.TextInput(label="Atas nama", max_length=60, required=False, default=lama.get("pemilik"))
        for x in (self.bank, self.nomor, self.pemilik):
            self.add_item(x)

    async def on_submit(self, i: discord.Interaction):
        await simpan_rekening(i, self.bank.value, self.nomor.value, self.pemilik.value, self.lanjut_tgl)


async def aksi_rekening(i: discord.Interaction, _=None):
    """Tombol Rekeningku dan perintah /rekening."""
    await i.response.send_modal(FormRekening(i.client.db.orang(i.user.id)))


async def simpan_rekening(i, bank: str, nomor: str, pemilik: str, lanjut_tgl: str | None = None):
    bot = i.client
    bank, nomor, pemilik = rapi(bank, 30), rapi(nomor, 30), rapi(pemilik, 60)
    if nomor and not all(c in "0123456789 -+" for c in nomor):
        return await balas(i, "Nomornya hanya boleh angka, spasi, dan tanda -. Coba isi lagi ya.")
    if bank and not nomor and bank.lower() not in ("tunai", "cash"):
        return await balas(i, f"Nomor {aman(bank)}-nya belum diisi. Kalau hanya terima tunai, isi bank dengan **Tunai**.")
    if nomor and not bank:
        return await balas(i, "Bank / e-wallet-nya belum diisi.")
    bot.db.catat_nama(i.user.id, i.user.display_name)
    bot.db.simpan_rekening(i.user.id, bank, nomor, pemilik)
    if not bank:
        await balas(i, "Rekening kamu sudah dihapus 🗑️")
        return await bot.rekening_berubah(i.user.id)
    if lanjut_tgl:
        await balas(i, "Rekening disimpan ✅ Punya QRIS? Pasang lewat `/qris`.")
        await tawarkan(i, lanjut_tgl)
    else:
        await balas(i, f"Rekening disimpan ✅ Punya QRIS? Pasang lewat `/qris`.\n> {teks_rekening(bot.db.orang(i.user.id))}")
    await bot.rekening_berubah(i.user.id)


def teks_rekening(o: dict | None, qris: str = "**QRIS**") -> str:
    """qris: cara menyebut QRIS-nya, tergantung gambarnya ikut dikirim atau tidak."""
    cara = []
    if o and o["bank"]:
        cara.append(f"**{aman(o['bank'])}** `{o['nomor']}`" + (f" a/n {aman(o['pemilik'])}" if o["pemilik"] else "")
                    if o["nomor"] else "tunai langsung ke orangnya")
    if o and o["qris"]:
        cara.append(qris)
    return " atau ".join(cara) or "_rekening belum diisi, tanya langsung ke orangnya_"


# ================= klik tombol =================

def semua_tempat(bot) -> list[tuple[str, str]]:
    return [*bot.atur.menu, ("✏️", "Lain-lain")]


def tempat_boleh(bot, tgl: str) -> tuple[list[str], bool]:
    """
    (tempat yang bisa dititipi, dibatasi atau tidak). Begitu ada yang beli, cukup tempat yang mereka pilih, supaya mereka
    tidak perlu ke mana-mana lagi. Belum ada yang beli, atau ada yang mengambil semua sisanya: semua tempat.
    """
    semua, klaim = [n for _, n in semua_tempat(bot)], bot.db.klaim(tgl)
    boleh = [n for n in semua if n in klaim]
    return (boleh, True) if boleh and SISA not in klaim else (semua, False)


def belinya_di(boleh: list[str]) -> str:
    return f"Hari ini belinya di **{aman(', '.join(boleh))}**."


def sekaligus(bot, boleh: list[str], batas: bool) -> bool:
    """Semua tempat hari ini muat di satu popup, jadi tidak perlu memilih tempat dulu."""
    return batas and (len(boleh) == 1 or susun_form(bot, boleh) is not None)


def form_nitip(bot, tgl: str, uid: int, menu: str, ganti: bool = False) -> FormNitip:
    boleh, batas = tempat_boleh(bot, tgl)
    tempat = boleh if sekaligus(bot, boleh, batas) else [menu]
    return FormNitip(bot, tgl, tempat, bot.db.pesanan_orang(tgl, uid), bot.link_web(uid, tgl),
                     [t for t in boleh if t not in tempat] if batas else [], ganti)


def isi_tempat(bot, tgl: str, uid: int) -> tuple[str, discord.ui.View]:
    """Titipannya sekarang, dan pilihan tempat kalau tempatnya masih perlu dipilih."""
    milik, (boleh, batas) = bot.db.pesanan_orang(tgl, uid), tempat_boleh(bot, tgl)
    langsung, isi = sekaligus(bot, boleh, batas), []
    if not langsung:
        isi.append(pilihan("Pilih tempat lain…" if milik else "Pilih tempatnya…", f"tempat:{tgl}", [
            discord.SelectOption(label=nama, value=nama, emoji=emoji, description="Ketik sendiri" if nama == "Lain-lain"
                                 else ringkas_harga(bot.atur.katalog.get(nama, {}))) for emoji, nama in semua_tempat(bot) if nama in boleh]))
    ket = f"{belinya_di(boleh)}{' Boleh pesan dari semuanya, pilih satu-satu.' if not langsung else ''}\n" if batas else ""
    if not milik:
        if not langsung and (lalu := pesanan_lalu(bot, tgl, uid)) and lalu["semua"]:
            isi.append(tombol(f"Kayak {lalu['kapan']}", "🔁", f"ulang:{tgl}:sini"))
        return f"🍱 **Mau makan apa?** {ket or 'Pilih tempatnya, nanti menunya muncul.'}".strip(), wadah(*isi)
    bisa = [p["menu"] for p in milik if p["menu"] in boleh]
    if langsung:
        isi.append(tombol("Ubah menunya" if bisa else "Ganti menunya", "✏️", f"tempat:{tgl}:{boleh[0]}", Gaya.success))
    else:
        isi += [tombol("Ubah menunya" if len(bisa) == 1 else f"Ubah {m}", "✏️", f"tempat:{tgl}:{m}", Gaya.success) for m in bisa[:6]]
    isi += tombol_porsi(tgl, milik)
    if len(milik) > 1:
        isi += [tombol(f"Batal {p['menu']}", "🗑️", f"batal:{tgl}:{p['menu']}") for p in milik[:6]]
    isi.append(tombol("Batal semua" if len(milik) > 1 else "Batal nitip", "🗑️", f"batal:{tgl}"))
    penuh = {p["id"] for p in bot.db.penuh(tgl)}
    return ket + "\n".join(f"Titipanmu sekarang: **{aman(isi_pesanan(p))}** · {teks_harga(p)}"
                           + (f"\n⚠️ {alasan_penuh(bot, p)}" if p["id"] in penuh else
                              "" if p["menu"] in boleh or p["pembeli_id"] else "\n⚠️ Yang ini belum ada yang beli. Ganti atau batalin ya.")
                           for p in milik), wadah(*isi)


async def aksi_nitip(i: discord.Interaction, isi: str):
    """isi = tanggal (tombol Nitip), tanggal:tempat (tombol Pesen), atau kosong = hari ini (pesan standby)."""
    bot, (tgl, _, menu) = i.client, isi.partition(":")
    tgl = tgl or bot.hari_ini()
    h = bot.db.hari(tgl)
    if not h:
        return await balas(i, belum_buka(bot))
    if not h["buka"]:
        return await balas(i, SUDAH_TUTUP)
    bot.db.catat_nama(i.user.id, i.user.display_name)
    boleh, batas = tempat_boleh(bot, tgl)
    if menu in boleh or sekaligus(bot, boleh, batas) and not bot.db.pesanan(tgl, i.user.id):
        return await i.response.send_modal(form_nitip(bot, tgl, i.user.id, menu))
    await balas(i, *isi_tempat(bot, tgl, i.user.id))


def pesanan_lalu(bot, tgl: str, uid: int) -> dict | None:
    """
    Pesanan terakhir orang ini, disesuaikan dengan hari ini: harga sekarang, dan hanya tempat yang bisa dititipi.
    {kapan, semua: [siap disimpan], asli: [pesanan lama], hilang: [menu yang sudah tidak ada]}. None kalau belum pernah nitip.
    """
    asli, boleh = bot.db.pesanan_terakhir(tgl, uid), tempat_boleh(bot, tgl)[0]
    if not asli:
        return None
    lama, semua, hilang = asli[0]["tgl"], [], []
    for p in asli:
        if p["menu"] not in boleh:
            continue
        harga = {n: h for grup in bot.atur.katalog.get(p["menu"], {}).values() for n, h in grup}
        item = [{"nama": x["nama"], "qty": x["qty"], "harga": harga[x["nama"]]} for x in p["item"] if x["nama"] in harga]
        hilang += [x["nama"] for x in p["item"] if x["nama"] not in harga]
        if item or p["detail"] or not harga and not p["item"]:
            semua.append({k: p[k] for k in ("menu", "detail", "resto", "catatan")} | {"item": item})
    kemarin = date.fromisoformat(tgl) - date.fromisoformat(lama) == timedelta(days=1)
    return {"kapan": "kemarin" if kemarin else tanggal_cantik(lama), "semua": semua, "asli": asli, "hilang": hilang}


def alasan_ulang(bot, tgl: str, lalu: dict | None) -> str:
    """Kenapa pesanan terakhirnya tidak bisa diulang."""
    if not lalu:
        return "Kamu belum pernah nitip, jadi belum ada yang bisa kuulang."
    boleh, batas = tempat_boleh(bot, tgl)
    ada = [n for _, n in semua_tempat(bot)]
    if not any(p["menu"] in ada for p in lalu["asli"]):
        kenapa = "Tempatnya udah nggak ada di daftar."
    elif batas and not any(p["menu"] in boleh for p in lalu["asli"]):
        kenapa = f"Hari ini belinya di {', '.join(boleh)}."
    else:
        kenapa = "Menunya udah nggak ada di daftar."
    return f"Pesananmu {lalu['kapan']}: {isi_semua(lalu['asli'])}. {kenapa}"


async def aksi_ulang(i: discord.Interaction, isi: str):
    """Kayak kemarin: pesanan terakhir langsung dicatat. isi = tanggal, atau tanggal:sini kalau jawabannya menggantikan pesannya."""
    bot, uid, (tgl, _, sini) = i.client, i.user.id, isi.partition(":")

    async def jawab(teks, view=None):
        await (i.response.edit_message(content=teks, view=view) if sini else balas(i, teks, view))
    h = bot.db.hari(tgl)
    if not h or not h["buka"]:
        return await jawab(SUDAH_TUTUP)
    if bot.db.pesanan(tgl, uid):  # klik dobel, atau sudah nitip yang lain
        return await jawab(*isi_tempat(bot, tgl, uid))
    lalu = pesanan_lalu(bot, tgl, uid)
    if not lalu or not lalu["semua"]:
        return await jawab(aman(alasan_ulang(bot, tgl, lalu)) + "\nKlik **Nitip** buat pilih yang lain ya.")
    bot.db.catat_nama(uid, i.user.display_name)
    if not bot.db.simpan_pesanan(tgl, uid, lalu["semua"], bot.sekarang().isoformat()):
        return await jawab(SUDAH_TUTUP)
    kurang = f"\n⚠️ Udah nggak ada di daftar, jadi nggak ikut: {aman(', '.join(lalu['hilang']))}" if lalu["hilang"] else ""
    if luar := [p["menu"] for p in lalu["asli"] if p["menu"] not in tempat_boleh(bot, tgl)[0]]:
        kurang += f"\n⚠️ Hari ini nggak ada yang ke {aman(', '.join(luar))}, jadi yang itu nggak ikut."
    teks, view = isi_tercatat(bot, tgl, uid, f"Kucatat, kayak {lalu['kapan']}~{kurang}")
    await jawab(teks, wadah(*(view.children if view else []), tombol("Batal nitip", "🗑️", f"batal:{tgl}")))
    await titipan_berubah(bot, tgl, uid)


async def aksi_giliran(i: discord.Interaction):
    """Perintah /giliran."""
    daftar = giliran(i.client, i.client.hari_ini())
    if not daftar:
        return await balas(i, "Belum ada yang pernah beliin orang lain, jadi belum ada gilirannya.")
    await balas(i, f"🛵 **Giliran beli** ({HARI_GILIRAN} hari terakhir)\n" + potong(
        [f"{no}. <@{g['user_id']}> · beli **{g['beli']}x**, nitip {g['nitip']}x" for no, g in enumerate(daftar, 1)], 1700)
        + "\n-# Paling atas yang paling jarang beli. Cuma saran, siapa aja boleh beli.")


async def aksi_tempat(i: discord.Interaction, isi: str):
    """Tempatnya sudah dipilih: isi = tanggal (dari daftar) atau tanggal:tempat (tombol Ubah menunya)."""
    bot, uid, (tgl, _, menu) = i.client, i.user.id, isi.partition(":")
    dari_daftar, h = not menu, bot.db.hari(tgl)
    if dari_daftar:
        menu = i.data["values"][0]
    if not h or not h["buka"]:
        return await i.response.edit_message(content=SUDAH_TUTUP, view=None)
    teks, view = isi_tempat(bot, tgl, uid)
    if menu not in tempat_boleh(bot, tgl)[0]:  # menu.txt sudah diganti, atau pembelinya ganti tempat
        if not view.children:
            return await i.response.send_modal(form_nitip(bot, tgl, uid, menu, ganti=True))
        return await i.response.edit_message(content=teks, view=view)
    await i.response.send_modal(form_nitip(bot, tgl, uid, menu, ganti=True))
    if dari_daftar and view.children:  # kosongkan lagi pilihannya, supaya tempat yang sama bisa dipilih ulang kalau popupnya ditutup
        with contextlib.suppress(discord.HTTPException):
            await i.edit_original_response(view=view)


async def aksi_batal(i: discord.Interaction, isi: str):
    """isi = tanggal (semuanya), atau tanggal:tempat."""
    bot, (tgl, _, menu) = i.client, isi.partition(":")
    if not bot.db.hapus_pesanan(tgl, i.user.id, menu or None):
        return await i.response.edit_message(
            content="Tidak ada yang dibatalkan. Titipannya sudah ditutup, atau memang sudah tidak ada.", view=None)
    if bot.db.pesanan(tgl, i.user.id):
        teks, view = isi_tempat(bot, tgl, i.user.id)
        await i.response.edit_message(content=f"Oke, yang {aman(menu)} kubatalin.\n{teks}", view=view)
    else:
        await i.response.edit_message(content="Oke, titipanmu kubatalin. Jangan lupa makan ya~ 🗑️", view=None)
    await titipan_berubah(bot, tgl, i.user.id)


def di_luar(bot, tgl: str) -> list[dict]:
    """Titipan yang masuk sebelum pembelinya menentukan tempat, dan tempatnya ternyata tidak dipilih siapa pun."""
    boleh, batas = tempat_boleh(bot, tgl)
    return [p for p in bot.db.pesanan_hari(tgl) if batas and p["menu"] not in boleh and not p["pembeli_id"]]


async def kabari_di_luar(bot, tgl: str) -> None:
    """DM sekali per titipan. Pesanannya tidak dihapus."""
    boleh = tempat_boleh(bot, tgl)[0]
    for p in bot.db.pesanan_hari(tgl):
        if p["pembeli_id"]:  # sudah ada yang beli. Kalau nanti dilepas lagi, orangnya perlu dikabari lagi
            bot.db.hapus_tanda(f"luar:{tgl}:{p['user_id']}:{p['menu']}")
    for p in di_luar(bot, tgl):
        if bot.db.pasang_tanda(f"luar:{tgl}:{p['user_id']}:{p['menu']}"):
            await bot.kirim_dm(p["user_id"], content=(
                f"{belinya_di(boleh)} Titipanmu, **{aman(isi_pesanan(p))}**, jadi belum ada yang beli.\n"
                "Klik **Nitip / Ubah** di channel buat ganti menu atau batalin. Kalau mau nunggu pembeli lain, biarin aja~"))


# ================= jadi pembeli =================

def isi_tawaran(bot, tgl: str, uid: int) -> tuple[str, discord.ui.View | None]:
    """Pilihan 'mau beliin yang mana'. Satu hari boleh ada beberapa pembeli."""
    h, daftar = bot.db.hari(tgl), bot.db.pesanan_hari(tgl)
    aku, klaim = bot.db.pembeli(tgl, uid), bot.db.klaim(tgl)
    milikku = [p for p in daftar if p["pembeli_id"] == uid]
    isi, opsi = [], []
    if h["buka"]:
        # Boleh memilih menu yang belum ada titipannya: yang nitip belakangan otomatis ikut.
        jumlah = Counter(p["menu"] for p in daftar)
        if klaim.get(SISA, uid) == uid:
            opsi.append(discord.SelectOption(label="Semua yang tidak diambil orang lain", value=SISA, emoji="🧺",
                                             default=SISA in klaim, description="Termasuk yang nitip belakangan"))
        opsi += [discord.SelectOption(label=f"{nama}" + (f" ({jumlah[nama]} titipan)" if jumlah[nama] else ""),
                                      value=f"m:{nama}", emoji=emoji, default=nama in klaim)
                 for emoji, nama in sorted([*bot.atur.menu, ("✏️", "Lain-lain")], key=lambda m: -jumlah[m[1]])
                 if klaim.get(nama, uid) == uid]
        teks = "🛵 **Kamu mau beliin yang mana?** Boleh pilih beberapa.\nYang nitip cuma bisa pesan dari tempat yang kamu pilih, jadi kamu nggak perlu ke mana-mana lagi."
    else:
        kosong = [p for p in daftar if not p["pembeli_id"]]
        jumlah = Counter(p["menu"] for p in kosong)
        if kosong:
            opsi.append(discord.SelectOption(label=f"Semua yang belum ada pembelinya ({len(kosong)})", value=SISA, emoji="🧺"))
            if len(jumlah) > 1:
                opsi += [discord.SelectOption(label=f"{m} ({n} titipan)", value=f"m:{m}", emoji="🍽️")
                         for m, n in jumlah.most_common(24)]
            teks = "🛵 **Titipan ini belum ada yang beli.** Ambil per menu, atau pilih orangnya."
        else:
            teks = "Semua titipan udah ada yang beli 👍 Kamu santai aja~"
            if not milikku:
                teks += "\nMau bantu? Minta salah satu pembeli klik **Lepas titipan**, lalu ambil di sini."
    if aku and h["buka"]:
        del opsi[24:]
        opsi.append(discord.SelectOption(label="Batal, bukan aku yang beli", value="batal", emoji="❌"))
    if opsi:
        isi.append(pilihan("Pilih yang mau dibeliin…", f"ambil:{tgl}", opsi, 25))
    if not h["buka"] and kosong:
        isi.append(pilihan("…atau pilih per orang", f"orang:{tgl}", opsi_orang(kosong), 25))
    if milikku:
        teks += f"\nSekarang kamu pegang **{len(milikku)} titipan**: {hitung_menu(milikku)}"
    if h["buka"] or kosong:
        batas = (bot.db.orang(uid) or {}).get("batas")
        teks += "\n💰 Batas belanja: " + (f"**{rupiah(batas)}**" if batas is not None else
                                         "_belum dipasang_. Pasang dulu kalau uangmu pas-pasan.")
        isi.append(tombol("Batas belanja", "💰", f"batas:{tgl}"))
    if aku and not h["buka"]:
        isi += list(view_pembeli(tgl, uid).children)
    return teks, wadah(*isi) if isi else None


def opsi_orang(daftar: list[dict]) -> list[discord.SelectOption]:
    """Satu baris per orang, walaupun pesanannya dari beberapa tempat."""
    grup: dict[int, list] = {}
    for p in daftar:
        grup.setdefault(p["user_id"], []).append(p)
    return [discord.SelectOption(label=g[0]["nama"][:100], value=str(u), description=isi_semua(g)[:100]) for u, g in list(grup.items())[:25]]


async def tawarkan(i: discord.Interaction, tgl: str, awalan: str = ""):
    teks, view = isi_tawaran(i.client, tgl, i.user.id)
    await balas(i, awalan + teks, view)


async def aksi_beli(i: discord.Interaction, tgl: str):
    bot = i.client
    tgl = tgl or bot.hari_ini()
    if not bot.db.hari(tgl):
        return await balas(i, belum_buka(bot))
    o = bot.db.orang(i.user.id)
    if not o or not (o["bank"] or o["qris"]):
        return await i.response.send_modal(FormRekening(o, tgl))
    await tawarkan(i, tgl, f"Nanti orang bayar ke {teks_rekening(o)} (ganti lewat `/rekening` atau `/qris`).\n\n")


class FormBatas(Form):
    def __init__(self, tgl: str, batas: int | None):
        super().__init__(title="💰 Batas belanja")
        self.tgl = tgl
        self.batas = discord.ui.TextInput(required=False, max_length=20, placeholder="contoh: 150k", default=f"{batas:,}".replace(",", ".") if batas else None)
        self.add_item(discord.ui.Label(text="Maksimal total titipan yang kamu beliin", component=self.batas,
                                       description="Termasuk makananmu. Kosongkan kalau nggak pakai batas."))

    async def on_submit(self, i: discord.Interaction):
        bot, uid, tgl, teks = i.client, i.user.id, self.tgl, self.batas.value.strip()
        batas = baca_harga(teks) if teks else None
        if teks and not batas:
            return await balas(i, "Angkanya belum kebaca. Tulis kayak `150k` atau `150.000`, atau kosongkan kalau nggak pakai batas.")
        bot.db.catat_nama(uid, i.user.display_name)
        bot.db.atur_batas(tgl, uid, batas)
        catatan = f"💰 Batas belanjamu sekarang **{rupiah(batas)}**. Kepakai terus sampai kamu ganti.\n" if batas else "💰 Oke, sekarang tanpa batas belanja.\n"
        if bot.db.hari(tgl)["buka"] and bot.db.pembeli(tgl, uid):
            return await setelah_ambil(i, tgl, catatan)
        teks, view = isi_tawaran(bot, tgl, uid)
        await i.response.edit_message(content=f"{catatan}\n{teks}", view=view)


async def aksi_batas(i: discord.Interaction, tgl: str):
    await i.response.send_modal(FormBatas(tgl, (i.client.db.orang(i.user.id) or {}).get("batas")))


def tidak_muat(jumlah: int) -> str:
    return f"⚠️ **{jumlah} titipan nggak muat** di batas belanjamu, jadi belum ada yang beli."


async def setelah_ambil(i: discord.Interaction, tgl: str, catatan: str = ""):
    """Balasan setelah mengambil titipan, lalu segarkan tampilan dan kirim daftar belanja kalau sudah tutup."""
    bot, uid = i.client, i.user.id
    h, aku = bot.db.hari(tgl), bot.db.pembeli(tgl, uid)
    if not aku:
        await i.response.edit_message(content=(catatan + "Kamu belum mengambil titipan apa-apa.").strip(), view=None)
        await titipan_berubah(bot, tgl, uid)
        return await kabari_di_luar(bot, tgl) if h["buka"] else None
    milikku = bot.db.pesanan_hari(tgl, uid)
    menu = ", ".join("semua sisanya" if m == SISA else aman(m) for m in aku["klaim"]) if h["buka"] else hitung_menu(milikku)
    teks = f"{catatan}✅ **Kucatat~** Kamu beliin **{menu}**.\n"
    if milikku:
        teks += f"Titipan yang kamu pegang sekarang: **{len(milikku)}**.\n"
    else:
        teks += "Belum ada yang nitip menu itu, jadi kamu belum pegang titipan apa-apa.\n"
    if h["buka"]:
        teks += "Kalau ada yang nitip menu itu nanti, otomatis masuk ke kamu. Daftar belanjanya dikirim ke DM waktu titipan ditutup.\n"
        if luar := di_luar(bot, tgl):
            teks += f"⚠️ {len(luar)} titipan di tempat lain belum ada yang beli. Orangnya kukabari biar ganti menu.\n"
        if penuh := [p for p in bot.db.penuh(tgl) if uid in bot.db.calon_pembeli(tgl, p["menu"])]:
            teks += f"{tidak_muat(len(penuh))} Orangnya kukabari. Kalau batasnya dinaikin, langsung masuk ke kamu.\n"
    if aku["batas"] is not None:
        teks += f"💰 {teks_batas(aku['batas'], sum(map(nilai, milikku)))}\n"
    emoji, cara = CARA.get(aku["cara"], CARA["jalan"])
    teks += f"\nCara beli: {emoji} {cara}. Kalau beda, ganti di bawah. Kalau sudah benar, klik **Selesai**."
    opsi = [discord.SelectOption(label=ket.capitalize(), value=c, emoji=e) for c, (e, ket) in CARA.items() if c != aku["cara"]]
    isi = [pilihan("Ganti cara beli (boleh dilewati)", f"cara:{tgl}", opsi), tombol("Selesai", "✅", f"beres:{tgl}", Gaya.success)]
    if h["buka"]:
        isi += [tombol("Ganti menu", "✏️", f"beli:{tgl}"), tombol("Batas belanja", "💰", f"batas:{tgl}")]
    await i.response.edit_message(content=teks, view=wadah(*isi))
    await titipan_berubah(bot, tgl, uid)
    if h["buka"]:
        await kabari_di_luar(bot, tgl)
    elif not await kirim_belanja(bot, tgl, uid):
        await balas(i, "DM kamu tertutup, jadi daftar belanjanya tidak terkirim. Isi harganya nanti dari sini:", view_pembeli(tgl, uid))


def sisa_tidak_muat(bot, tgl: str, cocok) -> str:
    """Setelah tutup: yang tadi dipilih tapi tetap belum ada pembelinya berarti tidak muat di batas belanjanya."""
    n = sum(1 for p in bot.db.pesanan_hari(tgl) if not p["pembeli_id"] and cocok(p))
    return f"{tidak_muat(n)} Naikin batasnya lewat **Aku yang beli**, lalu ambil lagi.\n" if n else ""


async def aksi_ambil(i: discord.Interaction, tgl: str):
    bot, pilih = i.client, i.data["values"]
    bot.db.catat_nama(i.user.id, i.user.display_name)
    if "batal" in pilih:
        bot.db.lepas(tgl, i.user.id)
        await i.response.edit_message(content="Oke, kamu nggak jadi yang beli. Nggak apa-apa~", view=None)
        await titipan_berubah(bot, tgl, i.user.id)
        return await (kabari_di_luar if bot.db.hari(tgl)["buka"] else kabari_kosong)(bot, tgl)
    mau = [n.removeprefix("m:") for n in pilih]
    keduluan = bot.db.ambil_menu(tgl, i.user.id, mau)
    catatan = ("⚠️ Keduluan orang lain: " + ", ".join("sisanya" if m == SISA else aman(m) for m in keduluan) + "\n") if keduluan else ""
    if not bot.db.hari(tgl)["buka"]:
        catatan += sisa_tidak_muat(bot, tgl, lambda p: SISA in mau or p["menu"] in mau)
    await setelah_ambil(i, tgl, catatan)


async def aksi_orang(i: discord.Interaction, tgl: str):
    bot, mau = i.client, [int(v) for v in i.data["values"]]
    bot.db.catat_nama(i.user.id, i.user.display_name)
    dapat = bot.db.ambil_orang(tgl, i.user.id, mau)
    sisa = {p["user_id"] for p in bot.db.pesanan_hari(tgl) if not p["pembeli_id"]}
    hilang = [u for u in mau if u not in dapat and u not in sisa]
    await setelah_ambil(i, tgl, (("⚠️ Keduluan orang lain: " + ", ".join(f"<@{u}>" for u in hilang) + "\n") if hilang else "")
                        + sisa_tidak_muat(bot, tgl, lambda p: p["user_id"] in mau))


async def aksi_cara(i: discord.Interaction, tgl: str):
    bot, nilai = i.client, i.data["values"][0]
    if nilai not in CARA or not bot.db.atur_cara(tgl, i.user.id, nilai):
        return await i.response.edit_message(content="Pilihan ini sudah tidak berlaku. Klik **Aku yang beli** lagi ya.", view=None)
    await aksi_beres(i, tgl)
    await segarkan_harian(bot, tgl)


async def aksi_beres(i: discord.Interaction, tgl: str):
    """Penutup: ringkasan pilihan, tanpa tombol lagi."""
    aku = i.client.db.pembeli(tgl, i.user.id)
    if not aku:
        return await i.response.edit_message(content="Kamu belum jadi yang beli. Klik **Aku yang beli** lagi ya.", view=None)
    emoji, cara = CARA.get(aku["cara"], CARA["jalan"])
    n = len(i.client.db.pesanan_hari(tgl, i.user.id))
    teks = f"✅ **Beres~** Kamu pegang {n} titipan, {cara} {emoji}."
    if i.client.db.hari(tgl)["buka"]:
        teks += " Tunggu daftar belanjanya di DM waktu titipan ditutup."
    await i.response.edit_message(content=teks + "\nMau ganti? Klik **Aku yang beli** lagi.", view=None)


def pecah(isi: str, uid: int) -> tuple[str, int]:
    """'2026-12-23:123' -> (tanggal, pembeli). Tombol lama tanpa pembeli berarti milik yang klik."""
    tgl, _, pembeli = isi.partition(":")
    return tgl, int(pembeli or uid)


async def aksi_lepas(i: discord.Interaction, isi: str):
    """Pembeli (atau admin, kalau pembelinya hilang) melepas titipan supaya bisa diambil pembeli lain."""
    bot, (tgl, pembeli) = i.client, pecah(isi, i.user.id)
    if pembeli != i.user.id and not admin(i.user):
        return await balas(i, f"Yang bisa melepas cuma <@{pembeli}> atau admin.")
    daftar = [p for p in bot.db.pesanan_hari(tgl, pembeli) if not p["ditagih"]]
    if not daftar:
        return await balas(i, "Tidak ada titipan yang bisa dilepas. Yang sudah ditagih tidak bisa dilepas.")
    opsi = opsi_orang(daftar)
    await balas(i, "↩️ Pilih titipan yang mau dilepas. Nanti pembeli lain bisa mengambilnya."
                + ("\n_Hanya 25 pertama yang tampil. Ulangi untuk sisanya._" if len(daftar) > 25 else ""),
                wadah(pilihan("Lepas titipan siapa?", f"lepas2:{tgl}:{pembeli}", opsi, 25)))


async def aksi_lepas2(i: discord.Interaction, isi: str):
    bot, (tgl, pembeli) = i.client, pecah(isi, i.user.id)
    if pembeli != i.user.id and not admin(i.user):
        return await balas(i, f"Yang bisa melepas cuma <@{pembeli}> atau admin.")
    dilepas = bot.db.lepas(tgl, pembeli, [int(v) for v in i.data["values"]])
    sisa = len(bot.db.pesanan_hari(tgl, pembeli))
    await i.response.edit_message(view=None, content=(
        "Dilepas: " + ", ".join(f"<@{u}>" for u in dilepas) + f"\nSisa {sisa} titipan." if dilepas else "Tidak ada yang berubah."))
    if dilepas:
        await titipan_berubah(bot, tgl, i.user.id)
        await kabari_kosong(bot, tgl)
        await kirim_belanja(bot, tgl, pembeli)
