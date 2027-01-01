"""
Bot Titip Makan Siang: pesan -> beli -> isi harga asli -> tagih -> bayar -> konfirmasi.
Titik masuk. Cara pakai ada di README.md.
"""

import asyncio
import logging
import socket
import sys
import time
from datetime import date, datetime
from logging.handlers import RotatingFileHandler

import aiohttp
import discord
from discord import app_commands
from discord.backoff import ExponentialBackoff
from discord.ext import tasks
from dotenv import load_dotenv

import jadwal
import menu
import modetes
import tagihan
import titipan
import web
from database import Database
from pengaturan import FOLDER, Pengaturan, tanggal_cantik
from titipan import balas

log = logging.getLogger("nitip")
discord.VoiceClient.warn_nacl = discord.VoiceClient.warn_dave = False  # bot ini tidak memakai voice
CRASH = 1
JEDA_SAMBUNG = 60  # detik. Bawaan discord.py bisa menunggu 17 menit walau internetnya sudah nyala lagi
PORT_KUNCI = 48917  # dipegang selama bot jalan, supaya tidak ada dua bot menyala bersamaan


class JedaSambung(ExponentialBackoff):
    def delay(self):
        return min(super().delay(), JEDA_SAMBUNG)


discord.client.ExponentialBackoff = JedaSambung  # discord.py tidak punya pengaturan untuk ini


def ringkas_putus(r: logging.LogRecord) -> bool:
    """Internet mati semalaman = ratusan percobaan. Cukup satu baris per percobaan, supaya log lain tidak tergusur."""
    if r.exc_info and str(r.msg).startswith("Attempting a reconnect"):
        r.msg, r.args, r.exc_info = f"{r.getMessage()} ({r.exc_info[1]!r})", (), None
    return True


# custom_id "t:<aksi>:<isi>" -> fungsi(interaksi, isi)
AKSI = {
    "nitip": titipan.aksi_nitip, "ulang": titipan.aksi_ulang, "tempat": titipan.aksi_tempat, "batal": titipan.aksi_batal, "porsi": titipan.aksi_porsi, "beli": titipan.aksi_beli, "cara": titipan.aksi_cara, "batas": titipan.aksi_batas,
    "ambil": titipan.aksi_ambil, "orang": titipan.aksi_orang, "lepas": titipan.aksi_lepas, "lepas2": titipan.aksi_lepas2,
    "beres": titipan.aksi_beres, "rekening": titipan.aksi_rekening,
    "harga": tagihan.aksi_harga, "kirim": tagihan.aksi_kirim, "utang": tagihan.aksi_utang, "belum": tagihan.aksi_belum,
    "transfer": tagihan.aksi_transfer, "tunai": tagihan.aksi_tunai, "bukti": tagihan.aksi_bukti, "terima": tagihan.aksi_terima, "tolak": tagihan.aksi_tolak,
    "lunasi": tagihan.aksi_lunasi, "lunasi2": tagihan.aksi_lunasi2,
    "batalterima": tagihan.aksi_batalterima, "batallunas": tagihan.aksi_batallunas, "batallunas2": tagihan.aksi_batallunas2,
    "qrishapus": tagihan.aksi_qrishapus,
    "menu": menu.aksi_menu, "menuawal": menu.aksi_awal, "menubaru": menu.aksi_baru, "menuubah": menu.aksi_ubah,
    "menuhapus": menu.aksi_hapus, "menuhapus2": menu.aksi_hapus2,
}


class NitipBot(discord.Client):
    def __init__(self, atur: Pengaturan, db: Database):
        super().__init__(intents=discord.Intents.default(), allowed_mentions=discord.AllowedMentions.none())
        self.atur, self.db = atur, db
        self.tree = app_commands.CommandTree(self)
        self.kunci = asyncio.Lock()        # buka, tutup, dan rekap: satu per satu
        self.kunci_pesan = asyncio.Lock()  # edit pesan harian dan kartu: satu per satu
        self.kunci_dm = asyncio.Lock()     # DM tagihan dan daftar belanja: satu per satu, supaya tidak dobel
        self.draf_menu: dict[tuple, tuple[str, str]] = {}  # tulisan di /menu yang gagal disimpan, supaya tidak mengetik ulang
        self.antre_harian: set[str] = set()
        self.kunci_web = web.Kunci(atur.folder_data / ".web_secret")
        self.alamat_web: str | None = None
        self.jadwal = jadwal.Jadwal(self)
        self.panel_siap = False  # pesan standby diperiksa sekali tiap bot menyala, dan setelah titipan ditutup
        self.panel_turun = False  # True = kirim ulang di paling bawah, supaya tidak tenggelam
        self._web = None
        self._dm_terakhir: dict[int, float] = {}
        pasang_perintah(self.tree, atur.mode_tes)

    # ---------- waktu ----------
    def sekarang(self) -> datetime:
        return datetime.now(self.atur.zona)

    def hari_ini(self) -> str:
        return self.sekarang().date().isoformat()

    # ---------- Discord ----------
    def server(self) -> list[discord.Guild]:
        return [g for g in self.guilds if self.atur.guild_id in (0, g.id)]

    def saluran(self, nama: str) -> discord.TextChannel | discord.Thread | None:
        """nama = nama channel (atau thread), atau ID-nya."""
        semua = [c for g in self.server() for c in (*g.text_channels, *g.threads)]
        return next((c for c in semua if c.name == nama), None) or next((c for c in semua if str(c.id) == nama), None)

    def pesan(self, channel_id: int, message_id: int) -> discord.PartialMessage:
        return self.get_partial_messageable(channel_id).get_partial_message(message_id)

    async def kirim_dm(self, uid: int, **isi) -> discord.Message | None:
        """None kalau tidak terkirim (DM tertutup, orangnya keluar, koneksi putus)."""
        try:
            orang = self.get_user(uid) or await self.fetch_user(uid)
            return await orang.send(**{k: v for k, v in isi.items() if v})
        except (discord.HTTPException, aiohttp.ClientError, OSError) as e:
            log.warning("DM ke %s gagal: %s", uid, e)
            return None

    async def kabari_admin(self, teks: str) -> None:
        uid = self.atur.admin_id or next((g.owner_id for g in self.server()), None)
        if uid:
            await self.kirim_dm(uid, content=teks[:2000])

    async def rekening_berubah(self, uid: int) -> None:
        await tagihan.segarkan_rekening(self, uid)

    def link_web(self, uid: int, tgl: str) -> str | None:
        # Link hanya berlaku di harinya, jadi untuk hari lain tidak usah ditawarkan.
        if not self.alamat_web or tgl != self.hari_ini():
            return None
        return f"{self.alamat_web}/?t={self.kunci_web.buat(uid, tgl)}"

    def boleh_ingatkan_dm(self, uid: int) -> bool:
        kini = time.monotonic()
        if kini - self._dm_terakhir.get(uid, -9999) < 600:
            return False
        self._dm_terakhir[uid] = kini
        return True

    # ---------- kejadian ----------
    async def setup_hook(self):
        self._web = await web.jalankan(self)
        if self.atur.guild_id:
            server = discord.Object(id=self.atur.guild_id)
            self.tree.copy_global_to(guild=server)
            try:
                await self.tree.sync(guild=server)
            except discord.HTTPException as e:
                log.error("Perintah / gagal didaftarkan: %s. Pastikan bot sudah diundang ke server dengan scope "
                          "'bot' dan 'applications.commands', dan GUILD_ID benar.", e)
        else:
            await self.tree.sync()
        self.detak.start()

    async def on_ready(self):
        a = self.atur
        log.info("Online sebagai %s di %s", self.user, ", ".join(g.name for g in self.server()) or "(belum ada server)")
        log.info("Buka %s di %s, tutup %s, rekap ke %s, tagihan ke %s%s", f"{a.jam_buka:%H:%M}", a.channel_nitip,
                 f"{a.jam_tutup:%H:%M}", a.channel_rekap, a.channel_tagihan or a.channel_rekap,
                 "" if a.ping_here else " (tanpa @here)")
        if a.mode_tes:
            log.warning("MODE TES menyala: ada perintah /tes-ulang. Matikan (MODE_TES=false) sebelum dipakai sungguhan.")
        for nama in dict.fromkeys((a.channel_nitip, a.channel_rekap, a.channel_tagihan or a.channel_rekap)):
            c = self.saluran(nama)
            if c is None:
                log.warning("Channel %s tidak ketemu. Buat channelnya, atau ubah nama/ID-nya di .env.", nama)
                continue
            izin = c.permissions_for(c.guild.me)
            kurang = [n for n, ada in (("View Channel", izin.view_channel), ("Send Messages", izin.send_messages),
                                       ("Embed Links", izin.embed_links)) if not ada]
            log.info("Channel #%s ketemu%s", c.name, f", TAPI izin bot kurang: {', '.join(kurang)}" if kurang else "")

    @tasks.loop(seconds=30)
    async def detak(self):
        await self.jadwal.detak()

    @detak.before_loop
    async def _tunggu(self):
        await self.wait_until_ready()

    @detak.error
    async def _detak_error(self, e: BaseException):
        log.error("Jadwal berhenti tidak terduga, dinyalakan lagi", exc_info=e)
        await asyncio.sleep(30)
        self.detak.restart()

    async def on_message(self, pesan: discord.Message):
        if pesan.guild or pesan.author.bot:
            return
        try:
            await tagihan.terima_dm(self, pesan)
        except Exception:
            log.exception("DM gagal diproses")
            await pesan.reply("Ada error, coba kirim lagi ya.")

    async def on_interaction(self, i: discord.Interaction):
        if i.type != discord.InteractionType.component:
            return
        cid = (i.data or {}).get("custom_id", "")
        awal, _, sisa = cid.partition(":")
        aksi, _, isi = sisa.partition(":")
        try:
            if awal + ":" != titipan.AWALAN or aksi not in AKSI:
                return await balas(i, "Tombol ini dari versi lama. Pakai pesan yang terbaru ya.")
            await AKSI[aksi](i, isi)
        except Exception:
            log.exception("Tombol %s gagal", cid)
            try:
                await balas(i, "Ada error, coba lagi ya.")
            except discord.HTTPException:
                pass

    async def close(self):
        if self._web:
            await self._web.cleanup()
            self._web = None
        await super().close()


# ================= perintah / =================

def baca_tanggal(teks: str) -> str | None:
    try:
        return date.fromisoformat(teks.strip()).isoformat()
    except ValueError:
        return None


def pasang_perintah(tree: app_commands.CommandTree, mode_tes: bool = False):
    def perintah(nama: str, ket: str, khusus_admin: bool = False):
        def bungkus(f):
            if khusus_admin:
                f = app_commands.default_permissions(manage_messages=True)(f)
            return tree.command(name=nama, description=ket)(app_commands.guild_only()(f))
        return bungkus

    @perintah("nitip-buka", "(admin) Buka atau kirim ulang pesan titipan hari ini di channel ini", True)
    async def nitip_buka(i: discord.Interaction):
        bot = i.client
        await i.response.defer(ephemeral=True, thinking=True)
        manual = bot.sekarang().time() >= bot.atur.jam_tutup
        ok = await titipan.buka(bot, bot.hari_ini(), i.channel, manual=manual)
        await balas(i, "Sudah ada tagihan yang dikirim hari ini, jadi titipan tidak bisa dibuka lagi." if not ok else
                    "Oke, pesannya udah kukirim~" + (" Karena sudah lewat jam tutup, tutup manual lewat `/nitip-tutup`." if manual else ""))

    @perintah("nitip-tutup", "(admin) Tutup titipan sekarang dan kirim rekap", True)
    async def nitip_tutup(i: discord.Interaction):
        bot = i.client
        h = bot.db.hari(bot.hari_ini())
        if not h or not h["buka"]:
            return await balas(i, "Titipan hari ini memang belum dibuka atau sudah ditutup.")
        await i.response.defer(ephemeral=True, thinking=True)
        await titipan.tutup(bot, h["tgl"])
        await balas(i, "Oke, udah kututup~")

    @perintah("rekap", "Lihat titipan satu hari")
    @app_commands.describe(tanggal="Kosongkan untuk hari ini. Format: 2026-12-31")
    async def rekap(i: discord.Interaction, tanggal: str | None = None):
        bot = i.client
        tgl = baca_tanggal(tanggal) if tanggal else bot.hari_ini()
        h = bot.db.hari(tgl) if tgl else None
        if not h:
            return await balas(i, "Tidak ada data untuk tanggal itu." if tgl else "Tulis tanggalnya seperti 2026-12-31.")
        baris = titipan.baris_kelompok(bot.db.pesanan_hari(tgl), bot.db.semua_pembeli(tgl))
        await i.response.send_message(embed=titipan.embed_harian(bot, h), ephemeral=True)
        potongan = titipan.bagi(baris)
        for isi in potongan[:5] if len(potongan) > 1 or "lagi_" in titipan.potong(baris, 3000) else []:
            await i.followup.send(embed=discord.Embed(title="Daftar lengkap", description=isi), ephemeral=True)

    @perintah("giliran", "Lihat siapa yang paling jarang beli")
    async def giliran(i: discord.Interaction):
        await titipan.aksi_giliran(i)

    @perintah("bayar", "Lihat semua tagihanmu yang belum dibayar, lalu bayar dari sini")
    async def bayar(i: discord.Interaction):
        await tagihan.aksi_bayar_semua(i)

    @perintah("utang", "Tagihan kamu, dan siapa yang belum bayar ke kamu")
    async def utang(i: discord.Interaction):
        await tagihan.aksi_utang(i)

    @perintah("rekening", "Isi, ganti, atau hapus rekening kamu untuk ditransfer")
    async def rekening(i: discord.Interaction):
        await titipan.aksi_rekening(i)

    @perintah("qris", "Pasang, lihat, atau hapus gambar QRIS kamu")
    @app_commands.describe(gambar="Gambar QRIS kamu. Kosongkan untuk melihat atau menghapus yang sekarang")
    async def qris(i: discord.Interaction, gambar: discord.Attachment | None = None):
        await tagihan.atur_qris(i, gambar)

    @perintah("ingatkan", "Ingatkan yang belum bayar ke kamu lewat DM (sekali sehari)")
    async def ingatkan(i: discord.Interaction):
        await tagihan.aksi_ingatkan(i)

    @perintah("menu", "(admin) Ubah tempat, menu, dan harga", True)
    async def ubah_menu(i: discord.Interaction):
        await menu.perintah(i)

    @perintah("libur", "(admin) Lihat, tambah, atau hapus hari libur", True)
    @app_commands.describe(tanggal="Contoh: 2026-12-31. Kosongkan untuk melihat daftar", keterangan="Contoh: Cuti bersama")
    async def libur(i: discord.Interaction, tanggal: str | None = None, keterangan: str | None = None):
        bot = i.client
        semua = {**bot.db.libur(), **bot.atur.libur}
        if not tanggal:
            nanti = [f"• {tanggal_cantik(t)} {t[:4]}: {titipan.aman(k)}" for t, k in sorted(semua.items()) if t >= bot.hari_ini()]
            return await balas(i, "**Libur berikutnya:**\n" + (titipan.potong(nanti[:15]) or "_tidak ada_")
                               + "\n\nIsi `tanggal` untuk menambah, atau menghapus yang sudah ada.")
        tgl = baca_tanggal(tanggal)
        if not tgl:
            return await balas(i, "Tulis tanggalnya seperti 2026-12-31.")
        if tgl in bot.atur.libur:
            return await balas(i, f"{tanggal_cantik(tgl)} sudah libur dari `libur.txt` ({titipan.aman(bot.atur.libur[tgl])}). "
                                  "Untuk menghapusnya, ubah file itu lalu restart bot.")
        if bot.db.hapus_libur(tgl):
            return await balas(i, f"{tanggal_cantik(tgl)} tidak libur lagi. Titipan dibuka seperti biasa.")
        bot.db.tambah_libur(tgl, titipan.rapi(keterangan, 60) or "Libur")
        await balas(i, f"{tanggal_cantik(tgl)} ditandai libur. Bot tidak membuka titipan otomatis hari itu.")

    if mode_tes:
        @perintah("tes-ulang", "(admin, mode tes) Ulangi hari ini dari kosong, atau coba pengingat dan rekap", True)
        @app_commands.describe(aksi="Mau coba apa?")
        @app_commands.choices(aksi=[app_commands.Choice(name=ket, value=a) for a, ket in modetes.AKSI.items()])
        async def tes_ulang(i: discord.Interaction, aksi: str):
            if not titipan.admin(i.user):
                return await balas(i, "Perintah ini khusus admin.")
            await i.response.defer(ephemeral=True, thinking=True)
            await balas(i, await modetes.jalankan(i.client, aksi, i.channel))

    @tree.error
    async def gagal(i: discord.Interaction, e: app_commands.AppCommandError):
        log.error("Perintah gagal", exc_info=e)
        await balas(i, "Ada error, coba lagi ya.")


# ================= mulai =================

def pasang_log(folder):
    folder.mkdir(parents=True, exist_ok=True)
    bentuk = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%d/%m %H:%M:%S")
    akar = logging.getLogger()
    akar.setLevel(logging.WARNING)
    log.setLevel(logging.INFO)
    logging.getLogger("discord.client").addFilter(ringkas_putus)
    for h in (logging.StreamHandler(), RotatingFileHandler(folder / "bot.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")):
        h.setFormatter(bentuk)
        akar.addHandler(h)


def main():
    load_dotenv(FOLDER / ".env")
    atur = Pengaturan.dari_env()
    if not atur.token or atur.token == "isi_token_bot_di_sini":
        raise SystemExit("DISCORD_TOKEN belum diisi. Buka file .env di folder ini, lalu tempel token bot.")
    kunci = socket.socket()
    try:
        kunci.bind(("127.0.0.1", PORT_KUNCI))
        kunci.listen(1)
    except OSError:
        raise SystemExit("Bot ini sudah jalan di jendela lain. Tutup yang itu dulu.") from None
    pasang_log(atur.folder_data)
    db = Database(atur.folder_data / "titipan.db")
    if n := db.bereskan_bayar_gantung():
        log.info("%d pembayaran yang terpotong dikembalikan jadi belum bayar", n)

    async def jalan():
        async with NitipBot(atur, db) as bot:
            await bot.start(atur.token)

    try:
        asyncio.run(jalan())
    except KeyboardInterrupt:
        pass
    except discord.LoginFailure:
        raise SystemExit("Token ditolak Discord. Buat token baru (Bot -> Reset Token), lalu tempel ke .env.") from None
    except Exception:
        log.critical("Bot berhenti tidak terduga", exc_info=True)
        raise SystemExit(CRASH) from None
    finally:
        db.tutup()
        kunci.close()


def utama() -> int:
    """
    Kode keluar untuk jalankan.bat: 0 = dimatikan, CRASH = nyalakan lagi, 2 = ada yang harus dibetulkan orang dulu
    (token, isi .env, database rusak, atau bot sudah jalan), jadi percuma dinyalakan ulang.
    """
    try:
        main()
    except SystemExit as e:
        if isinstance(e.code, str):
            print(e.code, file=sys.stderr)
            return 2
        return e.code or 0
    return 0


if __name__ == "__main__":
    sys.exit(utama())
