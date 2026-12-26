"""Titipan harian: pesan bertombol, pilih menu, pilih pembeli, tutup, dan daftar belanja."""

import io
import logging
import re
from collections import Counter

import discord

from database import SISA
from harga import rupiah
from pengaturan import tanggal_cantik

log = logging.getLogger("nitip")
AWALAN = "t:"  # awalan custom_id semua tombol bot ini
CARA = {"jalan": ("🚶", "jalan beli"), "gofood": ("🟢", "pesan lewat GoFood")}
IKON = {"belum": "⏳", "menunggu": "🔎", "lunas": "✅"}
Gaya = discord.ButtonStyle
MAKS_BAGIAN = 6  # menu yang dapat bagian sendiri di kartu harian; Discord membatasi 40 komponen per pesan
MAKS_HEADER = 8_000_000  # byte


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


def cocokkan(grup: dict[str, list], teks: str) -> tuple[list[dict], str]:
    """
    Pesanan yang diketik -> (lauk yang ada di daftar harga, sisanya). Contoh: "2x geprek dada, es teh, sambal banyak".
    Nama boleh tidak lengkap asal hanya cocok ke satu lauk. Kalau ragu, biarkan sebagai teks: harganya menyusul.
    """
    harga = {n: h for daftar in grup.values() for n, h in daftar}
    kata = {n: set(re.findall(r"\w+", n.lower())) for n in harga}
    if not teks and len(harga) == 1:
        teks = next(iter(harga))  # tempat yang menunya cuma satu
    jumlah, sisa = Counter(), []

    def ambil(bagian: str) -> bool:
        m = re.fullmatch(r"(?:(\d{1,2})\s*x?\s+)?(.*?)(?:\s+x\s*(\d{1,2}))?", bagian.strip(), re.I)
        dicari, qty = set(re.findall(r"\w+", m[2].lower())), int(m[1] or m[3] or 1)
        cocok = [n for n in harga if n.lower() == m[2].lower()] or [n for n in harga if dicari and dicari <= kata[n]]
        if len(cocok) != 1 or not 1 <= jumlah[cocok[0]] + qty <= 20:
            return False
        jumlah[cocok[0]] += qty
        return True

    for bagian in filter(None, map(str.strip, re.split(r"[,\n]", teks))):
        if not ambil(bagian):  # nama lauk bisa berisi +, jadi dipecah hanya kalau utuhnya tidak ketemu
            sisa += [x for x in filter(None, map(str.strip, bagian.split("+"))) if not ambil(x)]
    return [{"nama": n, "qty": q, "harga": harga[n]} for n, q in jumlah.items() if q], ", ".join(sisa)


def ringkas_harga(grup: dict[str, list]) -> str | None:
    """Keterangan di bawah nama tempat, maksimal 100 huruf (batas Discord)."""
    semua = [x for daftar in grup.values() for x in daftar]
    if not semua:
        return None
    teks = ", ".join(f"{n} {h / 1000:g}k" for n, h in semua)
    harga = [h for _, h in semua]
    return teks if len(teks) <= 100 else f"{len(semua)} menu, {rupiah(min(harga))} sampai {rupiah(max(harga))}"


def isi_pesanan(p: dict) -> str:
    """Isi pesanan tanpa harga dan catatan, belum di-escape."""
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
    """Daftar titipan. Kalau pembelinya lebih dari satu, dikelompokkan per pembeli."""
    if len(pembeli) < 2:
        return baris_pesanan(daftar)
    hasil, no = [], 1
    for uid, isi in per_pembeli(daftar, pembeli):
        hasil += [f"**Dibeliin <@{uid}>**" if uid else "**Belum ada yang beli**", *baris_pesanan(isi, no)]
        no += len(isi)
    return hasil


def hitung_menu(daftar: list[dict]) -> str:
    return " · ".join(f"{aman(m)} ×{n}" for m, n in Counter(p["menu"] for p in daftar).most_common())


def teks_pembeli(h: dict, pembeli: list[dict], daftar: list[dict]) -> str:
    if not pembeli:
        return "🛵 Yang beli: _belum ada, klik **Aku yang beli**_"
    baris = []
    for b in pembeli:
        emoji, cara = CARA.get(b["cara"], CARA["jalan"])
        n = sum(1 for p in daftar if p["pembeli_id"] == b["user_id"])
        apa = ""
        if h["buka"] and b["klaim"]:
            apa = " · " + ", ".join("semua sisanya" if m == SISA else aman(m) for m in b["klaim"])
        baris.append(f"🛵 <@{b['user_id']}> {emoji} _{cara}_{apa} ({n} titipan)")
    kosong = [p for p in daftar if not p["pembeli_id"]]
    if kosong:
        baris.append(f"⚠️ Belum ada yang beli: {hitung_menu(kosong)}")
    return "\n".join(baris)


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
    atas = f"### {judul_harian(h)}\n{status_harian(bot, h, daftar)}\n{potong(teks_pembeli(h, pembeli, daftar).splitlines(), 1000)}"
    kotak.add_item(ui.TextDisplay(atas)).add_item(ui.Separator())

    # Menu yang sudah dipilih pembeli ikut tampil walau belum ada yang nitip.
    klaim = [m for b in pembeli for m in b["klaim"] if m != SISA] if h["buka"] else []
    menu = list(dict.fromkeys([*(p["menu"] for p in daftar), *klaim]))
    bagian = [(m, [p for p in daftar if p["menu"] == m]) for m in menu[:MAKS_BAGIAN]]
    lain = [p for p in daftar if p["menu"] in menu[MAKS_BAGIAN:]]
    sisa, kelompok = 3600 - len(atas), len(bagian) + bool(lain)  # Discord: 4000 huruf untuk seluruh pesan
    for m, isi in bagian:
        kepala = f"### {ikon.get(m, '🍽️')} {aman(m)}\n-# {f'{len(isi)} orang' if isi else 'Belum ada yang nitip'}"
        teks = kepala + "\n" + potong([satu_baris(p, rincian(p) + (f" @ {p['resto']}" if p["resto"] else "")) for p in isi],
                                      max(50, sisa // kelompok - len(kepala)))
        sisa, kelompok = sisa - len(teks), kelompok - 1
        kotak.add_item(ui.Section(teks.strip(), accessory=tombol("Pesen", None, f"nitip:{t}:{m}", Gaya.success))
                       if h["buka"] and m in ikon else ui.TextDisplay(teks.strip()))
        kotak.add_item(ui.Separator())
    if lain:
        kotak.add_item(ui.TextDisplay("### 🍽️ Menu lain\n" + potong([satu_baris(p, isi_pesanan(p)) for p in lain], max(50, sisa - 20))))
        kotak.add_item(ui.Separator())

    if daftar:
        total = sum(p["harga"] if p["harga"] is not None else perkiraan(p) for p in daftar)
        pasti = all(p["harga"] is not None for p in daftar)
        bawah = f"**{len(daftar)} orang**" + (f" · **{'' if pasti else '±'}{rupiah(total)}**" if total else "")
        if any(p["ditagih"] for p in daftar):
            bawah += f"\n-# {KAKI}"
    else:
        bawah = "_Belum ada yang nitip. Klik **Nitip** buat jadi yang pertama._" if h["buka"] else "_Tidak ada yang nitip._"
    beres = bool(daftar) and all(p["ditagih"] for p in daftar)
    kotak.add_item(ui.TextDisplay(bawah)).add_item(ui.ActionRow(
        tombol("Nitip / Ubah", "🍱", f"nitip:{t}", Gaya.success, not h["buka"]),
        tombol("Aku yang beli", "🛵", f"beli:{t}", Gaya.primary, beres),
        tombol("Tagihanku", "💵", "utang"),
        tombol("Siapa belum bayar", "💸", "belum")))
    sapa = [ui.TextDisplay("@here Ayo titip makan siang!")] if h["buka"] and bot.atur.ping_here else []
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


# ================= pesan standby =================

def belum_buka(bot) -> str:
    return f"Titipan hari ini belum dibuka. Biasanya dibuka jam **{bot.atur.jam_buka:%H:%M}** di hari kerja."


def isi_panel(bot) -> dict:
    """Pesan tetap di channel nitip. Tombolnya tanpa tanggal, jadi selalu berlaku untuk hari ini."""
    a = bot.atur
    teks = (f"**Titip makan siang** 🍱\n"
            f"• **Nitip**: pilih menu dan tulis pesananmu. Buka tiap hari{' kerja' if a.libur_weekend else ''} "
            f"jam {a.jam_buka:%H:%M} sampai {a.jam_tutup:%H:%M}.\n"
            "• **Aku yang beli**: pilih titipan yang mau kamu beliin.\n"
            "• **Tagihanku**: lihat dan bayar tagihanmu, atau cek siapa yang belum bayar ke kamu. Bisa juga lewat `/bayar`.\n"
            "• **Siapa belum bayar**: daftar semua yang belum lunas.\n"
            "• **Rekeningku**: isi sekali, dipakai di semua tagihan. QRIS dipasang lewat `/qris`.")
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
            await saluran.send(f"🍽️ {tanggal_cantik(tgl)}: tidak ada yang nitip.")
        for uid, isi in kelompok:
            # Ditandai per pembeli: kalau yang kedua gagal terkirim, yang pertama tidak dikirim ulang.
            kunci = f"rekap:{tgl}:{uid or 'kosong'}"
            if bot.db.ada_tanda(kunci):
                continue
            await kirim_rekap_satu(bot, saluran, tgl, uid, isi)
            bot.db.pasang_tanda(kunci)
        bot.db.tandai_rekap(tgl)
        bot.panel_siap, bot.panel_turun = False, True  # jadwal memasangnya lagi di bawah rekap
    for uid, _ in kelompok:
        if uid:
            await kirim_belanja(bot, tgl, uid)
    dapat = {uid for uid, _ in kelompok}
    for b in pembeli:
        if b["klaim"] and b["user_id"] not in dapat:
            menu = ", ".join("semua sisanya" if m == SISA else aman(m) for m in b["klaim"])
            await bot.kirim_dm(b["user_id"], content=(
                f"Titipan {tanggal_cantik(tgl)} sudah ditutup. Tidak ada titipan yang masuk ke kamu "
                f"(pilihanmu: **{menu}**), jadi kamu tidak perlu beli apa-apa 👍"))


async def kirim_rekap_satu(bot, saluran, tgl: str, uid: int | None, daftar: list[dict]) -> None:
    if uid:
        sapa = f"<@{uid}> ini {len(daftar)} titipan yang kamu beliin 🛵 Setelah beli, klik **Isi harga**."
        judul, warna, view = "📋 Rekap Titipan", discord.Color.blurple(), view_pembeli(tgl, uid)
    else:
        sapa = f"⚠️ {len(daftar)} titipan belum ada yang beli. Siapa yang mau beliin? 🛵"
        judul, warna = "🙋 Belum ada yang beli", discord.Color.red()
        view = wadah(tombol("Aku yang beli", "🛵", f"beli:{tgl}", Gaya.primary))
    potongan = bagi(baris_pesanan(daftar))
    for no, isi in enumerate(potongan):
        akhir = no == len(potongan) - 1
        await saluran.send(sapa if no == 0 else None, **({"view": view} if akhir else {}),
                           embed=discord.Embed(title=f"{judul} — {tanggal_cantik(tgl)}", color=warna, description=isi),
                           allowed_mentions=discord.AllowedMentions(users=True))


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
                "Makasih sudah mau beliin! Setelah beli, klik **Isi harga**." if no == 0 else None)):
            return False
    return True


# ================= form =================

class Form(discord.ui.Modal):
    async def on_error(self, i: discord.Interaction, e: Exception):
        log.error("Form %s gagal", type(self).__name__, exc_info=e)
        await balas(i, "Ada error, coba lagi ya.")


class FormNitip(Form):
    """Satu popup untuk semuanya: pilih menu, isi pesanan, atau batal. menu = yang langsung terpilih waktu dibuka."""

    def __init__(self, bot, tgl: str, menu: str, lama: dict | None, link: str | None):
        super().__init__(title="🍱 Mau nitip apa?")
        self.tgl = tgl
        self.sama = lama if lama and lama["menu"] == menu else None  # titipan yang isinya ditampilkan di form
        sama = self.sama or {}
        self.awal = rapi(rincian(lama), 200) if self.sama else ""
        opsi = [discord.SelectOption(label=nama, value=f"m:{nama}", emoji=emoji, default=nama == menu,
                                     description=ringkas_harga(bot.atur.katalog.get(nama, {})))
                for emoji, nama in [*bot.atur.menu, ("✏️", "Lain-lain")]]
        opsi[-1].label = "Lain-lain (ketik sendiri)"
        if lama:
            opsi.append(discord.SelectOption(label="Batal nitip", value="batal", emoji="🗑️", description="Hapus titipanku"))
        self.menu = discord.ui.Select(placeholder="Pilih makanan…", options=opsi)
        self.detail = discord.ui.TextInput(required=False, max_length=200, default=self.awal or None,
                                           placeholder="contoh: rendang + perkedel, nasi setengah")
        self.resto = discord.ui.TextInput(required=False, max_length=80, default=sama.get("resto") or None,
                                          placeholder="contoh: Padang Sederhana")
        self.catatan = discord.ui.TextInput(required=False, max_length=150, default=sama.get("catatan") or None,
                                            placeholder="contoh: pedas, tanpa sayur")
        atas = [f"Titipanmu sekarang: **{aman(isi_pesanan(lama))}**"] if lama else []
        if link:
            atas.append(f"🌐 [Buka menu lengkap]({link}) untuk lihat semua harga dan pilih satu-satu.")
        if atas:
            self.add_item(discord.ui.TextDisplay("\n".join(atas)))
        for label, ket, x in (("Mau makan apa?", None, self.menu),
                              ("Pesan apa?", "Boleh kosong, menunya bisa dipilih setelah Kirim. Lain-lain wajib diisi.", self.detail),
                              ("Warung / resto (opsional)", None, self.resto), ("Catatan (opsional)", None, self.catatan)):
            self.add_item(discord.ui.Label(text=label, description=ket, component=x))

    async def on_submit(self, i: discord.Interaction):
        bot, nilai = i.client, self.menu.values[0]
        if nilai == "batal":
            if not bot.db.hapus_pesanan(self.tgl, i.user.id):
                return await balas(i, "Tidak ada yang dibatalkan. Titipannya sudah ditutup, atau memang sudah tidak ada.")
            await balas(i, "Titipan kamu dibatalkan 🗑️")
            return await segarkan_harian(bot, self.tgl)
        menu, detail, item = nilai.removeprefix("m:"), rapi(self.detail.value, 200), []
        if self.sama and self.sama["menu"] == menu and detail == self.awal:
            detail, item = self.sama["detail"], self.sama["item"]  # tidak diubah: lauk dari web tetap punya harga
        elif menu in bot.atur.katalog:
            item, detail = cocokkan(bot.atur.katalog[menu], detail)
        await simpan_form(i, self.tgl, {"menu": menu, "detail": detail, "item": item,
                                        "resto": rapi(self.resto.value, 80), "catatan": rapi(self.catatan.value, 150)})


async def simpan_form(i, tgl: str, isi: dict):
    bot, uid = i.client, i.user.id
    bot.db.catat_nama(uid, i.user.display_name)
    lama = bot.db.pesanan(tgl, uid)
    if isi["menu"] == "Lain-lain" and not isi["detail"]:
        return await balas(i, "Kalau pilih **Lain-lain**, tulis dulu mau nitip apa ya ✍️")
    if not bot.db.simpan_pesanan(tgl, uid, isi, bot.sekarang().isoformat()):
        return await balas(i, "Yah, titipan sudah ditutup.")
    await balas(i, *isi_dicatat(bot, tgl, uid, "Titipan kamu diubah" if lama else "Sip, titipan kamu dicatat"))
    await segarkan_harian(bot, tgl)


def daftar_lauk(bot, menu: str) -> list[list]:
    return [x for daftar in bot.atur.katalog.get(menu, {}).values() for x in daftar]


def isi_dicatat(bot, tgl: str, uid: int, kepala: str) -> tuple[str, discord.ui.View | None]:
    """Jawaban setelah nitip, dengan pilihan menu dan harganya. Satu pilihan Discord maksimal 25 baris, jadi dibagi."""
    p = bot.db.pesanan(tgl, uid)
    semua, punya = daftar_lauk(bot, p["menu"]), {x["nama"] for x in p["item"]}
    teks, isi = f"{kepala} 🙏\n> {aman(isi_pesanan(p))} · {teks_harga(p)}", []
    if len(semua) > 1:
        for n in range(0, min(len(semua), 100), 25):
            s = pilihan("Pilih menunya…" if not n else "Menu lainnya…", f"lauk:{tgl}:{n}", [
                discord.SelectOption(label=nama, value=nama, description=rupiah(harga), default=nama in punya)
                for nama, harga in semua[n:n + 25]], 25)
            s.min_values = 0  # boleh dikosongkan lagi
            isi.append(s)
        if not p["item"]:
            teks += "\nPilih menunya di bawah supaya harganya terisi."
    link = bot.link_web(uid, tgl) if semua else None
    if link:
        isi.append(discord.ui.Button(label="Pilih lauk satu-satu", emoji="🌐", url=link))
    return teks, wadah(*isi) if isi else None


async def aksi_lauk(i: discord.Interaction, isi: str):
    """Menu dipilih dari jawaban setelah nitip. Pilihan di bagian lain dan jumlahnya tidak berubah."""
    bot, uid, (tgl, _, awal) = i.client, i.user.id, isi.partition(":")
    p, nilai = bot.db.pesanan(tgl, uid), i.data["values"]
    bagian = dict(daftar_lauk(bot, p["menu"])[int(awal):int(awal) + 25]) if p else {}
    if not bagian or not set(nilai) <= bagian.keys():
        return await i.response.edit_message(content="Pilihan ini sudah tidak berlaku. Klik **Nitip / Ubah** lagi ya.", view=None)
    lama = {x["nama"]: x for x in p["item"]}
    item = [x for x in p["item"] if x["nama"] not in bagian or x["nama"] in nilai] \
        + [{"nama": n, "qty": 1, "harga": bagian[n]} for n in nilai if n not in lama]
    kata = [set(re.findall(r"\w+", n.lower())) for n in nilai]  # "geprek dada" tidak perlu lagi setelah menunya dipilih
    detail = ", ".join(x for x in map(str.strip, p["detail"].split(",")) if not any(set(re.findall(r"\w+", x.lower())) <= k for k in kata))
    if not bot.db.simpan_pesanan(tgl, uid, {**p, "item": item, "detail": detail}, bot.sekarang().isoformat()):
        return await i.response.edit_message(content="Yah, titipan sudah ditutup.", view=None)
    teks, view = isi_dicatat(bot, tgl, uid, "Sip, titipan kamu dicatat")
    await i.response.edit_message(content=teks, view=view)
    await segarkan_harian(bot, tgl)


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

async def aksi_nitip(i: discord.Interaction, isi: str):
    """isi = tanggal (tombol Nitip), tanggal:menu (tombol Pesen), atau kosong = hari ini (pesan standby)."""
    bot, (tgl, _, menu) = i.client, isi.partition(":")
    tgl = tgl or bot.hari_ini()
    h = bot.db.hari(tgl)
    if not h:
        return await balas(i, belum_buka(bot))
    if not h["buka"]:
        return await balas(i, "Yah, titipan sudah ditutup.")
    bot.db.catat_nama(i.user.id, i.user.display_name)
    p = bot.db.pesanan(tgl, i.user.id)
    await i.response.send_modal(FormNitip(bot, tgl, menu or (p["menu"] if p else ""), p, bot.link_web(i.user.id, tgl)))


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
        teks = "🛵 **Kamu mau beliin yang mana?** Boleh pilih beberapa. Pembeli lain bisa ambil sisanya."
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
            teks = "Semua titipan sudah ada yang beli 👍"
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
    if aku and not h["buka"]:
        isi += list(view_pembeli(tgl, uid).children)
    return teks, wadah(*isi) if isi else None


def opsi_orang(daftar: list[dict]) -> list[discord.SelectOption]:
    return [discord.SelectOption(label=p["nama"][:100], value=str(p["user_id"]), description=isi_pesanan(p)[:100])
            for p in daftar[:25]]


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


async def setelah_ambil(i: discord.Interaction, tgl: str, catatan: str = ""):
    """Balasan setelah mengambil titipan, lalu segarkan tampilan dan kirim daftar belanja kalau sudah tutup."""
    bot, uid = i.client, i.user.id
    h, aku = bot.db.hari(tgl), bot.db.pembeli(tgl, uid)
    if not aku:
        await i.response.edit_message(content=(catatan + "Kamu belum mengambil titipan apa-apa.").strip(), view=None)
        return await segarkan_harian(bot, tgl)
    milikku = bot.db.pesanan_hari(tgl, uid)
    menu = ", ".join("semua sisanya" if m == SISA else aman(m) for m in aku["klaim"]) if h["buka"] else hitung_menu(milikku)
    teks = f"{catatan}✅ **Tercatat.** Kamu beliin **{menu}**.\n"
    if milikku:
        teks += f"Titipan yang kamu pegang sekarang: **{len(milikku)}**.\n"
    else:
        teks += "Belum ada yang nitip menu itu, jadi kamu belum pegang titipan apa-apa.\n"
    if h["buka"]:
        teks += "Kalau ada yang nitip menu itu nanti, otomatis masuk ke kamu. Daftar belanjanya dikirim ke DM waktu titipan ditutup.\n"
    emoji, cara = CARA.get(aku["cara"], CARA["jalan"])
    teks += f"\nCara beli: {emoji} {cara}. Kalau beda, ganti di bawah. Kalau sudah benar, klik **Selesai**."
    opsi = [discord.SelectOption(label=ket.capitalize(), value=c, emoji=e) for c, (e, ket) in CARA.items() if c != aku["cara"]]
    isi = [pilihan("Ganti cara beli (boleh dilewati)", f"cara:{tgl}", opsi), tombol("Selesai", "✅", f"beres:{tgl}", Gaya.success)]
    if h["buka"]:
        isi.append(tombol("Ganti menu", "✏️", f"beli:{tgl}"))
    await i.response.edit_message(content=teks, view=wadah(*isi))
    await segarkan_harian(bot, tgl)
    if not h["buka"] and not await kirim_belanja(bot, tgl, uid):
        await balas(i, "DM kamu tertutup, jadi daftar belanjanya tidak terkirim. Isi harganya nanti dari sini:", view_pembeli(tgl, uid))


async def aksi_ambil(i: discord.Interaction, tgl: str):
    bot, nilai = i.client, i.data["values"]
    bot.db.catat_nama(i.user.id, i.user.display_name)
    if "batal" in nilai:
        bot.db.lepas(tgl, i.user.id)
        await i.response.edit_message(content="Oke, kamu batal jadi yang beli.", view=None)
        await segarkan_harian(bot, tgl)
        return await kabari_kosong(bot, tgl)
    keduluan = bot.db.ambil_menu(tgl, i.user.id, [n.removeprefix("m:") for n in nilai])
    catatan = ("⚠️ Keduluan orang lain: " + ", ".join("sisanya" if m == SISA else aman(m) for m in keduluan) + "\n") if keduluan else ""
    await setelah_ambil(i, tgl, catatan)


async def aksi_orang(i: discord.Interaction, tgl: str):
    bot, mau = i.client, [int(v) for v in i.data["values"]]
    bot.db.catat_nama(i.user.id, i.user.display_name)
    dapat = bot.db.ambil_orang(tgl, i.user.id, mau)
    hilang = [u for u in mau if u not in dapat]
    await setelah_ambil(i, tgl, ("⚠️ Keduluan orang lain: " + ", ".join(f"<@{u}>" for u in hilang) + "\n") if hilang else "")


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
    teks = f"✅ **Beres!** Kamu pegang {n} titipan, {cara} {emoji}."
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
        await segarkan_harian(bot, tgl)
        await kabari_kosong(bot, tgl)
        await kirim_belanja(bot, tgl, pembeli)
