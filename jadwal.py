"""
Jadwal otomatis. Tiap 30 detik semua langkah dicek; masing-masing berdiri sendiri, jadi satu yang gagal
tidak mematikan yang lain. Yang gagal dicoba lagi dengan jeda makin lama, dan admin dikabari sekali.
"""

import logging
from datetime import date, datetime, time, timedelta

import tagihan
import titipan

log = logging.getLogger("nitip")
JEDA_MAKS = 600
SIMPAN_CADANGAN = 14
PERINGATAN_PEMBELI = 20  # menit sebelum titipan ditutup
JAM_ISI_HARGA = (time(13), time(15))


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


async def belum_ada_pembeli(bot):
    """Sekali sehari, menjelang tutup: kabari channel kalau masih ada titipan tanpa pembeli."""
    kini, tgl = bot.sekarang(), bot.hari_ini()
    h, kunci = bot.db.hari(tgl), f"tanpapembeli:{tgl}:"
    sisa = datetime.combine(kini.date(), bot.atur.jam_tutup, kini.tzinfo) - kini
    if not h or not h["buka"] or h["manual"] or not h["message_id"] or not timedelta(0) < sisa <= timedelta(minutes=PERINGATAN_PEMBELI):
        return
    if any(not p["pembeli_id"] for p in bot.db.pesanan_hari(tgl)) and not bot.db.ada_tanda(kunci):
        await titipan.kabari_tanpa_pembeli(bot, tgl, -(-int(sisa.total_seconds()) // 60))
        bot.db.pasang_tanda(kunci)


async def isi_harga(bot):
    """Pembeli yang belum mengirim tagihan diingatkan jam 13:00 dan 15:00. Titipan yang dibuka manual tidak punya jam, jadi dilewati."""
    tgl, h = bot.hari_ini(), bot.db.hari(bot.hari_ini())
    lewat = [j for j in JAM_ISI_HARGA if bot.sekarang().time() >= j]
    if not lewat or not h or h["buka"] or h["manual"]:
        return
    for b in bot.db.semua_pembeli(tgl):
        # PC baru nyala jam 15:30? Cukup satu pengingat. Ditandai dulu, supaya restart tidak mengirim dobel.
        baru = [bot.db.pasang_tanda(f"isiharga:{tgl}:{b['user_id']}:{j:%H}") for j in lewat]
        if baru[-1]:
            await tagihan.ingatkan_isi_harga(bot, tgl, b["user_id"], len(lewat) > 1)


async def kartu(bot):
    for tgl, pembeli in bot.db.kartu_tertunda():
        await tagihan.kartu(bot, tgl, pembeli)


async def pengingat(bot):
    kini = bot.sekarang()
    if kini.weekday() == 4 and kini.time() >= bot.atur.jam_pengingat and not alasan_libur(bot, bot.hari_ini()):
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


LANGKAH = [("pesan standby", titipan.pasang_panel), ("tutup titipan", tutup), ("buka titipan", buka),
           ("peringatan pembeli", belum_ada_pembeli), ("pengingat isi harga", isi_harga), ("kartu tagihan", kartu),
           ("DM daftar belanja", titipan.susulkan_belanja), ("DM tagihan", tagihan.susulkan_tagihan),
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
