"""Harga asli, tagihan, pembayaran, dan pengingat utang."""

import io
import logging
import re
from collections import Counter

import discord

from harga import baca_daftar, rupiah
from pengaturan import BULAN, tanggal_cantik
from titipan import (IKON, Form, Gaya, admin, aman, balas, isi_pesanan, pecah, pilihan, perkiraan, potong, rapi,
                     segarkan_harian, teks_rekening, tombol, wadah)

log = logging.getLogger("nitip")
MAKS_FILE = 10 * 1024 * 1024
MAKS_QRIS = 3 * 1024 * 1024
QRIS_PER_PESAN = 3  # 3 x 3 MB, masih di bawah batas 10 MB per pesan
DIAM = discord.AllowedMentions.none()


# ================= QRIS =================

def jenis_gambar(isi: bytes) -> str | None:
    """Dilihat dari isinya, bukan dari nama file."""
    if isi.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if isi.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if isi[:4] == b"RIFF" and isi[8:12] == b"WEBP":
        return "webp"
    return None


def berkas_qris(bot, orang) -> list[discord.File]:
    """Gambar QRIS dari orang-orang ini, siap dilampirkan (yang belum punya dilewati)."""
    hasil = []
    for uid in orang:
        q = bot.db.qris(uid)
        if q and len(hasil) < QRIS_PER_PESAN:
            nama = re.sub(r"[^a-z0-9]+", "-", (bot.db.orang(uid) or {}).get("nama", "").lower()).strip("-") or uid
            hasil.append(discord.File(io.BytesIO(q[1]), f"qris-{nama}.{q[0]}"))
    return hasil


async def atur_qris(i: discord.Interaction, gambar: discord.Attachment | None):
    bot = i.client
    await i.response.defer(ephemeral=True, thinking=True)
    hapus = wadah(tombol("Hapus QRIS", "🗑️", "qrishapus", Gaya.danger))
    if not gambar:
        if not bot.db.qris(i.user.id):
            return await balas(i, "Kamu belum memasang QRIS. Ketik `/qris`, lalu pilih gambarnya di kolom `gambar`.")
        return await balas(i, "Ini QRIS kamu yang dilihat orang:", hapus, berkas_qris(bot, [i.user.id]))
    if gambar.size > MAKS_QRIS:
        return await balas(i, "Gambarnya lebih dari 3 MB. Kirim yang lebih kecil, misalnya hasil screenshot.")
    isi = await gambar.read()
    tipe = jenis_gambar(isi)
    if not tipe:
        return await balas(i, "Gambarnya harus PNG, JPG, atau WEBP.")
    bot.db.catat_nama(i.user.id, i.user.display_name)
    bot.db.simpan_qris(i.user.id, tipe, isi)
    await balas(i, "QRIS dipasang ✅ Ini yang akan dilihat orang. Coba scan dulu pakai HP lain, pastikan namanya benar.",
                hapus, berkas_qris(bot, [i.user.id]))
    await segarkan_rekening(bot, i.user.id)


async def aksi_qrishapus(i: discord.Interaction, _=None):
    ada = i.client.db.hapus_qris(i.user.id)
    await i.response.edit_message(content="QRIS kamu sudah dihapus 🗑️" if ada else "QRIS-nya memang sudah tidak ada.",
                                  view=None, attachments=[])
    if ada:
        await segarkan_rekening(i.client, i.user.id)


async def segarkan_rekening(bot, pembeli: int) -> None:
    """Rekening atau QRIS diganti: tagihan yang belum lunas ikut diperbarui, supaya tidak ada yang bayar ke yang lama."""
    piutang = bot.db.piutang(pembeli)
    if not piutang:
        return
    await segarkan_tagihan(bot, {"pesanan": piutang})
    for p in piutang:
        await perbarui_dm(bot, p)


# ================= isi harga =================

def boleh_urus(bot, tgl: str, pembeli: int, user) -> str | None:
    """Alasan kenapa user ini tidak boleh mengurus harga pembeli itu. None = boleh."""
    h = bot.db.hari(tgl)
    if not h:
        return "Data hari itu tidak ada."
    if h["buka"]:
        return "Titipan masih dibuka. Harga bisa diisi setelah ditutup."
    if pembeli != user.id and not admin(user):
        return f"Yang bisa mengisi harga ini cuma yang beli (<@{pembeli}>)."
    if not bot.db.pesanan_hari(tgl, pembeli):
        return "Tidak ada titipan yang dipegang. Klik **Aku yang beli** dulu ya."
    return None


class FormHarga(Form):
    def __init__(self, tgl: str, pembeli: int, daftar: list[dict]):
        super().__init__(title=f"🧾 Harga {tanggal_cantik(tgl)}"[:45])
        self.tgl, self.pembeli = tgl, pembeli
        self.uids = [p["user_id"] for p in daftar]
        ruang = max(0, min(70, 3900 // max(1, len(daftar)) - 40))
        baris = []
        for no, p in enumerate(daftar, 1):
            # Perkiraan hanya dipakai kalau semua isinya ada harganya di katalog.
            nilai = p["harga"] if p["harga"] is not None else (
                perkiraan(p) if p["item"] and not p["detail"] else None)
            ket = f" ({rapi(isi_pesanan(p), ruang)})" if ruang > 5 else ""
            baris.append(f"{no}. {p['nama'][:20]}{ket} = {'' if nilai is None else nilai}")
        self.isi = discord.ui.TextInput(label="Ubah angka setelah tanda = saja", max_length=4000,
                                        style=discord.TextStyle.paragraph, default="\n".join(baris)[:4000])
        self.add_item(self.isi)

    async def on_submit(self, i: discord.Interaction):
        await simpan_harga(i, self.tgl, self.pembeli, self.uids, self.isi.value)


async def aksi_harga(i: discord.Interaction, isi: str):
    bot, (tgl, pembeli) = i.client, pecah(isi, i.user.id)
    alasan = boleh_urus(bot, tgl, pembeli, i.user)
    if alasan:
        return await balas(i, alasan)
    await i.response.send_modal(FormHarga(tgl, pembeli, bot.db.pesanan_hari(tgl, pembeli)))


async def simpan_harga(i, tgl: str, pembeli: int, uids: list[int], teks: str):
    bot, kode = i.client, f"{tgl}:{pembeli}"
    alasan = boleh_urus(bot, tgl, pembeli, i.user)
    if alasan:
        return await balas(i, alasan)
    await i.response.defer(ephemeral=True, thinking=True)
    hasil, masalah = baca_daftar(teks, len(uids))
    berubah, ditolak = bot.db.isi_harga(tgl, pembeli, {uids[no - 1]: nilai for no, nilai in hasil.items()})
    daftar = bot.db.pesanan_hari(tgl, pembeli)
    baru = [p for p in daftar if not p["ditagih"]]
    diperbarui = [p for p in daftar if p["ditagih"] and p["user_id"] in berubah]
    kurang = [p for p in baru if p["harga"] is None]
    pesan = []
    if diperbarui:
        pesan.append("✅ Harga diperbarui: " + potong([f"<@{p['user_id']}>" for p in diperbarui], 600).replace("\n", ", "))
    if ditolak:
        pesan.append("🔒 Tidak diubah karena sudah dibayar atau menunggu konfirmasi: "
                     + potong([f"<@{u}>" for u in ditolak], 400).replace("\n", ", "))
    if kurang:
        pesan.append("✍️ Harganya belum ada: " + potong([f"**{aman(p['nama'])}**" for p in kurang], 700).replace("\n", ", "))
    elif masalah:
        pesan.append("⚠️ Baris ini tidak terbaca, harga lamanya tetap dipakai:\n"
                     + potong([f"• {aman(b[:80])}" for b in masalah], 400))
    if masalah or kurang:
        pesan.append("Tulis harganya seperti `29000`, `29.000`, atau `29k`.")
    if kurang:
        view = wadah(tombol("Lanjut isi harga", "🧾", f"harga:{kode}", Gaya.success))
    elif baru:
        rincian = potong([f"• {aman(p['nama'])}: {rupiah(p['harga'])}" for p in baru], 700)
        pesan.append(f"**Cek dulu sebelum dikirim:**\n{rincian}\n**Total {rupiah(sum(p['harga'] for p in baru))}** — "
                     "harusnya sama dengan yang kamu bayar.")
        view = wadah(tombol("Kirim tagihan", "📨", f"kirim:{kode}", Gaya.success), tombol("Ubah harga", "✏️", f"harga:{kode}"))
    else:
        view = wadah(tombol("Ubah lagi", "✏️", f"harga:{kode}"))
    await balas(i, "\n".join(pesan) or "Tidak ada harga yang berubah.", view)
    if diperbarui:
        await segarkan_tagihan(bot, {"pesanan": diperbarui})
        for p in diperbarui:
            if p["user_id"] != pembeli:
                await perbarui_dm(bot, p)


# ================= kirim tagihan =================

def embed_kartu(bot, tgl: str, pembeli: int, daftar: list[dict]) -> discord.Embed:
    orang = bot.db.orang(pembeli) or {"nama": "?", "bank": None, "qris": 0}
    tagih = [p for p in daftar if p["user_id"] != pembeli]
    harus, masuk = sum(p["harga"] for p in tagih), sum(p["harga"] for p in tagih if p["status"] == "lunas")
    sisa = sum(1 for p in tagih if p["status"] != "lunas")
    pendek = [f"{no}. <@{p['user_id']}> · **{rupiah(p['harga'])}** {IKON[p['status']]}"
              + (" _(yang beli)_" if p["user_id"] == pembeli else "") for no, p in enumerate(daftar, 1)]
    lengkap = [f"{b}\n-# {aman(isi_pesanan(p))}" for b, p in zip(pendek, daftar)]
    e = discord.Embed(
        title=f"🧾 Tagihan {orang['nama']} — {tanggal_cantik(tgl)}",
        color=discord.Color.orange() if sisa else discord.Color.green(),
        description=(f"Bayar ke <@{pembeli}>: {teks_rekening(orang, '**QRIS** (klik **Bayar**)')}\n\n"
                     # Kalau orangnya banyak, isi pesanannya disembunyikan supaya semua nama tetap muat.
                     f"{potong(lengkap if len(chr(10).join(lengkap)) <= 3500 else pendek, 3500)}")[:4096])
    penuh = 10 if not harus else masuk * 10 // harus
    e.add_field(name=f"Sisa {rupiah(harus - masuk)} · {sisa} orang belum lunas" if sisa else "🎉 Lunas semua",
                value=f"`{'▰' * penuh}{'▱' * (10 - penuh)}` {rupiah(masuk)} / {rupiah(harus)}\n"
                      f"Total belanja {rupiah(sum(p['harga'] for p in daftar))}", inline=False)
    e.set_footer(text="✅ lunas   🔎 menunggu konfirmasi   ⏳ belum bayar")
    return e


async def kartu(bot, tgl: str, pembeli: int) -> None:
    """Kirim kartu tagihan satu pembeli, atau perbarui yang sudah ada."""
    async with bot.kunci_pesan:
        b = bot.db.pembeli(tgl, pembeli)
        daftar = [p for p in bot.db.pesanan_hari(tgl, pembeli) if p["ditagih"]]
        if not b or not daftar:
            return
        kode = f"{tgl}:{pembeli}"
        lunas = all(p["status"] == "lunas" for p in daftar)
        isi = {"embed": embed_kartu(bot, tgl, pembeli, daftar), "view": wadah(*([] if lunas else [
            tombol("Bayar", "💵", "utang", Gaya.success), tombol("Tandai lunas", "✅", f"lunasi:{kode}")]),
            tombol("Ubah harga", "✏️", f"harga:{kode}"))}
        if b["kartu_message_id"]:
            try:
                await bot.pesan(b["kartu_channel_id"], b["kartu_message_id"]).edit(**isi)
                return
            except discord.NotFound:
                pass  # kartunya dihapus orang: kirim yang baru
            except discord.HTTPException as e:
                return log.warning("Kartu %s gagal diperbarui: %s", kode, e)
        tujuan = bot.atur.channel_tagihan or bot.atur.channel_rekap
        saluran = bot.saluran(tujuan)
        if saluran is None:
            raise RuntimeError(f"Channel tagihan {tujuan} tidak ketemu")
        pesan = await saluran.send(**isi, allowed_mentions=DIAM)
        bot.db.simpan_kartu(tgl, pembeli, pesan.channel.id, pesan.id)


def isi_dm(bot, p: dict) -> dict:
    lunas = p["status"] == "lunas"
    teks = (f"🧾 **Tagihan makan siangmu {'sudah lunas' if lunas else 'sudah siap'}!**\n\n"
            f"🍱 Pesanan: **{aman(isi_pesanan(p))}**\n"
            f"💰 Total: **{rupiah(p['harga'])}**\n"
            f"📅 Tanggal: {tanggal_cantik(p['tgl'])}\n"
            f"🛵 Dibeliin: <@{p['pembeli_id']}>\n")
    if lunas:
        return {"content": teks + "\n_Tidak ada yang perlu dibayar lagi. Makasih!_ ✅", "view": None}
    rekening = teks_rekening(bot.db.orang(p["pembeli_id"]), "**QRIS** di gambar ini")
    return {"content": teks + f"🏦 Bayar ke: {rekening}\n\n"
                              "_Sudah transfer? Kirim screenshot buktinya ke chat ini, ya. Makasih!_",
            "view": wadah(tombol("Bayar tunai", "💵", f"tunai:{p['pembeli_id']}"))}


async def perbarui_dm(bot, p: dict) -> None:
    if not p["dm_message_id"]:
        return
    try:
        gambar = [] if p["status"] == "lunas" else berkas_qris(bot, [p["pembeli_id"]])
        await bot.pesan(p["dm_channel_id"], p["dm_message_id"]).edit(**isi_dm(bot, p), attachments=gambar)
    except discord.HTTPException as e:
        log.warning("DM tagihan %s gagal diperbarui: %s", p["id"], e)


async def aksi_kirim(i: discord.Interaction, isi: str):
    bot, (tgl, pembeli) = i.client, pecah(isi, i.user.id)
    alasan = boleh_urus(bot, tgl, pembeli, i.user)
    if alasan:
        return await balas(i, alasan)
    await i.response.defer()
    hasil, baru = bot.db.kirim_tagihan(tgl, pembeli)
    if hasil != "ok":
        return await balas(i, {"sudah": "Tagihannya sudah dikirim 👍", "harga": "Masih ada harga yang kosong."}.get(
            hasil, "Tagihan belum bisa dikirim."))
    await i.edit_original_response(content="📨 Mengirim tagihan…", view=None)
    catatan = ""
    try:
        await kartu(bot, tgl, pembeli)
    except Exception as e:
        log.error("Kartu %s gagal dikirim: %s", isi, e)
        catatan = "\n⚠️ Kartu tagihan belum masuk ke channel. Bot akan mencoba lagi sendiri."
    await segarkan_harian(bot, tgl)
    gagal, jumlah = [], 0
    for p in bot.db.pesanan_hari(tgl, pembeli):
        if p["user_id"] not in baru or p["user_id"] == pembeli or p["harga"] == 0:
            continue
        pesan = await bot.kirim_dm(p["user_id"], **isi_dm(bot, p), files=berkas_qris(bot, [pembeli]))
        if pesan:
            jumlah += 1
            bot.db.simpan_dm(p["id"], pesan.channel.id, pesan.id)
        else:
            gagal.append(f"<@{p['user_id']}>")
    if gagal:
        catatan += "\n⚠️ DM-nya tertutup, kasih tahu langsung ya: " + potong(gagal, 1500).replace("\n", ", ")
    await i.edit_original_response(content=f"✅ Tagihan dikirim ke {jumlah} orang.{catatan}"[:2000], view=None)


# ================= lihat utang =================

def isi_utang(bot, uid: int, pembeli: int | None = None) -> tuple[str, discord.ui.View | None, list[discord.File]] | None:
    """Tagihan uid yang belum lunas, dikelompokkan per orang yang harus dibayar, plus gambar QRIS mereka."""
    semua = [p for p in bot.db.utang(uid) if pembeli in (None, p["pembeli_id"])]
    if not semua:
        return None
    baris, tunai = [], []
    for pid in dict.fromkeys(p["pembeli_id"] for p in semua):
        grup = [p for p in semua if p["pembeli_id"] == pid]
        belum = [p for p in grup if p["status"] == "belum"]
        baris.append(f"\n**Ke <@{pid}>** · {teks_rekening(bot.db.orang(pid), '**QRIS** di bawah')}")
        baris += [f"{IKON[p['status']]} {tanggal_cantik(p['tgl'])}: {rupiah(p['harga'])}"
                  + (" _(menunggu konfirmasi)_" if p["status"] == "menunggu" else "") for p in grup]
        if belum:
            total = sum(p["harga"] for p in belum)
            baris.append(f"Belum dibayar: **{rupiah(total)}**")
            nama = (bot.db.orang(pid) or {}).get("nama", "pembeli")
            tunai.append(tombol(f"Tunai ke {nama[:30]} ({rupiah(total)})", "💵", f"tunai:{pid}"))
    bayar_ke = list(dict.fromkeys(p["pembeli_id"] for p in semua if p["status"] == "belum"))
    if sum(1 for u in bayar_ke if (bot.db.orang(u) or {}).get("qris")) > QRIS_PER_PESAN:
        baris.append(f"_Hanya {QRIS_PER_PESAN} QRIS pertama yang tampil. Sisanya ada di DM tagihan masing-masing._")
    if tunai:
        baris.append("\nSudah transfer? Kirim **screenshot buktinya** lewat DM ke bot ini.")
    return potong(baris, 1700).strip(), wadah(*tunai[:20]) if tunai else None, berkas_qris(bot, bayar_ke)


async def aksi_utang(i: discord.Interaction, _=None):
    """Tombol Bayar / Tagihanku dan perintah /utang."""
    bot = i.client
    await i.response.defer(ephemeral=True, thinking=True)  # mengunggah QRIS bisa lebih dari 3 detik
    teks, view, gambar = isi_utang(bot, i.user.id) or ("Kamu tidak punya tagihan 🎉", None, [])
    piutang = bot.db.piutang(i.user.id)
    if piutang:
        teks += "\n\n**Yang belum bayar ke kamu:**\n" + potong(per_orang(piutang), 200 if len(teks) > 1500 else 600)
    if view and i.guild_id:
        view = wadah(*view.children, discord.ui.Button(
            label="Buka DM bot", emoji="📸", url=f"https://discord.com/users/{bot.user.id}"))
    await balas(i, teks, view, gambar)


def per_orang(daftar: list[dict]) -> list[str]:
    jumlah: Counter = Counter()
    for p in daftar:
        jumlah[p["user_id"]] += p["harga"]
    return [f"• <@{u}>: {rupiah(n)}" for u, n in jumlah.most_common()]


async def aksi_belum(i: discord.Interaction, _=None):
    semua = i.client.db.semua_utang()
    if not semua:
        return await balas(i, "Semua tagihan sudah lunas 🎉")
    baris = []
    for pid in dict.fromkeys(p["pembeli_id"] for p in semua):
        baris += [f"**Ke <@{pid}>:**", *per_orang([p for p in semua if p["pembeli_id"] == pid])]
    await balas(i, "💸 **Belum lunas**\n" + potong(baris, 1800))


# ================= bayar =================

def view_putusan(bid: int) -> list:
    return [tombol("Terima", "✅", f"terima:{bid}", Gaya.success), tombol("Tolak", "❌", f"tolak:{bid}", Gaya.danger)]


def teks_bayar(b: dict) -> str:
    cara = "bayar **tunai**" if b["cara"] == "tunai" else "kirim **bukti transfer**"
    hari = potong([f"• {tanggal_cantik(p['tgl'])}: {rupiah(p['harga'])}" for p in b["pesanan"]], 900)
    return f"💰 <@{b['pembayar_id']}> {cara} **{rupiah(b['total'])}**\n{hari}"


async def ajukan(bot, pembayar, pembeli: int, tanggal: list[str] | None, cara: str, lampiran=()) -> str:
    """Kunci tagihannya, teruskan ke pembeli, dan return kalimat untuk si pembayar."""
    b = bot.db.ajukan_bayar(pembayar.id, pembeli, tanggal, cara, bot.sekarang().isoformat())
    if not b:
        return "Tagihan itu sudah lunas atau sedang menunggu konfirmasi."
    try:
        berkas = [await a.to_file() for a in lampiran]
        pesan = await bot.kirim_dm(pembeli, content=teks_bayar(b) + "\n\nCek uangnya sudah masuk, lalu klik **Terima**.",
                                   view=wadah(*view_putusan(b["id"])), **({"files": berkas} if berkas else {}))
    except Exception as e:
        log.error("Pembayaran %s gagal diteruskan: %r", b["id"], e)
        pesan = None
    if not pesan:
        bot.db.batalkan_bayar(b["id"])
        return (f"Gagal meneruskan ke <@{pembeli}>, mungkin DM-nya tertutup. Kabari orangnya langsung, "
                "dia bisa klik **Tandai lunas** di kartu tagihan. Tagihanmu belum berubah.")
    bot.db.bayar_terkirim(b["id"])
    await segarkan_tagihan(bot, b)
    return (f"{'📨 Bukti' if cara == 'transfer' else '📨 Kabar bayar tunai'} **{rupiah(b['total'])}** sudah diteruskan ke "
            f"<@{pembeli}>. Tunggu dikonfirmasi ya!")


async def segarkan_tagihan(bot, b: dict) -> None:
    """Perbarui kartu dan pesan harian yang menyangkut pesanan-pesanan ini."""
    for tgl, pembeli in dict.fromkeys((p["tgl"], p["pembeli_id"]) for p in b["pesanan"]):
        try:
            await kartu(bot, tgl, pembeli)
        except Exception as e:  # uangnya sudah tercatat; tampilan tidak boleh menggagalkan
            log.error("Kartu %s gagal diperbarui: %s", tgl, e)
    for tgl in dict.fromkeys(p["tgl"] for p in b["pesanan"]):
        await segarkan_harian(bot, tgl)


async def aksi_tunai(i: discord.Interaction, pembeli: str):
    await i.response.defer(ephemeral=True, thinking=True)
    await balas(i, await ajukan(i.client, i.user, int(pembeli), None, "tunai"))


def bukti_valid(pesan) -> tuple[list, str | None]:
    semua = [a for a in pesan.attachments
             if (a.content_type or "").startswith("image/") or a.content_type == "application/pdf"][:4]
    if any(a.size > MAKS_FILE for a in semua) or sum(a.size for a in semua) > MAKS_FILE:
        return [], "Ukuran buktinya lebih dari 10 MB. Kirim screenshot yang lebih kecil ya."
    return semua, None


async def terima_dm(bot, pesan: discord.Message) -> None:
    """DM ke bot: gambar = bukti transfer."""
    utang = bot.db.utang(pesan.author.id)
    belum = [p for p in utang if p["status"] == "belum"]
    lampiran, masalah = bukti_valid(pesan)
    if masalah:
        return await pesan.reply(masalah)
    if not lampiran:
        if belum and bot.boleh_ingatkan_dm(pesan.author.id):
            await pesan.reply("Kalau sudah bayar, kirim **screenshot bukti transfernya** ke sini. "
                              "Cek tagihanmu lewat `/utang` di server.")
        return
    if not belum:
        if utang:
            ke = ", ".join(f"<@{u}>" for u in dict.fromkeys(p["pembeli_id"] for p in utang))
            return await pesan.reply(f"Pembayaranmu masih menunggu konfirmasi {ke}. "
                                     "Gambar ini tidak diteruskan, kirim langsung ke orangnya kalau perlu.")
        return await pesan.reply("Kamu tidak punya tagihan, jadi gambar ini tidak diteruskan ke siapa-siapa 👍")
    if len(belum) == 1:
        return await pesan.reply(await ajukan(bot, pesan.author, belum[0]["pembeli_id"], None, "transfer", lampiran))
    opsi = []
    for pid in dict.fromkeys(p["pembeli_id"] for p in belum):
        grup = [p for p in belum if p["pembeli_id"] == pid]
        nama = (bot.db.orang(pid) or {}).get("nama", "pembeli")[:40]
        if len(grup) > 1:
            opsi.append(discord.SelectOption(label=f"Semua ke {nama}: {rupiah(sum(p['harga'] for p in grup))}",
                                             value=f"semua:{pid}", description=f"{len(grup)} tagihan", emoji="💰"))
        opsi += [discord.SelectOption(label=f"{nama}, {tanggal_cantik(p['tgl'])}: {rupiah(p['harga'])}",
                                      value=f"hari:{p['tgl']}", emoji="🧾") for p in grup]
    await pesan.reply("📸 Bukti diterima! Transfer ini buat tagihan yang mana?",
                      view=wadah(pilihan("Pilih tagihannya…", f"bukti:{pesan.id}", opsi)))


async def aksi_bukti(i: discord.Interaction, pesan_id: str):
    bot, (jenis, _, nilai) = i.client, i.data["values"][0].partition(":")
    await i.response.defer()
    try:
        pesan = await i.channel.fetch_message(int(pesan_id))
    except discord.HTTPException:
        return await i.edit_original_response(content="Gambarnya sudah tidak ada. Kirim ulang buktinya ya.", view=None)
    if pesan.author.id != i.user.id:
        return
    lampiran, _ = bukti_valid(pesan)
    if jenis == "semua":
        pembeli, tanggal = int(nilai), None
    else:
        p = bot.db.pesanan(nilai, i.user.id)
        pembeli, tanggal = (p or {}).get("pembeli_id") or 0, [nilai]
    if not lampiran:
        return await i.edit_original_response(content="Gambarnya sudah tidak ada. Kirim ulang buktinya ya.", view=None)
    await i.edit_original_response(content="📨 Meneruskan bukti…", view=None)
    await i.edit_original_response(content=await ajukan(bot, i.user, pembeli, tanggal, "transfer", lampiran), view=None)


async def _putuskan(i: discord.Interaction, bid: str, terima: bool):
    bot = i.client
    await i.response.defer()
    hasil = bot.db.putuskan_bayar(int(bid), i.user.id, terima)
    if hasil == "bukan":
        return await balas(i, "Cuma yang beli yang bisa mengonfirmasi pembayaran ini.")
    b = bot.db.bayar(int(bid))
    if hasil != "ok":
        akhir = {"terima": "sudah diterima ✅", "tolak": "sudah ditolak ❌"}.get((b or {}).get("status"), "sudah tidak berlaku")
        return await balas(i, f"Pembayaran ini {akhir}.")
    await i.edit_original_response(
        content=f"{teks_bayar(b)}\n\n" + ("✅ **Diterima, sudah lunas.**" if terima else "❌ **Ditolak, statusnya kembali belum bayar.**"),
        view=None)
    await bot.kirim_dm(b["pembayar_id"], content=(
        f"✅ Pembayaran **{rupiah(b['total'])}** ke <@{b['pembeli_id']}> sudah diterima. Makasih! 🎉" if terima else
        f"❌ Pembayaran **{rupiah(b['total'])}** ditolak <@{b['pembeli_id']}>. Cek lagi transfernya atau tanya orangnya, "
        "lalu kirim bukti yang benar ke sini."))
    await segarkan_tagihan(bot, b)


async def aksi_terima(i, bid: str):
    await _putuskan(i, bid, True)


async def aksi_tolak(i, bid: str):
    await _putuskan(i, bid, False)


async def aksi_lunasi(i: discord.Interaction, isi: str):
    """Pembeli menandai lunas sendiri, untuk yang bayar langsung atau DM-nya tertutup."""
    bot, (tgl, pembeli) = i.client, pecah(isi, i.user.id)
    milik = [p for p in bot.db.pesanan_hari(tgl, pembeli) if p["ditagih"]]
    if pembeli != i.user.id or not milik:
        return await balas(i, "Cuma yang beli yang bisa menandai lunas.")
    belum = [p for p in milik if p["status"] != "lunas"]
    if not belum:
        return await balas(i, "Semua sudah lunas 🎉")
    opsi = [discord.SelectOption(label=f"{p['nama'][:50]}: {rupiah(p['harga'])}", value=str(p["user_id"]),
                                 emoji=IKON[p["status"]]) for p in belum]
    await balas(i, "Siapa yang uangnya sudah kamu terima?"
                + ("\n_Hanya 25 pertama yang tampil. Ulangi untuk sisanya._" if len(opsi) > 25 else ""),
                wadah(pilihan("Pilih orangnya…", f"lunasi2:{tgl}", opsi, 25)))


async def aksi_lunasi2(i: discord.Interaction, tgl: str):
    bot = i.client
    await i.response.defer()
    uids = bot.db.tandai_lunas(tgl, i.user.id, [int(v) for v in i.data["values"]])
    await i.edit_original_response(
        content="✅ Ditandai lunas: " + ", ".join(f"<@{u}>" for u in uids) if uids else "Tidak ada yang berubah.", view=None)
    if not uids:
        return
    await segarkan_tagihan(bot, {"pesanan": [{"tgl": tgl, "pembeli_id": i.user.id}]})
    for u in uids:
        await bot.kirim_dm(u, content=f"✅ Tagihan {tanggal_cantik(tgl)} sudah ditandai lunas oleh <@{i.user.id}>. Makasih! 🎉")


# ================= pengingat & rekap bulanan =================

async def ingatkan(bot, uid: int, pembeli: int | None = None) -> bool:
    if not any(p["status"] == "belum" and pembeli in (None, p["pembeli_id"]) for p in bot.db.utang(uid)):
        return False
    teks, view, gambar = isi_utang(bot, uid, pembeli)
    return await bot.kirim_dm(uid, content=f"👋 Pengingat, tagihan makan siangmu belum lunas:\n{teks}", view=view,
                              files=gambar) is not None


async def aksi_ingatkan(i: discord.Interaction):
    bot = i.client
    orang = list(dict.fromkeys(p["user_id"] for p in bot.db.piutang(i.user.id) if p["status"] == "belum"))
    if not orang:
        return await balas(i, "Tidak ada yang perlu diingatkan 🎉")
    if not bot.db.pasang_tanda(f"ingatkan:{bot.hari_ini()}:{i.user.id}"):
        return await balas(i, "Hari ini kamu sudah mengirim pengingat. Coba lagi besok ya.")
    await i.response.defer(ephemeral=True, thinking=True)
    gagal = [u for u in orang if not await ingatkan(bot, u, i.user.id)]
    teks = f"📨 Pengingat dikirim ke {len(orang) - len(gagal)} orang."
    if gagal:
        teks += "\n⚠️ DM-nya tertutup: " + ", ".join(f"<@{u}>" for u in gagal)
    await balas(i, teks)


async def pengingat_mingguan(bot, tgl: str, coba: bool = False) -> tuple[list[int], list[int]]:
    """
    Tiap orang ditandai sebelum dikirimi, jadi restart di tengah jalan tidak mengirim dobel.
    coba=True: kirim sekarang tanpa menandai, supaya jadwal aslinya tidak ikut terlewat. Return (terkirim, gagal).
    """
    hasil: dict[int, bool] = {}
    for uid in dict.fromkeys(p["user_id"] for p in bot.db.semua_utang() if p["status"] == "belum"):
        if coba or bot.db.pasang_tanda(f"mingguan:{tgl}:{uid}"):
            hasil[uid] = await ingatkan(bot, uid)
    menunggu = bot.db.bayar_menunggu()
    for pid in dict.fromkeys(b["pembeli_id"] for b in menunggu):
        if coba or bot.db.pasang_tanda(f"konfirmasi:{tgl}:{pid}"):
            for b in [b for b in menunggu if b["pembeli_id"] == pid][:10]:
                ok = await bot.kirim_dm(pid, content=f"🔎 Masih menunggu konfirmasi kamu:\n{teks_bayar(b)}",
                                        view=wadah(*view_putusan(b["id"])))
                hasil[pid] = hasil.get(pid, True) and ok is not None
    return [u for u, ok in hasil.items() if ok], [u for u, ok in hasil.items() if not ok]


def embed_bulanan(bot, bulan: str) -> discord.Embed | None:
    r = bot.db.rekap_bulan(bulan)
    if not r["baris"]:
        return None
    tagih = [b for b in r["baris"] if b["ditagih"]]
    sisa = [b for b in tagih if b["status"] != "lunas"]
    menu = Counter(b["menu"] for b in r["baris"]).most_common(3)
    beli = Counter(p for _, p in {(b["tgl"], b["pembeli_id"]) for b in tagih}).most_common(3)
    e = discord.Embed(title=f"📊 Rekap makan siang {BULAN[int(bulan[5:]) - 1]} {bulan[:4]}", color=discord.Color.gold())
    e.add_field(name="Titipan", value=f"{len(r['baris'])} titipan di {r['hari']} hari")
    e.add_field(name="Total belanja", value=rupiah(sum(b["harga"] for b in tagih)))
    e.add_field(name="Belum lunas", value=rupiah(sum(b["harga"] for b in sisa)) if sisa else "Lunas semua 🎉")
    e.add_field(name="Menu terlaris", value="\n".join(f"{aman(m)} ×{n}" for m, n in menu))
    if beli:
        e.add_field(name="Paling sering beliin", value="\n".join(f"<@{u}> ×{n}" for u, n in beli))
    tanpa = len(r["baris"]) - len(tagih)
    if tanpa:
        e.set_footer(text=f"{tanpa} titipan belum ditagih, jadi tidak masuk total belanja.")
    return e


async def rekap_bulanan(bot, bulan: str, coba: bool = False) -> bool:
    """coba=True: kirim sekarang tanpa menandai, jadi yang asli tetap terkirim tanggal 1. Return terkirim atau tidak."""
    if not coba and bot.db.ada_tanda(f"bulanan:{bulan}"):
        return False
    e = embed_bulanan(bot, bulan)
    if e:
        saluran = bot.saluran(bot.atur.channel_rekap)
        if saluran is None:
            raise RuntimeError(f"Channel #{bot.atur.channel_rekap} tidak ketemu")
        await saluran.send(embed=e, allowed_mentions=DIAM, **({} if coba else {"nonce": f"bulanan-{bulan}"}))
    if not coba:
        bot.db.pasang_tanda(f"bulanan:{bulan}")
    return e is not None
