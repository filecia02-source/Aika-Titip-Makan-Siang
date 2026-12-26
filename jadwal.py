"""
Jadwal otomatis. Tiap 30 detik semua langkah dicek; masing-masing berdiri sendiri, jadi satu yang gagal
tidak mematikan yang lain. Yang gagal dicoba lagi dengan jeda makin lama, dan admin dikabari sekali.
"""

import logging
from datetime import date, timedelta

import tagihan
import titipan

log = logging.getLogger("nitip")
JEDA_MAKS = 600
SIMPAN_CADANGAN = 14


def alasan_libur(bot, tgl: str) -> str | None:
    d = date.fromisoformat(tgl)
    if bot.atur.libur_weekend and d.weekday() >= 5:
        return "akhir pekan"
    return bot.atur.libur.get(tgl) or bot.db.libur().get(tgl)


async def tutup(bot):
    kini, hari_ini = bot.sekarang(), bot.hari_ini()
    for h in bot.db.hari_terbuka():
        lewat = h["tgl"] < hari_ini
        if lewat or (not h["manual"] and kini.time() >= bot.atur.jam_tutup):
            await titipan.tutup(bot, h["tgl"])
    for tgl in bot.db.rekap_tertunda():
        await titipan.kirim_rekap(bot, tgl)


async def buka(bot):
    tgl = bot.hari_ini()
    if not bot.atur.jam_buka <= bot.sekarang().time() < bot.atur.jam_tutup or alasan_libur(bot, tgl):
        return
    h = bot.db.hari(tgl)
    if h and (h["message_id"] or not h["buka"]):
        return
    saluran = bot.saluran(bot.atur.channel_nitip)
    if saluran is None:
        raise RuntimeError(f"Channel #{bot.atur.channel_nitip} tidak ketemu")
    await titipan.buka(bot, tgl, saluran, otomatis=True)


async def kartu(bot):
    for tgl, pembeli in bot.db.kartu_tertunda():
        await tagihan.kartu(bot, tgl, pembeli)


async def pengingat(bot):
    kini = bot.sekarang()
    if kini.weekday() == 4 and kini.time() >= bot.atur.jam_pengingat:
        await tagihan.pengingat_mingguan(bot, bot.hari_ini())


async def bulanan(bot):
    """Tanggal 1 jam buka. Kalau PC mati hari itu, disusulkan sampai tanggal 7."""
    kini = bot.sekarang()
    if kini.day <= 7 and kini.time() >= bot.atur.jam_buka:
        akhir_bulan_lalu = kini.date().replace(day=1) - timedelta(days=1)
        await tagihan.rekap_bulanan(bot, akhir_bulan_lalu.strftime("%Y-%m"))


async def cadangan(bot):
    folder = bot.atur.folder_data / "cadangan"
    tujuan = folder / f"titipan-{bot.hari_ini()}.db"
    if tujuan.exists():
        return
    bot.db.cadangkan(tujuan)
    for lama in sorted(folder.glob("titipan-????-??-??.db"))[:-SIMPAN_CADANGAN]:
        lama.unlink()


LANGKAH = [("pesan standby", titipan.pasang_panel), ("tutup titipan", tutup), ("buka titipan", buka), ("kartu tagihan", kartu),
           ("pengingat Jumat", pengingat), ("rekap bulanan", bulanan), ("cadangan data", cadangan)]


class Jadwal:
    def __init__(self, bot):
        self.bot = bot
        self.gagal: dict[str, tuple[int, object]] = {}  # langkah -> (berapa kali, kapan boleh coba lagi)

    async def detak(self):
        for nama, langkah in LANGKAH:
            kali, nanti = self.gagal.get(nama, (0, None))
            kini = self.bot.sekarang()
            if nanti and kini < nanti:
                continue
            try:
                await langkah(self.bot)
            except Exception as e:
                kali += 1
                self.gagal[nama] = (kali, kini + timedelta(seconds=min(JEDA_MAKS, 30 * 2 ** min(kali - 1, 10))))
                log.error("Jadwal '%s' gagal (ke-%d): %r", nama, kali, e)
                if kali == 1:
                    await self.bot.kabari_admin(f"⚠️ **{nama}** gagal: {e}\nBot akan mencoba lagi sendiri. "
                                                "Cek nama channel di `.env` dan izin bot di channel itu.")
            else:
                if kali:
                    del self.gagal[nama]
                    log.info("Jadwal '%s' sudah normal lagi", nama)
                    await self.bot.kabari_admin(f"✅ **{nama}** sudah normal lagi.")
