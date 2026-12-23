"""Discord tiruan untuk tes. Setiap pesan diperiksa terhadap batas asli Discord."""

import sys
import tempfile
import types
import warnings
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import discord  # noqa: E402

warnings.filterwarnings("ignore", category=DeprecationWarning, module="discord")

import bot as inti  # noqa: E402
from database import Database  # noqa: E402
from pengaturan import Pengaturan  # noqa: E402


def galat(kelas=discord.Forbidden, status=403):
    return kelas(types.SimpleNamespace(status=status, reason="tes"), "ditolak (tes)")


def periksa(isi: dict):
    teks, embed, view = isi.get("content") or "", isi.get("embed"), isi.get("view")
    assert len(teks) <= 2000, f"pesan {len(teks)} huruf"
    assert teks or embed or isi.get("files") or view, "pesan kosong"
    if embed:
        assert len(embed) <= 6000 and len(embed.description or "") <= 4096
        assert all(f.name and f.value and len(f.value) <= 1024 for f in embed.fields)
    assert len(isi.get("files") or []) <= 10
    if view:
        baris = view.to_components()
        assert 1 <= len(baris) <= 5
        for k in [k for b in baris for k in b["components"]]:
            assert len(k.get("custom_id", "")) <= 100
            assert len(k.get("label") or "") <= 80
            if k["type"] == 3:
                assert 1 <= len(k["options"]) <= 25
                assert all(len(o["label"]) <= 100 and len(o["value"]) <= 100 for o in k["options"])
                assert len({o["value"] for o in k["options"]}) == len(k["options"]), "pilihan dobel"


def tombol_di(isi: dict) -> dict[str, str]:
    """{label: custom_id} yang masih bisa diklik"""
    v = isi.get("view")
    return {k["label"]: k["custom_id"] for b in (v.to_components() if v else []) for k in b["components"]
            if k["type"] == 2 and "custom_id" in k and not k.get("disabled")}


class Pesan:
    def __init__(self, saluran, mid, isi, penulis=None):
        self.channel, self.id, self.isi = saluran, mid, isi
        self.author, self.attachments, self.guild = penulis, [], None

    async def edit(self, **isi):
        if self.id not in self.channel.pesan:
            raise galat(discord.NotFound, 404)
        baru = {**self.isi, **isi}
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
        assert len(form.title) <= 45
        for x in form.children:
            label = x.to_component_dict()["label"]
            assert len(label) <= 45 and len(x.default or "") <= (x.max_length or 4000), label
            assert len(x.placeholder or "") <= 100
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
        return self.jawaban[-1]["content"] if self.jawaban else ""


class Dunia:
    """Bot asli + Discord tiruan + jam yang bisa diatur."""

    def __init__(self, **atur):
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.atur = Pengaturan(folder_data=Path(self.folder.name), web_host="127.0.0.1", **{"libur": {}, **atur})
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
        """Kirim form yang tadi dibuka."""
        i = Interaksi(self, uid)
        for kolom, v in zip(form.children, nilai):
            kolom._value = v
        await form.on_submit(i)
        return i

    async def kirim_gambar(self, uid, *gambar):
        s = self.dm(uid)
        Saluran.nomor += 1
        p = s.pesan[Saluran.nomor] = Pesan(s, Saluran.nomor, {}, self.orang(uid))
        p.attachments = list(gambar)
        await self.bot.on_message(p)
        return s.akhir

    async def nitip(self, uid, menu="Bakso", detail="1 porsi", tgl=None):
        f = (await self.klik(uid, f"pilih:{tgl or self.bot.hari_ini()}", f"m:{menu}")).form
        return await self.isi(uid, f, detail, "", "")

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
