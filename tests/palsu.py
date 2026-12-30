"""Discord tiruan untuk tes. Setiap pesan diperiksa terhadap batas asli Discord."""

import sys
import tempfile
import types
import warnings
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import discord  # noqa: E402

warnings.filterwarnings("ignore", category=DeprecationWarning, module="discord")

import bot as inti  # noqa: E402
from database import Database  # noqa: E402
from pengaturan import Pengaturan, baca_katalog, baca_menu  # noqa: E402

CONTOH = Path(__file__).resolve().parent / "contoh"  # menu khusus tes, supaya menu asli bebas diganti


def galat(kelas=discord.Forbidden, status=403):
    return kelas(types.SimpleNamespace(status=status, reason="tes"), "ditolak (tes)")


def semua_komponen(isi: dict) -> list[dict]:
    """Semua komponen satu pesan, termasuk yang bersarang di kartu."""
    def telusuri(daftar):
        for k in daftar:
            yield k
            yield from telusuri(k.get("components", []) + [k[x] for x in ("accessory", "component") if x in k])
    return list(telusuri(isi["view"].to_components())) if isi.get("view") else []


def teks_kartu(isi: dict) -> str:
    return "\n".join(k["content"] for k in semua_komponen(isi) if k["type"] == 10)


def kolom_form(form) -> list:
    """Kolom isian di popup, tanpa teks dan labelnya."""
    return [getattr(x, "component", x) for x in form.children if not isinstance(x, discord.ui.TextDisplay)]


def periksa_pilihan(k: dict):
    assert 1 <= len(k["options"]) <= 25
    assert all(len(o["label"]) <= 100 and len(o["value"]) <= 100 for o in k["options"])
    assert len({o["value"] for o in k["options"]}) == len(k["options"]), "pilihan dobel"


def periksa(isi: dict):
    teks, embed, view = isi.get("content") or "", isi.get("embed"), isi.get("view")
    assert len(teks) <= 2000, f"pesan {len(teks)} huruf"
    assert teks or embed or isi.get("files") or view, "pesan kosong"
    if embed:
        assert len(embed) <= 6000 and len(embed.description or "") <= 4096
        assert all(f.name and f.value and len(f.value) <= 1024 for f in embed.fields)
    assert len(isi.get("files") or []) <= 10
    if view:
        semua = semua_komponen(isi)
        if view.has_components_v2():
            assert not teks and not embed, "kartu tidak boleh punya content atau embed"
            assert len(semua) <= 40, f"{len(semua)} komponen"
            assert len(teks_kartu(isi)) <= 4000, f"kartu {len(teks_kartu(isi))} huruf"
            berkas = {f"attachment://{f.filename}" for f in isi.get("files") or isi.get("attachments") or []}
            assert {x["media"]["url"] for k in semua if k["type"] == 12 for x in k["items"]} == berkas, "gambar tidak ikut dikirim"
        else:
            assert 1 <= len(view.to_components()) <= 5
        cid = [k["custom_id"] for k in semua if "custom_id" in k]
        assert len(set(cid)) == len(cid), "custom_id dobel"
        for k in semua:
            assert len(k.get("custom_id", "")) <= 100
            assert len(k.get("label") or "") <= 80
            if k["type"] == 3:
                periksa_pilihan(k)


def tombol_di(isi: dict) -> dict[str, str]:
    """{label: custom_id} yang masih bisa diklik"""
    return {k["label"]: k["custom_id"] for k in semua_komponen(isi)
            if k["type"] == 2 and "custom_id" in k and not k.get("disabled")}


class Pesan:
    def __init__(self, saluran, mid, isi, penulis=None):
        self.channel, self.id, self.isi = saluran, mid, isi
        self.author, self.attachments, self.guild = penulis, [], None

    async def edit(self, **isi):
        if self.id not in self.channel.pesan:
            raise galat(discord.NotFound, 404)
        baru = {**self.isi, **isi}
        if "attachments" in isi:  # menggantikan semua berkas lama
            baru.pop("files", None)
        periksa(baru)
        self.isi = baru

    async def delete(self):
        del self.channel.pesan[self.id]

    async def reply(self, teks, **isi):
        return await self.channel.send(teks, **isi)


class Saluran:
    nomor = 1000

    def __init__(self, dunia, cid, nama):
        self.dunia, self.id, self.name, self.pesan, self.tolak = dunia, cid, nama, {}, None

    async def send(self, content=None, **isi):
        if self.tolak:
            raise self.tolak
        isi["content"] = content
        periksa(isi)
        Saluran.nomor += 1
        p = self.pesan[Saluran.nomor] = Pesan(self, Saluran.nomor, isi)
        return p

    async def fetch_message(self, mid):
        if mid not in self.pesan:
            raise galat(discord.NotFound, 404)
        return self.pesan[mid]

    @property
    def akhir(self) -> dict:
        return list(self.pesan.values())[-1].isi


class Kunci(NamedTuple):
    """Penanda berkas yang diupload lewat popup."""
    id: str


class Gambar:
    def __init__(self, tipe="image/png", size=1000, isi=b"\x89PNG\r\n\x1a\nqr"):
        self.content_type, self.size, self.isi = tipe, size, isi

    async def read(self):
        return self.isi

    async def to_file(self):
        return "berkas"


class Respons:
    def __init__(self, i):
        self.i, self.selesai = i, False

    def is_done(self):
        return self.selesai

    def _sekali(self):
        assert not self.selesai, "interaksi dijawab dua kali"
        self.selesai = True

    async def defer(self, **_):
        self._sekali()

    async def send_message(self, content=None, **isi):
        self._sekali()
        isi["content"] = content
        periksa(isi)
        self.i.jawaban.append(isi)

    async def edit_message(self, **isi):
        self._sekali()
        periksa(isi)
        self.i.jawaban.append(isi)

    async def send_modal(self, form):
        self._sekali()
        assert len(form.title) <= 45 and 1 <= len(form.children) <= 5
        for x in form.children:
            k = x.to_component_dict()
            assert len(k.get("label") or "") <= 45 and len(k.get("description") or "") <= 100
        for x in kolom_form(form):
            if isinstance(x, discord.ui.FileUpload):
                assert 1 <= (x.max_values or 1) <= 10
                continue
            assert len(x.placeholder or "") <= 100
            if isinstance(x, discord.ui.Select):
                periksa_pilihan(x.to_component_dict())
            else:
                assert len(x.default or "") <= (x.max_length or 4000)
        self.i.form = form


class Interaksi:
    """Satu klik tombol / pilihan / kirim form dari satu orang."""

    def __init__(self, dunia, uid, nilai=None, cid="", di_dm=False):
        self.client, self.data = dunia.bot, {"custom_id": cid, "values": nilai or []}
        self.type = discord.InteractionType.component
        self.user = dunia.orang(uid)
        self.guild_id = None if di_dm else 1
        self.channel = dunia.dm(uid) if di_dm else dunia.umum
        self.jawaban, self.form = [], None
        self.response, self.followup = Respons(self), types.SimpleNamespace(send=self._susulan)

    async def _susulan(self, content=None, **isi):
        assert self.response.selesai
        isi["content"] = content
        periksa(isi)
        self.jawaban.append(isi)

    async def edit_original_response(self, **isi):
        await self._susulan(**isi)

    @property
    def teks(self) -> str:
        return (self.jawaban[-1].get("content") or "") if self.jawaban else ""


class Dunia:
    """Bot asli + Discord tiruan + jam yang bisa diatur."""

    def __init__(self, **atur):
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        lokasi = Path(self.folder.name)
        self.atur = Pengaturan(folder_data=lokasi, web_host="127.0.0.1", **{
            "libur": {}, "folder_desain": lokasi / "desain", "folder_menu": lokasi / "menu", "menu": baca_menu(CONTOH / "menu.txt"),
            "katalog": baca_katalog(CONTOH / "katalog.json"), "pilihan": {}, **atur})
        self.kini = datetime(2026, 12, 23, 9, 0, tzinfo=self.atur.zona)  # Rabu
        self.umum, self.rekap = Saluran(self, 1, "general"), Saluran(self, 2, "titipan-masuk")
        self.invoice = Saluran(self, 3, "invoice")
        self.dms: dict[int, Saluran] = {}
        self.admin: set[int] = set()
        self.kabar_admin: list[str] = []
        self.db = Database(self.atur.folder_data / "titipan.db")
        self.nyalakan()

    def nyalakan(self):
        """Bot baru dengan data yang sama = bot di-restart."""
        b = self.bot = inti.NitipBot(self.atur, self.db)
        b.panel_siap = True  # pesan standby punya tes sendiri
        b.sekarang = lambda: self.kini
        b.saluran = lambda nama: next((s for s in (self.umum, self.rekap, self.invoice) if s.name == nama), None)
        b.pesan = self._pesan
        b.kirim_dm = self._kirim_dm
        b.kabari_admin = self._kabari
        b._connection.user = types.SimpleNamespace(id=999)

    async def _kabari(self, teks):
        self.kabar_admin.append(teks)

    def _pesan(self, cid, mid):
        semua = [self.umum, self.rekap, self.invoice, *self.dms.values()]
        s = next(s for s in semua if s.id == cid)
        return s.pesan.get(mid) or Pesan(s, mid, {})

    async def _kirim_dm(self, uid, **isi):
        try:
            return await self.dm(uid).send(**{k: v for k, v in isi.items() if v})
        except discord.HTTPException:
            return None

    def dm(self, uid) -> Saluran:
        return self.dms.setdefault(uid, Saluran(self, 10_000 + uid, f"dm{uid}"))

    def orang(self, uid):
        return types.SimpleNamespace(id=uid, display_name=f"Orang{uid}", bot=False,
                                     guild_permissions=types.SimpleNamespace(manage_messages=uid in self.admin))

    def jam(self, jam: int, menit: int = 0, hari: int | None = None, bulan: int | None = None, tahun: int | None = None):
        self.kini = self.kini.replace(hour=jam, minute=menit, day=hari or self.kini.day,
                                      month=bulan or self.kini.month, year=tahun or self.kini.year)

    async def detak(self):
        await self.bot.jadwal.detak()

    async def klik(self, uid, aksi, nilai=None, di_dm=False) -> Interaksi:
        cid = aksi if aksi.startswith("t:") else "t:" + aksi
        i = Interaksi(self, uid, [nilai] if isinstance(nilai, str) else nilai, cid, di_dm)
        await self.bot.on_interaction(i)
        assert i.jawaban or i.form, f"{cid} tidak menjawab apa-apa"
        assert "Ada error" not in i.teks, cid
        return i

    async def isi(self, uid, form, *nilai) -> Interaksi:
        """Kirim form yang tadi dibuka, lewat pembaca form asli discord.py. Berkas dan pilihan ganda ditulis sebagai list."""
        i, kiriman, berkas = Interaksi(self, uid), [], {}
        for k, v in zip(kolom_form(form), nilai):
            banyak = v if isinstance(v, list) else [v]
            if isinstance(k, discord.ui.FileUpload):
                berkas = {Kunci(str(n)): g for n, g in enumerate(banyak)}
                banyak = [x.id for x in berkas]
            kiriman.append({"type": k.type.value, "custom_id": k.custom_id, "value": v, "values": banyak})
        form._refresh(i, kiriman, berkas)
        await form.on_submit(i)
        return i

    async def kirim_gambar(self, uid, *gambar):
        s = self.dm(uid)
        Saluran.nomor += 1
        p = s.pesan[Saluran.nomor] = Pesan(s, Saluran.nomor, {}, self.orang(uid))
        p.attachments = list(gambar)
        await self.bot.on_message(p)
        return s.akhir

    async def kirim_bukti(self, uid) -> str:
        """Kirim screenshot ke DM bot, lalu jawab pertanyaan 'ini untuk siapa'. Return jawaban bot."""
        tanya = await self.kirim_gambar(uid, Gambar())
        return (await self.klik(uid, tombol_di(tanya)["Ya, kirim buktinya"], di_dm=True)).teks

    async def nitip(self, uid, menu="Bakso", detail="1 porsi", tgl=None):
        """Pilih tempat, lalu kirim popupnya. Kalau tempatnya punya daftar menu, nama menu di detail dipilih dan sisanya jadi catatan."""
        f = (await self.klik(uid, f"tempat:{tgl or self.bot.hari_ini()}", menu)).form
        *pilih, _ = kolom_form(f)
        if not isinstance(pilih[0], discord.ui.Select):
            return await self.isi(uid, f, detail, "")
        kata = [x.strip() for x in detail.split(",") if x.strip()]
        nilai = [[o.value for o in s.options if o.value.lower() in map(str.lower, kata)] for s in pilih]
        dipilih = {n.lower() for x in nilai for n in x}
        if not dipilih:
            nilai[0] = [pilih[0].options[0].value]
        return await self.isi(uid, f, *nilai, ", ".join(x for x in kata if x.lower() not in dipilih)[:150])

    async def sampai_ditagih(self, pembeli=3, harga=None, orang=(1, 2, 3)) -> str:
        """Jalankan satu hari sampai tagihan terkirim. Return tanggalnya."""
        self.jam(9)
        await self.detak()
        tgl = self.bot.hari_ini()
        for u in orang:
            await self.nitip(u)
        form = (await self.klik(pembeli, f"beli:{tgl}")).form
        if form:  # rekening atau QRIS belum ada
            await self.isi(pembeli, form, "BCA", "1234567890", "Citra")
        await self.klik(pembeli, f"ambil:{tgl}", "*")
        await self.klik(pembeli, f"cara:{tgl}", "jalan")
        self.jam(11, 40)
        await self.detak()
        f = (await self.klik(pembeli, f"harga:{tgl}")).form
        harga = harga or {1: "20k", 2: "15.000", 3: "10000"}
        await self.isi(pembeli, f, "\n".join(f"{n}. x = {harga[u]}" for n, u in enumerate(orang, 1)))
        await self.klik(pembeli, f"kirim:{tgl}")
        return tgl

    def status(self, tgl) -> dict[int, str]:
        return {p["user_id"]: p["status"] for p in self.db.pesanan_hari(tgl)}

    def bubar(self):
        self.db.tutup()
        self.folder.cleanup()
