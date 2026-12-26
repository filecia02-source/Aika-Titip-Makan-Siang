"""
Alat bantu selama bot masih dicoba. Perintah /tes-ulang hanya terdaftar kalau MODE_TES=true di .env.
"""

import logging

import discord

import tagihan
import titipan
from pengaturan import BULAN

log = logging.getLogger("nitip")
AKSI = {"ulang": "Mulai hari ini dari kosong", "pengingat": "Coba pengingat Jumat (DM ke semua yang belum bayar)",
        "bulanan": "Coba rekap bulanan (data bulan ini)"}


async def jalankan(bot, aksi: str, saluran) -> str:
    """Return kalimat untuk admin yang menjalankan."""
    return await {"ulang": ulang, "pengingat": pengingat, "bulanan": bulanan}[aksi](bot, saluran)


async def ulang(bot, saluran) -> str:
    """Hapus data hari ini (setelah dicadangkan), lalu buka titipan baru. Rekening, QRIS, dan hari lain tidak disentuh."""
    tgl = bot.hari_ini()
    async with bot.kunci:
        cadangan = bot.atur.folder_data / "cadangan" / f"sebelum-tes-ulang-{bot.sekarang():%Y%m%d-%H%M%S-%f}.db"
        bot.db.cadangkan(cadangan)
        h = bot.db.hari(tgl)
        lama = bot.db.kosongkan_hari(tgl)
    log.info("Tes ulang %s: %d titipan dihapus, cadangan %s", tgl, lama["titipan"], cadangan.name)
    manual = bot.sekarang().time() >= bot.atur.jam_tutup
    tujuan = bot.saluran(bot.atur.channel_nitip) or saluran
    await titipan.buka(bot, tgl, tujuan, manual=manual)
    for cid, mid in lama["pesan"]:
        tanda = "🧪 _Dari tes sebelumnya, sudah tidak berlaku._"
        isi = titipan.jadi_kartu(discord.ui.TextDisplay(tanda)) if h and mid == h["message_id"] else {"content": tanda, "view": None}
        try:
            await bot.pesan(cid, mid).edit(**isi)
        except discord.HTTPException as e:
            log.warning("Pesan tes lama %s gagal ditandai: %s", mid, e)
    if lama["lain"]:
        await tagihan.segarkan_tagihan(bot, {"pesanan": lama["lain"]})
    return (f"🧪 Hari ini mulai dari kosong. {lama['titipan']} titipan lama dihapus, rekening dan QRIS tetap ada.\n"
            f"Titipan baru dibuka di <#{tujuan.id}>. "
            + ("Tutupnya manual lewat `/nitip-tutup`." if manual else f"Tutup otomatis jam {bot.atur.jam_tutup:%H:%M}.")
            + f"\n-# Data lama: data/cadangan/{cadangan.name}")


async def pengingat(bot, _) -> str:
    terkirim, gagal = await tagihan.pengingat_mingguan(bot, bot.hari_ini(), coba=True)
    if not terkirim and not gagal:
        return "🧪 Tidak ada yang belum bayar, jadi tidak ada pengingat yang dikirim."
    return (f"🧪 Pengingat dikirim ke {len(terkirim)} orang. Jadwal Jumat yang asli tetap jalan."
            + ("\n⚠️ DM-nya tertutup: " + titipan.potong([f"<@{u}>" for u in gagal], 1500).replace("\n", ", ") if gagal else ""))


async def bulanan(bot, _) -> str:
    kini = bot.sekarang()
    bulan = f"{BULAN[kini.month - 1]} {kini.year}"
    if not await tagihan.rekap_bulanan(bot, kini.strftime("%Y-%m"), coba=True):
        return f"🧪 Belum ada titipan di {bulan}, jadi tidak ada yang bisa direkap."
    return f"🧪 Rekap {bulan} dikirim ke channel rekap. Yang asli tetap dikirim tanggal 1."
