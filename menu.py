"""
Perintah /menu: admin mengubah tempat, menu, dan harga dari Discord. Hasilnya ditulis ke menu.txt dan katalog.json
(yang lama disalin dulu ke data/cadangan), lalu langsung dipakai tanpa restart.
"""

import json
import logging
import shutil

import discord

from harga import baca_harga, rupiah
from impor_menu import tulis_json
from pengaturan import baca_katalog, baca_menu, baca_pilihan, baris_menu
from titipan import Form, Gaya, admin, aman, balas, pilihan, potong, rapi, tombol, wadah

log = logging.getLogger("nitip")
MAKS_TEMPAT, MAKS_ISI = 22, 75  # 75 = 3 kolom pilihan di popup Nitip, masing-masing 25
EMOJI = {"🍽️": "Umum", "🍗": "Ayam", "🍛": "Nasi", "🍜": "Mie", "🥣": "Bakso, soto", "🥗": "Sayur", "🍢": "Sate", "🐟": "Ikan", "🥩": "Daging",
         "🍔": "Burger", "🍕": "Pizza", "🍣": "Jepang", "🥟": "Dimsum", "🥪": "Roti", "🧋": "Boba", "🥤": "Minuman", "☕": "Kopi", "🍦": "Es krim", "🍰": "Kue"}
CONTOH = "[Makanan]\nNasi goreng = 15000\nMie goreng = 14k\n\n[Minuman]\nEs teh = 5000"
KHUSUS = "Perintah ini khusus admin."


def teks_menu(grup: dict[str, list]) -> str:
    """Isi satu tempat, dalam bentuk yang bisa diedit dan dibaca lagi oleh baca_teks()."""
    return "\n\n".join("\n".join([f"[{k}]", *(f"{n} = {h}" for n, h in isi)]) for k, isi in grup.items())


def baca_teks(teks: str) -> tuple[dict[str, list], list[str]]:
    """Return (menu per kategori, baris yang bermasalah)."""
    grup, masalah, sudah, kategori = {}, [], set(), "Menu"
    for baris in filter(None, map(str.strip, teks.splitlines())):
        if baris.startswith("[") and baris.endswith("]"):
            kategori = rapi(baris[1:-1].replace("|", "/"), 45) or "Menu"
            continue
        nama, sama_dengan, harga = baris.rpartition("=")
        nama, nilai = rapi(nama, 200), baca_harga(harga)
        alasan = ("" if sama_dengan else "belum ada tanda =") or ("" if nama else "namanya kosong") or (
            "namanya lebih dari 80 huruf" if len(nama) > 80 else "") or ("harganya tidak terbaca" if nilai is None else "") or (
            "namanya dobel" if nama.lower() in sudah else "")
        if alasan:
            masalah.append(f"{baris[:80]} ({alasan})")
            continue
        sudah.add(nama.lower())
        grup.setdefault(kategori, []).append([nama, nilai])
    if len(sudah) > MAKS_ISI:
        masalah.append(f"Isinya {len(sudah)}, maksimal {MAKS_ISI} per tempat")
    return grup, masalah


def beda(lama: dict[str, list], baru: dict[str, list]) -> list[str]:
    dulu, kini = ({n: h for isi in x.values() for n, h in isi} for x in (lama, baru))
    return ([f"➕ {aman(n)} {rupiah(h)}" for n, h in kini.items() if n not in dulu]
            + [f"✏️ {aman(n)} {rupiah(dulu[n])} → **{rupiah(h)}**" for n, h in kini.items() if n in dulu and dulu[n] != h]
            + [f"🗑️ {aman(n)}" for n in dulu if n not in kini])


def simpan(bot, tempat: str, grup: dict[str, list] | None, emoji: str | None = None) -> None:
    """
    grup=None: hapus tempatnya. emoji: tempat baru. Berkasnya dibaca ulang dulu, jadi yang diedit tangan tidak tertimpa.
    ValueError kalau berkasnya rusak; berkas dan menu yang sedang dipakai tidak berubah.
    """
    folder = bot.atur.folder_menu
    f_menu, f_katalog, f_pilihan = folder / "menu.txt", folder / "katalog.json", folder / "pilihan.json"
    try:
        baca_menu(f_menu), baca_katalog(f_katalog), baca_pilihan(f_pilihan)
    except SystemExit as e:  # di sini tidak boleh ikut mematikan bot
        raise ValueError(str(e)) from None
    cadangan = bot.atur.folder_data / "cadangan" / f"menu-{bot.sekarang():%Y%m%d-%H%M%S-%f}"
    cadangan.mkdir(parents=True, exist_ok=True)
    for f in (f_menu, f_katalog, f_pilihan):
        if f.exists():
            shutil.copy2(f, cadangan)
    katalog = json.loads(f_katalog.read_text(encoding="utf-8"))
    if grup:
        katalog[tempat] = grup
    else:
        katalog.pop(tempat, None)
    tulis_json(f_katalog, katalog)
    if emoji or grup is None:
        baris = f_menu.read_text(encoding="utf-8").rstrip("\n").split("\n")
        baris = [*baris, f"{emoji} {tempat}"] if emoji else [b for b in baris if (baris_menu(b) or ("", ""))[1] != tempat]
        sementara = f_menu.with_suffix(".baru")
        sementara.write_text("\n".join(baris) + "\n", encoding="utf-8")
        sementara.replace(f_menu)
    if grup is None and f_pilihan.exists():
        opsi = json.loads(f_pilihan.read_text(encoding="utf-8"))
        if opsi.pop(tempat, None):
            tulis_json(f_pilihan, opsi)
    bot.atur.menu, bot.atur.katalog, bot.atur.pilihan = baca_menu(f_menu), baca_katalog(f_katalog), baca_pilihan(f_pilihan)


# ================= tampilan =================

def isi_awal(bot) -> tuple[str, discord.ui.View]:
    menu = bot.atur.menu
    penuh = len(menu) >= MAKS_TEMPAT
    opsi = [discord.SelectOption(label=n, value=n, emoji=e, description=f"{j} menu" if (j := sum(map(len, bot.atur.katalog.get(n, {}).values())))
                                 else "Belum ada daftar menunya") for e, n in menu]
    return (f"📋 **Mau ubah menu tempat mana?** ({len(menu)} tempat{', udah penuh' if penuh else ''})",
            wadah(pilihan("Pilih tempatnya…", "menu", opsi), tombol("Tambah tempat", "➕", "menubaru", mati=penuh)))


def isi_tempat(bot, tempat: str, awalan: str = "") -> tuple[str, discord.ui.View]:
    grup = bot.atur.katalog.get(tempat, {})
    baris = [b for k, isi in grup.items() for b in (f"**{aman(k)}**", *(f"• {aman(n)} · {rupiah(h)}" for n, h in isi))]
    teks = f"{awalan}📋 **{aman(tempat)}**\n" + (potong(baris, 1900 - len(awalan) - 100)
                                               or "_Belum ada daftar menunya. Yang nitip ngetik sendiri pesanannya._")
    return teks, wadah(tombol("Ubah menu & harga", "✏️", f"menuubah:{tempat}", Gaya.success),
                       tombol("Hapus tempat", "🗑️", f"menuhapus:{tempat}", Gaya.danger), tombol("Tempat lain", "↩️", "menuawal"))


class FormMenu(Form):
    """tempat=None: tempat baru. draf = (nama, teks) yang tadi gagal disimpan."""

    def __init__(self, bot, tempat: str | None, draf: tuple[str, str] | None = None):
        super().__init__(title=f"✏️ {tempat}"[:45] if tempat else "➕ Tempat baru")
        ui = discord.ui
        self.tempat, self.awal = tempat, teks_menu(bot.atur.katalog.get(tempat, {}))
        nama, teks = draf or ("", self.awal)
        self.nama = self.emoji = None
        if not tempat:
            self.nama = ui.TextInput(max_length=60, default=nama or None, placeholder="contoh: Warteg Bahari")
            self.emoji = ui.Select(required=False, placeholder="🍽️ Umum", options=[
                discord.SelectOption(label=k, value=e, emoji=e) for e, k in EMOJI.items()])
            self.add_item(ui.Label(text="Nama tempat", component=self.nama))
            self.add_item(ui.Label(text="Gambar", component=self.emoji))
        self.isi = ui.TextInput(style=discord.TextStyle.paragraph, required=False, max_length=4000, default=teks or None, placeholder=CONTOH)
        self.add_item(ui.Label(text="Menu dan harga", component=self.isi,
                               description="Satu baris satu menu: nama = harga. Judul kategori pakai [ ]. Hapus baris = hapus menu."))

    async def on_submit(self, i: discord.Interaction):
        bot = i.client
        if not admin(i.user):
            return await balas(i, KHUSUS)
        tempat = self.tempat or rapi(self.nama.value, 60)
        grup, masalah = baca_teks(self.isi.value)
        if not self.tempat:
            masalah = [m for m in [salah_nama(bot, tempat)] if m] + masalah
        elif tempat not in [n for _, n in bot.atur.menu]:
            masalah = ["Tempat ini baru aja dihapus"]
        elif teks_menu(bot.atur.katalog.get(tempat, {})) != self.awal:
            masalah = ["Menunya baru aja diubah orang lain. Klik **Tempat lain**, lalu buka lagi tempat ini"]
        if masalah:
            bot.draf_menu[i.user.id, self.tempat] = (tempat, self.isi.value)
            return await i.response.edit_message(
                content="⚠️ **Belum kusimpan.** Yang perlu dibenerin:\n" + potong([f"• {aman(m)}" for m in masalah], 1500)
                        + "\nTulisanmu masih ada, klik **Lanjut edit**.",
                view=wadah(tombol("Lanjut edit", "✏️", f"menuubah:{self.tempat}" if self.tempat else "menubaru", Gaya.success),
                           tombol("Tempat lain", "↩️", "menuawal")))
        lama = bot.atur.katalog.get(tempat, {})
        if self.tempat and grup == lama:
            teks, view = isi_tempat(bot, tempat, "Nggak ada yang berubah.\n\n")
            return await i.response.edit_message(content=teks, view=view)
        try:
            simpan(bot, tempat, grup, None if self.tempat else (self.emoji.values or ["🍽️"])[0])
        except (OSError, ValueError) as e:
            log.error("Menu %s gagal disimpan: %s", tempat, e)
            bot.draf_menu[i.user.id, self.tempat] = (tempat, self.isi.value)
            return await balas(i, f"Belum bisa disimpan: {aman(str(e))[:1500]}")
        bot.draf_menu.pop((i.user.id, self.tempat), None)
        log.info("Menu %s diubah oleh %s", tempat, i.user.id)
        ubah = potong(beda(lama, grup), 800) or "Urutan atau kategorinya berubah."
        teks, view = isi_tempat(bot, tempat, f"✅ **Udah kusimpan~** Langsung kepakai.\n{ubah}\n\n")
        await i.response.edit_message(content=teks, view=view)


def salah_nama(bot, nama: str) -> str | None:
    if len(bot.atur.menu) >= MAKS_TEMPAT:
        return f"Tempatnya udah {MAKS_TEMPAT}, itu batasnya. Hapus satu dulu"
    if not nama or not nama[0].isalnum():
        return "Nama tempatnya harus diawali huruf atau angka"
    if nama.lower() in ["lain-lain", *(n.lower() for _, n in bot.atur.menu)]:
        return f"{nama} udah ada"
    return None


# ================= klik =================

async def perintah(i: discord.Interaction):
    if not admin(i.user):
        return await balas(i, KHUSUS)
    await balas(i, *isi_awal(i.client))


async def _boleh(i: discord.Interaction, tempat: str | None = None) -> bool:
    if not admin(i.user):
        await balas(i, KHUSUS)
        return False
    if tempat is not None and tempat not in [n for _, n in i.client.atur.menu]:
        teks, view = isi_awal(i.client)
        await i.response.edit_message(content=f"Tempat itu udah nggak ada.\n{teks}", view=view)
        return False
    return True


async def aksi_awal(i: discord.Interaction, _=None):
    if await _boleh(i):
        teks, view = isi_awal(i.client)
        await i.response.edit_message(content=teks, view=view)


async def aksi_menu(i: discord.Interaction, _=None):
    tempat = i.data["values"][0]
    if await _boleh(i, tempat):
        i.client.draf_menu.pop((i.user.id, tempat), None)
        teks, view = isi_tempat(i.client, tempat)
        await i.response.edit_message(content=teks, view=view)


async def aksi_ubah(i: discord.Interaction, tempat: str):
    if not await _boleh(i, tempat):
        return
    if len(teks_menu(i.client.atur.katalog.get(tempat, {}))) > 4000:
        return await balas(i, "Menunya kepanjangan buat popup Discord. Ubah lewat `katalog.json` ya.")
    await i.response.send_modal(FormMenu(i.client, tempat, i.client.draf_menu.get((i.user.id, tempat))))


async def aksi_baru(i: discord.Interaction, _=None):
    if await _boleh(i):
        await i.response.send_modal(FormMenu(i.client, None, i.client.draf_menu.get((i.user.id, None))))


def masih_dipakai(bot, tempat: str) -> str | None:
    tgl = bot.hari_ini()
    if len(bot.atur.menu) < 2:
        return "Ini tempat terakhir, jadi nggak bisa dihapus."
    if (bot.db.hari(tgl) or {}).get("buka") and (tempat in bot.db.klaim(tgl) or any(p["menu"] == tempat for p in bot.db.pesanan_hari(tgl))):
        return "Hari ini masih ada yang nitip atau beli di sini. Hapusnya setelah titipan ditutup ya."
    return None


async def aksi_hapus(i: discord.Interaction, tempat: str):
    if not await _boleh(i, tempat):
        return
    alasan = masih_dipakai(i.client, tempat)
    if alasan:
        return await balas(i, alasan)
    await i.response.edit_message(content=f"🗑️ Hapus **{aman(tempat)}** beserta semua menunya? Tagihan yang lama tetap ada.", view=wadah(
        tombol("Ya, hapus", "🗑️", f"menuhapus2:{tempat}", Gaya.danger), tombol("Nggak jadi", "↩️", "menuawal")))


async def aksi_hapus2(i: discord.Interaction, tempat: str):
    if not await _boleh(i, tempat):
        return
    alasan = masih_dipakai(i.client, tempat)
    if alasan:
        return await balas(i, alasan)
    try:
        simpan(i.client, tempat, None)
    except (OSError, ValueError) as e:
        log.error("Tempat %s gagal dihapus: %s", tempat, e)
        return await balas(i, f"Belum bisa dihapus: {aman(str(e))[:1500]}")
    log.info("Tempat %s dihapus oleh %s", tempat, i.user.id)
    teks, view = isi_awal(i.client)
    await i.response.edit_message(content=f"✅ **{aman(tempat)}** udah kuhapus.\n{teks}", view=view)
