"""Jalankan: python -m unittest discover -s tests"""

import asyncio
import contextlib
import io
import json
import logging
import re
import shutil
import sqlite3
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from palsu import CONTOH, Dunia, Gambar, Interaksi, discord, galat, kolom_form, semua_komponen, teks_kartu, tombol_di

from aiohttp import ClientSession, web as aioweb

import bot as inti
import impor_menu
import jadwal
import menu
import tagihan
import titipan
import web
from database import Database
from harga import baca_daftar, baca_harga
from pengaturan import FOLDER, baca_katalog, baca_libur, baca_menu, baca_pilihan


class Kasus(unittest.IsolatedAsyncioTestCase):
    atur: dict = {}

    async def asyncSetUp(self):
        self.d = Dunia(**self.atur)
        self.addCleanup(self.d.bubar)


class TesHarga(unittest.TestCase):
    def test_format(self):
        for teks, nilai in {"13k": 13000, "13rb": 13000, "13 ribu": 13000, "10,5k": 10500, "10.5K": 10500, "10.000": 10000,
                            "1.250.000": 1250000, "Rp 12.500": 12500, "15000": 15000, "0": 0, "gratis": 0}.items():
            self.assertEqual(baca_harga(teks), nilai, teks)
        for teks in ("", "10.5", "1.2.3", "29", "-5000", "abc", "12k5", "99999999999", "²000", "٣٠٠٠"):
            self.assertIsNone(baca_harga(teks), teks)

    def test_daftar(self):
        self.assertEqual(baca_daftar("1. A (x = y) = 20k\n\n2) B = 5.000", 2), ({1: 20000, 2: 5000}, []))
        hasil, masalah = baca_daftar("1. A =\n9. B = 5000\nngawur\n2. C = 1000\n2. C = 2000", 3)
        self.assertEqual(hasil, {})
        self.assertEqual(len(masalah), 4)


class TesHarian(Kasus):
    async def test_buka_sekali_lalu_tutup_dan_rekap(self):
        d = self.d
        d.jam(8, 59); await d.detak()
        self.assertFalse(d.umum.pesan)
        d.jam(9); await d.detak(); await d.detak()
        self.assertEqual(len(d.umum.pesan), 1)
        self.assertIn("@here", teks_kartu(d.umum.akhir))
        self.assertTrue(d.umum.akhir["allowed_mentions"].everyone)
        await d.nitip(1)
        self.assertIn("🥣 Bakso\n-# 1 orang\n<@1> — 1 porsi", teks_kartu(d.umum.akhir))
        f = (await d.klik(1, "nitip:2026-12-23:Bakso")).form
        d.jam(11, 40); await d.detak(); await d.detak()
        self.assertEqual(len(d.rekap.pesan), 1)
        self.assertNotIn("Nitip / Ubah", tombol_di(d.umum.akhir))
        self.assertIn("Udah tutup", (await d.klik(1, "nitip:2026-12-23")).teks)
        self.assertIn("Udah tutup", (await d.isi(1, f, "2 porsi", "")).teks)  # popup dibuka sebelum tutup
        self.assertNotIn("Titipan buka", teks_kartu(d.umum.akhir))
        for aksi in ("tempat:2026-12-23:Bakso", "batal:2026-12-23"):  # daftar tempat dibuka sebelum tutup
            self.assertIn("tutup", (await d.klik(1, aksi)).teks)
        self.assertTrue(d.db.pesanan("2026-12-23", 1))

    async def test_sapaan_buka_tanpa_here(self):
        d = self.d
        d.bot.atur.ping_here = False
        await d.detak()
        self.assertIn("Titipan buka", teks_kartu(d.umum.akhir))
        self.assertNotIn("@here", teks_kartu(d.umum.akhir))

    async def test_ubah_dan_batal(self):
        d = self.d
        await d.detak()
        await d.nitip(1)
        i = await d.nitip(1, "Lain-lain", "siomay @everyone **tebal**")
        self.assertIn("Kuubah", i.teks)
        self.assertNotIn("@everyone", teks_kartu(d.umum.akhir))
        self.assertEqual(len(d.db.pesanan_hari("2026-12-23")), 1)
        i = await d.klik(1, tombol_di((await d.klik(1, "nitip:2026-12-23")).jawaban[-1])["Batal nitip"])
        self.assertIn("kubatalin", i.teks)
        self.assertFalse(d.db.pesanan_hari("2026-12-23"))

    async def test_libur_dan_akhir_pekan(self):
        d = self.d
        d.atur.libur["2026-12-25"] = "Natal"
        d.db.tambah_libur("2026-12-24", "Cuti")
        for hari in (24, 25, 26, 27):
            d.jam(9, 0, hari); await d.detak()
        self.assertFalse(d.umum.pesan)
        d.jam(9, 0, 28); await d.detak()
        self.assertEqual(len(d.umum.pesan), 1)

    async def test_pembeli_wajib_rekening_dan_tidak_bisa_direbut(self):
        d, t = self.d, "2026-12-23"
        await d.detak()
        await d.nitip(1)
        f = (await d.klik(3, f"beli:{t}")).form
        self.assertIn("belum diisi", (await d.isi(3, f, "BCA", "", "")).teks)
        self.assertIn("angka", (await d.isi(3, f, "BCA", "12`34", "")).teks)
        i = await d.isi(3, f, "BCA", "123", "C")
        self.assertIn("disimpan", " ".join(str(j.get("content")) for j in i.jawaban))
        await d.klik(3, f"ambil:{t}", "*")
        self.assertIn("Keduluan", (await d.klik(4, f"ambil:{t}", "*")).teks)
        self.assertEqual([b["user_id"] for b in d.db.semua_pembeli(t)], [3])
        self.assertIn("tidak berlaku", (await d.klik(4, f"cara:{t}", "jalan")).teks)
        await d.klik(3, f"ambil:{t}", "batal")
        self.assertFalse(d.db.semua_pembeli(t))
        self.assertIsNone(d.db.pesanan(t, 1)["pembeli_id"])

    async def test_pembeli_setelah_tutup_tetap_dapat_daftar(self):
        d, t = self.d, "2026-12-23"
        await d.detak()
        await d.nitip(1)
        d.jam(12); await d.detak()
        self.assertIn("belum ada yang beli", d.rekap.akhir["content"])
        await d.isi(3, (await d.klik(3, f"beli:{t}")).form, "Tunai", "", "")
        await d.klik(3, f"ambil:{t}", "*")
        await d.klik(3, f"cara:{t}", "gofood")
        self.assertIn("Isi harga", tombol_di(d.dm(3).akhir))

    async def test_buka_manual_malam_ditutup_besoknya(self):
        d = self.d
        d.jam(15)
        import titipan
        await titipan.buka(d.bot, "2026-12-23", d.umum, manual=True)
        await d.nitip(1); await d.detak()
        self.assertTrue(d.db.hari("2026-12-23")["buka"])
        d.jam(0, 1, 24); await d.detak()
        self.assertFalse(d.db.hari("2026-12-23")["buka"])

    async def test_kirim_ulang_menghapus_pesan_lama(self):
        import titipan
        await self.d.detak()
        await self.d.nitip(1)
        await titipan.buka(self.d.bot, "2026-12-23", self.d.umum)
        self.assertEqual(len(self.d.umum.pesan), 1)
        self.assertIn("Bakso", teks_kartu(self.d.umum.akhir))

    async def test_daftar_belanja_dijumlah(self):
        import titipan
        d, t = self.d, "2026-12-23"
        await d.detak()
        for u, n in ((1, 2), (2, 1)):
            d.db.catat_nama(u, f"O{u}")
            d.db.simpan_pesanan(t, u, {"menu": "Warteg", "item": [{"nama": "Ayam goreng", "qty": n, "harga": 12000}]}, "x")
        self.assertIn("• Ayam goreng ×3", titipan.daftar_belanja(d.db.pesanan_hari(t)))


class TesPopup(Kasus):
    T = "2026-12-23"

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.d.detak()

    async def buka(self, uid, tempat):
        """Popup tempat itu -> (form, yang sudah terpilih, isi kolom teks)."""
        f = (await self.d.klik(uid, f"nitip:{self.T}:{tempat}")).form
        kolom = kolom_form(f)
        return (f, [o.value for k in kolom if isinstance(k, discord.ui.Select) for o in k.options if o.default],
                [k.default for k in kolom if isinstance(k, discord.ui.TextInput)])

    async def test_pilih_tempat_lalu_menunya(self):
        d = self.d
        i = await d.klik(1, f"nitip:{self.T}")
        tempat = semua_komponen(i.jawaban[-1])[1]
        self.assertEqual([o["value"] for o in tempat["options"]], [n for _, n in d.atur.menu] + ["Lain-lain"])
        self.assertNotIn("Batal nitip", tombol_di(i.jawaban[-1]))
        i = await d.klik(1, tempat["custom_id"].removeprefix("t:"), "Nasi Padang")
        self.assertEqual(i.form.title, "🍱 Nasi Padang")
        menu, catatan = kolom_form(i.form)
        self.assertEqual((menu.options[2].label, menu.options[2].description), ("Rendang", "Rp18.000"))
        self.assertTrue(menu.required)
        self.assertFalse(catatan.required)
        self.assertEqual(len(i.jawaban), 1)  # daftar tempatnya dikosongkan lagi
        i = await d.isi(1, i.form, ["Nasi putih", "Rendang"], "kuah dipisah")
        self.assertIn("Nasi Padang: Nasi putih, Rendang · ±Rp24.000\n> Catatan: kuah dipisah", i.teks)
        i = await d.klik(1, f"nitip:{self.T}")
        self.assertIn("Titipanmu sekarang: **Nasi Padang: Nasi putih, Rendang**", i.teks)
        f = (await d.klik(1, tombol_di(i.jawaban[-1])["Ubah menunya"])).form
        self.assertEqual([o.value for o in kolom_form(f)[0].options if o.default], ["Nasi putih", "Rendang"])

    async def test_pesen_di_kartu_langsung_ke_menunya(self):
        d = self.d
        await d.nitip(1, "Bakso")
        pesen = tombol_di(d.umum.akhir)["Pesen"]
        f = (await d.klik(2, pesen)).form
        self.assertEqual(f.title, "🍱 Bakso")
        await d.isi(2, f, "2 porsi", "")
        self.assertIn("2 orang", teks_kartu(d.umum.akhir))
        await d.nitip(3, "Soto", "soto ayam")
        f, _, isian = await self.buka(3, "Bakso")
        self.assertEqual(isian, [None, None])  # isi Soto tidak terbawa ke Bakso
        self.assertIn("Soto: soto ayam**, nanti diganti", f.children[0].content)
        self.assertEqual((await self.buka(3, "Soto"))[2], ["soto ayam", None])

    async def test_lain_lain_wajib_ditulis(self):
        d = self.d
        self.assertIn("tulis dulu", (await d.nitip(1, "Lain-lain", "  ")).teks)
        self.assertFalse(d.db.pesanan_hari(self.T))

    async def test_menu_panjang_dibagi(self):
        d = self.d
        f, _, _ = await self.buka(1, "Warteg")  # 62 menu
        self.assertEqual([len(k.options) for k in kolom_form(f)[:-1]], [21, 20, 25])
        self.assertIn("minimal satu", (await d.isi(1, f, [], [], [], "pedas")).teks)
        self.assertFalse(d.db.pesanan_hari(self.T))
        i = await d.isi(1, f, ["Nasi putih"], ["Rendang"], ["Es jeruk"], "")
        self.assertIn("±Rp25.000", i.teks)

    async def test_isi_dari_web_tidak_hilang(self):
        d = self.d
        d.db.catat_nama(1, "A")
        d.db.simpan_pesanan(self.T, 1, {"menu": "Warteg", "detail": "kuah", "catatan": "pedas", "item": [
            {"nama": "Rendang", "qty": 2, "harga": 15000}, {"nama": "Menu lama", "qty": 1, "harga": 1000}]}, "x")
        f, terpilih, isian = await self.buka(1, "Warteg")
        self.assertEqual((terpilih, isian), (["Rendang"], ["pedas; kuah"]))
        await d.isi(1, f, [], ["Rendang", "Telur dadar"], [], isian[0])
        p = d.db.pesanan(self.T, 1)
        self.assertEqual([(x["nama"], x["qty"]) for x in p["item"]], [("Rendang", 2), ("Telur dadar", 1), ("Menu lama", 1)])
        self.assertEqual((p["detail"], p["catatan"]), ("", "pedas; kuah"))

    async def test_link_web_ikut(self):
        d = self.d
        d.bot.alamat_web = "http://contoh"
        self.assertIn("http://contoh/?t=", (await self.buka(1, "Warteg"))[0].children[0].content)
        self.assertEqual(semua_komponen((await d.nitip(1, "Warteg")).jawaban[-1])[-1]["label"], "Buka di web")
        self.assertFalse(semua_komponen((await d.nitip(1, "Bakso")).jawaban[-1]))  # Bakso contoh tidak punya daftar menu

    async def test_menu_asli_muat_di_popup(self):
        from pengaturan import FOLDER, baca_katalog, baca_menu
        d = self.d = Dunia(menu=baca_menu(FOLDER / "menu.txt"), katalog=baca_katalog(FOLDER / "katalog.json"))
        self.addCleanup(d.bubar)
        d.bot.alamat_web = "http://contoh"
        await d.detak()
        for u, (_, tempat) in enumerate(d.atur.menu, 1):  # batas Discord diperiksa palsu.periksa dan send_modal
            grup = d.atur.katalog[tempat]
            self.assertTrue(1 <= len(titipan.ringkas_harga(grup)) <= 100)
            await d.nitip(u, tempat)
            f, terpilih, _ = await self.buka(u, tempat)
            opsi = {o.value: o.description for k in kolom_form(f)[:-1] for o in k.options}
            self.assertEqual(opsi, {n: titipan.rupiah(h) for daftar in grup.values() for n, h in daftar})  # semua menu ada, dengan harganya
            self.assertEqual(len(terpilih), 1)
        self.assertEqual((await self.buka(99, "Mie Obama"))[1], [d.atur.katalog["Mie Obama"]["Mie"][0][0]])  # menunya cuma satu: langsung terpilih


class TesKartu(Kasus):
    T = "2026-12-23"

    def pasang(self, nama="header.png", isi=b"gambar"):
        self.d.atur.folder_desain.mkdir(exist_ok=True)
        (self.d.atur.folder_desain / nama).write_bytes(isi)

    def gambar(self):
        return [x["media"]["url"] for k in semua_komponen(self.d.umum.akhir) if k["type"] == 12 for x in k["items"]]

    async def test_header(self):
        d = self.d
        await d.detak()
        self.assertEqual(self.gambar(), [])
        self.pasang()  # dipasang waktu bot jalan: muncul di pembaruan berikutnya
        await d.nitip(1)
        self.assertEqual(self.gambar(), ["attachment://header.png"])
        self.assertEqual(d.umum.akhir["attachments"][0].fp.read(), b"gambar")
        d.jam(11, 40); await d.detak()
        self.assertEqual(self.gambar(), ["attachment://header.png"])

    async def test_header_tidak_cocok_dilewati(self):
        for nama, isi in (("header.png", b""), ("header.psd", b"x"), ("header.gif", b"x" * 8_000_001)):
            self.pasang(nama, isi)
        await self.d.detak()
        self.assertEqual(self.gambar(), [])

    async def test_orang_di_kartu_tidak_ikut_dipanggil(self):
        d = self.d
        await d.detak(); await d.nitip(1)
        i = Interaksi(d, 9)
        await d.bot.tree.get_command("nitip-buka").callback(i)
        sebut = d.umum.akhir["allowed_mentions"]
        self.assertTrue(sebut.everyone)
        self.assertFalse(sebut.users or sebut.roles)

    async def test_semua_menu_ramai_tetap_muat(self):
        d, uid = self.d, 100
        self.pasang()
        await d.detak()
        for _, menu in [*d.atur.menu, ("", "Lain-lain")]:
            for _ in range(5):
                uid += 1
                await d.nitip(uid, menu, "pakai _garis_ dan *bintang* " * 7)
        for u in range(1, 16):
            d.db.catat_nama(u, "x"); d.db.simpan_rekening(u, "BCA", "1", "")
            await d.klik(u, f"ambil:{self.T}", f"m:{d.atur.menu[u - 1][1]}")
        isi = teks_kartu(d.umum.akhir)  # batas Discord diperiksa di palsu.periksa()
        self.assertIn("80 orang", isi)
        self.assertIn("Menu lain", isi)

    async def test_menu_pilihan_pembeli_ikut_tampil(self):
        d = self.d
        await d.detak()
        d.db.catat_nama(9, "x"); d.db.simpan_rekening(9, "BCA", "1", "")
        await d.klik(9, f"ambil:{self.T}", "m:Soto")
        self.assertIn("Soto\n-# Belum ada yang nitip", teks_kartu(d.umum.akhir))
        self.assertEqual(tombol_di(d.umum.akhir)["Pesen"], f"t:nitip:{self.T}:Soto")


class TesTempatPembeli(Kasus):
    """Yang beli sudah menentukan tempatnya, jadi yang nitip cuma melihat tempat itu. Memakai menu asli."""
    T, B, N, M = "2026-12-23", "Geprek Bunkan", "Nescafe", "Mixue"

    async def asyncSetUp(self):
        from pengaturan import FOLDER, baca_katalog, baca_menu, baca_pilihan
        d = self.d = Dunia(menu=baca_menu(FOLDER / "menu.txt"), katalog=baca_katalog(FOLDER / "katalog.json"),
                           pilihan=baca_pilihan(FOLDER / "pilihan.json"))
        self.addCleanup(d.bubar)
        await d.detak()
        for u in (11, 12):
            d.db.catat_nama(u, f"Orang{u}")
            d.db.simpan_rekening(u, "BCA", str(u) * 3, "")

    async def beli(self, uid, *tempat):
        return await self.d.klik(uid, f"ambil:{self.T}", [f"m:{t}" for t in tempat])

    def isi_db(self, uid):
        return {p["menu"]: ([x["nama"] for x in p["item"]], p["catatan"], p["pembeli_id"]) for p in self.d.db.pesanan_orang(self.T, uid)}

    @staticmethod
    def label(f):
        return [x.text for x in f.children if isinstance(x, discord.ui.Label)]

    async def pesan_dua(self, uid):
        """Geprek + kopi dalam satu popup."""
        f = (await self.d.klik(uid, f"nitip:{self.T}")).form
        return await self.d.isi(uid, f, ["Nasi Geprek Dada"], "Bawang", "Dipisah", [self.kopi], "tanpa timun")

    @property
    def kopi(self):
        return self.d.atur.katalog[self.N]["Kopi"][0][0]

    async def test_satu_tempat_langsung_ke_menunya(self):
        d, t = self.d, self.T
        self.assertIsNone((await d.klik(1, f"nitip:{t}")).form)  # belum ada yang beli: pilih tempat dulu
        await self.beli(11, self.B)
        f = (await d.klik(1, f"nitip:{t}")).form
        self.assertEqual((f.title, self.label(f)), ("🍱 Geprek Bunkan", ["Nasi geprek", "Ala carte", "Jenis sambel", "Cara sambel", "Catatan (opsional)"]))
        await d.isi(1, f, ["Nasi Geprek Dada"], ["Es Teh Manis"], "Teri", "Dicampur", "tanpa timun")
        self.assertEqual(self.isi_db(1), {self.B: (["Nasi Geprek Dada", "Es Teh Manis"], "Jenis sambel: Teri; Cara sambel: Dicampur; tanpa timun", 11)})
        # Ubah: pilihan lama terisi. Tanpa geprek, sambelnya tidak ikut dicatat.
        i = await d.klik(1, f"nitip:{t}")
        self.assertEqual(set(tombol_di(i.jawaban[-1])), {"Ubah menunya", "Atur jumlah", "Batal nitip"})
        f = (await d.klik(1, tombol_di(i.jawaban[-1])["Ubah menunya"])).form
        k = kolom_form(f)
        self.assertEqual(([o.value for s in k[:4] for o in s.options if o.default], k[4].default),
                         (["Nasi Geprek Dada", "Es Teh Manis", "Teri", "Dicampur"], "tanpa timun"))
        self.assertIn("minimal satu", (await d.isi(1, f, [], [], [], [], "")).teks)
        await d.isi(1, f, [], ["Es Teh Manis"], "Teri", [], "")
        self.assertEqual(self.isi_db(1), {self.B: (["Es Teh Manis"], "", 11)})
        self.assertEqual((await d.klik(2, tombol_di(d.umum.akhir)["Pesen"])).form.title, "🍱 Geprek Bunkan")
        self.assertEqual((await d.klik(2, f"nitip:{t}:Mixue")).form.title, "🍱 Geprek Bunkan")  # tombol lama

    async def test_dua_tempat_satu_popup_satu_tagihan(self):
        d, t = self.d, self.T
        await self.beli(11, self.B, self.N)
        f = (await d.klik(1, f"nitip:{t}")).form
        self.assertEqual(self.label(f), ["Geprek Bunkan", "Jenis sambel", "Cara sambel", "Nescafe", "Catatan (opsional)"])
        i = await self.pesan_dua(1)
        self.assertIn(f"Nescafe: {self.kopi}", i.teks)
        self.assertEqual(self.isi_db(1), {self.B: (["Nasi Geprek Dada"], "Jenis sambel: Bawang; Cara sambel: Dipisah; tanpa timun", 11),
                                          self.N: ([self.kopi], "tanpa timun", 11)})
        f = (await d.klik(2, f"nitip:{t}")).form
        await d.isi(2, f, [], [], [], [self.kopi], "")
        self.assertEqual(list(self.isi_db(2)), [self.N])
        self.assertIn("**2 orang**", teks_kartu(d.umum.akhir))
        d.jam(11, 40); await d.detak()
        self.assertIn(f"{self.kopi} ×2", d.dm(11).akhir["embed"].description)
        f = (await d.klik(11, f"harga:{t}:11")).form
        i = await d.isi(11, f, "1. x = 15k\n2. x = 5k\n3. x = 6k")
        self.assertIn("Orang1 (Nescafe): Rp5.000", i.teks)
        await d.klik(11, f"kirim:{t}:11")
        self.assertEqual(len(d.dm(1).pesan), 1)
        dm = d.dm(1).akhir
        self.assertIn("Total: **Rp20.000**", dm["content"])
        self.assertIn("Nescafe", dm["content"])
        kartu = d.rekap.pesan[d.db.pembeli(t, 11)["kartu_message_id"]]
        self.assertIn("2 orang belum lunas", kartu.isi["embed"].fields[0].name)
        self.assertIn("<@1> · **Rp20.000**", kartu.isi["embed"].description)
        # Harga salah satu dibetulkan: DM yang sama diperbarui.
        await d.isi(11, (await d.klik(11, f"harga:{t}:11")).form, "1. x = 15k\n2. x = 7k\n3. x = 6k")
        self.assertEqual((len(d.dm(1).pesan), "Rp22.000" in d.dm(1).akhir["content"]), (1, True))
        self.assertIn("Rp22.000", (await d.klik(1, "utang")).jawaban[-1]["embed"].description)
        await d.klik(1, tombol_di(dm)["Bayar tunai"], di_dm=True)
        self.assertIn("**Rp22.000**", d.dm(11).akhir["content"])
        await d.klik(11, tombol_di(d.dm(11).akhir)["Terima"], di_dm=True)
        self.assertEqual({p["status"] for p in d.db.pesanan_orang(t, 1)}, {"lunas"})
        self.assertFalse(d.db.utang(1))

    async def test_dua_pembeli_dua_tagihan(self):
        d, t = self.d, self.T
        await self.beli(11, self.B); await self.beli(12, self.N)
        await self.pesan_dua(1)
        self.assertEqual([x[2] for x in self.isi_db(1).values()], [11, 12])
        d.jam(11, 40); await d.detak()
        for u, harga in ((11, "15k"), (12, "5k")):
            await d.isi(u, (await d.klik(u, f"harga:{t}:{u}")).form, f"1. x = {harga}")
            await d.klik(u, f"kirim:{t}:{u}")
        self.assertEqual(len(d.dm(1).pesan), 2)
        tanya = await d.kirim_gambar(1, Gambar())
        pilih = [k for k in semua_komponen(tanya) if k["type"] == 3][0]
        self.assertEqual([o["value"] for o in pilih["options"]], [f"hari:{t}:11", f"hari:{t}:12"])
        await d.klik(1, pilih["custom_id"], f"hari:{t}:12", di_dm=True)
        self.assertEqual({p["pembeli_id"]: p["status"] for p in d.db.pesanan_orang(t, 1)}, {11: "belum", 12: "menunggu"})
        await d.klik(12, tombol_di(d.dm(12).akhir)["Terima"], di_dm=True)
        await d.klik(1, f"tunai:11:{t}", di_dm=True)
        self.assertEqual({p["pembeli_id"]: p["status"] for p in d.db.pesanan_orang(t, 1)}, {11: "menunggu", 12: "lunas"})

    async def test_lepas_dan_tandai_lunas_per_orang(self):
        d, t = self.d, self.T
        await self.beli(11, self.B, self.N)
        await self.pesan_dua(1); await self.pesan_dua(2)
        d.jam(11, 40); await d.detak()
        i = await d.klik(11, f"lepas:{t}:11")
        self.assertEqual(len(i.jawaban[-1]["view"].children[0].options), 2)
        await d.klik(11, f"lepas2:{t}:11", ["1"])
        await d.klik(12, f"orang:{t}", ["1"])
        self.assertEqual({x[2] for x in self.isi_db(1).values()}, {12})
        await d.isi(11, (await d.klik(11, f"harga:{t}:11")).form, "1. x = 15k\n2. x = 5k")
        await d.klik(11, f"kirim:{t}:11")
        i = await d.klik(11, f"lunasi:{t}:11")
        self.assertEqual([o.label for o in i.jawaban[-1]["view"].children[0].options], ["Orang2: Rp20.000"])
        await d.klik(11, f"lunasi2:{t}", ["2"])
        self.assertFalse(d.db.utang(2))

    async def test_tidak_muat_dipilih_satu_satu(self):
        d, t = self.d, self.T
        await self.beli(11, self.B, self.M)
        i = await d.klik(1, f"nitip:{t}")
        self.assertIn("belinya di **Geprek Bunkan, Mixue**", i.teks)
        self.assertEqual([o.value for o in i.jawaban[-1]["view"].children[0].options], [self.B, self.M])
        f = (await d.klik(1, f"tempat:{t}", self.B)).form
        await d.isi(1, f, ["Nasi Geprek Dada"], [], [], [], "")
        f = (await d.klik(1, f"tempat:{t}", self.M)).form
        self.assertEqual(self.label(f)[2:], ["Gula", "Es", "Catatan (opsional)"])
        await d.isi(1, f, [f.pilih[0][1].options[0].value], [], "50%", [], "")
        self.assertEqual([(m, x[1]) for m, x in self.isi_db(1).items()], [(self.B, ""), (self.M, "Gula: 50%")])  # yang pertama tidak hilang
        i = await d.klik(1, f"nitip:{t}")
        tb = tombol_di(i.jawaban[-1])
        self.assertEqual(set(tb), {"Ubah Geprek Bunkan", "Ubah Mixue", "Atur jumlah", "Batal Geprek Bunkan", "Batal Mixue", "Batal semua"})
        await d.klik(1, tb["Batal Geprek Bunkan"])
        self.assertEqual(list(self.isi_db(1)), [self.M])
        await d.klik(1, f"batal:{t}")
        self.assertFalse(self.isi_db(1))

    async def test_terlanjur_nitip_di_tempat_lain(self):
        d, t = self.d, self.T
        await d.nitip(1, self.M); await d.nitip(2, self.B)
        lama = (await d.klik(3, f"tempat:{t}", self.M)).form  # popup sudah terbuka sebelum pembelinya memilih
        i = await self.beli(11, self.B)
        self.assertIn("1 titipan di tempat lain", i.teks)
        self.assertIn("belinya di **Geprek Bunkan**", d.dm(1).akhir["content"])
        self.assertFalse(d.dm(2).pesan)
        self.assertEqual(list(self.isi_db(1)), [self.M])  # tidak dihapus
        await self.beli(11, self.B, self.N); await self.beli(11, self.B)
        self.assertEqual(len(d.dm(1).pesan), 1)
        self.assertIn("belum kucatat", (await d.isi(3, lama, [lama.pilih[0][1].options[0].value], [], [], [], "")).teks)
        self.assertFalse(self.isi_db(3))
        i = await d.klik(1, f"nitip:{t}")
        self.assertIn("belum ada yang beli", i.teks)
        f = (await d.klik(1, tombol_di(i.jawaban[-1])["Ganti menunya"])).form
        self.assertIn("Mixue nanti diganti", f.children[-1].description)
        await d.isi(1, f, ["Nasi Geprek Dada"], [], [], [], "")
        self.assertEqual({m: x[2] for m, x in self.isi_db(1).items()}, {self.B: 11})

    async def test_pembeli_batal_penitipnya_dikabari(self):
        d, t = self.d, self.T
        await d.nitip(1, self.B); await d.nitip(2, self.N)
        await self.beli(11, self.B); await self.beli(12, self.N)
        self.assertFalse(d.dm(1).pesan)
        n = len(d.dm(2).pesan)
        await d.klik(11, f"ambil:{t}", "batal")
        self.assertIn("belinya di **Nescafe**", d.dm(1).akhir["content"])
        self.assertEqual(len(d.dm(2).pesan), n)  # yang pembelinya masih ada tidak diganggu
        # Sempat ada yang beli lagi, lalu batal lagi: dikabari lagi.
        await self.beli(11, self.B); await d.klik(11, f"ambil:{t}", "batal")
        self.assertEqual(len(d.dm(1).pesan), 2)

    async def test_catatan_tiap_tempat_tidak_kecampur(self):
        d, t = self.d, self.T
        await self.beli(11, self.B, self.N)
        async def pesan(catatan):
            f = (await d.klik(1, f"tempat:{t}:{self.B}")).form
            await d.isi(1, f, ["Nasi Geprek Dada"], [], [], [self.kopi], f.catatan.default or "" if catatan is None else catatan)
            return [x[1] for x in self.isi_db(1).values()]
        self.assertEqual(await pesan("bunkan: tanpa timun; pedas; Nescafe: es sedikit"), ["tanpa timun; pedas", "es sedikit"])
        self.assertEqual(await pesan(None), ["tanpa timun; pedas", "es sedikit"])  # dibuka lalu disimpan lagi
        self.assertEqual(await pesan("dipisah; Nescafe: es sedikit"), ["dipisah", "dipisah; es sedikit"])
        self.assertEqual(await pesan("Nescafe: tanpa gula"), ["", "tanpa gula"])
        self.assertEqual(await pesan(None), ["", "tanpa gula"])
        self.assertEqual(await pesan("sambel: banyak"), ["sambel: banyak"] * 2)
        self.assertEqual(await pesan(None), ["sambel: banyak"] * 2)

    async def test_catatan_panjang_tidak_terpotong(self):
        d, t = self.d, self.T
        await self.beli(11, self.B, self.N)
        panjang = {self.B: "a" * 240, self.N: "b" * 240}
        d.db.catat_nama(1, "A")
        d.db.simpan_pesanan(t, 1, [{"menu": m, "catatan": c, "item": [{"nama": n, "qty": 1, "harga": 1}]} for (m, c), n in zip(
            panjang.items(), ("Nasi Geprek Dada", self.kopi))], "x")
        f = (await d.klik(1, f"tempat:{t}:{self.B}")).form
        await d.isi(1, f, ["Nasi Geprek Dada"], [], [], [self.kopi], f.catatan.default)
        self.assertEqual({m: x[1] for m, x in self.isi_db(1).items()}, panjang)

    async def test_kembali_ke_semua_tempat(self):
        d, t = self.d, self.T
        await self.beli(11, self.B)
        self.assertEqual(titipan.tempat_boleh(d.bot, t), ([self.B], True))
        await self.beli(12, self.N)
        self.assertEqual(titipan.tempat_boleh(d.bot, t), ([self.B, self.N], True))
        await d.klik(12, f"ambil:{t}", ["*"])
        self.assertFalse(titipan.tempat_boleh(d.bot, t)[1])
        await d.klik(12, f"ambil:{t}", "batal"); await d.klik(11, f"ambil:{t}", "batal")
        self.assertEqual(len(titipan.tempat_boleh(d.bot, t)[0]), len(d.atur.menu) + 1)

    async def test_semua_pasangan_tempat_bisa_dipesan(self):
        """Batas Discord diperiksa send_modal dan periksa()."""
        d, t = self.d, self.T
        nama = [n for _, n in titipan.semua_tempat(d.bot)]
        for a in nama:
            for b in nama[nama.index(a):]:
                d.db.kon.execute("DELETE FROM klaim"); d.db.kon.execute("DELETE FROM pesanan")
                d.db.ambil_menu(t, 11, list({a, b}))
                i = await d.klik(1, f"nitip:{t}")
                if a == b:
                    self.assertTrue(i.form, a)
                if not i.form:
                    self.assertTrue((await d.klik(1, f"tempat:{t}", b)).form)


class TesBatasBelanja(Kasus):
    """Pembeli memasang batas uang. Yang tidak muat tetap tercatat, tapi belum ada yang beli."""
    T = "2026-12-23"
    atur = {"menu": [("🍗", "Geprek"), ("🥣", "Bakso")], "katalog": {
        "Geprek": {"Menu": [("Paket A", 20000), ("Paket B", 50000)]}, "Bakso": {"Menu": [("Urat", 15000)]}}}

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.d.detak()
        for u in (3, 4):
            self.d.db.catat_nama(u, f"Orang{u}")
            self.d.db.simpan_rekening(u, "BCA", str(u) * 5, "")

    async def batas(self, uid, teks):
        return await self.d.isi(uid, (await self.d.klik(uid, f"batas:{self.T}")).form, teks)

    async def ambil(self, uid, *tempat):
        return await self.d.klik(uid, f"ambil:{self.T}", [t if t == "*" else f"m:{t}" for t in tempat])

    async def porsi(self, uid, *jumlah):
        return await self.d.isi(uid, (await self.d.klik(uid, f"porsi:{self.T}:0")).form, *map(str, jumlah))

    def pegang(self, tgl=None):
        """{orang: pembelinya}"""
        return {p["user_id"]: p["pembeli_id"] for p in self.d.db.pesanan_hari(tgl or self.T)}

    def dm(self, uid) -> str:
        return "\n".join(p.isi.get("content") or "" for p in self.d.dm(uid).pesan.values())

    async def test_dipasang_dulu_lalu_penuh(self):
        d = self.d
        i = await d.klik(3, f"beli:{self.T}")
        self.assertIn("belum dipasang", i.teks)
        self.assertIn("Batas belanja", tombol_di(i.jawaban[-1]))
        i = await self.batas(3, "50k")
        self.assertIn("**Rp50.000**", i.teks)
        self.assertIn("mau beliin yang mana", i.teks)  # lanjut ke pilihan tempat
        self.assertIn("Kepakai ±Rp0 dari Rp50.000", (await self.ambil(3, "Geprek")).teks)
        await d.nitip(1, "Geprek", "Paket A"); await d.nitip(2, "Geprek", "Paket A")
        kartu = teks_kartu(d.umum.akhir)
        self.assertIn("Kepakai ±Rp40.000 dari Rp50.000, sisa Rp10.000", kartu)
        self.assertNotIn("belum ada yang beli", kartu)
        i = await d.nitip(5, "Geprek", "Paket A")  # tinggal 10 ribu
        self.assertIn("Kucatat", i.teks)
        self.assertIn("Uang belanja <@3> tinggal Rp10.000, jadi yang ini belum ada yang beli", i.teks)
        self.assertEqual(self.pegang(), {1: 3, 2: 3, 5: None})
        kartu = teks_kartu(d.umum.akhir)
        self.assertIn("<@5> — Paket A · ±Rp20.000 ⚠️ _belum ada yang beli_", kartu)
        self.assertEqual(kartu.count("_belum ada yang beli_"), 1)
        self.assertIn("tinggal Rp10.000", titipan.isi_tempat(d.bot, self.T, 5)[0])
        self.assertFalse(d.dm(5).pesan)  # sudah dijawab langsung, tidak perlu DM
        await d.klik(1, f"batal:{self.T}")  # ada tempat lagi: otomatis masuk, orangnya dikabari sekali
        self.assertEqual(self.pegang(), {2: 3, 5: 3})
        self.assertEqual(self.dm(5).count("Udah ada yang beli~ **Geprek: Paket A** dibeliin <@3>"), 1)
        await titipan.titipan_berubah(d.bot, self.T)
        self.assertEqual(len(d.dm(5).pesan), 1)

    async def test_dipasang_belakangan_yang_nitip_duluan_didahulukan(self):
        d = self.d
        for u in (1, 2, 5):
            await d.nitip(u, "Geprek", "Paket A")
        await self.ambil(3, "Geprek")
        self.assertEqual(self.pegang(), {1: 3, 2: 3, 5: 3})
        i = await self.batas(3, "45.000")
        self.assertIn("**1 titipan nggak muat**", i.teks)
        self.assertIn("Kepakai ±Rp40.000 dari Rp45.000, sisa Rp5.000", i.teks)
        self.assertEqual(self.pegang(), {1: 3, 2: 3, 5: None})
        self.assertIn("Uang belanja <@3> tinggal Rp5.000", self.dm(5))
        self.assertFalse(self.dm(1) + self.dm(2))
        i = await self.batas(3, "60k")
        self.assertNotIn("nggak muat", i.teks)
        self.assertIn("udah penuh", teks_kartu(d.umum.akhir))  # pas 60 ribu
        self.assertEqual(self.pegang(), {1: 3, 2: 3, 5: 3})
        self.assertEqual(self.dm(5).count("Udah ada yang beli"), 1)
        self.assertIn("tanpa batas", (await self.batas(3, "")).teks)
        self.assertIsNone(d.db.orang(3)["batas"])
        self.assertNotIn("💰", teks_kartu(d.umum.akhir))

    async def test_nambah_porsi_kelewat_lalu_dikurangi(self):
        d = self.d
        await self.batas(3, "50k"); await self.ambil(3, "Geprek")
        await d.nitip(1, "Geprek", "Paket A"); await d.nitip(2, "Geprek", "Paket A")
        self.assertIn("tinggal Rp30.000, jadi yang ini belum", (await self.porsi(2, 2)).teks)
        self.assertEqual(self.pegang(), {1: 3, 2: None})
        i = await self.porsi(2, 1)
        self.assertNotIn("⚠️", i.teks)
        self.assertEqual(self.pegang(), {1: 3, 2: 3})
        self.assertFalse(d.dm(2).pesan)
        await d.nitip(1, "Geprek", "Paket B")  # ganti menu yang lebih mahal
        self.assertEqual(self.pegang(), {1: None, 2: 3})
        d.db.atur_batas(None, 3, 10000)  # batas turun tanpa menyentuh hari ini: yang sudah dipegang dan tidak jadi lebih mahal tetap
        await d.nitip(2, "Geprek", "Paket A, pedas")
        self.assertEqual(self.pegang()[2], 3)

    async def test_makanan_pembeli_sendiri_selalu_masuk(self):
        d = self.d
        await d.nitip(1, "Geprek", "Paket A")
        await d.nitip(3, "Geprek", "Paket B")
        await self.batas(3, "60k"); await self.ambil(3, "Geprek")  # punyanya 50 ribu dihitung duluan
        self.assertEqual(self.pegang(), {1: None, 3: 3})
        self.assertIn("tinggal Rp10.000", self.dm(1))
        await self.batas(3, "30k")
        self.assertEqual(self.pegang(), {1: None, 3: 3})
        self.assertIn("udah penuh", teks_kartu(d.umum.akhir))
        self.assertIn("udah penuh", (await d.nitip(2, "Geprek", "Paket A")).teks)

    async def test_kelebihannya_ke_pembeli_lain(self):
        d = self.d
        await self.batas(3, "20k"); await self.ambil(3, "Geprek"); await self.ambil(4, "*")
        await d.nitip(1, "Geprek", "Paket A"); await d.nitip(2, "Geprek", "Paket A"); await d.nitip(5, "Bakso", "Urat")
        self.assertEqual(self.pegang(), {1: 3, 2: 4, 5: 4})
        await self.batas(4, "15k")  # dua-duanya terbatas
        self.assertEqual(self.pegang(), {1: 3, 2: None, 5: 4})
        await d.klik(3, f"ambil:{self.T}", "batal")
        self.assertEqual(self.pegang(), {1: None, 2: None, 5: 4})
        await d.klik(4, f"ambil:{self.T}", "batal")  # tidak ada pembeli sama sekali: bukan soal batas lagi
        self.assertFalse(d.db.penuh(self.T))
        self.assertNotIn("_belum ada yang beli_", teks_kartu(d.umum.akhir))
        await self.ambil(4, "Geprek")  # batasnya masih 15 ribu
        self.assertEqual(self.pegang(), {1: None, 2: None, 5: None})
        self.assertEqual([p["user_id"] for p in d.db.penuh(self.T)], [1, 2])

    async def test_harga_belum_ketahuan(self):
        """Yang diketik bebas tidak ada harganya: diterima selama uangnya masih ada, ditolak kalau sudah habis."""
        d = self.d
        await self.batas(3, "20k"); await self.ambil(3, "*")
        await d.nitip(1, "Lain-lain", "siomay"); await d.nitip(2, "Geprek", "Paket A"); await d.nitip(5, "Lain-lain", "batagor")
        self.assertEqual(self.pegang(), {1: 3, 2: 3, 5: None})

    async def test_setelah_tutup(self):
        d = self.d
        for u in (1, 2, 5):
            await d.nitip(u, "Geprek", "Paket A")
        d.jam(11, 40); await d.detak()
        await self.batas(3, "40k")
        i = await self.ambil(3, "*")
        self.assertIn("1 titipan nggak muat", "\n".join(j.get("content") or "" for j in i.jawaban))
        self.assertEqual(self.pegang(), {1: 3, 2: 3, 5: None})
        self.assertIn("Dibeliin", "\n".join(titipan.baris_kelompok(d.db.pesanan_hari(self.T), d.db.semua_pembeli(self.T))))
        i = await d.klik(4, f"orang:{self.T}", "1")  # sudah dipegang orang 3
        self.assertIn("Keduluan", i.teks)
        i = await self.batas(3, "30k")  # sudah tutup: yang sudah diambil tidak dilepas diam-diam
        self.assertEqual(self.pegang(), {1: 3, 2: 3, 5: None})
        i = await d.klik(3, f"orang:{self.T}", "5")
        self.assertIn("nggak muat", i.teks)
        self.assertNotIn("Keduluan", i.teks)
        await self.batas(3, "60k")
        await d.klik(3, f"orang:{self.T}", "5")
        self.assertEqual(self.pegang(), {1: 3, 2: 3, 5: 3})
        await self.batas(4, "5k")
        d.db.lepas(self.T, 3, [5])
        self.assertIn("belum mengambil", (await self.ambil(4, "*")).teks)  # satu pun tidak muat
        self.assertIsNone(d.db.pembeli(self.T, 4))

    async def test_dipakai_lagi_besoknya_dan_salah_tulis(self):
        d = self.d
        for salah in ("seratus", "29", "0"):
            self.assertIn("belum kebaca", (await self.batas(3, salah)).teks)
        self.assertIsNone(d.db.orang(3)["batas"])
        await self.batas(3, "150 ribu")
        f = (await d.klik(3, f"batas:{self.T}")).form
        self.assertEqual(f.batas.default, "150.000")
        d.jam(11, 40); await d.detak()
        d.jam(9, hari=24); await d.detak()
        self.assertIn("**Rp150.000**", (await d.klik(3, "beli:2026-12-24")).teks)
        await d.nitip(1, "Geprek", "Paket A"); d.db.ambil_menu("2026-12-24", 3, ["*"])
        self.assertEqual(d.db.sisa_batas("2026-12-24", 3), 130000)  # dihitung per hari

    async def test_dilepas_lalu_dibuka_lagi_tidak_ditarik_balik(self):
        d, db = self.d, self.d.db
        await self.batas(3, "40k"); await self.ambil(3, "Geprek")
        for u in (1, 2, 5):
            await d.nitip(u, "Geprek", "Paket A")
        d.jam(11, 40); await d.detak()
        db.buka_hari(self.T, True)
        db.lepas(self.T, 3, [1])  # sengaja dilepas. Yang menunggu (5) masuk menggantikan
        self.assertEqual(self.pegang(), {1: None, 2: 3, 5: 3})
        db.hapus_pesanan(self.T, 2)
        self.assertEqual(self.pegang(), {1: None, 5: 3})

    def test_acak_batas_tidak_pernah_jebol(self):
        import random
        d, db, t = self.d, self.d.db, self.T
        for benih in range(6):
            r = random.Random(benih)
            db.kosongkan_hari(t); db.buka_hari(t, False)
            for u in range(1, 9):
                db.catat_nama(u, f"O{u}"); db.atur_batas(None, u, None)
            for _ in range(150):
                u, x = r.randint(1, 8), r.random()
                if x < .5:
                    m = r.choice(["Geprek", "Bakso", "Soto"])
                    db.simpan_pesanan(t, u, [{"menu": m, "item": [{"nama": "a", "qty": r.randint(1, 3), "harga": r.choice([8000, 15000, 27000])}]}],
                                      "x", r.choice([(), ("Geprek", "Bakso", "Soto")]))
                elif x < .6:
                    db.hapus_pesanan(t, u)
                elif x < .7:
                    db.ubah_jumlah(t, u, {(m, "a"): r.randint(1, 4) for m in ("Geprek", "Bakso", "Soto")})
                elif x < .82:
                    db.ambil_menu(t, r.randint(1, 3), r.sample(["Geprek", "Bakso", "Soto", "*"], r.randint(1, 2)))
                elif x < .87:
                    db.lepas(t, r.randint(1, 3))
                else:
                    db.atur_batas(t, r.randint(1, 3), r.choice([None, 20000, 50000, 90000]))
                semua, penuh = db.pesanan_hari(t), [p["id"] for p in db.penuh(t)]
                for b in (1, 2, 3):
                    batas, punya = db.orang(b)["batas"], [p for p in semua if p["pembeli_id"] == b]
                    if batas is not None and all(p["user_id"] != b for p in punya):
                        self.assertLessEqual(sum(map(titipan.nilai, punya)), batas)
                for p in semua:
                    calon = db.calon_pembeli(t, p["menu"])
                    if not p["pembeli_id"]:  # tanpa pembeli hanya kalau memang tidak ada yang mau atau tidak ada yang muat
                        self.assertEqual(p["id"] in penuh, bool(calon))
                        self.assertFalse(any(db._muat(p, c) for c in calon))
                    self.assertEqual(p["harga"], None)


class TesKayakKemarin(Kasus):
    T, B, N, M = TesTempatPembeli.T, TesTempatPembeli.B, TesTempatPembeli.N, TesTempatPembeli.M
    asyncSetUp = TesTempatPembeli.asyncSetUp
    beli, isi_db = TesTempatPembeli.beli, TesTempatPembeli.isi_db

    def lama(self, uid, *isi, tgl="2026-12-22", pembeli=None):
        """Pesanan di hari yang sudah lewat."""
        db = self.d.db
        db.catat_nama(uid, f"Orang{uid}")
        db.buka_hari(tgl, False)
        assert db.simpan_pesanan(tgl, uid, [{"menu": m, "item": [{"nama": n, "qty": q, "harga": 1} for n, q in item], "catatan": c} for m, item, c in isi], "x")
        db.tutup_hari(tgl); db.tandai_rekap(tgl)
        if pembeli:
            db.ambil_menu(tgl, pembeli, ["*"])

    async def test_sekali_klik(self):
        d, t = self.d, self.T
        self.lama(1, (self.B, [("Nasi Geprek Dada", 2)], "Jenis sambel: Bawang"))
        i = await d.klik(1, tombol_di(d.umum.akhir)["Kayak kemarin"])
        self.assertIn("kayak kemarin~", i.teks)
        self.assertEqual(self.isi_db(1), {self.B: (["Nasi Geprek Dada"], "Jenis sambel: Bawang", None)})
        x = d.db.pesanan(t, 1)["item"][0]
        harga = dict(h for g in d.atur.katalog[self.B].values() for h in g)["Nasi Geprek Dada"]
        self.assertEqual((x["qty"], x["harga"]), (2, harga))  # harga sekarang, bukan yang lama
        self.assertIn("Atur jumlah", tombol_di(i.jawaban[-1]))
        self.assertIn("Titipanmu sekarang", (await d.klik(1, f"ulang:{t}")).teks)  # klik dobel tidak mengubah apa-apa
        self.assertEqual(len(d.db.pesanan_hari(t)), 1)
        await d.klik(1, tombol_di(i.jawaban[-1])["Batal nitip"])
        self.assertFalse(d.db.pesanan_hari(t))

    async def test_disesuaikan_dengan_hari_ini(self):
        d, t = self.d, self.T
        self.lama(1, (self.B, [("Nasi Geprek Dada", 1), ("Sudah Hilang", 1)], ""), (self.M, [("Apa Aja", 1)], ""), tgl="2026-12-18")
        await self.beli(11, self.B)
        i = await d.klik(1, f"ulang:{t}")
        self.assertIn("kayak Jumat, 18 Des", i.teks)
        self.assertIn("Sudah Hilang", i.teks)
        self.assertIn("nggak ada yang ke Mixue", i.teks)
        self.assertEqual(self.isi_db(1), {self.B: (["Nasi Geprek Dada"], "", 11)})

    async def test_tidak_bisa_diulang(self):
        d, t = self.d, self.T
        self.assertIn("belum pernah nitip", (await d.klik(1, f"ulang:{t}")).teks)
        self.lama(1, (self.B, [("Nasi Geprek Dada", 1)], ""))
        self.lama(2, (self.B, [("Sudah Hilang", 1)], ""), tgl="2026-12-21")
        self.assertIn("udah nggak ada di daftar", (await d.klik(2, f"ulang:{t}")).teks)
        self.lama(4, ("Tempat Lama", [("Rendang", 1)], ""))
        self.assertIn("Tempatnya udah nggak ada", (await d.klik(4, f"ulang:{t}")).teks)
        await self.beli(11, self.M)
        self.assertIn("Hari ini belinya di Mixue", (await d.klik(1, f"ulang:{t}")).teks)
        self.assertFalse(d.db.pesanan_hari(t))
        d.db.tutup_hari(t)
        self.assertIn("Udah tutup", (await d.klik(1, f"ulang:{t}")).teks)

    async def test_pesan_hari_ini_diperbarui_saat_bot_nyala(self):
        d = self.d
        d.umum.akhir["view"] = None  # pesan dari versi lama, belum ada tombolnya
        d.nyalakan(); d.bot.panel_siap = False
        await d.detak()
        self.assertEqual(sum(bool(p.isi.get("view")) and "Aku yang beli" in tombol_di(p.isi) for p in d.umum.pesan.values()), 2)  # pesan hari ini dan standby
        self.assertTrue(any("Kayak kemarin" in tombol_di(p.isi) for p in d.umum.pesan.values() if p.isi.get("view")))

    async def test_tombol_di_pilihan_tempat(self):
        d, t = self.d, self.T
        self.assertNotIn("Kayak kemarin", tombol_di((await d.klik(1, f"nitip:{t}")).jawaban[-1]))
        self.lama(1, (self.B, [("Nasi Geprek Dada", 1)], ""))
        await d.klik(1, tombol_di((await d.klik(1, f"nitip:{t}")).jawaban[-1])["Kayak kemarin"])
        self.assertIn(self.B, self.isi_db(1))

    async def test_giliran(self):
        d, t = self.d, self.T
        async def perintah():
            i = Interaksi(d, 1)
            await d.bot.tree.get_command("giliran").callback(i)
            return i.teks
        self.assertIn("Belum ada yang pernah", await perintah())
        isi = (self.B, [("Nasi Geprek Dada", 1)], "")
        for u in (1, 2, 3):
            self.lama(u, isi, tgl="2026-12-22"); self.lama(u, isi, tgl="2026-12-21")
        self.lama(3, isi, tgl="2026-12-18")
        d.db.ambil_menu("2026-12-22", 1, ["*"]); d.db.ambil_menu("2026-12-21", 1, ["*"]); d.db.ambil_menu("2026-12-18", 2, ["*"])
        self.lama(9, isi, tgl="2026-10-01"); d.db.ambil_menu("2026-10-01", 3, ["*"])  # sudah terlalu lama
        urut = [(g["user_id"], g["beli"], g["nitip"]) for g in titipan.giliran(d.bot, t)]
        self.assertEqual(urut, [(3, 0, 3), (2, 1, 2), (1, 2, 0)])
        teks = await perintah()
        self.assertIn("1. <@3> · beli **0x**, nitip 3x", teks)
        await d.klik(1, f"ulang:{t}")
        self.assertNotIn("Paling jarang beli", teks_kartu(d.umum.akhir))  # baru satu orang
        await d.klik(2, f"ulang:{t}")
        self.assertIn("Paling jarang beli: <@2>", teks_kartu(d.umum.akhir))
        d.jam(11, 25); await d.detak()
        self.assertIn("Paling jarang beli: <@2>", d.umum.akhir["content"])
        await self.beli(1, self.B)
        d.db.catat_nama(5, "Baru"); d.db.simpan_pesanan(t, 5, {"menu": self.B, "detail": "1"}, "x")
        self.assertEqual(titipan.giliran_hari_ini(d.bot, t, d.db.pesanan_hari(t)), 2)  # yang baru pertama nitip tidak langsung disuruh


class TesPanel(Kasus):
    atur = {"channel_tagihan": "invoice"}

    def nyalakan(self):
        self.d.nyalakan()
        self.d.bot.panel_siap = False

    async def test_hanya_di_channel_nitip_dan_tidak_dobel(self):
        d = self.d
        d.jam(8)
        for _ in range(2):
            self.nyalakan()
            await d.detak(); await d.detak()
            self.assertEqual([len(s.pesan) for s in (d.umum, d.rekap, d.invoice)], [1, 0, 0])
        d.umum.pesan.clear()  # dihapus orang
        self.nyalakan(); await d.detak()
        self.assertEqual(len(d.umum.pesan), 1)

    async def test_yang_di_channel_lain_dibersihkan(self):
        """Dulu tiap channel punya satu. Sekarang sisanya dihapus, dan yang di channel nitip pindah ke paling bawah."""
        d = self.d
        d.jam(8)
        for s in (d.umum, d.invoice):
            d.db.simpan_panel(s.id, (await s.send("standby lama")).id)
        await d.umum.send("obrolan")
        self.nyalakan(); await d.detak()
        self.assertFalse(d.invoice.pesan)
        self.assertEqual([p.isi["content"].split("\n")[0] for p in d.umum.pesan.values()], ["obrolan", "**Titip makan siang** 🍱"])
        self.assertEqual(list(d.db.panel()), [d.umum.id])

    async def test_pindah_ke_bawah_setelah_tutup(self):
        d = self.d
        d.atur.channel_rekap = d.umum.name
        d.jam(8); self.nyalakan(); await d.detak()
        d.jam(9); await d.detak()
        await d.nitip(1)
        self.assertNotIn("Rekeningku", tombol_di(d.umum.akhir))  # titipan hari ini lebih baru
        d.jam(11, 40); await d.detak(); await d.detak(); await d.detak()
        self.assertIn("Rekeningku", tombol_di(d.umum.akhir))
        self.assertEqual(sum("Rekeningku" in tombol_di(p.isi) for p in d.umum.pesan.values()), 1)

    async def test_tinggal_klik(self):
        d = self.d
        d.jam(8); self.nyalakan(); await d.detak()
        t = tombol_di(d.umum.akhir)
        self.assertIn("Belum buka", (await d.klik(1, t["Nitip"])).teks)
        self.assertIn("Belum buka", (await d.klik(1, t["Aku yang beli"])).teks)
        d.jam(9); await d.detak()
        self.assertIn("Mau makan apa", (await d.klik(1, t["Nitip"])).teks)
        await d.nitip(1)
        self.assertEqual(d.db.pesanan("2026-12-23", 1)["menu"], "Bakso")
        self.assertTrue((await d.klik(2, t["Rekeningku"])).form)
        for nama in ("Aku yang beli", "Tagihanku", "Siapa belum bayar"):
            await d.klik(1, t[nama])
        d.jam(11, 40); await d.detak()
        self.assertIn("Udah tutup", (await d.klik(1, t["Nitip"])).teks)

    async def test_channel_hilang_tidak_menghalangi_yang_lain(self):
        d = self.d
        d.atur.channel_nitip = "salah"
        d.jam(8); self.nyalakan(); await d.detak()
        self.assertIn("salah tidak ketemu", d.kabar_admin[0])
        self.assertTrue(list((d.atur.folder_data / "cadangan").iterdir()))  # langkah lain tetap jalan


class TesTagihan(Kasus):
    async def test_satu_hari_penuh(self):
        d = self.d
        t = await d.sampai_ditagih()
        kartu = d.rekap.akhir["embed"]
        self.assertIn("Total belanja Rp45.000", kartu.fields[0].value)
        self.assertIn("/ Rp35.000", kartu.fields[0].value)
        self.assertEqual(d.status(t), {1: "belum", 2: "belum", 3: "lunas"})
        dm = d.dm(1).pesan[d.db.pesanan(t, 1)["dm_message_id"]]
        for x in ("Ini tagihannya", "Total: **Rp20.000**", "Dibeliin: <@3>", "`1234567890`"):
            self.assertIn(x, dm.isi["content"])
        # transfer -> tolak -> kirim ulang -> terima
        self.assertIn("Rp20.000** ke <@3>", (await d.kirim_gambar(1, Gambar()))["content"])
        self.assertEqual(d.status(t)[1], "belum")  # belum dikirim sebelum dijawab
        self.assertIn("kuantar", await d.kirim_bukti(1))
        self.assertEqual(d.status(t)[1], "menunggu")
        self.assertEqual(d.dm(3).akhir["files"], ["berkas"])
        await d.klik(3, tombol_di(d.dm(3).akhir)["Tolak"], di_dm=True)
        self.assertEqual(d.status(t)[1], "belum")
        self.assertIn("ditolak", d.dm(1).akhir["content"])
        await d.kirim_bukti(1)
        await d.klik(3, tombol_di(d.dm(3).akhir)["Terima"], di_dm=True)
        self.assertEqual(d.status(t)[1], "lunas")
        lunas = tagihan.isi_dm(d.bot, d.db.pesanan(t, 1))["content"]
        self.assertIn("udah lunas", lunas)
        self.assertNotIn("Bayar ke", lunas)
        # tunai
        await d.klik(2, "tunai:3")
        await d.klik(3, tombol_di(d.dm(3).akhir)["Terima"], di_dm=True)
        self.assertEqual(set(d.status(t).values()), {"lunas"})
        self.assertIn("Lunas semua", d.rekap.akhir["embed"].fields[0].name)
        self.assertNotIn("Sudah transfer", tombol_di(d.rekap.akhir))

    async def test_harga_wajib_lengkap_dan_yang_terbaca_disimpan(self):
        d, t = self.d, "2026-12-23"
        await d.detak()
        await d.nitip(1); await d.nitip(2)
        await d.isi(3, (await d.klik(3, f"beli:{t}")).form, "BCA", "1", "")
        await d.klik(3, f"ambil:{t}", "*")
        self.assertIn("masih dibuka", (await d.klik(3, f"harga:{t}")).teks)
        d.jam(11, 40); await d.detak()
        i = await d.isi(3, (await d.klik(3, f"harga:{t}")).form, "1. A = 20k\n2. B = 10.5")
        self.assertIn("Orang2", i.teks)
        self.assertNotIn("Kirim tagihan", tombol_di(i.jawaban[-1]))
        self.assertIn("kosong", (await d.klik(3, f"kirim:{t}")).teks)
        self.assertIn("= 20000", (await d.klik(3, f"harga:{t}")).form.isi.default)

    async def test_hanya_pembeli_yang_boleh(self):
        d = self.d
        t = await d.sampai_ditagih()
        await d.klik(1, "tunai:3")
        for aksi in ("terima:1", "tolak:1"):
            self.assertIn("Cuma yang beli", (await d.klik(1, aksi)).teks)
        self.assertIn("Cuma yang beli", (await d.klik(1, f"lunasi:{t}")).teks)
        await d.klik(1, f"lunasi2:{t}", "1")
        for aksi in ("harga", "kirim"):
            self.assertIn("cuma yang beli", (await d.klik(1, f"{aksi}:{t}:3")).teks)
            self.assertIn("Tidak ada titipan", (await d.klik(1, f"{aksi}:{t}")).teks)
        self.assertIn("cuma <@3>", (await d.klik(1, f"lepas:{t}:3")).teks)
        await d.klik(1, f"lepas2:{t}:3", "1")
        self.assertEqual(d.db.pesanan(t, 1)["pembeli_id"], 3)
        self.assertEqual(d.status(t)[1], "menunggu")

    async def test_klik_dobel(self):
        d = self.d
        t = await d.sampai_ditagih()
        jumlah = len(d.dm(1).pesan)
        self.assertIn("sudah dikirim", (await d.klik(3, f"kirim:{t}")).teks)
        self.assertEqual(len(d.dm(1).pesan), jumlah)
        await d.klik(1, "tunai:3")
        self.assertIn("menunggu", (await d.klik(1, "tunai:3")).teks)
        await d.klik(3, "terima:1")
        self.assertIn("sudah diterima", (await d.klik(3, "terima:1")).teks)
        self.assertIn("sudah diterima", (await d.klik(3, "tolak:1")).teks)
        self.assertEqual(d.status(t)[1], "lunas")

    async def test_restart_saat_menunggu(self):
        d = self.d
        t = await d.sampai_ditagih()
        await d.kirim_bukti(1)
        d.nyalakan()
        self.assertEqual(d.db.bereskan_bayar_gantung(), 0)
        await d.detak()
        await d.klik(3, tombol_di(d.dm(3).akhir)["Terima"], di_dm=True)
        self.assertEqual(d.status(t)[1], "lunas")

    async def test_mati_sebelum_bukti_terkirim(self):
        d = self.d
        t = await d.sampai_ditagih()
        d.db.ajukan_bayar(1, 3, None, "transfer", "x")
        self.assertEqual(d.db.bereskan_bayar_gantung(), 1)
        self.assertEqual(d.status(t)[1], "belum")

    async def test_mati_di_tengah_kirim_tagihan(self):
        d = self.d
        d.dm(1).tolak = RuntimeError("mati")  # bot mati sebelum DM pertama sampai
        with self.assertRaises(AssertionError), self.assertLogs("nitip", "ERROR"):
            await d.sampai_ditagih()
        t = d.bot.hari_ini()
        self.assertFalse(d.dm(1).pesan or d.dm(2).pesan)
        d.dm(1).tolak = galat()  # DM-nya ternyata tertutup
        d.nyalakan(); await d.detak(); await d.detak()
        self.assertEqual((len(d.dm(2).pesan), "Total: **Rp15.000**" in d.dm(2).akhir["content"]), (1, True))
        self.assertIn("<@1>", d.dm(3).akhir["content"])  # pembelinya dikabari sekali
        n = len(d.dm(3).pesan)
        await d.klik(2, tombol_di(d.dm(2).akhir)["Bayar tunai"], di_dm=True)
        self.assertEqual(len(d.dm(3).pesan), n + 1)
        self.assertEqual(d.status(t)[2], "menunggu")

    async def test_susulan_melewati_yang_sudah_lunas(self):
        d = self.d
        d.dm(1).tolak = RuntimeError("mati")
        with self.assertRaises(AssertionError), self.assertLogs("nitip", "ERROR"):
            await d.sampai_ditagih()
        d.dm(1).tolak = None
        d.db.tandai_lunas(d.bot.hari_ini(), 3, [1])
        d.nyalakan(); await d.detak()
        self.assertEqual((len(d.dm(1).pesan), len(d.dm(2).pesan)), (0, 1))

    async def test_jadwal_tidak_ikut_mengirim_tagihan(self):
        """Jadwal berdetak selagi tagihan dikirim: tiap orang tetap dapat satu DM."""
        d, asli = self.d, self.d.bot.kirim_dm
        jadwal_jalan = []
        async def lambat(uid, **isi):
            if "Ini tagihannya" in (isi.get("content") or ""):
                jadwal_jalan.append(asyncio.create_task(tagihan.susulkan_tagihan(d.bot)))
                await asyncio.sleep(0.01)
            return await asli(uid, **isi)
        d.bot.kirim_dm = lambat
        await d.sampai_ditagih()
        await asyncio.gather(*jadwal_jalan)
        self.assertEqual((len(jadwal_jalan), len(d.dm(1).pesan), len(d.dm(2).pesan)), (2, 1, 1))

    async def test_mati_sebelum_daftar_belanja_terkirim(self):
        d = self.d
        d.jam(9); await d.detak()
        await d.nitip(1)
        for u, menu in ((3, "m:Bakso"), (4, "*")):
            d.db.catat_nama(u, "X"); d.db.simpan_rekening(u, "BCA", "1", "")
            await d.klik(u, "ambil:2026-12-23", menu)
        d.dm(3).tolak = RuntimeError("mati")
        d.jam(11, 40)
        with self.assertLogs("nitip", "ERROR"):
            await d.detak()
        self.assertFalse(d.dm(4).pesan)
        d.dm(3).tolak = None
        d.nyalakan(); await d.detak(); await d.detak()
        self.assertEqual((len(d.rekap.pesan), len(d.dm(3).pesan), len(d.dm(4).pesan)), (1, 1, 1))
        self.assertIn("Daftar belanja", d.dm(3).akhir["embed"].title)
        self.assertIn("nggak usah beli", d.dm(4).akhir["content"])

    async def test_ditandai_lunas_lalu_tombol_lama_diklik(self):
        d = self.d
        t = await d.sampai_ditagih()
        await d.klik(1, f"tunai:3:{t}"); await d.klik(2, f"tunai:3:{t}")
        satu, dua = [tombol_di(p.isi) for p in list(d.dm(3).pesan.values())[-2:]]
        await d.klik(3, f"lunasi2:{t}", ["1", "2"])
        n = len(d.dm(1).pesan), len(d.dm(2).pesan)
        self.assertIn("sudah diterima", (await d.klik(3, satu["Tolak"], di_dm=True)).teks)
        self.assertIn("sudah diterima", (await d.klik(3, dua["Terima"], di_dm=True)).teks)
        self.assertEqual((len(d.dm(1).pesan), len(d.dm(2).pesan)), n)  # tidak ada kabar yang salah
        self.assertEqual(set(d.status(t).values()), {"lunas"})

    async def test_sebagian_ditandai_lunas_lalu_ditolak(self):
        d = self.d
        t1 = await d.sampai_ditagih()
        d.jam(9, hari=24)
        t2 = await d.sampai_ditagih(harga={1: "7k", 2: "15k", 3: "10k"})
        d.db.catat_nama(1, "A")
        await tagihan.ajukan(d.bot, d.orang(1), 3, None, "tunai")
        tb = tombol_di(d.dm(3).akhir)
        await d.klik(3, f"lunasi2:{t1}", ["1"])
        i = await d.klik(3, tb["Tolak"], di_dm=True)
        self.assertIn("**Rp7.000**", i.teks)
        self.assertNotIn("Rp20.000", i.teks)
        self.assertIn("**Rp7.000** ditolak", d.dm(1).akhir["content"])
        self.assertEqual((d.status(t1)[1], d.status(t2)[1]), ("lunas", "belum"))

    async def test_batalin_terima(self):
        d = self.d
        t = await d.sampai_ditagih()
        await d.kirim_bukti(1)
        i = await d.klik(3, tombol_di(d.dm(3).akhir)["Terima"], di_dm=True)
        self.assertEqual(d.status(t)[1], "lunas")
        d.nyalakan()
        batal = "batalterima:1"
        self.assertIn("Cuma yang beli", (await d.klik(1, batal)).teks)
        self.assertEqual(d.status(t)[1], "lunas")
        i = await d.klik(3, batal, di_dm=True)
        self.assertIn("Udah dibatalin", i.teks)
        self.assertEqual(d.status(t)[1], "menunggu")
        self.assertIn("nggak perlu kirim bukti lagi", d.dm(1).akhir["content"])
        n = len(d.dm(1).pesan)
        self.assertIn("tidak bisa dibatalkan", (await d.klik(3, batal, di_dm=True)).teks)  # klik dobel
        self.assertEqual(len(d.dm(1).pesan), n)
        await d.klik(3, "tolak:1", di_dm=True)
        self.assertEqual(d.status(t)[1], "belum")
        self.assertIn("tidak bisa dibatalkan", (await d.klik(3, batal, di_dm=True)).teks)
        await d.kirim_bukti(1)
        await d.klik(3, "terima:2", di_dm=True)
        self.assertEqual(d.status(t)[1], "lunas")

    async def test_tombol_batalin_muncul_setelah_terima(self):
        d = self.d
        t = await d.sampai_ditagih()
        await d.klik(1, f"tunai:3:{t}")
        i = await d.klik(3, tombol_di(d.dm(3).akhir)["Terima"], di_dm=True)
        i = await d.klik(3, tombol_di(i.jawaban[-1])["Salah klik, batalin"], di_dm=True)
        self.assertEqual(set(tombol_di(i.jawaban[-1])), {"Terima", "Tolak"})
        await d.klik(3, tombol_di(i.jawaban[-1])["Terima"], di_dm=True)
        self.assertEqual(d.status(t)[1], "lunas")

    async def test_batalin_terima_tidak_menyentuh_yang_ditandai_manual(self):
        d = self.d
        t1 = await d.sampai_ditagih()
        d.jam(9, hari=24)
        t2 = await d.sampai_ditagih(harga={1: "7k", 2: "15k", 3: "10k"})
        await tagihan.ajukan(d.bot, d.orang(1), 3, None, "tunai")
        await d.klik(3, f"lunasi2:{t1}", ["1"])
        await d.klik(3, "terima:1", di_dm=True)
        i = await d.klik(3, "batalterima:1", di_dm=True)
        self.assertIn("**Rp7.000**", i.teks)
        self.assertEqual((d.status(t1)[1], d.status(t2)[1]), ("lunas", "menunggu"))

    async def test_batalin_tandai_lunas(self):
        d = self.d
        t = await d.sampai_ditagih()
        kartu = lambda: tombol_di(d.db.pembeli(t, 3) and d.rekap.akhir)
        self.assertNotIn("Batalin lunas", kartu())
        await d.klik(1, f"tunai:3:{t}")  # buktinya belum diputuskan
        await d.klik(3, f"lunasi2:{t}", ["1", "2"])
        self.assertIn("Batalin lunas", kartu())
        self.assertIn("Cuma yang beli", (await d.klik(1, f"batallunas:{t}:3")).teks)
        await d.klik(1, f"batallunas2:{t}", ["1", "2"])
        self.assertEqual(set(d.status(t).values()), {"lunas"})
        i = await d.klik(3, kartu()["Batalin lunas"])
        self.assertEqual([o.value for o in i.jawaban[-1]["view"].children[0].options], ["1", "2"])  # pesanan pembeli tidak ikut
        await d.klik(3, f"batallunas2:{t}", ["1", "2"])
        self.assertEqual((d.status(t)[1], d.status(t)[2]), ("menunggu", "belum"))
        self.assertIn("ternyata belum lunas", d.dm(2).akhir["content"])
        self.assertIn("Tandai lunas", kartu())
        await d.klik(3, "terima:1", di_dm=True)
        self.assertEqual(d.status(t)[1], "lunas")
        self.assertIn("Batalin yang udah lunas", tombol_di((await d.klik(3, f"lunasi:{t}:3")).jawaban[-1]))

    async def test_batalin_lama_tidak_menyentuh_pembayaran_baru(self):
        d = self.d
        t = await d.sampai_ditagih()
        await d.klik(1, f"tunai:3:{t}"); await d.klik(3, "terima:1", di_dm=True)
        await d.klik(3, f"batallunas2:{t}", ["1"])
        self.assertEqual(d.status(t)[1], "belum")
        await d.klik(1, f"tunai:3:{t}"); await d.klik(3, "terima:2", di_dm=True)
        self.assertIn("tidak bisa dibatalkan", (await d.klik(3, "batalterima:1", di_dm=True)).teks)
        self.assertEqual(d.status(t)[1], "lunas")

    async def test_dm_pembeli_tertutup(self):
        d = self.d
        t = await d.sampai_ditagih()
        d.dm(3).tolak = galat()
        self.assertIn("Gagal", await d.kirim_bukti(1))
        self.assertEqual(d.status(t)[1], "belum")
        await d.klik(3, f"lunasi2:{t}", ["1", "2"])
        self.assertEqual(set(d.status(t).values()), {"lunas"})

    async def test_dm_penitip_tertutup(self):
        d = self.d
        d.dm(1).tolak = galat()
        t = await d.sampai_ditagih()
        self.assertIsNone(d.db.pesanan(t, 1)["dm_message_id"])
        self.assertIn("<@1>", d.rekap.akhir["embed"].description)

    async def test_ubah_harga_setelah_ditagih(self):
        d = self.d
        t = await d.sampai_ditagih()
        await d.klik(2, "tunai:3")
        f = (await d.klik(3, f"harga:{t}")).form
        i = await d.isi(3, f, "1. a = 22k\n2. b = 1k\n3. c = 11k")
        self.assertIn("🔒", i.teks)
        self.assertEqual([p["harga"] for p in d.db.pesanan_hari(t)], [22000, 15000, 11000])
        self.assertIn("Rp22.000", d.dm(1).akhir["content"])
        self.assertIn("Rp48.000", d.rekap.akhir["embed"].fields[0].value)
        self.assertEqual(d.status(t)[3], "lunas")

    async def test_gratis_langsung_lunas(self):
        d = self.d
        t = await d.sampai_ditagih(harga={1: "gratis", 2: "5k", 3: "0"})
        self.assertEqual(d.status(t)[1], "lunas")
        self.assertFalse(d.dm(1).pesan)

    async def test_beberapa_tagihan_pilih_satu(self):
        d = self.d
        a = await d.sampai_ditagih()
        d.jam(9, 0, 24)
        b = await d.sampai_ditagih()
        balasan = await d.kirim_gambar(1, Gambar())
        pilih = balasan["view"].to_components()[0]["components"][0]
        self.assertEqual([o["value"] for o in pilih["options"]], ["semua:3", f"hari:{a}:3", f"hari:{b}:3"])
        await d.klik(1, pilih["custom_id"], f"hari:{b}:3", di_dm=True)
        self.assertEqual((d.status(a)[1], d.status(b)[1]), ("belum", "menunggu"))
        await d.klik(3, tombol_di(d.dm(3).akhir)["Tolak"], di_dm=True)
        await d.klik(1, pilih["custom_id"], "semua:3", di_dm=True)
        self.assertIn("Rp40.000", d.dm(3).akhir["content"])
        await d.klik(3, tombol_di(d.dm(3).akhir)["Terima"], di_dm=True)
        self.assertEqual((d.status(a)[1], d.status(b)[1]), ("lunas", "lunas"))

    async def test_bayar_dari_popup(self):
        d = self.d
        a = await d.sampai_ditagih()
        dm = tombol_di(d.dm(1).akhir)
        f = (await d.klik(1, dm["Sudah transfer"], di_dm=True)).form
        self.assertEqual(len(kolom_form(f)), 1)  # cuma satu tagihan: tinggal upload
        n = len(d.dm(3).pesan)
        self.assertIn("harus gambar", (await d.isi(1, f, [Gambar("text/html")])).teks)
        self.assertIn("10 MB", (await d.isi(1, f, [Gambar(size=11 * 1024 * 1024)])).teks)
        self.assertEqual((d.status(a)[1], len(d.dm(3).pesan)), ("belum", n))
        self.assertIn("kuantar", (await d.isi(1, f, [Gambar(), Gambar()])).teks)
        self.assertEqual((d.status(a)[1], d.dm(3).akhir["files"]), ("menunggu", ["berkas", "berkas"]))
        self.assertIn("sedang menunggu", (await d.isi(1, f, [Gambar()])).teks)  # popup lama dikirim lagi
        self.assertIn("menunggu", (await d.klik(1, dm["Sudah transfer"], di_dm=True)).teks)
        await d.klik(3, tombol_di(d.dm(3).akhir)["Terima"], di_dm=True)
        self.assertIn("udah lunas", (await d.klik(1, dm["Bayar tunai"], di_dm=True)).teks)
        kartu = tombol_di(d.rekap.akhir)
        self.assertIn("nggak punya tagihan", (await d.klik(9, kartu["Sudah transfer"])).teks)
        self.assertIn("kuantar", (await d.klik(2, kartu["Bayar tunai"])).teks)

    async def test_popup_pilih_beberapa_hari(self):
        d = self.d
        a = await d.sampai_ditagih()
        d.jam(9, 0, 24)
        b = await d.sampai_ditagih()
        d.jam(9, 0, 25)
        c = await d.sampai_ditagih()
        f = (await d.klik(1, tombol_di(d.rekap.akhir)["Sudah transfer"])).form
        self.assertEqual([(o.value, o.default) for o in kolom_form(f)[0].options], [(a, False), (b, False), (c, True)])
        await d.isi(1, f, [a, c], [Gambar()])
        self.assertEqual([d.status(t)[1] for t in (a, b, c)], ["menunggu", "belum", "menunggu"])
        self.assertIn("Rp40.000", d.dm(3).akhir["content"])
        # tunai juga ditanya dulu kalau tagihannya lebih dari satu, supaya tidak semuanya ikut terkirim
        f = (await d.klik(2, "tunai:3")).form
        self.assertTrue(all(o.default for o in kolom_form(f)[0].options))
        await d.isi(2, f, [b])
        self.assertEqual([d.status(t)[2] for t in (a, b, c)], ["belum", "menunggu", "belum"])

    async def test_gambar_yang_tidak_perlu_diteruskan(self):
        d = self.d
        self.assertIn("nggak punya tagihan", (await d.kirim_gambar(9, Gambar()))["content"])
        await d.sampai_ditagih()
        n = len(d.dm(3).pesan)
        self.assertIn("10 MB", (await d.kirim_gambar(1, Gambar(size=11 * 1024 * 1024)))["content"])
        self.assertIn("screenshot", (await d.kirim_gambar(1, Gambar("text/html")))["content"])
        self.assertEqual(len(d.dm(3).pesan), n)

    async def test_utang_dan_belum(self):
        d = self.d
        await d.sampai_ditagih()
        i = await d.klik(1, "utang")
        self.assertIn("Rp20.000", i.jawaban[-1]["embed"].description)
        self.assertIn("belum bayar ke kamu", (await d.klik(3, "utang")).teks)
        self.assertIn("<@2>: Rp15.000", (await d.klik(1, "belum")).teks)

    async def test_utang_ke_beberapa_orang(self):
        d = self.d
        d.bot.alamat_web = "http://contoh"
        a = await d.sampai_ditagih(pembeli=3)
        d.jam(9, 0, 24)
        b = await d.sampai_ditagih(pembeli=2)
        isi = (await d.klik(1, "utang")).jawaban[-1]
        t = tombol_di(isi)
        self.assertEqual(list(t), ["Transfer ke Orang3 (Rp20.000)", "Tunai ke Orang3", "Transfer ke Orang2 (Rp20.000)", "Tunai ke Orang2"])
        self.assertEqual([len(x["components"]) for x in isi["view"].to_components()], [2, 2, 1])  # sebaris per orang, lalu link web
        n = len(d.dm(3).pesan)
        await d.isi(1, (await d.klik(1, t["Transfer ke Orang2 (Rp20.000)"])).form, [Gambar()])
        self.assertEqual((d.status(a)[1], d.status(b)[1], len(d.dm(3).pesan)), ("belum", "menunggu", n))
        self.assertIn("bukti transfer", d.dm(2).akhir["content"])

    async def test_keterangan_harga_di_daftar_belanja(self):
        d, t = self.d, "2026-12-23"
        await d.detak()
        d.db.catat_nama(1, "A"); d.db.catat_nama(3, "Citra")
        d.db.simpan_rekening(3, "BCA", "123", "Citra")
        await d.klik(3, f"ambil:{t}", "*")
        for detail, ada in (("", False), ("telur asin", True)):  # detail = yang ditulis di web karena tidak ada di daftar
            d.db.simpan_pesanan(t, 1, {"menu": "Warteg", "item": [{"nama": "Rendang", "qty": 1, "harga": 15000}], "detail": detail}, "x")
            await titipan.kirim_belanja(d.bot, t, 3)
            self.assertEqual("menyusul" in d.dm(3).akhir["embed"].footer.text, ada)

    async def bayar(self, uid) -> dict:
        i = Interaksi(self.d, uid)
        await self.d.bot.tree.get_command("bayar").callback(i)
        return i.jawaban[-1]

    async def test_perintah_bayar(self):
        d = self.d
        self.assertIn("nggak punya tagihan", (await self.bayar(1))["content"])
        hari = []
        for tgl, pembeli in ((21, 3), (22, 3), (23, 2)):
            d.jam(9, 0, tgl)
            hari.append(await d.sampai_ditagih(pembeli=pembeli))
        isi = await self.bayar(1)
        teks = isi["embed"].description
        for x in ("Ke <@3>", "Senin, 21 Des · Bakso: 1 porsi — **Rp20.000**", "Subtotal: **Rp40.000**", "Ke <@2>", "belum dibayar: Rp60.000"):
            self.assertIn(x, teks)
        # dua hari ke orang yang sama dibayar dengan satu bukti
        f = (await d.klik(1, tombol_di(isi)["Transfer ke Orang3 (Rp40.000)"])).form
        self.assertTrue(all(o.default for o in kolom_form(f)[0].options))
        await d.isi(1, f, hari[:2], [Gambar()])
        self.assertEqual([d.status(t)[1] for t in hari], ["menunggu", "menunggu", "belum"])
        isi = await self.bayar(1)
        self.assertIn("belum dibayar: Rp20.000", isi["embed"].description)
        self.assertEqual(list(tombol_di(isi)), ["Transfer ke Orang2 (Rp20.000)", "Tunai ke Orang2"])
        # yang ditagih ke orang lain hanya muncul di /utang
        self.assertFalse((await self.bayar(3)).get("embed").fields)
        self.assertIn("<@1>", (await d.klik(3, "utang")).jawaban[-1]["embed"].fields[0].value)

    async def test_bayar_ke_banyak_orang_tetap_muat(self):
        d = self.d
        for n in range(24):
            t, pembeli = f"2026-11-{n + 1:02}", 100 + n % 12
            d.db.catat_nama(pembeli, f"{pembeli}" + "N" * 29)
            d.db.simpan_rekening(pembeli, "B" * 30, "1" * 30, "P" * 60)
            d.db.kon.execute("INSERT INTO hari(tgl, buka) VALUES(?, 0)", (t,))
            d.db.kon.execute("INSERT INTO pesanan(tgl, user_id, menu, item, detail, resto, catatan, waktu, harga, pembeli_id, ditagih) "
                             "VALUES(?, 1, 'Bakso', '[]', ?, '', '', '', 10000, ?, 1)", (t, "*" * 200, pembeli))
        isi = await self.bayar(1)  # batas Discord diperiksa palsu.periksa
        self.assertIn("Rp240.000", isi["embed"].description)
        self.assertEqual(len(tombol_di(isi)), 20)
        self.assertTrue(await tagihan.ingatkan(d.bot, 1))

    async def test_pembeli_tidak_bisa_diganti_setelah_ditagih(self):
        d = self.d
        t = await d.sampai_ditagih()
        d.admin.add(7)
        await d.klik(7, f"ambil:{t}", "*")
        await d.klik(7, f"orang:{t}", "1")
        self.assertIn("tidak bisa dilepas", (await d.klik(7, f"lepas:{t}:3")).teks)
        await d.klik(3, f"ambil:{t}", "batal")
        self.assertEqual({p["pembeli_id"] for p in d.db.pesanan_hari(t)}, {3})
        self.assertEqual([b["user_id"] for b in d.db.semua_pembeli(t)], [3])

    async def test_rombongan_besar_tidak_melewati_batas_discord(self):
        d, t = self.d, "2026-12-23"
        await d.detak()
        for u in range(100, 160):
            await d.nitip(u, detail="nasi goreng spesial pakai telur dua _pedas_ " * 4)
        await d.isi(3, (await d.klik(3, f"beli:{t}")).form, "BCA", "1", "")
        await d.klik(3, f"ambil:{t}", "*")
        d.jam(11, 40); await d.detak()
        terkirim = " ".join(p.isi["embed"].description for p in d.rekap.pesan.values())
        self.assertTrue(all(f"<@{u}>" in terkirim for u in range(100, 160)))  # rekap tidak memotong siapa pun
        await d.klik(3, f"lepas:{t}:3")
        f = (await d.klik(3, f"harga:{t}")).form
        self.assertEqual(f.isi.default.count("\n"), 59)
        await d.isi(3, f, "\n".join(f"{n}. x = 10k" for n in range(1, 61)))
        await d.klik(3, f"kirim:{t}")
        self.assertIn("Rp600.000", d.rekap.akhir["embed"].fields[0].value)
        for aksi in ("belum", f"lunasi:{t}"):
            await d.klik(3, aksi)


class TesBanyakPembeli(Kasus):
    T = "2026-12-23"

    async def mulai(self):
        """1-2 nitip Bakso, 3-4 nitip Warteg, 5 Lain-lain. 11 dan 12 punya rekening."""
        d = self.d
        await d.detak()
        for u, menu in ((1, "Bakso"), (2, "Bakso"), (3, "Warteg"), (4, "Warteg"), (5, "Lain-lain")):
            await d.nitip(u, menu)
        for u in (11, 12, 13):
            d.db.catat_nama(u, f"Orang{u}")
            d.db.simpan_rekening(u, "BCA", str(u) * 3, "")

    def pegang(self):
        hasil = {}
        for p in self.d.db.pesanan_hari(self.T):
            hasil.setdefault(p["pembeli_id"], []).append(p["user_id"])
        return hasil

    async def tagih(self, pembeli, harga):
        d = self.d
        await d.isi(pembeli, (await d.klik(pembeli, f"harga:{self.T}:{pembeli}")).form,
                    "\n".join(f"{n}. x = {h}" for n, h in enumerate(harga, 1)))
        return await d.klik(pembeli, f"kirim:{self.T}:{pembeli}")

    async def test_dua_pembeli_sampai_lunas(self):
        d, t = self.d, self.T
        await self.mulai()
        await d.klik(11, f"ambil:{t}", ["m:Bakso"])
        await d.klik(12, f"ambil:{t}", ["*"])
        await d.nitip(6, "Bakso"); await d.nitip(7, "Warteg")  # yang belakangan ikut pembeli menunya
        await d.nitip(5, "Bakso")                                # ganti menu, ganti pembeli
        self.assertEqual(self.pegang(), {11: [1, 2, 5, 6], 12: [3, 4, 7]})
        self.assertIn("<@11>", teks_kartu(d.umum.akhir))
        self.assertIn("<@12>", teks_kartu(d.umum.akhir))
        d.jam(11, 40); await d.detak()
        rekap = [p.isi["content"] for p in d.rekap.pesan.values()]
        self.assertEqual([("<@11>" in r, "<@12>" in r) for r in rekap], [(True, False), (False, True)])
        self.assertIn("Orang1", d.dm(11).akhir["embed"].description)
        self.assertNotIn("Orang3", d.dm(11).akhir["embed"].description)
        await self.tagih(11, ["10k"] * 4)
        self.assertEqual({p["user_id"] for p in d.db.pesanan_hari(t) if p["ditagih"]}, {1, 2, 5, 6})
        self.assertEqual(len(d.dm(3).pesan), 1)  # cuma kabar waktu 11 memilih Bakso saja, bukan tagihan
        self.assertIn("belum ada yang beli", d.dm(3).akhir["content"])
        self.assertIn("Sebagian", teks_kartu(d.umum.akhir))
        await self.tagih(12, ["20k"] * 3)
        self.assertIn("`111111`", d.dm(1).akhir["content"])
        self.assertIn("`121212`", d.dm(3).akhir["content"])
        kartu = {u: d.rekap.pesan[d.db.pembeli(t, u)["kartu_message_id"]].isi["embed"] for u in (11, 12)}
        self.assertIn("Orang11", kartu[11].title)
        self.assertIn("Rp40.000", kartu[11].fields[0].value)
        self.assertIn("Rp60.000", kartu[12].fields[0].value)
        # bukti transfer sampai ke pembeli yang benar
        n = len(d.dm(12).pesan)
        await d.kirim_bukti(1)
        self.assertEqual(len(d.dm(12).pesan), n)
        await d.klik(11, tombol_di(d.dm(11).akhir)["Terima"], di_dm=True)
        self.assertEqual((d.status(t)[1], d.status(t)[3]), ("lunas", "belum"))
        i = await d.klik(11, tombol_di(d.rekap.pesan[d.db.pembeli(t, 11)["kartu_message_id"]].isi)["Tandai lunas"])
        menu = i.jawaban[-1]["view"].to_components()[0]["components"][0]
        self.assertEqual([o["value"] for o in menu["options"]], ["2", "5", "6"])
        await d.klik(11, menu["custom_id"], ["2", "3"])  # 3 bukan titipan milik 11
        self.assertEqual((d.status(t)[2], d.status(t)[3]), ("lunas", "belum"))

    async def test_semua_dulu_lalu_dibantu(self):
        d, t = self.d, self.T
        await self.mulai()
        await d.klik(11, f"ambil:{t}", ["*"])
        await d.klik(12, f"ambil:{t}", ["m:Warteg"])
        self.assertEqual(self.pegang(), {11: [1, 2, 5], 12: [3, 4]})
        self.assertIn("Keduluan", (await d.klik(13, f"ambil:{t}", ["m:Warteg"])).teks)
        await d.klik(12, f"ambil:{t}", "batal")
        self.assertEqual(self.pegang(), {11: [1, 2, 3, 4, 5]})

    async def test_lepas_per_orang_setelah_tutup(self):
        d, t = self.d, self.T
        await self.mulai()
        await d.klik(11, f"ambil:{t}", ["*"])
        d.jam(11, 40); await d.detak()
        await d.isi(11, (await d.klik(11, f"harga:{t}:11")).form, "1. x = 9k\n2. x = 9k")
        await d.klik(11, f"lepas2:{t}:11", ["2", "4"])
        self.assertIn("belum ada yang beli", d.rekap.akhir["content"])
        self.assertIsNone(d.db.pesanan(t, 2)["harga"])
        await d.klik(12, f"orang:{t}", ["2"])
        self.assertIn("Keduluan", (await d.klik(13, f"orang:{t}", ["1", "2"])).teks)
        await d.klik(13, f"ambil:{t}", ["*"])
        self.assertEqual(self.pegang(), {11: [1, 3, 5], 12: [2], 13: [4]})
        self.assertIn("Orang2", d.dm(12).akhir["embed"].description)
        d.db.buka_hari(t, True)  # dibuka lagi: yang diambil per orang tidak hilang
        await d.klik(14, f"ambil:{t}", ["m:Pizza"])
        self.assertEqual(self.pegang(), {11: [1, 3, 5], 12: [2], 13: [4]})

    async def test_balasan_jelas_kalau_belum_ada_titipan(self):
        d, t = self.d, self.T
        await self.mulai()
        i = await d.klik(11, f"ambil:{t}", ["m:Pizza"])
        self.assertIn("Kucatat", i.teks)
        self.assertIn("belum pegang titipan", i.teks)
        view = i.jawaban[-1]["view"].to_components()
        self.assertEqual([o["value"] for o in view[0]["components"][0]["options"]].count("jalan"), 0)
        self.assertIn("Ganti menu", tombol_di(i.jawaban[-1]))
        i = await d.klik(11, f"ambil:{t}", ["m:Bakso"])
        self.assertIn("sekarang: **2**", i.teks)
        self.assertIn("pegang 2 titipan", (await d.klik(11, tombol_di(i.jawaban[-1])["Selesai"])).teks)
        self.assertIn("Beres", (await d.klik(11, f"cara:{t}", "gofood")).teks)
        self.assertIn("belum jadi", (await d.klik(13, f"beres:{t}")).teks)

    async def test_pembeli_tanpa_titipan_dikabari_sekali(self):
        d, t = self.d, self.T
        await self.mulai()
        await d.klik(11, f"ambil:{t}", ["m:Bakso", "m:Nasi Goreng"])  # Nasi Goreng kosong, tapi Bakso ada: cukup daftar belanja
        await d.klik(12, f"ambil:{t}", ["m:Soto", "m:Sate"])
        self.assertFalse(d.dm(12).pesan)
        d.jam(11, 40); await d.detak()
        d.nyalakan(); await d.detak()
        self.assertEqual((len(d.dm(11).pesan), len(d.dm(12).pesan)), (1, 1))
        self.assertIn("Orang1", d.dm(11).akhir["embed"].description)
        self.assertIn("**Soto, Sate**", d.dm(12).akhir["content"])
        self.assertIn("nggak usah beli", d.dm(12).akhir["content"])
        self.assertFalse(any("<@12>" in p.isi["content"] for p in d.rekap.pesan.values()))

    async def test_semua_sisanya_ternyata_kosong(self):
        d, t = self.d, self.T
        await d.detak()
        d.db.simpan_rekening(11, "BCA", "1", "")
        await d.klik(11, f"ambil:{t}", ["*"])
        d.dm(11).tolak = galat()  # DM tertutup tidak boleh menggagalkan penutupan
        d.jam(11, 40); await d.detak()
        self.assertIn("titipan kosong", d.rekap.akhir["content"])
        self.assertFalse(d.kabar_admin)
        d.dm(11).tolak = None
        d.db.buka_hari(t, True)  # dibuka lagi lalu ditutup lagi: kabarnya dikirim lagi
        import titipan
        await titipan.tutup(d.bot, t)
        self.assertIn("semua sisanya", d.dm(11).akhir["content"])

    async def test_admin_melepas_pembeli_yang_hilang(self):
        d, t = self.d, self.T
        await self.mulai()
        await d.klik(11, f"ambil:{t}", ["*"])
        d.jam(11, 40); await d.detak()
        d.admin.add(9)
        await d.klik(9, f"lepas2:{t}:11", ["1", "2", "3", "4", "5"])
        self.assertEqual(self.pegang(), {None: [1, 2, 3, 4, 5]})

    async def test_rekap_kedua_gagal_yang_pertama_tidak_dobel(self):
        d, t = self.d, self.T
        await self.mulai()
        await d.klik(11, f"ambil:{t}", ["m:Bakso"]); await d.klik(12, f"ambil:{t}", ["m:Warteg"])
        asli, gagal = d.rekap.send, [True]

        async def kirim(*a, **k):
            if "<@12>" in str(a) and gagal:
                raise galat()
            return await asli(*a, **k)
        d.rekap.send = kirim
        d.jam(11, 40); await d.detak()
        gagal.clear()
        d.jam(11, 50); await d.detak(); await d.detak()
        isi = [p.isi["content"] for p in d.rekap.pesan.values()]
        self.assertEqual([sum(k in r for r in isi) for k in ("<@11>", "<@12>", "belum ada yang beli")], [1, 1, 1])

    async def test_pembeli_saling_nitip(self):
        d, t = self.d, self.T
        await self.mulai()
        await d.nitip(11, "Warteg"); await d.nitip(12, "Bakso")
        await d.klik(11, f"ambil:{t}", ["m:Bakso"]); await d.klik(12, f"ambil:{t}", ["*"])
        d.jam(11, 40); await d.detak()
        await self.tagih(11, ["10k"] * 3); await self.tagih(12, ["10k"] * 4)
        self.assertEqual((d.status(t)[11], d.status(t)[12]), ("belum", "belum"))
        self.assertIn("<@12>", (await d.klik(11, "utang")).jawaban[-1]["embed"].description)


class TesQris(Kasus):
    async def pasang(self, uid, gambar=None):
        i = Interaksi(self.d, uid)
        await tagihan.atur_qris(i, gambar)
        return i

    async def test_qris_ikut_di_tagihan_utang_dan_pengingat(self):
        d = self.d
        i = await self.pasang(3, Gambar())
        self.assertIn("dipasang", i.teks)
        self.assertEqual(i.jawaban[-1]["files"][0].filename, "qris-orang3.png")
        await d.sampai_ditagih()
        dm = d.dm(1).akhir
        self.assertIn("QRIS", dm["content"])
        self.assertEqual(dm["files"][0].fp.read(), Gambar().isi)
        self.assertIn("klik **Lihat QRIS**", d.rekap.akhir["embed"].description)
        self.assertEqual(len((await d.klik(1, "utang")).jawaban[-1]["files"]), 1)
        await tagihan.ingatkan(d.bot, 1)
        self.assertEqual(len(d.dm(1).akhir["files"]), 1)

    async def test_ganti_dan_hapus_memperbarui_tagihan_lama(self):
        d = self.d
        t = await d.sampai_ditagih()
        dm = d.dm(1).pesan[d.db.pesanan(t, 1)["dm_message_id"]]
        self.assertNotIn("QRIS", dm.isi["content"])
        await self.pasang(3, Gambar(isi=b"\xff\xd8\xffbaru"))
        self.assertIn("QRIS", dm.isi["content"])
        self.assertEqual(dm.isi["attachments"][0].filename, "qris-orang3.jpg")
        i = await self.pasang(3)
        await d.klik(3, tombol_di(i.jawaban[-1])["Hapus QRIS"])
        self.assertNotIn("QRIS", dm.isi["content"])
        self.assertEqual(dm.isi["attachments"], [])
        import titipan
        await titipan.simpan_rekening(Interaksi(d, 3), "DANA", "0812", "")
        self.assertIn("DANA", dm.isi["content"])
        self.assertIn("DANA", d.rekap.akhir["embed"].description)

    async def test_cukup_qris_tanpa_rekening(self):
        await self.d.detak()
        await self.pasang(3, Gambar())
        i = await self.d.klik(3, "beli:2026-12-23")
        self.assertIsNone(i.form)
        self.assertIn("QRIS", i.teks)

    async def test_ditolak(self):
        self.assertIn("belum memasang", (await self.pasang(3)).teks)
        self.assertIn("harus PNG", (await self.pasang(3, Gambar(isi=b"<html>"))).teks)
        self.assertIn("3 MB", (await self.pasang(3, Gambar(size=4_000_000))).teks)
        self.assertIsNone(self.d.db.qris(3))

    async def test_banyak_pembeli_dibatasi(self):
        d = self.d
        for hari, pembeli in ((21, 11), (22, 12), (23, 13), (24, 14)):
            d.jam(9, 0, hari)
            await self.pasang(pembeli, Gambar())
            await d.sampai_ditagih(pembeli=pembeli, orang=(1,), harga={1: "10k"})
        i = await d.klik(1, "utang")
        self.assertEqual(len(i.jawaban[-1]["files"]), 3)
        self.assertIn("3 QRIS pertama", i.jawaban[-1]["embed"].description)


class TesChannel(unittest.IsolatedAsyncioTestCase):
    async def test_nama_atau_id(self):
        import types
        import bot
        c = types.SimpleNamespace(id=123456789012345678, name="rekap")
        t = types.SimpleNamespace(id=77, name="thread")
        dunia = types.SimpleNamespace(server=lambda: [types.SimpleNamespace(text_channels=[c], threads=[t])])
        for isi in ("rekap", "123456789012345678"):
            self.assertIs(bot.NitipBot.saluran(dunia, isi), c)
        self.assertIs(bot.NitipBot.saluran(dunia, "77"), t)
        self.assertIsNone(bot.NitipBot.saluran(dunia, "lain"))


class TesChannelTagihan(Kasus):
    atur = {"channel_tagihan": "invoice"}

    async def test_semua_invoice_ke_satu_channel(self):
        d, t = self.d, "2026-12-23"
        await d.detak()
        await d.nitip(1); await d.nitip(2, "Warteg")
        for u, menu in ((11, "m:Bakso"), (12, "*")):
            d.db.catat_nama(u, f"Orang{u}"); d.db.simpan_rekening(u, "BCA", "1", "")
            await d.klik(u, f"ambil:{t}", [menu])
        d.jam(11, 40); await d.detak()
        for u in (11, 12):
            await d.isi(u, (await d.klik(u, f"harga:{t}:{u}")).form, "1. x = 10k")
            await d.klik(u, f"kirim:{t}:{u}")
        self.assertEqual(len(d.invoice.pesan), 2)
        self.assertEqual(len(d.rekap.pesan), 2)  # rekap tetap di channel rekap
        await d.klik(11, f"lunasi2:{t}", ["1"])
        self.assertEqual(len(d.invoice.pesan), 2)  # diperbarui, bukan dikirim ulang
        self.assertIn("Lunas semua", d.invoice.pesan[d.db.pembeli(t, 11)["kartu_message_id"]].isi["embed"].fields[0].name)


class TesJadwal(Kasus):
    async def test_gagal_kirim_tidak_mematikan_jadwal(self):
        d = self.d
        d.umum.tolak = galat()
        await d.detak(); await d.detak()
        self.assertEqual(len(d.kabar_admin), 1)
        self.assertTrue(list((d.atur.folder_data / "cadangan").glob("*.db")))
        d.umum.tolak = None
        d.jam(9, 5); await d.detak()
        self.assertEqual(len(d.umum.pesan), 1)
        self.assertIn("normal", d.kabar_admin[-1])

    async def test_rekap_gagal_dicoba_lagi(self):
        d = self.d
        await d.detak(); await d.nitip(1)
        d.rekap.tolak = galat()
        d.jam(11, 40); await d.detak()
        d.rekap.tolak = None
        d.jam(11, 45); await d.detak(); await d.detak()
        self.assertEqual(len(d.rekap.pesan), 1)

    async def test_kartu_gagal_dicoba_lagi(self):
        d = self.d
        asli, d.rekap.send = d.rekap.send, None

        async def tolak_kartu(*a, **k):
            if "Tagihan" in k["embed"].title:
                raise galat()
            return await asli(*a, **k)
        d.rekap.send = tolak_kartu
        t = await d.sampai_ditagih()
        self.assertIsNone(d.db.pembeli(t, 3)["kartu_message_id"])
        d.rekap.send = asli
        await d.detak()
        self.assertTrue(d.db.pembeli(t, 3)["kartu_message_id"])

    async def test_pengingat_jumat_sekali(self):
        d = self.d
        await d.sampai_ditagih()
        await d.klik(2, "tunai:3")
        n = {u: len(d.dm(u).pesan) for u in (1, 2, 3)}
        d.jam(15, 59, 25); await d.detak()
        d.jam(16, 0); await d.detak(); d.nyalakan(); await d.detak()
        self.assertEqual({u: len(d.dm(u).pesan) - n[u] for u in n}, {1: 1, 2: 0, 3: 1})
        self.assertIn("Terima", tombol_di(d.dm(3).akhir))

    async def test_pengingat_jumat_libur_dilewati(self):
        d = self.d
        await d.sampai_ditagih()
        n = len(d.dm(1).pesan)
        d.atur.libur["2026-12-25"] = "Natal"
        d.jam(16, 0, 25); await d.detak()
        self.assertEqual(len(d.dm(1).pesan), n)
        d.jam(16, 0, 1, 1, 2027); await d.detak()
        self.assertEqual(len(d.dm(1).pesan), n + 1)

    async def test_sambung_lagi_paling_lama_semenit(self):
        jeda, tidur = [], asyncio.sleep
        async def catat(detik):
            jeda.append(detik)
            if len(jeda) == 40:
                await self.d.bot.close()
            await tidur(0)
        self.d.bot.ws = unittest.mock.Mock(close=unittest.mock.AsyncMock())  # sebelumnya sempat tersambung
        putus = OSError("getaddrinfo failed 100%")
        with unittest.mock.patch("discord.client.DiscordWebSocket.from_client", side_effect=putus), \
                unittest.mock.patch("discord.client.asyncio.sleep", catat), self.assertLogs("discord.client", "ERROR") as log:
            logging.getLogger("discord.client").addFilter(inti.ringkas_putus)
            self.addCleanup(logging.getLogger("discord.client").removeFilter, inti.ringkas_putus)
            await self.d.bot.connect()
        self.assertEqual((len(jeda), max(jeda)), (40, 60))
        self.assertTrue(all("failed 100%" in b and "\n" not in b for b in log.output), log.output[0])

    async def test_belum_ada_pembeli_menjelang_tutup(self):
        d, t = self.d, "2026-12-23"
        d.jam(9); await d.detak()
        d.jam(11, 25); await d.detak()
        self.assertEqual(len(d.umum.pesan), 1)  # belum ada yang nitip
        d.jam(11, 19); await d.nitip(1); await d.nitip(2); await d.detak()
        self.assertEqual(len(d.umum.pesan), 1)  # belum waktunya
        d.jam(11, 20)
        d.umum.tolak = galat()
        with self.assertLogs("nitip", "ERROR"):
            await d.detak()
        d.umum.tolak = None
        d.jam(11, 25); await d.detak(); d.nyalakan(); await d.detak()
        self.assertEqual(len(d.umum.pesan), 2)
        self.assertIn("15 menit lagi tutup, tapi **2 titipan** belum ada yang beli: Bakso ×2", d.umum.akhir["content"])
        self.assertEqual(tombol_di(d.umum.akhir), {"Aku yang beli": f"t:beli:{t}"})
        self.assertTrue(d.umum.akhir["content"].startswith("<@1> <@2>\n"))
        self.assertEqual([o.id for o in d.umum.akhir["allowed_mentions"].users], [1, 2])

    async def test_peringatan_hanya_memanggil_yang_belum_ada_pembelinya(self):
        d, t = self.d, "2026-12-23"
        d.jam(9); await d.detak(); await d.nitip(1); await d.nitip(2, "Warteg")
        d.db.catat_nama(3, "C"); d.db.simpan_rekening(3, "BCA", "1", "")
        await d.klik(3, f"ambil:{t}", "m:Bakso")
        d.jam(11, 20); await d.detak()
        self.assertIn("<@2>", d.umum.akhir["content"]); self.assertNotIn("<@1>", d.umum.akhir["content"])
        self.assertEqual([o.id for o in d.umum.akhir["allowed_mentions"].users], [2])

    async def test_peringatan_orang_banyak_tetap_muat(self):
        d = self.d
        d.jam(9); await d.detak()
        for u in range(10**18, 10**18 + 90):
            d.db.simpan_pesanan("2026-12-23", u, {"menu": "Bakso", "detail": "1"}, "x")
        d.jam(11, 20); await d.detak()
        self.assertIn("**90 titipan**", d.umum.akhir["content"])

    async def test_sudah_ada_pembeli_tidak_diperingatkan(self):
        d, t = self.d, "2026-12-23"
        d.jam(9); await d.detak(); await d.nitip(1)
        d.db.catat_nama(3, "C"); d.db.simpan_rekening(3, "BCA", "1", "")
        await d.klik(3, f"ambil:{t}", "*")
        d.jam(11, 30); await d.detak()
        self.assertEqual(len(d.umum.pesan), 1)

    async def test_pengingat_isi_harga(self):
        d, t = self.d, "2026-12-23"
        d.jam(9); await d.detak()
        await d.nitip(1); await d.nitip(3); await d.nitip(4, "Warteg")
        for u, menu in ((3, "m:Bakso"), (4, "m:Warteg")):  # orang 4 cuma beli punyanya sendiri
            d.db.catat_nama(u, "X"); d.db.simpan_rekening(u, "BCA", "1", "")
            await d.klik(u, f"ambil:{t}", menu)
        d.jam(11, 40); await d.detak()
        n = len(d.dm(3).pesan), len(d.dm(4).pesan)
        d.jam(12, 59); await d.detak()
        self.assertEqual(len(d.dm(3).pesan), n[0])
        d.jam(13); await d.detak(); d.nyalakan(); await d.detak()
        self.assertEqual((len(d.dm(3).pesan), len(d.dm(4).pesan)), (n[0] + 1, n[1]))
        self.assertIn("**1 orang** yang nunggu", d.dm(3).akhir["content"])
        d.jam(15); await d.detak(); d.jam(17); await d.detak()
        self.assertEqual(len(d.dm(3).pesan), n[0] + 2)
        self.assertIn("masih belum", d.dm(3).akhir["content"])
        self.assertTrue((await d.klik(3, tombol_di(d.dm(3).akhir)["Isi harga"], di_dm=True)).form)

    async def test_pengingat_isi_harga_berhenti_setelah_ditagih(self):
        d = self.d
        await d.sampai_ditagih()
        n = len(d.dm(3).pesan)
        d.jam(13); await d.detak(); d.jam(15); await d.detak()
        self.assertEqual(len(d.dm(3).pesan), n)

    async def test_pc_baru_nyala_sore_cukup_satu_pengingat(self):
        d, t = self.d, "2026-12-23"
        d.jam(9); await d.detak(); await d.nitip(1)
        d.db.catat_nama(3, "C"); d.db.simpan_rekening(3, "BCA", "1", "")
        await d.klik(3, f"ambil:{t}", "*")
        d.jam(11, 40); await d.detak()
        n = len(d.dm(3).pesan)
        d.jam(15, 30); await d.detak(); await d.detak()
        self.assertEqual(len(d.dm(3).pesan), n + 1)

    def test_kode_keluar_untuk_nyala_ulang(self):
        for salah, kode in ((None, 0), (SystemExit("token salah"), 2), (SystemExit(inti.CRASH), inti.CRASH)):
            with unittest.mock.patch("bot.main", side_effect=salah), contextlib.redirect_stderr(io.StringIO()) as layar:
                self.assertEqual(inti.utama(), kode)
            self.assertEqual("token salah" in layar.getvalue(), kode == 2)

    async def test_crash_dicatat_di_log(self):
        def jatuh(jalan):
            jalan.close()
            raise RuntimeError("tiba-tiba")
        with unittest.mock.patch.multiple("bot", load_dotenv=unittest.mock.DEFAULT, pasang_log=unittest.mock.DEFAULT, PORT_KUNCI=0), \
                unittest.mock.patch("bot.Pengaturan.dari_env", return_value=self.d.atur), \
                unittest.mock.patch("bot.asyncio.run", jatuh), self.assertLogs("nitip", "CRITICAL") as log:
            self.d.atur.token = "x"
            self.assertEqual(await asyncio.to_thread(inti.utama), inti.CRASH)
        self.assertIn("tiba-tiba", log.output[0])

    async def test_ingatkan_sekali_sehari(self):
        d = self.d
        await d.sampai_ditagih()
        for harapan in ("kuantar ke 2", "udah kuingatkan"):
            i = Interaksi(d, 3)
            await tagihan.aksi_ingatkan(i)
            self.assertIn(harapan, i.teks)

    async def test_rekap_bulanan_sekali(self):
        d = self.d
        await d.sampai_ditagih()
        n = len(d.rekap.pesan)
        d.jam(9, 0, 2, 1, 2027); await d.detak(); await d.detak()
        self.assertEqual(len(d.rekap.pesan), n + 1)
        self.assertIn("Desember 2026", d.rekap.akhir["embed"].title)

    async def test_cadangan_14_hari_dan_bisa_dibuka(self):
        d = self.d
        for h in range(1, 21):
            d.jam(7, 0, h); await jadwal.cadangan(d.bot)
        berkas = sorted((d.atur.folder_data / "cadangan").iterdir())
        self.assertEqual(len(berkas), 14)
        Database(berkas[-1]).tutup()


class TesData(unittest.TestCase):
    def test_database_rusak_tidak_ditimpa(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as f:
            p = Path(f) / "a.db"
            p.write_bytes(b"rusak" * 1000)
            with self.assertRaises(SystemExit):
                Database(p)
            self.assertEqual(p.read_bytes(), b"rusak" * 1000)

    def test_data_versi_lama_terbawa(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as f:
            p = Path(f) / "a.db"
            k = sqlite3.connect(p)
            k.executescript("""
CREATE TABLE orang(user_id INTEGER PRIMARY KEY, nama TEXT NOT NULL, bank TEXT, nomor TEXT, pemilik TEXT);
CREATE TABLE hari(tgl TEXT PRIMARY KEY, buka INTEGER NOT NULL DEFAULT 1, manual INTEGER NOT NULL DEFAULT 0,
  channel_id INTEGER, message_id INTEGER, pembeli_id INTEGER, cara TEXT, rekap_terkirim INTEGER NOT NULL DEFAULT 0,
  ditagih INTEGER NOT NULL DEFAULT 0, kartu_channel_id INTEGER, kartu_message_id INTEGER);
CREATE TABLE pesanan(id INTEGER PRIMARY KEY, tgl TEXT NOT NULL REFERENCES hari(tgl), user_id INTEGER NOT NULL,
  menu TEXT NOT NULL, item TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', resto TEXT NOT NULL DEFAULT '',
  catatan TEXT NOT NULL DEFAULT '', waktu TEXT NOT NULL, harga INTEGER, status TEXT NOT NULL DEFAULT 'belum',
  dm_channel_id INTEGER, dm_message_id INTEGER, UNIQUE(tgl, user_id));
INSERT INTO hari VALUES('2026-12-22',0,0,1,2,3,'jalan',1,1,5,6),('2026-12-23',1,0,1,3,NULL,NULL,0,0,NULL,NULL);
INSERT INTO pesanan(tgl,user_id,menu,item,waktu,harga) VALUES('2026-12-22',1,'Bakso','[]','x',9000),('2026-12-23',1,'Bakso','[]','x',NULL);
""")
            k.close()
            for _ in range(2):  # dibuka dua kali: naik versinya cukup sekali
                db = Database(p)
                self.assertEqual([u["harga"] for u in db.piutang(3)], [9000])
                self.assertEqual(db.pembeli("2026-12-22", 3)["kartu_message_id"], 6)
                self.assertFalse(db.semua_pembeli("2026-12-23"))
                self.assertEqual(len(db.pesanan_hari("2026-12-23")), 1)
                db.tutup()
            self.assertEqual(len(list((Path(f) / "cadangan").iterdir())), 1)

    def test_data_versi_2_terbawa(self):
        import database
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as f:
            p = Path(f) / "a.db"
            k = sqlite3.connect(p)
            k.executescript(database.SKEMA.replace("UNIQUE(tgl, user_id, menu)", "UNIQUE(tgl, user_id)") + """
INSERT INTO hari(tgl,buka) VALUES('2026-12-22',0),('2026-12-23',1);
INSERT INTO pesanan(id,tgl,user_id,menu,waktu,harga,status,pembeli_id,ditagih,dm_message_id) VALUES
  (7,'2026-12-22',1,'Bakso','x',9000,'menunggu',3,1,77),(9,'2026-12-23',1,'Bakso','x',NULL,'belum',NULL,0,NULL);
INSERT INTO bayar VALUES(4,1,3,'tunai',9000,'menunggu','x',1);
INSERT INTO bayar_pesanan VALUES(4,7);
ALTER TABLE orang DROP COLUMN batas;
PRAGMA user_version=2;""")
            k.close()
            for _ in range(2):
                db = Database(p)
                self.assertEqual([(x["id"], x["dm_message_id"]) for x in db.bayar(4)["pesanan"]], [(7, 77)])
                self.assertEqual(db.pesanan("2026-12-23", 1)["id"], 9)
                self.assertEqual(db.kon.execute("PRAGMA foreign_keys").fetchone()[0], 1)
                with self.assertRaises(sqlite3.IntegrityError):  # tabel lain masih menunjuk ke tabel yang benar
                    db.kon.execute("INSERT INTO bayar_pesanan VALUES(4,999)")
                db.tutup()
            db = Database(p)
            isi = [{"menu": m} for m in ("Bakso", "Soto")]
            self.assertTrue(db.simpan_pesanan("2026-12-23", 1, isi, "x"))
            self.assertEqual([x["menu"] for x in db.pesanan_orang("2026-12-23", 1)], ["Bakso", "Soto"])
            self.assertEqual(db.putuskan_bayar(4, 3, True), "ok")
            self.assertEqual(db.pesanan("2026-12-22", 1)["status"], "lunas")
            db.tutup()
            self.assertEqual(len(list((Path(f) / "cadangan").iterdir())), 1)

    def test_data_versi_3_terbawa(self):
        import database
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as f:
            p = Path(f) / "a.db"
            k = sqlite3.connect(p)
            k.executescript(database.SKEMA + """
ALTER TABLE orang DROP COLUMN batas;
INSERT INTO orang VALUES(3,'Citra','BCA','123','Citra');
INSERT INTO hari(tgl,buka) VALUES('2026-12-23',1);
INSERT INTO pembeli(tgl,user_id) VALUES('2026-12-23',3);
INSERT INTO pesanan(tgl,user_id,menu,waktu,pembeli_id) VALUES('2026-12-23',1,'Bakso','x',3);
PRAGMA user_version=3;""")
            k.close()
            for _ in range(2):
                db = Database(p)
                self.assertEqual((db.orang(3)["nomor"], db.pembeli("2026-12-23", 3)["batas"]), ("123", None))  # tanpa batas, seperti sebelumnya
                self.assertEqual(db.pesanan("2026-12-23", 1)["pembeli_id"], 3)
                db.tutup()
            self.assertEqual(len(list((Path(f) / "cadangan").iterdir())), 1)

    def test_transaksi_batal_utuh(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as f:
            db = Database(Path(f) / "a.db")
            with self.assertRaises(sqlite3.IntegrityError), db.transaksi() as k:
                k.execute("INSERT INTO libur VALUES('2026-01-01','a')")
                k.execute("INSERT INTO libur VALUES('2026-01-01','b')")
            self.assertEqual(db.libur(), {})
            db.tutup()

    def test_berkas_bawaan(self):
        menu = [n for _, n in baca_menu(FOLDER / "menu.txt")]
        self.assertLessEqual(set(baca_katalog(FOLDER / "katalog.json")), set(menu))
        self.assertLessEqual(set(baca_pilihan(FOLDER / "pilihan.json")), set(menu))
        self.assertIn("2026-12-25", baca_libur(FOLDER / "libur.txt"))


class TesPorsi(Kasus):
    T = "2026-12-23"

    def isi_db(self, uid):
        return {x["nama"]: x["qty"] for p in self.d.db.pesanan_orang(self.T, uid) for x in p["item"]}

    async def test_atur_jumlah_setelah_nitip(self):
        d = self.d
        await d.detak()
        i = await d.nitip(1, "Warteg", "Nasi putih, Ayam goreng, tanpa kuah")
        f = (await d.klik(1, tombol_di(i.jawaban[-1])["Atur jumlah"])).form
        self.assertEqual([x.text for x in f.children], ["Nasi putih", "Ayam goreng"])
        i = await d.isi(1, f, "1", "3")
        self.assertIn("3x Ayam goreng", i.teks); self.assertIn("±Rp41.000", i.teks); self.assertIn("tanpa kuah", i.teks)
        self.assertEqual(self.isi_db(1), {"Nasi putih": 1, "Ayam goreng": 3})
        self.assertIn("3x Ayam goreng", teks_kartu(d.umum.akhir))
        # Jumlah lama terisi, dan tidak hilang waktu menunya diubah.
        f = (await d.klik(1, tombol_di((await d.klik(1, f"nitip:{self.T}")).jawaban[-1])["Atur jumlah"])).form
        self.assertEqual([o.value for k in kolom_form(f) for o in k.options if o.default], ["1", "3"])
        await d.nitip(1, "Warteg", "Ayam goreng")
        self.assertEqual(self.isi_db(1), {"Ayam goreng": 3})
        await d.isi(1, f, "2", "5")  # popup lama: nasinya sudah tidak dipesan
        self.assertEqual(self.isi_db(1), {"Ayam goreng": 5})

    async def test_pesanan_panjang_dan_yang_diketik(self):
        d = self.d
        await d.detak()
        nama = [n for isi in d.atur.katalog["Warteg"].values() for n, _ in isi][:12]
        d.db.catat_nama(1, "A")
        d.db.simpan_pesanan(self.T, 1, {"menu": "Warteg", "item": [{"nama": n, "qty": 1, "harga": 1000} for n in nama]}, "x")
        tb = tombol_di((await d.klik(1, f"nitip:{self.T}")).jawaban[-1])
        self.assertEqual([x for x in tb if "jumlah" in x], ["Atur jumlah (1-5)", "Atur jumlah (6-10)", "Atur jumlah (11-12)"])
        await d.isi(1, (await d.klik(1, tb["Atur jumlah (11-12)"])).form, "2", "20")
        self.assertEqual(list(self.isi_db(1).values()), [1] * 10 + [2, 20])
        self.assertNotIn("Atur jumlah", tombol_di((await d.nitip(2, "Bakso", "1 porsi")).jawaban[-1]))

    async def test_setelah_tutup_atau_dibatalkan(self):
        d = self.d
        await d.detak()
        await d.nitip(1, "Warteg", "Ayam goreng"); await d.nitip(2, "Warteg", "Ayam goreng")
        f = (await d.klik(1, f"porsi:{self.T}:0")).form
        await d.klik(2, f"batal:{self.T}")
        self.assertIn("Mau makan apa", (await d.klik(2, f"porsi:{self.T}:0")).teks)
        d.jam(11, 40); await d.detak()
        self.assertIn("tutup", (await d.isi(1, f, "4")).teks); self.assertIn("tutup", (await d.klik(1, f"porsi:{self.T}:0")).teks)
        self.assertEqual(self.isi_db(1), {"Ayam goreng": 1})


class TesUbahMenu(Kasus):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.folder = self.d.atur.folder_menu
        shutil.copytree(CONTOH, self.folder)
        self.d.admin.add(9)

    async def buka(self, tempat):
        await self.d.klik(9, "menu", tempat)
        return (await self.d.klik(9, f"menuubah:{tempat}")).form

    def cadangan(self):
        return list((self.d.atur.folder_data / "cadangan").glob("menu-*"))

    async def test_ubah_harga_langsung_kepakai(self):
        d = self.d
        await d.detak()
        i = Interaksi(d, 9)
        await d.bot.tree.get_command("menu").callback(i)
        self.assertEqual(len(i.jawaban[-1]["view"].children[0].options), len(d.atur.menu))
        lama = d.atur.katalog["Warteg"]
        f = await self.buka("Warteg")
        self.assertEqual(menu.baca_teks(f.isi.default), (lama, []))
        teks = f.isi.default.replace("Nasi putih = 5000", "Nasi putih = 6k").replace("Lontong = 4000", "Ketupat = 4.500")
        i = await d.isi(9, f, teks)
        for x in ("Nasi putih Rp5.000 → **Rp6.000**", "➕ Ketupat Rp4.500", "🗑️ Lontong"):
            self.assertIn(x, i.teks)
        self.assertEqual(baca_katalog(self.folder / "katalog.json"), d.atur.katalog)
        self.assertIn("_catatan", json.loads((self.folder / "katalog.json").read_text(encoding="utf-8")))
        self.assertEqual(baca_katalog(self.cadangan()[0] / "katalog.json")["Warteg"], lama)
        await d.nitip(1, "Warteg", "Nasi putih")
        self.assertEqual(d.db.pesanan("2026-12-23", 1)["item"][0]["harga"], 6000)
        self.assertIn("Nggak ada yang berubah", (await d.isi(9, await self.buka("Warteg"), teks_sama := (await self.buka("Warteg")).isi.default)).teks)
        self.assertTrue(teks_sama); self.assertEqual(len(self.cadangan()), 1)

    async def test_salah_tulis_tidak_disimpan_dan_bisa_dilanjut(self):
        d, sebelum = self.d, (self.folder / "katalog.json").read_bytes()
        salah = "Nasi = 5k\nnasi = 6k\nAyam 10000\nTelur = lima\n = 3000\n" + "x" * 81 + " = 1k"
        i = await d.isi(9, await self.buka("Warteg"), salah)
        for x in ("dobel", "belum ada tanda =", "tidak terbaca", "namanya kosong", "lebih dari 80"):
            self.assertIn(x, i.teks)
        f = (await d.klik(9, tombol_di(i.jawaban[-1])["Lanjut edit"])).form
        self.assertEqual(f.isi.default, salah)
        self.assertEqual((self.folder / "katalog.json").read_bytes(), sebelum)
        self.assertIn("maksimal 75", (await d.isi(9, f, "\n".join(f"m{n} = 1k" for n in range(76)))).teks)
        self.assertNotIn("m1 =", (await self.buka("Warteg")).isi.default)  # dibuka dari awal: tulisan lama dibuang
        self.assertFalse(self.cadangan())

    async def test_tambah_lalu_hapus_tempat(self):
        d, awal = self.d, (self.folder / "menu.txt").read_text(encoding="utf-8")
        f = (await d.klik(9, "menubaru")).form
        for nama in ("warteg", "Lain-lain", "_x", "# x", "*"):
            self.assertIn("Belum kusimpan", (await d.isi(9, f, nama, [], "A = 1k")).teks, nama)
        await d.isi(9, f, "Seblak Teh Ani", "🍜", "[Seblak]\nOri = 12k\nCeker = 15k")
        self.assertEqual(d.atur.menu[-1], ("🍜", "Seblak Teh Ani"))
        self.assertEqual((self.folder / "menu.txt").read_text(encoding="utf-8").rstrip(), awal.rstrip() + "\n🍜 Seblak Teh Ani")
        await d.detak()
        await d.nitip(1, "Seblak Teh Ani", "Ceker")
        self.assertIn("masih ada yang nitip", (await d.klik(9, "menuhapus:Seblak Teh Ani")).teks)
        self.assertIn("masih ada yang nitip", (await d.klik(9, "menuhapus2:Seblak Teh Ani")).teks)
        d.jam(11, 40); await d.detak()
        self.assertIn("Hapus **Seblak", (await d.klik(9, "menuhapus:Seblak Teh Ani")).teks)
        await d.klik(9, "menuhapus2:Seblak Teh Ani")
        self.assertNotIn("Seblak Teh Ani", [n for _, n in d.atur.menu]); self.assertNotIn("Seblak Teh Ani", d.atur.katalog)
        self.assertEqual((self.folder / "menu.txt").read_text(encoding="utf-8").rstrip(), awal.rstrip())
        self.assertIn("udah nggak ada", (await d.klik(9, "menuubah:Seblak Teh Ani")).teks)
        self.assertTrue(d.db.pesanan("2026-12-23", 1))

    async def test_hapus_tidak_kena_nama_mirip(self):
        (self.folder / "menu.txt").write_text("Bakso Rudal\n🥣 Rudal\n🍜 Mie\n", encoding="utf-8")
        self.d.atur.menu = baca_menu(self.folder / "menu.txt")
        await self.d.klik(9, "menuhapus2:Rudal")
        self.assertEqual([n for _, n in self.d.atur.menu], ["Bakso Rudal", "Mie"])

    async def test_khusus_admin_dan_batas(self):
        d = self.d
        f = await self.buka("Warteg")
        for aksi in ("menuawal", "menubaru", "menuubah:Warteg", "menuhapus:Warteg", "menuhapus2:Warteg"):
            self.assertIn("khusus admin", (await d.klik(1, aksi)).teks)
        self.assertIn("khusus admin", (await d.klik(1, "menu", "Warteg")).teks)
        self.assertIn("khusus admin", (await d.isi(1, f, "A = 1k")).teks)
        f2 = await self.buka("Warteg")
        await d.isi(9, f, "A = 1k")
        self.assertIn("diubah orang lain", (await d.isi(9, f2, "B = 1k")).teks)
        for n in range(22 - len(d.atur.menu)):
            menu.simpan(d.bot, f"Tempat {n}", {}, "🍜")
        self.assertNotIn("Tambah tempat", tombol_di((await d.klik(9, "menuawal")).jawaban[-1]))
        self.assertIn("itu batasnya", (await d.isi(9, menu.FormMenu(d.bot, None), "Satu lagi", [], "")).teks)

    async def test_berkas_rusak_bot_tetap_jalan(self):
        d, f = self.d, await self.buka("Warteg")
        (self.folder / "katalog.json").write_text("{rusak", encoding="utf-8")
        lama = d.atur.katalog
        with self.assertLogs("nitip", "ERROR"):
            self.assertIn("Belum bisa disimpan", (await d.isi(9, f, "A = 1k")).teks)
        self.assertIs(d.atur.katalog, lama)
        self.assertEqual((self.folder / "katalog.json").read_text(encoding="utf-8"), "{rusak")

    async def test_menu_asli_bisa_dibuka_dan_disimpan(self):
        for berkas in ("menu.txt", "katalog.json", "pilihan.json"):
            shutil.copy(FOLDER / berkas, self.folder)
        a = self.d.atur
        a.menu, a.katalog = baca_menu(self.folder / "menu.txt"), baca_katalog(self.folder / "katalog.json")
        semula, pilihan = json.loads(json.dumps(a.katalog)), baca_pilihan(self.folder / "pilihan.json")
        for _, n in a.menu:
            f = await self.buka(n)
            self.assertEqual(menu.baca_teks(f.isi.default or ""), (a.katalog.get(n, {}), []), n)
            await self.d.isi(9, f, f.isi.default + "\nTes = 1k")
            await self.d.isi(9, await self.buka(n), f.isi.default)
        self.assertEqual((a.katalog, a.pilihan), (semula, pilihan))


class TesPerintah(Kasus):
    async def test_semua_perintah_valid(self):
        perintah = {c.name: c.to_dict(self.d.bot.tree) for c in self.d.bot.tree.get_commands()}
        self.assertEqual(set(perintah), {"nitip-buka", "nitip-tutup", "rekap", "bayar", "utang", "rekening", "qris", "ingatkan", "libur", "menu", "giliran"})
        self.assertTrue(all(len(c["description"]) <= 100 for c in perintah.values()))
        for nama in ("nitip-buka", "nitip-tutup", "libur", "menu"):
            self.assertTrue(perintah[nama]["default_member_permissions"], nama)

    async def jalankan(self, uid, nama, **isi):
        i = Interaksi(self.d, uid)
        await self.d.bot.tree.get_command(nama).callback(i, **isi)
        return i

    async def test_buka_tutup_rekap_libur(self):
        d = self.d
        self.assertIn("memang belum", (await self.jalankan(1, "nitip-tutup")).teks)
        await self.jalankan(1, "nitip-buka")
        await d.nitip(1)
        await self.jalankan(1, "rekening")
        d.db.simpan_rekening(1, "BCA", "1", "")
        await d.klik(1, "ambil:2026-12-23", "*")
        await self.jalankan(1, "nitip-tutup")
        self.assertIn("Rekap", d.rekap.akhir["embed"].title)
        self.assertIn("Bakso", (await self.jalankan(1, "rekap")).jawaban[-1]["embed"].description)
        self.assertIn("Tidak ada", (await self.jalankan(1, "rekap", tanggal="2020-01-01")).teks)
        self.assertIn("seperti", (await self.jalankan(1, "rekap", tanggal="kemarin")).teks)
        self.assertIn("ditandai libur", (await self.jalankan(1, "libur", tanggal="2026-12-24")).teks)
        self.assertIn("24 Des", (await self.jalankan(1, "libur")).teks)
        self.assertIn("tidak libur lagi", (await self.jalankan(1, "libur", tanggal="2026-12-24")).teks)

    async def test_tes_ulang_tidak_ada_di_luar_mode_tes(self):
        self.assertIsNone(self.d.bot.tree.get_command("tes-ulang"))

    async def test_tombol_versi_lama(self):
        for cid in ("n2:nitip", "t:tidakada", ""):
            i = Interaksi(self.d, 1, cid=cid)
            await self.d.bot.on_interaction(i)
            self.assertIn("versi lama", i.teks)


class TesModeTes(Kasus):
    atur = {"mode_tes": True}

    async def ulang(self, aksi="ulang", uid=9):
        self.d.admin.add(9)
        i = Interaksi(self.d, uid)
        await self.d.bot.tree.get_command("tes-ulang").callback(i, aksi=aksi)
        return i.teks

    async def test_perintah_valid_dan_khusus_admin(self):
        c = self.d.bot.tree.get_command("tes-ulang").to_dict(self.d.bot.tree)
        self.assertTrue(c["default_member_permissions"])
        self.assertLessEqual(len(c["description"]), 100)
        self.assertTrue(all(len(x["name"]) <= 100 for x in c["options"][0]["choices"]))
        await self.d.detak(); await self.d.nitip(1)
        self.assertIn("khusus admin", await self.ulang(uid=5))
        self.assertTrue(self.d.db.pesanan("2026-12-23", 1))

    async def test_ulang_lalu_satu_hari_penuh_lagi(self):
        d = self.d
        t = await d.sampai_ditagih()
        d.db.simpan_qris(3, "png", b"x")
        await d.kirim_bukti(1)
        terima_lama = tombol_di(d.dm(3).akhir)["Terima"]
        dm_lama, kartu_lama = d.dm(2).akhir, d.rekap.akhir
        self.assertIn("klik tombol", dm_lama["content"])
        kabar = await self.ulang()
        self.assertIn("3 titipan lama dihapus", kabar)
        self.assertIn("nitip-tutup", kabar)  # sudah lewat 11:40
        self.assertFalse(d.db.pesanan_hari(t) or d.db.semua_pembeli(t) or d.db.semua_utang())
        self.assertTrue(d.db.orang(3)["bank"] and d.db.orang(3)["qris"])
        self.assertIn("Nitip / Ubah", tombol_di(d.umum.akhir))
        # Yang lama ditandai dan tombolnya hilang
        for isi in (d.dm(2).akhir, d.rekap.akhir, next(iter(d.umum.pesan.values())).isi):
            self.assertIn("tidak berlaku", isi["content"] or teks_kartu(isi))
            self.assertFalse(tombol_di(isi))
        # Cadangannya lengkap
        cadangan, = (d.atur.folder_data / "cadangan").glob("sebelum-tes-ulang-*.db")
        lama = Database(cadangan)
        self.assertEqual(len(lama.pesanan_hari(t)), 3)
        lama.tutup()
        # Putaran kedua: rekap, tagihan, dan bukti jalan seperti baru
        for u in (1, 2, 3):
            await d.nitip(u)
        await d.klik(3, f"ambil:{t}", "*")
        i = Interaksi(d, 9)
        await d.bot.tree.get_command("nitip-tutup").callback(i)
        self.assertIn("Rekap", d.rekap.akhir["embed"].title)
        await d.isi(3, (await d.klik(3, f"harga:{t}")).form, "1. a = 5k\n2. b = 6k\n3. c = 7k")
        await d.klik(3, f"kirim:{t}")
        await d.kirim_bukti(1)
        self.assertNotEqual(tombol_di(d.dm(3).akhir)["Terima"], terima_lama)
        self.assertIn("tidak berlaku", (await d.klik(3, terima_lama, di_dm=True)).teks)
        self.assertEqual(d.status(t)[1], "menunggu")
        await d.klik(3, tombol_di(d.dm(3).akhir)["Terima"], di_dm=True)
        self.assertEqual(d.status(t)[1], "lunas")

    async def test_ulang_dua_kali_dan_waktu_masih_kosong(self):
        d = self.d
        d.atur.folder_desain.mkdir()
        (d.atur.folder_desain / "header.png").write_bytes(b"x")  # header lama harus ikut dilepas
        self.assertIn("0 titipan", await self.ulang())
        self.assertIn("11:40", await self.ulang())
        self.assertEqual(len(list((d.atur.folder_data / "cadangan").glob("sebelum-tes-ulang-*.db"))), 1)  # jam tiruan diam
        d.jam(11, 40); await d.detak()
        self.assertFalse(d.db.hari("2026-12-23")["buka"])

    async def test_ulang_tidak_menyentuh_hari_lain(self):
        d = self.d
        a = await d.sampai_ditagih()
        d.jam(9, 0, 24)
        b = await d.sampai_ditagih()
        pilih = (await d.kirim_gambar(1, Gambar()))["view"].to_components()[0]["components"][0]
        await d.klik(1, pilih["custom_id"], "semua:3", di_dm=True)  # satu bukti untuk dua hari
        await self.ulang()
        self.assertEqual(d.status(a), {1: "belum", 2: "belum", 3: "lunas"})
        self.assertFalse(d.db.pesanan_hari(b))
        self.assertEqual(d.db.kon.execute("PRAGMA foreign_key_check").fetchall(), [])

    async def test_coba_pengingat_tidak_memblokir_yang_asli(self):
        d = self.d
        self.assertIn("Tidak ada yang belum bayar", await self.ulang("pengingat"))
        await d.sampai_ditagih()
        d.jam(12, 0, 25)
        d.dm(2).tolak = galat()
        kabar = await self.ulang("pengingat")
        self.assertIn("ke 1 orang", kabar)
        self.assertIn("<@2>", kabar)
        d.dm(2).tolak = None
        n = len(d.dm(1).pesan)
        d.jam(16); await d.detak()
        self.assertEqual(len(d.dm(1).pesan), n + 1)

    async def test_coba_bulanan_tidak_memblokir_yang_asli(self):
        d = self.d
        self.assertIn("Belum ada titipan", await self.ulang("bulanan"))
        await d.sampai_ditagih()
        self.assertIn("Rekap Desember 2026", await self.ulang("bulanan"))
        self.assertIn("Desember 2026", d.rekap.akhir["embed"].title)
        n = len(d.rekap.pesan)
        d.jam(9, 0, 2, 1, 2027); await d.detak()
        self.assertEqual(len(d.rekap.pesan), n + 1)


class TesImporMenu(unittest.TestCase):
    """Nama dan harga di sini karangan, hanya untuk tes."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.f = Path(t.name)
        for n in ("katalog.json", "menu.txt"):
            shutil.copy(CONTOH / n, self.f)

    def impor(self, nama, isi, *arg):
        (self.f / nama).write_text(isi, encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as o:
            impor_menu.main([str(self.f / nama), *arg], self.f)
        return o.getvalue()

    def test_json(self):
        isi = json.dumps({"Naspad": {"items": [{"name": "Rendang", "price": 20000, "category": "Lauk"}, {"name": "Es teh", "price": 5000}],
                                     "options": [{"name": "Kuah", "choices": ["Banyak", "Dikit"], "only": ["rendang"]}]},
                          "Ayam Geprek": {"items": [{"name": "Geprek dada", "price": 17000}], "options": []},
                          "Tempat lain": {"items": [{"name": "X", "price": 1000}]}})
        semula = (self.f / "katalog.json").read_bytes()
        self.assertIn("~ Rendang Rp18.000 -> Rp20.000", self.impor("m.json", isi))
        self.assertEqual((self.f / "katalog.json").read_bytes(), semula)
        self.impor("m.json", isi, "--tulis")
        k = baca_katalog(self.f / "katalog.json")
        self.assertEqual(k["Nasi Padang"], {"Lauk": [["Rendang", 20000]], "Menu": [["Es teh", 5000]]})
        self.assertEqual(k["Ayam Geprek"], {"Menu": [["Geprek dada", 17000]]})
        self.assertIn("Warteg", k)
        self.assertNotIn("Tempat lain", k)
        self.assertEqual(baca_pilihan(self.f / "pilihan.json"), {"Nasi Padang": [{"nama": "Kuah", "pilihan": ["Banyak", "Dikit"], "hanya": ["rendang"]}]})
        self.assertEqual(len(list((self.f / "data" / "cadangan").iterdir())), 1)

    def test_teks(self):
        self.impor("m.txt", "# Ayam\nPaha geprek 12,5k\nDada 15.112\n? Level [geprek]: 1, 2, 3\n", "--nama", "Warung Baru", "--tulis")
        self.assertEqual(baca_katalog(self.f / "katalog.json")["Warung Baru"], {"Ayam": [["Paha geprek", 12500], ["Dada", 15112]]})
        self.assertIn("Warung Baru", [n for _, n in baca_menu(self.f / "menu.txt")])
        for salah in ("Paha\n", "Paha 10k\npaha 11k\n", ""):
            with self.assertRaises(SystemExit):
                self.impor("s.txt", salah, "--nama", "Naspad", "--tulis")


class TesWeb(Kasus):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.d.bot.loop = asyncio.get_running_loop()
        await self.d.detak()
        r = aioweb.AppRunner(web.buat_app(self.d.bot))
        await r.setup()
        self.addAsyncCleanup(r.cleanup)
        situs = aioweb.TCPSite(r, "127.0.0.1", 0)
        await situs.start()
        self.url = f"http://127.0.0.1:{situs._server.sockets[0].getsockname()[1]}"
        self.c = ClientSession()
        self.addAsyncCleanup(self.c.close)
        self.t = self.d.bot.kunci_web.buat(1, "2026-12-23")

    async def pesan(self, order, t=None):
        async with self.c.post(self.url + "/api/order", json={"t": t or self.t, "order": order}) as r:
            return r.status, await r.json()

    async def test_harga_dari_server(self):
        s, j = await self.pesan({"menu": "Warteg", "items": [{"nama": "Rendang", "qty": 2, "harga": 1}]})
        self.assertEqual((s, j["ok"]), (200, True))
        self.assertEqual(self.d.db.pesanan("2026-12-23", 1)["item"], [{"nama": "Rendang", "qty": 2, "harga": 15000}])
        await asyncio.sleep(0.05)
        self.assertIn("2x Rendang · ±Rp30.000", teks_kartu(self.d.umum.akhir))
        self.assertTrue((await self.pesan(None))[1]["ok"])
        self.assertIsNone(self.d.db.pesanan("2026-12-23", 1))

    async def test_kayak_kemarin(self):
        db, t = self.d.db, "2026-12-23"
        self.assertIsNone((await self.ambil(1))["lalu"])
        self.assertFalse((await self.pesan({"ulang": True}))[1]["ok"])
        db.catat_nama(1, "A"); db.catat_nama(2, "Citra"); db.buka_hari("2026-12-22", False)
        db.simpan_pesanan("2026-12-22", 1, {"menu": "Warteg", "item": [{"nama": "Rendang", "qty": 2, "harga": 1}]}, "x")
        db.ambil_menu("2026-12-22", 2, ["*"]); db.tutup_hari("2026-12-22"); db.tandai_rekap("2026-12-22")
        s = await self.ambil(1)
        self.assertEqual(s["lalu"], {"kapan": "kemarin", "isi": "Warteg: 2x Rendang", "harga": 30000})
        self.assertEqual(s["giliran"], [{"nama": "A", "beli": 0, "nitip": 1, "me": True}, {"nama": "Citra", "beli": 1, "nitip": 0, "me": False}])
        j = (await self.pesan({"ulang": True}))[1]
        self.assertEqual((j["ok"], j["state"]["lalu"], j["state"]["order"]["items"]), (True, None, [{"nama": "Rendang", "qty": 2, "harga": 15000}]))
        self.assertFalse((await self.pesan({"ulang": True}))[1]["ok"])
        self.assertEqual(len(db.pesanan_hari(t)), 1)
        db.hapus_pesanan(t, 1); db.tutup_hari(t)
        self.assertIn("ditutup", (await self.pesan({"ulang": True}))[1]["msg"])

    async def test_isi_ngawur_ditolak(self):
        for o in ([], "x", {"menu": "Tidak ada"}, {"menu": "Lain-lain"}, {"menu": "Warteg", "items": []}, {"menu": ["a"]},
                  {"menu": "Warteg", "items": [{"nama": "Emas", "qty": 1}]}, {"menu": "Warteg", "items": [{"nama": "Rendang", "qty": -1}]},
                  {"menu": "Warteg", "items": [{"nama": "Rendang", "qty": True}]}, {"menu": "Warteg", "items": {"a": 1}}):
            self.assertEqual((await self.pesan(o))[0], 400, o)
        async with self.c.post(self.url + "/api/order", data=b"[1") as r:
            self.assertEqual(r.status, 400)
        self.assertFalse(self.d.db.pesanan_hari("2026-12-23"))

    async def test_hanya_tempat_pilihan_pembeli(self):
        db, t = self.d.db, "2026-12-23"
        db.catat_nama(2, "Citra"); db.ambil_menu(t, 2, ["Warteg", "Bakso"])
        s = await self.ambil(1)
        self.assertEqual(([m["nama"] for m in s["menus"]], s["batas"]), (["Warteg", "Bakso"], True))
        kode, j = await self.pesan({"menu": "Soto", "detail": "1"})
        self.assertEqual((kode, j["ok"], j["state"]["order"]), (200, False, None))
        self.assertIn("belinya di Warteg, Bakso", j["msg"])
        await self.pesan({"menu": "Warteg", "items": [{"nama": "Rendang", "qty": 1}]})
        j = (await self.pesan({"menu": "Bakso", "detail": "1 porsi"}))[1]
        self.assertIn("ditambah", j["msg"])
        self.assertEqual([(o["menu"], o["pembeli"]) for o in j["state"]["orders"]], [("Warteg", "Citra"), ("Bakso", "Citra")])
        self.assertEqual(j["state"]["orang"], 1)
        for salah in ({"batal": True}, {"batal": True, "menu": 5}):
            self.assertEqual((await self.pesan(salah))[0], 400)
        j = (await self.pesan({"menu": "Warteg", "batal": True}))[1]
        self.assertEqual([o["menu"] for o in j["state"]["orders"]], ["Bakso"])
        db.atur_batas(t, 2, 15000)  # uang belanjanya cuma cukup satu lauk
        self.assertNotIn("belum ada yang beli", (await self.pesan({"menu": "Warteg", "items": [{"nama": "Rendang", "qty": 1}]}))[1]["msg"])
        j = (await self.pesan({"menu": "Warteg", "items": [{"nama": "Rendang", "qty": 2}]}))[1]
        self.assertTrue(j["ok"])
        self.assertIn("Uang belanja Citra tinggal Rp15.000, jadi yang ini belum ada yang beli.", j["msg"])
        o = next(o for o in j["state"]["orders"] if o["menu"] == "Warteg")
        self.assertEqual((o["pembeli"], "belum ada yang beli" in o["text"]), (None, True))
        db.lepas(t, 2)
        await self.pesan({"menu": "Soto", "detail": "1"})  # tidak dibatasi lagi: yang baru menggantikan
        self.assertEqual([p["menu"] for p in db.pesanan_orang(t, 1)], ["Soto"])

    async def test_link(self):
        k = self.d.bot.kunci_web
        kemarin = k.buat(1, "2026-12-22")
        for t in ("", "abc", kemarin, self.t[:-3] + "AAA", "é" * 10):
            async with self.c.get(self.url + "/", params={"t": t}) as r:
                self.assertEqual(r.status, 403, t)
            if t:
                self.assertEqual((await self.pesan(None, t))[0], 403)
        async with self.c.get(self.url + "/", params={"t": self.t}) as r:
            self.assertEqual(r.status, 200)
            self.assertEqual(r.headers["Referrer-Policy"], "no-referrer")

    async def test_script_di_nama_tidak_jalan(self):
        self.d.db.catat_nama(1, "</script><script>alert(1)</script>")
        async with self.c.get(self.url + "/", params={"t": self.t}) as r:
            self.assertNotIn("<script>alert", await r.text())

    async def test_halaman_baru(self):
        self.d.bot.atur.pilihan = {"Warteg": [{"nama": "Sambal", "pilihan": ["Dipisah", "Dicampur"], "hanya": []}]}
        await self.pesan({"menu": "Warteg", "items": [{"nama": "Rendang", "qty": 1}], "catatan": "Sambal: Dipisah"})
        async with self.c.get(self.url + "/api/state", params={"t": self.t}) as r:
            s = (await r.json())["state"]
        self.assertEqual((s["list"][0]["isi"], s["list"][0]["harga_teks"]), ("Warteg: Rendang", "±Rp15.000"))
        self.assertEqual(s["list"][0]["items"], [{"nama": "Rendang", "qty": 1, "harga": 15000}])
        self.assertNotIn("catatan", s["list"][0])
        self.assertEqual((s["order"]["catatan"], s["pilihan"]["Warteg"][0]["nama"]), ("Sambal: Dipisah", "Sambal"))
        async with self.c.get(self.url + "/", params={"t": self.t}) as r:
            html = await r.text()
            self.assertIn("'self' data:", r.headers["Content-Security-Policy"])
        self.assertNotIn("__STATE__", html)
        for nama in set(re.findall(r"aset/[\w.-]+", html)):
            async with self.c.get(f"{self.url}/{nama}") as r:
                self.assertEqual(r.status, 200, nama)
        async with self.c.get(self.url + "/aset/../.env") as r:
            self.assertNotEqual(r.status, 200)

    async def ambil(self, uid):
        async with self.c.get(self.url + "/api/state", params={"t": self.d.bot.kunci_web.buat(uid, "2026-12-23")}) as r:
            return (await r.json())["state"]

    async def test_tagihan(self):
        db, tgl = self.d.db, "2026-12-23"
        for uid, nama in ((1, "Andi"), (2, "Raka"), (3, "Citra")):
            db.catat_nama(uid, nama)
        db.simpan_rekening(2, "BCA", "0001234567", "Raka Contoh")
        db.simpan_qris(2, "png", b"\x89PNG\r\n\x1a\nqr")
        for hari, harga in (("2026-11-30", 9000), (tgl, 24000)):
            db.buka_hari(hari, False)
            for uid in (1, 2, 3):
                db.simpan_pesanan(hari, uid, {"menu": "Bakso", "item": [], "detail": "", "resto": "", "catatan": ""}, hari)
            db.kon.execute("UPDATE pesanan SET pembeli_id=2, harga=?, ditagih=1, status=CASE user_id WHEN 2 THEN 'lunas' ELSE 'belum' END "
                           "WHERE tgl=?", (harga, hari))
        db.tandai_lunas(tgl, 2, [3])

        t = (await self.ambil(1))["tagihan"]
        self.assertEqual([(b["ke"], b["nomor"], b["qris"], [x["harga"] for x in b["tagihan"]]) for b in t["bayar"]],
                         [("Raka", "0001234567", True, [9000, 24000])])
        self.assertEqual((t["harus"], t["masuk"], t["sisa"], t["ke"]), (48000, 24000, 1, "Raka"))
        self.assertRegex(t["nomor"], r"^TM-261223-\d+$")
        self.assertEqual([(b["bulan"], b["total"]) for b in t["belanja"]][-2:], [("Nov", 9000), ("Des", 24000)])
        self.assertEqual([(r["bulan"], r["status"]) for r in t["riwayat"]], [("Desember 2026", "belum"), ("November 2026", "belum")])

        raka = (await self.ambil(2))["tagihan"]
        self.assertEqual((raka["bayar"], raka["nomor"], raka["riwayat"]), ([], None, []))
        self.assertEqual({p["nama"]: sum(x["harga"] for x in p["tagihan"]) for p in raka["piutang"]}, {"Andi": 33000, "Citra": 9000})

        # Orang yang tidak punya utang tidak boleh melihat rekening atau QRIS siapa pun.
        lain = await self.ambil(4)
        self.assertNotIn("0001234567", json.dumps(lain))
        for uid, pemilik, status in ((1, 2, 200), (4, 2, 404), (1, 3, 404), (2, 2, 404)):
            async with self.c.get(f"{self.url}/qris/{pemilik}", params={"t": self.d.bot.kunci_web.buat(uid, tgl)}) as r:
                self.assertEqual(r.status, status, (uid, pemilik))
        async with self.c.get(self.url + "/qris/2", params={"t": "salah"}) as r:
            self.assertEqual(r.status, 403)
        db.tandai_lunas(tgl, 2, [1])
        db.tandai_lunas("2026-11-30", 2, [1])
        self.assertEqual((await self.ambil(1))["tagihan"]["bayar"], [])

    async def test_dibatasi(self):
        status = []
        for _ in range(35):
            async with self.c.get(self.url + "/", params={"t": "salah"}) as r:
                status.append(r.status)
        self.assertEqual(status[-1], 429)
        async with self.c.get(self.url + "/", params={"t": self.t}) as r:
            self.assertEqual(r.status, 200)

    async def test_ditolak_setelah_tutup(self):
        self.d.jam(11, 40); await self.d.detak()
        self.assertFalse((await self.pesan({"menu": "Bakso"}))[1]["ok"])


if __name__ == "__main__":
    unittest.main()
