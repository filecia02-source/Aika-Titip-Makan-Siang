"""
Penyimpanan data (SQLite). Setiap perubahan yang menyangkut uang dilakukan dalam satu transaksi,
jadi klik dobel atau bot mati di tengah jalan tidak membuat data setengah jadi.

Satu hari bisa punya beberapa pembeli. Tiap pesanan dipegang satu pembeli (pesanan.pembeli_id), dan tiap
pembeli menagih pesanan yang dia pegang sendiri. Selama titipan masih buka, pembagiannya mengikuti tabel
`klaim` (pembeli X mengambil menu Y, atau '*' = semua sisanya).

Pembeli boleh punya batas belanja (orang.batas). Titipan yang tidak muat tetap dicatat tanpa pembeli, ditandai `penuh:`,
dan otomatis masuk begitu ada tempat. Yang nitip duluan didahulukan, dan pesanan si pembeli sendiri selalu muat.

Satu orang boleh nitip dari beberapa tempat sehari: satu baris pesanan per tempat, karena pembelinya bisa beda.

Status pesanan: 'belum' -> 'menunggu' (bukti dikirim, tunggu pembeli) -> 'lunas'
"""

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

SKEMA = """
CREATE TABLE IF NOT EXISTS orang(
  user_id INTEGER PRIMARY KEY, nama TEXT NOT NULL, bank TEXT, nomor TEXT, pemilik TEXT, batas INTEGER);
CREATE TABLE IF NOT EXISTS qris(user_id INTEGER PRIMARY KEY, tipe TEXT NOT NULL, isi BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS hari(
  tgl TEXT PRIMARY KEY, buka INTEGER NOT NULL DEFAULT 1, manual INTEGER NOT NULL DEFAULT 0,
  channel_id INTEGER, message_id INTEGER, rekap_terkirim INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS pembeli(
  tgl TEXT NOT NULL REFERENCES hari(tgl), user_id INTEGER NOT NULL, cara TEXT NOT NULL DEFAULT 'jalan',
  kartu_channel_id INTEGER, kartu_message_id INTEGER, PRIMARY KEY(tgl, user_id));
CREATE TABLE IF NOT EXISTS klaim(
  tgl TEXT NOT NULL, menu TEXT NOT NULL, user_id INTEGER NOT NULL, PRIMARY KEY(tgl, menu),
  FOREIGN KEY(tgl, user_id) REFERENCES pembeli(tgl, user_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS pesanan(
  id INTEGER PRIMARY KEY, tgl TEXT NOT NULL REFERENCES hari(tgl), user_id INTEGER NOT NULL,
  menu TEXT NOT NULL, item TEXT NOT NULL DEFAULT '[]', detail TEXT NOT NULL DEFAULT '',
  resto TEXT NOT NULL DEFAULT '', catatan TEXT NOT NULL DEFAULT '', waktu TEXT NOT NULL,
  harga INTEGER, status TEXT NOT NULL DEFAULT 'belum', dm_channel_id INTEGER, dm_message_id INTEGER,
  pembeli_id INTEGER, ditagih INTEGER NOT NULL DEFAULT 0,
  UNIQUE(tgl, user_id, menu));
CREATE TABLE IF NOT EXISTS bayar(
  id INTEGER PRIMARY KEY, pembayar_id INTEGER NOT NULL, pembeli_id INTEGER NOT NULL, cara TEXT NOT NULL,
  total INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'menunggu', waktu TEXT NOT NULL,
  terkirim INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS bayar_pesanan(
  bayar_id INTEGER NOT NULL REFERENCES bayar(id), pesanan_id INTEGER NOT NULL REFERENCES pesanan(id),
  PRIMARY KEY(bayar_id, pesanan_id));
CREATE TABLE IF NOT EXISTS libur(tgl TEXT PRIMARY KEY, ket TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tanda(kunci TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS panel(channel_id INTEGER PRIMARY KEY, message_id INTEGER NOT NULL);
"""

PESANAN = """SELECT p.*, COALESCE(o.nama, '?') AS nama FROM pesanan p LEFT JOIN orang o USING(user_id) """
# Utang: sudah ditagih, belum lunas, dan bukan pesanan si pembeli sendiri.
UTANG = PESANAN + "WHERE p.ditagih=1 AND p.status!='lunas' AND p.user_id!=p.pembeli_id "
SISA = "*"  # klaim untuk semua menu yang tidak diambil pembeli lain
VERSI = 4

# Versi 1 hanya mengenal satu pembeli per hari, dicatat di tabel hari.
DARI_VERSI_1 = """
ALTER TABLE pesanan ADD COLUMN pembeli_id INTEGER;
ALTER TABLE pesanan ADD COLUMN ditagih INTEGER NOT NULL DEFAULT 0;
INSERT INTO pembeli(tgl,user_id,cara,kartu_channel_id,kartu_message_id)
  SELECT tgl, pembeli_id, COALESCE(cara,'jalan'), kartu_channel_id, kartu_message_id FROM hari WHERE pembeli_id IS NOT NULL;
INSERT INTO klaim(tgl,menu,user_id) SELECT tgl, '*', pembeli_id FROM hari WHERE pembeli_id IS NOT NULL;
UPDATE pesanan SET pembeli_id=(SELECT pembeli_id FROM hari h WHERE h.tgl=pesanan.tgl),
  ditagih=(SELECT ditagih FROM hari h WHERE h.tgl=pesanan.tgl);
ALTER TABLE hari DROP COLUMN pembeli_id;
ALTER TABLE hari DROP COLUMN cara;
ALTER TABLE hari DROP COLUMN ditagih;
ALTER TABLE hari DROP COLUMN kartu_channel_id;
ALTER TABLE hari DROP COLUMN kartu_message_id;
"""

# Versi 2 hanya mengizinkan satu pesanan per orang per hari. Aturan UNIQUE tidak bisa diubah, jadi tabelnya disalin.
KOLOM = "id,tgl,user_id,menu,item,detail,resto,catatan,waktu,harga,status,dm_channel_id,dm_message_id,pembeli_id,ditagih"
DARI_VERSI_2 = f"""
ALTER TABLE pesanan RENAME TO pesanan_lama;
{re.search(r"CREATE TABLE IF NOT EXISTS pesanan[(].*?[)][)];", SKEMA, re.S)[0]}
INSERT INTO pesanan({KOLOM}) SELECT {KOLOM} FROM pesanan_lama;
DROP TABLE pesanan_lama;
"""

# Versi 3 belum mengenal batas belanja.
DARI_VERSI_3 = "ALTER TABLE orang ADD COLUMN batas INTEGER;"


def _pesanan(baris) -> dict:
    d = dict(baris)
    d["item"] = json.loads(d["item"])
    return d


def nilai(p: dict) -> int:
    """Harga pesanan: yang asli kalau sudah diisi, kalau belum perkiraan dari daftar menu. Yang diketik bebas dihitung 0."""
    return p["harga"] if p["harga"] is not None else sum(x["qty"] * x["harga"] for x in p["item"])


class Database:
    def __init__(self, berkas: Path | str):
        self.berkas = Path(berkas)
        self.berkas.parent.mkdir(parents=True, exist_ok=True)
        self.kon = sqlite3.connect(self.berkas, isolation_level=None)
        self.kon.row_factory = sqlite3.Row
        try:
            self.kon.execute("PRAGMA busy_timeout=5000")
            if self.kon.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("quick_check gagal")
            self.kon.execute("PRAGMA journal_mode=WAL")
            self._siapkan()
        except sqlite3.DatabaseError as e:
            self.kon.close()
            # Jangan pernah mulai dari kosong: itu yang bikin data lama tertimpa.
            raise SystemExit(f"Database rusak ({e}): {self.berkas}\n"
                             f"Salin file terbaru dari folder {self.berkas.parent / 'cadangan'} untuk menggantikannya."
                             ) from None

    def _siapkan(self):
        """Buat tabel, dan naikkan data versi lama. Data lama disalin dulu ke folder cadangan."""
        lama = self.kon.execute("SELECT 1 FROM sqlite_master WHERE name='hari'").fetchone()
        versi = self.kon.execute("PRAGMA user_version").fetchone()[0] or (1 if lama else VERSI)
        if versi > VERSI:
            raise SystemExit(f"Data di {self.berkas} dibuat bot versi lebih baru. Pakai bot versi terbaru.")
        if versi < VERSI:
            self.cadangkan(self.berkas.parent / "cadangan" / f"sebelum-versi-{VERSI}-{datetime.now():%Y%m%d-%H%M%S}.db")
        # Selama tabel disalin, tabel lain tetap menunjuk ke nama "pesanan". Dua PRAGMA ini tidak berlaku di dalam transaksi.
        self.kon.execute("PRAGMA foreign_keys=OFF")
        self.kon.execute("PRAGMA legacy_alter_table=ON")
        with self.transaksi() as k:
            for perintah in ";".join([SKEMA, DARI_VERSI_1 if versi < 2 else "", DARI_VERSI_2 if versi < 3 else "",
                                      DARI_VERSI_3 if versi < 4 else ""]).split(";"):
                if perintah.strip():
                    k.execute(perintah)
            if k.execute("PRAGMA foreign_key_check").fetchone():
                raise sqlite3.DatabaseError("data antar tabel tidak cocok")
            k.execute(f"PRAGMA user_version={VERSI}")
        self.kon.execute("PRAGMA legacy_alter_table=OFF")
        self.kon.execute("PRAGMA foreign_keys=ON")

    def tutup(self):
        self.kon.close()

    @contextmanager
    def transaksi(self):
        self.kon.execute("BEGIN IMMEDIATE")
        try:
            yield self.kon
        except BaseException:
            self.kon.execute("ROLLBACK")
            raise
        self.kon.execute("COMMIT")

    def _satu(self, sql, *arg) -> dict | None:
        b = self.kon.execute(sql, arg).fetchone()
        return dict(b) if b else None

    def _ubah(self, sql, *arg) -> bool:
        return self.kon.execute(sql, arg).rowcount > 0

    # ---------- orang ----------
    def catat_nama(self, uid: int, nama: str):
        self.kon.execute("INSERT INTO orang(user_id, nama) VALUES(?,?) "
                         "ON CONFLICT(user_id) DO UPDATE SET nama=excluded.nama", (uid, nama[:60]))

    def orang(self, uid: int | None) -> dict | None:
        """Data orang + 'qris': 1 kalau dia sudah memasang QRIS."""
        return self._satu("SELECT o.*, EXISTS(SELECT 1 FROM qris q WHERE q.user_id=o.user_id) AS qris "
                          "FROM orang o WHERE user_id=?", uid) if uid else None

    def qris(self, uid: int) -> tuple[str, bytes] | None:
        b = self.kon.execute("SELECT tipe, isi FROM qris WHERE user_id=?", (uid,)).fetchone()
        return (b["tipe"], b["isi"]) if b else None

    def simpan_qris(self, uid: int, tipe: str, isi: bytes):
        self.kon.execute("INSERT OR REPLACE INTO qris VALUES(?,?,?)", (uid, tipe, isi))

    def hapus_qris(self, uid: int) -> bool:
        return self._ubah("DELETE FROM qris WHERE user_id=?", uid)

    def simpan_rekening(self, uid: int, bank: str | None, nomor: str | None, pemilik: str | None):
        self.kon.execute("UPDATE orang SET bank=?, nomor=?, pemilik=? WHERE user_id=?",
                         (bank or None, nomor or None, pemilik or None, uid))

    # ---------- hari ----------
    def hari(self, tgl: str) -> dict | None:
        return self._satu("SELECT * FROM hari WHERE tgl=?", tgl)

    def buka_hari(self, tgl: str, manual: bool) -> bool:
        """Buka (atau buka lagi) titipan. False kalau sudah ada yang ditagih."""
        with self.transaksi() as k:
            if k.execute("SELECT 1 FROM pesanan WHERE tgl=? AND ditagih=1", (tgl,)).fetchone():
                return False
            k.execute("INSERT OR IGNORE INTO hari(tgl) VALUES(?)", (tgl,))
            k.execute("UPDATE hari SET buka=1, manual=?, rekap_terkirim=0 WHERE tgl=?", (int(manual), tgl))
            k.execute("DELETE FROM tanda WHERE kunci LIKE ? OR kunci LIKE ?", (f"rekap:{tgl}:%", f"belanja:{tgl}:%"))
        return True

    def tutup_hari(self, tgl: str) -> bool:
        return self._ubah("UPDATE hari SET buka=0 WHERE tgl=? AND buka=1", tgl)

    def kosongkan_hari(self, tgl: str) -> dict:
        """
        Khusus mode tes: hapus semua data satu hari. Orang, rekening, QRIS, dan hari lain tetap.
        Baris `bayar` tidak dihapus, hanya dibatalkan: kalau nomornya terpakai lagi, tombol Terima yang lama
        di DM bisa menerima pembayaran yang baru.
        Return {titipan: jumlah, pesan: [(channel, pesan)], lain: tagihan hari lain yang kembali belum bayar}.
        """
        with self.transaksi() as k:
            pesan = [tuple(b) for b in k.execute(
                "SELECT channel_id, message_id FROM hari WHERE tgl=?1 AND message_id IS NOT NULL UNION ALL "
                "SELECT kartu_channel_id, kartu_message_id FROM pembeli WHERE tgl=?1 AND kartu_message_id IS NOT NULL UNION ALL "
                "SELECT dm_channel_id, dm_message_id FROM pesanan WHERE tgl=?1 AND dm_message_id IS NOT NULL", (tgl,))]
            gantung = [b[0] for b in k.execute(
                "SELECT DISTINCT b.id FROM bayar b JOIN bayar_pesanan bp ON bp.bayar_id=b.id "
                "JOIN pesanan p ON p.id=bp.pesanan_id WHERE p.tgl=? AND b.status='menunggu'", (tgl,))]
            lain = []
            for bid in gantung:
                lain += [dict(b) for b in k.execute(
                    "SELECT p.tgl, p.pembeli_id FROM pesanan p JOIN bayar_pesanan bp ON bp.pesanan_id=p.id "
                    "WHERE bp.bayar_id=? AND p.tgl!=?", (bid, tgl))]
                self._putus(k, bid, "batal")
            k.execute("DELETE FROM bayar_pesanan WHERE pesanan_id IN (SELECT id FROM pesanan WHERE tgl=?)", (tgl,))
            jumlah = k.execute("DELETE FROM pesanan WHERE tgl=?", (tgl,)).rowcount
            for tabel in ("klaim", "pembeli", "hari"):
                k.execute(f"DELETE FROM {tabel} WHERE tgl=?", (tgl,))
            k.execute("DELETE FROM tanda WHERE kunci LIKE ?", (f"%:{tgl}:%",))
        return {"titipan": jumlah, "pesan": pesan, "lain": lain}

    def simpan_pesan_harian(self, tgl: str, channel_id: int, message_id: int):
        self.kon.execute("UPDATE hari SET channel_id=?, message_id=? WHERE tgl=?", (channel_id, message_id, tgl))

    def simpan_kartu(self, tgl: str, pembeli: int, channel_id: int, message_id: int):
        self.kon.execute("UPDATE pembeli SET kartu_channel_id=?, kartu_message_id=? WHERE tgl=? AND user_id=?",
                         (channel_id, message_id, tgl, pembeli))

    def tandai_rekap(self, tgl: str, pembeli: list[int] | tuple = ()):
        """pembeli = yang masih harus dikirimi DM. Dicatat bersamaan, jadi DM-nya tidak hilang kalau bot mati di sini."""
        with self.transaksi() as k:
            k.execute("UPDATE hari SET rekap_terkirim=1 WHERE tgl=?", (tgl,))
            k.executemany("INSERT OR IGNORE INTO tanda VALUES(?)", [(f"belanja:{tgl}:{u}",) for u in pembeli])

    # ---------- pembeli ----------
    def semua_pembeli(self, tgl: str) -> list[dict]:
        """Semua pembeli hari itu + menu yang mereka klaim."""
        klaim = self.klaim(tgl)
        return [{**dict(b), "klaim": [m for m, u in klaim.items() if u == b["user_id"]]} for b in self.kon.execute(
            "SELECT b.*, COALESCE(o.nama,'?') AS nama, o.batas FROM pembeli b LEFT JOIN orang o USING(user_id) "
            "WHERE tgl=? ORDER BY b.rowid", (tgl,))]

    def pembeli(self, tgl: str, uid: int) -> dict | None:
        return next((b for b in self.semua_pembeli(tgl) if b["user_id"] == uid), None)

    def klaim(self, tgl: str) -> dict[str, int]:
        return {b["menu"]: b["user_id"] for b in self.kon.execute(
            "SELECT menu, user_id FROM klaim WHERE tgl=? ORDER BY rowid", (tgl,))}

    def sisa_batas(self, tgl: str, uid: int) -> int | None:
        """Sisa uang belanja pembeli ini, bisa minus. None kalau dia tidak memasang batas."""
        b = self._satu("SELECT batas FROM orang WHERE user_id=?", uid)
        return b["batas"] - sum(map(nilai, self.pesanan_hari(tgl, uid))) if b and b["batas"] is not None else None

    def calon_pembeli(self, tgl: str, menu: str) -> list[int]:
        """Yang mau beli dari tempat ini: yang memilihnya khusus, lalu yang mengambil semua sisanya."""
        klaim = self.klaim(tgl)
        return list(dict.fromkeys(klaim[m] for m in (menu, SISA) if m in klaim))

    def _muat(self, p: dict, uid: int) -> bool:
        """Pesanan p (yang belum dipegang uid) masih muat di batas uid. Yang harganya belum ketahuan ditolak kalau sudah habis."""
        sisa = self.sisa_batas(p["tgl"], uid)
        return sisa is None or p["user_id"] == uid or sisa > 0 and nilai(p) <= sisa

    def _cari_pembeli(self, k, p: dict) -> int | None:
        """Calon pertama yang masih muat. Kalau ada calon tapi semuanya penuh, pesanannya ditandai menunggu."""
        calon = self.calon_pembeli(p["tgl"], p["menu"])
        baru = next((u for u in calon if self._muat(p, u)), None)
        if calon and not baru:
            k.execute("INSERT OR IGNORE INTO tanda VALUES(?)", (f"penuh:{p['tgl']}:{p['user_id']}:{p['menu']}",))
        return baru

    def penuh(self, tgl: str) -> list[dict]:
        """Titipan tanpa pembeli karena batas belanja pembelinya tidak cukup."""
        return [p for p in self.pesanan_hari(tgl) if not p["pembeli_id"] and self.ada_tanda(f"penuh:{tgl}:{p['user_id']}:{p['menu']}")]

    def _isi_yang_menunggu(self, k, tgl: str):
        """Dipanggil setelah ada yang berubah. Selama masih buka, yang tadinya tidak muat dicoba lagi, yang nitip duluan didahulukan."""
        for jenis, syarat in (("penuh", "AND pembeli_id IS NULL"), ("tunggu", "")):  # tanda yang pesanannya sudah tidak begitu lagi
            k.execute(f"DELETE FROM tanda WHERE kunci LIKE ? AND kunci NOT IN (SELECT '{jenis}:' || tgl || ':' || user_id || ':' || menu "
                      f"FROM pesanan WHERE tgl=? {syarat})", (f"{jenis}:{tgl}:%", tgl))
        if not k.execute("SELECT 1 FROM hari WHERE tgl=? AND buka=1", (tgl,)).fetchone():
            return
        for p in self.penuh(tgl):
            k.execute("DELETE FROM tanda WHERE kunci=?", (f"penuh:{tgl}:{p['user_id']}:{p['menu']}",))
            if baru := self._cari_pembeli(k, p):
                k.execute("UPDATE pesanan SET pembeli_id=?, harga=NULL WHERE id=?", (baru, p["id"]))

    def _bagi_ulang(self, k, tgl: str, uid: int, batas_saja: bool = False):
        """
        Klaim uid berubah. Titipan yang sudah dipegang orang lain hanya pindah kalau menunya diklaim khusus.
        batas_saja: cuma batas belanjanya yang berubah, jadi yang dia pegang tetap miliknya selama masih muat.
        """
        klaim = self.klaim(tgl)
        daftar = sorted((p for p in self.pesanan_hari(tgl) if not p["ditagih"]), key=lambda p: (p["user_id"] != uid, p["id"]))
        k.execute("UPDATE pesanan SET pembeli_id=NULL WHERE tgl=? AND pembeli_id=? AND ditagih=0", (tgl, uid))
        for p in daftar:
            lama = p["pembeli_id"]
            if lama and lama != uid:
                baru = uid if klaim.get(p["menu"]) == uid and self._muat(p, uid) else lama
            elif batas_saja and not lama:
                continue
            else:
                baru = uid if batas_saja and self._muat(p, uid) else self._cari_pembeli(k, p)
                if batas_saja and not baru:  # diambil setelah tutup lalu dibuka lagi: tidak ada klaimnya, tapi tetap menunggu
                    k.execute("INSERT OR IGNORE INTO tanda VALUES(?)", (f"penuh:{tgl}:{p['user_id']}:{p['menu']}",))
            k.execute("UPDATE pesanan SET pembeli_id=?, harga=? WHERE id=?", (baru, p["harga"] if baru == lama else None, p["id"]))
        self._isi_yang_menunggu(k, tgl)

    def atur_batas(self, tgl: str | None, uid: int, batas: int | None):
        """Batas belanja uid, dipakai terus sampai diganti. Kalau titipannya masih buka, pembagiannya ikut disesuaikan."""
        with self.transaksi() as k:
            k.execute("UPDATE orang SET batas=? WHERE user_id=?", (batas, uid))
            if k.execute("SELECT 1 FROM hari WHERE tgl=? AND buka=1", (tgl,)).fetchone():
                self._bagi_ulang(k, tgl, uid, batas_saja=True)

    def ambil_menu(self, tgl: str, uid: int, menu: list[str]) -> list[str]:
        """
        Jadi pembeli untuk menu-menu ini. Return menu yang gagal karena keduluan orang lain.
        Masih buka: pilihan ini menggantikan pilihan lamanya, dan titipan yang masuk belakangan ikut.
        Sudah tutup: hanya mengambil titipan yang belum ada pembelinya, tidak merebut milik orang lain.
        Yang tidak muat di batas belanjanya dibiarkan tanpa pembeli.
        """
        keduluan = []
        with self.transaksi() as k:
            h = k.execute("SELECT * FROM hari WHERE tgl=?", (tgl,)).fetchone()
            if not h:
                return menu
            k.execute("INSERT OR IGNORE INTO pembeli(tgl,user_id) VALUES(?,?)", (tgl, uid))
            if h["buka"]:
                k.execute("DELETE FROM klaim WHERE tgl=? AND user_id=?", (tgl, uid))
            for m in menu:
                if h["buka"]:
                    if not k.execute("INSERT OR IGNORE INTO klaim VALUES(?,?,?)", (tgl, m, uid)).rowcount:
                        keduluan.append(m)
                elif not self._ambil_kosong(k, tgl, uid, lambda p: m in (SISA, p["menu"]))[0]:
                    keduluan.append(m)
            if h["buka"]:
                self._bagi_ulang(k, tgl, uid)
            self._isi_yang_menunggu(k, tgl)
            self._buang_kosong(k, tgl, uid)
        return keduluan

    def _ambil_kosong(self, k, tgl: str, uid: int, cocok) -> tuple[list[int], list[int]]:
        """Setelah tutup: ambil yang cocok dan belum ada pembelinya, selama muat. Return (orang yang cocok, orang yang didapat)."""
        ada = sorted((p for p in self.pesanan_hari(tgl) if not p["pembeli_id"] and cocok(p)), key=lambda p: (p["user_id"] != uid, p["id"]))
        dapat = []
        for p in ada:
            if self._muat(p, uid):
                k.execute("UPDATE pesanan SET pembeli_id=? WHERE id=?", (uid, p["id"]))
                dapat.append(p["user_id"])
        return [p["user_id"] for p in ada], dapat

    def ambil_orang(self, tgl: str, uid: int, orang: list[int]) -> list[int]:
        """Setelah tutup: ambil titipan orang-orang tertentu yang belum ada pembelinya. Return yang berhasil."""
        with self.transaksi() as k:
            if not k.execute("SELECT 1 FROM hari WHERE tgl=? AND buka=0", (tgl,)).fetchone():
                return []
            k.execute("INSERT OR IGNORE INTO pembeli(tgl,user_id) VALUES(?,?)", (tgl, uid))
            dapat = self._ambil_kosong(k, tgl, uid, lambda p: p["user_id"] in orang)[1]
            self._isi_yang_menunggu(k, tgl)
            self._buang_kosong(k, tgl, uid)
        return [u for u in orang if u in dapat]

    def _buang_kosong(self, k, tgl: str, uid: int):
        """Hapus dari daftar pembeli kalau tidak memegang apa-apa."""
        k.execute("DELETE FROM pembeli WHERE tgl=?1 AND user_id=?2 AND kartu_message_id IS NULL "
                  "AND NOT EXISTS(SELECT 1 FROM klaim WHERE tgl=?1 AND user_id=?2) "
                  "AND NOT EXISTS(SELECT 1 FROM pesanan WHERE tgl=?1 AND pembeli_id=?2)", (tgl, uid))

    def lepas(self, tgl: str, uid: int, orang: list[int] | None = None) -> list[int]:
        """
        Lepas titipan supaya bisa diambil pembeli lain. orang=None: batal jadi pembeli sama sekali.
        Yang sudah ditagih tidak bisa dilepas. Return orang yang titipannya dilepas.
        """
        with self.transaksi() as k:
            milik = list(dict.fromkeys(b[0] for b in k.execute(
                "SELECT user_id FROM pesanan WHERE tgl=? AND pembeli_id=? AND ditagih=0 ORDER BY id", (tgl, uid)) if orang is None or b[0] in orang))
            for u in milik:  # harga ikut dikosongkan: pembeli berikutnya bisa beli di tempat lain
                k.execute("UPDATE pesanan SET pembeli_id=NULL, harga=NULL WHERE tgl=? AND user_id=? AND pembeli_id=? AND ditagih=0",
                          (tgl, u, uid))
            if orang is None:
                k.execute("DELETE FROM klaim WHERE tgl=? AND user_id=?", (tgl, uid))
                if k.execute("SELECT 1 FROM hari WHERE tgl=? AND buka=1", (tgl,)).fetchone():
                    self._bagi_ulang(k, tgl, uid)
            self._isi_yang_menunggu(k, tgl)
            self._buang_kosong(k, tgl, uid)
        return milik

    def atur_cara(self, tgl: str, uid: int, cara: str) -> bool:
        return self._ubah("UPDATE pembeli SET cara=? WHERE tgl=? AND user_id=?", cara, tgl, uid)

    # ---------- jadwal ----------
    def hari_terbuka(self) -> list[dict]:
        return [dict(b) for b in self.kon.execute("SELECT * FROM hari WHERE buka=1 ORDER BY tgl")]

    def rekap_tertunda(self) -> list[str]:
        return [b[0] for b in self.kon.execute(
            "SELECT tgl FROM hari WHERE buka=0 AND rekap_terkirim=0 ORDER BY tgl")]

    def kartu_tertunda(self) -> list[tuple[str, int]]:
        return [(b[0], b[1]) for b in self.kon.execute(
            "SELECT tgl, user_id FROM pembeli b WHERE kartu_message_id IS NULL AND EXISTS("
            "SELECT 1 FROM pesanan p WHERE p.tgl=b.tgl AND p.pembeli_id=b.user_id AND p.ditagih=1) ORDER BY tgl")]

    # ---------- pesanan ----------
    def pesanan_hari(self, tgl: str, pembeli: int | None = None) -> list[dict]:
        """Semua pesanan hari itu, atau hanya yang dipegang satu pembeli."""
        return [_pesanan(b) for b in self.kon.execute(
            PESANAN + "WHERE p.tgl=?1 AND (?2 IS NULL OR p.pembeli_id=?2) ORDER BY p.id", (tgl, pembeli))]

    def pesanan_orang(self, tgl: str, uid: int) -> list[dict]:
        """Semua pesanan satu orang hari itu, satu per tempat."""
        return [_pesanan(b) for b in self.kon.execute(PESANAN + "WHERE p.tgl=? AND p.user_id=? ORDER BY p.id", (tgl, uid))]

    def pesanan(self, tgl: str, uid: int) -> dict | None:
        """Pesanan pertamanya saja. Yang butuh semuanya memakai pesanan_orang()."""
        return next(iter(self.pesanan_orang(tgl, uid)), None)

    def pesanan_terakhir(self, tgl: str, uid: int) -> list[dict]:
        """Semua pesanan orang ini di hari terakhir dia nitip, sebelum tgl."""
        b = self._satu("SELECT MAX(tgl) AS tgl FROM pesanan WHERE user_id=? AND tgl<?", uid, tgl)
        return self.pesanan_orang(b["tgl"], uid) if b["tgl"] else []

    def giliran(self, sejak: str) -> list[dict]:
        """
        [{user_id, nama, beli, nitip}] dalam hari, yang paling jarang beli duluan. Beli = membelikan orang lain.
        Hari yang titipannya masih buka belum dihitung.
        """
        return [dict(b) for b in self.kon.execute("""
            WITH x AS (SELECT p.* FROM pesanan p JOIN hari h USING(tgl)
                       WHERE p.tgl>=? AND h.buka=0 AND p.pembeli_id IS NOT NULL AND p.pembeli_id!=p.user_id),
                 y AS (SELECT DISTINCT pembeli_id AS user_id, tgl, 1 AS beli FROM x UNION ALL SELECT DISTINCT user_id, tgl, 0 FROM x)
            SELECT user_id, COALESCE(o.nama,'?') AS nama, SUM(beli) AS beli, SUM(1-beli) AS nitip
            FROM y LEFT JOIN orang o USING(user_id) GROUP BY user_id ORDER BY beli, nitip DESC, nama""", (sejak,))]

    def simpan_pesanan(self, tgl: str, uid: int, isi: dict | list[dict], waktu: str, sisakan: tuple | list = ()) -> bool:
        """
        Simpan pesanan, satu isi per tempat. Pesanan lamanya di tempat lain diganti, kecuali yang ada di `sisakan`.
        False kalau titipan sudah ditutup.
        """
        semua = isi if isinstance(isi, list) else [isi]
        with self.transaksi() as k:
            if not k.execute("SELECT 1 FROM hari WHERE tgl=? AND buka=1", (tgl,)).fetchone():
                return False
            lama = {p["menu"]: p for p in self.pesanan_orang(tgl, uid)}
            buang = [m for m in lama if m not in sisakan and m not in [x["menu"] for x in semua]]
            for baru in [x["menu"] for x in semua if x["menu"] not in lama][:len(buang)]:  # ganti tempat: urutannya di daftar tetap
                k.execute("UPDATE pesanan SET menu=? WHERE tgl=? AND user_id=? AND menu=?", (baru, tgl, uid, buang.pop(0)))
            for menu in buang:
                k.execute("DELETE FROM pesanan WHERE tgl=? AND user_id=? AND menu=?", (tgl, uid, menu))
            for isi in semua:
                k.execute("""INSERT INTO pesanan(tgl,user_id,menu,item,detail,resto,catatan,waktu)
                VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(tgl,user_id,menu) DO UPDATE SET item=excluded.item, detail=excluded.detail,
                resto=excluded.resto, catatan=excluded.catatan, waktu=excluded.waktu, pembeli_id=NULL, harga=NULL""",
                          (tgl, uid, isi["menu"], json.dumps(isi.get("item") or [], ensure_ascii=False),
                           isi.get("detail", ""), isi.get("resto", ""), isi.get("catatan", ""), waktu))
            for isi in semua:  # setelah semuanya tersimpan, supaya isi lamanya tidak ikut dihitung ke batas belanja
                self._pasang_pembeli(k, tgl, uid, isi["menu"], lama.get(isi["menu"]))
            self._isi_yang_menunggu(k, tgl)
        return True

    def _pasang_pembeli(self, k, tgl: str, uid: int, menu: str, lama: dict | None):
        """Pesanan yang baru disimpan. Tetap di pembeli lamanya kalau tidak jadi lebih mahal, atau masih muat."""
        p = next(p for p in self.pesanan_orang(tgl, uid) if p["menu"] == menu)
        pemegang = lama and lama["pembeli_id"]
        baru = pemegang if pemegang and (nilai(p) <= nilai(lama) or self._muat(p, pemegang)) else self._cari_pembeli(k, p)
        k.execute("UPDATE pesanan SET pembeli_id=? WHERE id=?", (baru, p["id"]))

    def ubah_jumlah(self, tgl: str, uid: int, jumlah: dict[tuple[str, str], int]) -> bool:
        """{(tempat, nama menu): porsi}. Yang sudah tidak dipesan dilewati. False kalau titipan sudah ditutup."""
        with self.transaksi() as k:
            if not k.execute("SELECT 1 FROM hari WHERE tgl=? AND buka=1", (tgl,)).fetchone():
                return False
            for p in self.pesanan_orang(tgl, uid):
                baru = [{**x, "qty": jumlah.get((p["menu"], x["nama"]), x["qty"])} for x in p["item"]]
                if baru != p["item"]:
                    k.execute("UPDATE pesanan SET item=?, harga=NULL, pembeli_id=NULL WHERE id=?", (json.dumps(baru, ensure_ascii=False), p["id"]))
                    self._pasang_pembeli(k, tgl, uid, p["menu"], p)
            self._isi_yang_menunggu(k, tgl)
        return True

    def hapus_pesanan(self, tgl: str, uid: int, menu: str | None = None) -> bool:
        """menu=None: semua pesanannya hari itu."""
        with self.transaksi() as k:
            ada = self._ubah("DELETE FROM pesanan WHERE tgl=?1 AND user_id=?2 AND (?3 IS NULL OR menu=?3) "
                             "AND EXISTS(SELECT 1 FROM hari WHERE tgl=?1 AND buka=1)", tgl, uid, menu)
            self._isi_yang_menunggu(k, tgl)
        return ada

    def simpan_dm(self, pesanan_id: int, channel_id: int, message_id: int):
        self.kon.execute("UPDATE pesanan SET dm_channel_id=?, dm_message_id=? WHERE id=?",
                         (channel_id, message_id, pesanan_id))

    # ---------- tagihan ----------
    def isi_harga(self, tgl: str, pembeli: int, harga: dict[int, int]) -> tuple[list[int], list[int]]:
        """{id pesanan: harga} untuk titipan yang dipegang pembeli ini. Return (yang berubah, yang ditolak karena sudah dibayar)."""
        berubah, ditolak = [], []
        with self.transaksi() as k:
            for pid, nilai in harga.items():
                p = k.execute("SELECT * FROM pesanan WHERE tgl=? AND id=? AND pembeli_id=?", (tgl, pid, pembeli)).fetchone()
                if not p or p["harga"] == nilai:
                    continue
                # Pesanan pembeli sendiri dan yang gratis lunas tanpa ada uang pindah, jadi tetap boleh dibetulkan.
                if p["status"] != "belum" and p["user_id"] != pembeli and p["harga"] != 0:
                    ditolak.append(pid)
                    continue
                status = "lunas" if p["ditagih"] and (nilai == 0 or p["user_id"] == pembeli) else "belum"
                k.execute("UPDATE pesanan SET harga=?, status=? WHERE id=?", (nilai, status, pid))
                berubah.append(pid)
        return berubah, ditolak

    def kirim_tagihan(self, tgl: str, pembeli: int) -> tuple[str, list[int]]:
        """Tagih semua titipan yang dipegang pembeli ini dan belum ditagih. ('ok'|'buka'|'sudah'|'harga', [id pesanan])"""
        with self.transaksi() as k:
            if not k.execute("SELECT 1 FROM hari WHERE tgl=? AND buka=0", (tgl,)).fetchone():
                return "buka", []
            baru = k.execute("SELECT * FROM pesanan WHERE tgl=? AND pembeli_id=? AND ditagih=0 ORDER BY id", (tgl, pembeli)).fetchall()
            if not baru:
                return "sudah", []
            if any(p["harga"] is None for p in baru):
                return "harga", []
            for p in baru:
                lunas = p["harga"] == 0 or p["user_id"] == pembeli
                k.execute("UPDATE pesanan SET ditagih=1, status=? WHERE id=?", ("lunas" if lunas else "belum", p["id"]))
                if not lunas:  # dihapus setelah DM-nya dikirim, jadi yang terpotong bisa disusulkan
                    k.execute("INSERT OR IGNORE INTO tanda VALUES(?)", (f"dm:{tgl}:{pembeli}:{p['user_id']}",))
        return "ok", [p["id"] for p in baru]

    def utang(self, uid: int) -> list[dict]:
        return [_pesanan(b) for b in self.kon.execute(UTANG + "AND p.user_id=? ORDER BY p.tgl", (uid,))]

    def riwayat(self, uid: int) -> list[dict]:
        """Semua pesanan orang ini yang sudah ditagih, terbaru dulu, termasuk yang sudah lunas."""
        return [_pesanan(b) for b in self.kon.execute(PESANAN + "WHERE p.ditagih=1 AND p.user_id=? ORDER BY p.tgl DESC", (uid,))]

    def piutang(self, uid: int) -> list[dict]:
        return [_pesanan(b) for b in self.kon.execute(UTANG + "AND p.pembeli_id=? ORDER BY p.tgl, p.id", (uid,))]

    def semua_utang(self) -> list[dict]:
        return [_pesanan(b) for b in self.kon.execute(UTANG + "ORDER BY p.tgl, p.id")]

    def tandai_lunas(self, tgl: str, pembeli: int, uids: list[int]) -> list[int]:
        """Pembeli menandai lunas sendiri (mis. sudah dibayar langsung)."""
        with self.transaksi() as k:
            return [u for u in uids if k.execute(
                "UPDATE pesanan SET status='lunas' WHERE tgl=? AND user_id=? AND pembeli_id=? AND ditagih=1 AND status!='lunas'",
                (tgl, u, pembeli)).rowcount]

    def bisa_batal_lunas(self, tgl: str, pembeli: int) -> list[dict]:
        """Yang lunas karena pembelinya mengaku sudah terima uang. Yang gratis dan pesanannya sendiri tidak ikut."""
        return [_pesanan(b) for b in self.kon.execute(
            PESANAN + "WHERE p.tgl=? AND p.pembeli_id=? AND p.user_id!=p.pembeli_id AND p.ditagih=1 AND p.status='lunas' "
            "AND p.harga>0 ORDER BY p.id", (tgl, pembeli))]

    def batal_lunas(self, tgl: str, pembeli: int, uids: list[int]) -> list[dict]:
        """Salah tandai: kembali belum bayar, atau menunggu kalau buktinya masih belum diputuskan. Return yang berubah."""
        with self.transaksi() as k:
            daftar = [p for p in self.bisa_batal_lunas(tgl, pembeli) if p["user_id"] in uids]
            for p in daftar:
                k.execute("UPDATE pesanan SET status=CASE WHEN EXISTS(SELECT 1 FROM bayar b JOIN bayar_pesanan bp ON bp.bayar_id=b.id "
                          "WHERE bp.pesanan_id=?1 AND b.status='menunggu') THEN 'menunggu' ELSE 'belum' END WHERE id=?1", (p["id"],))
                k.execute("DELETE FROM tanda WHERE kunci LIKE ?", (f"terima:{tgl}:%:{p['id']}",))
        return daftar

    # ---------- pembayaran ----------
    def ajukan_bayar(self, pembayar: int, pembeli: int, tanggal: list[str] | None, cara: str, waktu: str) -> dict | None:
        """Kunci tagihan yang masih 'belum' jadi 'menunggu'. None kalau tidak ada yang bisa dibayar."""
        with self.transaksi() as k:
            baris = [b for b in k.execute(UTANG + "AND p.user_id=? AND p.pembeli_id=? AND p.status='belum'",
                                          (pembayar, pembeli)) if tanggal is None or b["tgl"] in tanggal]
            if not baris:
                return None
            total = sum(b["harga"] for b in baris)
            bid = k.execute("INSERT INTO bayar(pembayar_id,pembeli_id,cara,total,waktu) VALUES(?,?,?,?,?)",
                            (pembayar, pembeli, cara, total, waktu)).lastrowid
            for b in baris:
                k.execute("INSERT INTO bayar_pesanan VALUES(?,?)", (bid, b["id"]))
                k.execute("UPDATE pesanan SET status='menunggu' WHERE id=?", (b["id"],))
        return self.bayar(bid)

    def bayar(self, bid: int) -> dict | None:
        b = self._satu("SELECT * FROM bayar WHERE id=?", bid)
        if b:
            b["pesanan"] = [_pesanan(p) for p in self.kon.execute(
                PESANAN + "JOIN bayar_pesanan bp ON bp.pesanan_id=p.id WHERE bp.bayar_id=? ORDER BY p.tgl", (bid,))]
        return b

    def bayar_terkirim(self, bid: int):
        self.kon.execute("UPDATE bayar SET terkirim=1 WHERE id=?", (bid,))

    def bayar_menunggu(self) -> list[dict]:
        ids = [b[0] for b in self.kon.execute("SELECT id FROM bayar WHERE status='menunggu' AND terkirim=1 ORDER BY id")]
        # Yang semua tagihannya sudah ditandai lunas manual tidak perlu diputuskan lagi.
        return [b for b in map(self.bayar, ids) if any(p["status"] == "menunggu" for p in b["pesanan"])]

    def _putus(self, k, bid: int, status: str):
        k.execute("UPDATE bayar SET status=? WHERE id=?", (status, bid))
        k.execute("UPDATE pesanan SET status=? WHERE status='menunggu' AND id IN "
                  "(SELECT pesanan_id FROM bayar_pesanan WHERE bayar_id=?)",
                  ("lunas" if status == "terima" else "belum", bid))

    def putuskan_bayar(self, bid: int, pembeli: int, terima: bool) -> str:
        """'ok' | 'hilang' | 'bukan' | 'sudah'"""
        with self.transaksi() as k:
            b = k.execute("SELECT * FROM bayar WHERE id=?", (bid,)).fetchone()
            if not b:
                return "hilang"
            if b["pembeli_id"] != pembeli:
                return "bukan"
            if b["status"] != "menunggu":
                return "sudah"
            if not k.execute("SELECT 1 FROM pesanan p JOIN bayar_pesanan bp ON bp.pesanan_id=p.id "
                             "WHERE bp.bayar_id=? AND p.status='menunggu'", (bid,)).fetchone():
                k.execute("UPDATE bayar SET status='terima' WHERE id=?", (bid,))  # semuanya sudah ditandai lunas manual
                return "sudah"
            if terima:  # dicatat supaya Batalin cuma mengembalikan yang diterima di sini, bukan yang ditandai lunas manual
                k.execute("INSERT OR IGNORE INTO tanda SELECT 'terima:' || p.tgl || ':' || bp.bayar_id || ':' || p.id FROM pesanan p "
                          "JOIN bayar_pesanan bp ON bp.pesanan_id=p.id WHERE bp.bayar_id=? AND p.status='menunggu'", (bid,))
            self._putus(k, bid, "terima" if terima else "tolak")
        return "ok"

    def batal_terima(self, bid: int, pembeli: int) -> tuple[str, list[dict]]:
        """Salah klik Terima: pembayarannya menunggu diputuskan lagi. ('ok'|'bukan'|'sudah', [pesanan yang kembali])"""
        with self.transaksi() as k:
            b = self.bayar(bid)
            if b and b["pembeli_id"] != pembeli:
                return "bukan", []
            kunci = {p["id"]: f"terima:{p['tgl']}:{bid}:{p['id']}" for p in b["pesanan"]} if b and b["status"] == "terima" else {}
            daftar = [p for p in b["pesanan"] if p["status"] == "lunas" and self.ada_tanda(kunci[p["id"]])] if kunci else []
            if not daftar:
                return "sudah", []
            k.execute("UPDATE bayar SET status='menunggu' WHERE id=?", (bid,))
            for p in daftar:
                k.execute("UPDATE pesanan SET status='menunggu' WHERE id=?", (p["id"],))
                k.execute("DELETE FROM tanda WHERE kunci=?", (kunci[p["id"]],))
        return "ok", daftar

    def batalkan_bayar(self, bid: int):
        """Bukti gagal sampai ke pembeli: kembalikan tagihannya jadi belum bayar."""
        with self.transaksi() as k:
            if k.execute("SELECT 1 FROM bayar WHERE id=? AND status='menunggu'", (bid,)).fetchone():
                self._putus(k, bid, "batal")

    def bereskan_bayar_gantung(self) -> int:
        """Saat bot nyala: pembayaran yang terpotong sebelum sampai ke pembeli dikembalikan."""
        ids = [b[0] for b in self.kon.execute("SELECT id FROM bayar WHERE status='menunggu' AND terkirim=0")]
        for bid in ids:
            self.batalkan_bayar(bid)
        return len(ids)

    # ---------- libur, tanda, rekap bulanan, cadangan ----------
    def libur(self) -> dict[str, str]:
        return {b["tgl"]: b["ket"] for b in self.kon.execute("SELECT * FROM libur ORDER BY tgl")}

    def tambah_libur(self, tgl: str, ket: str):
        self.kon.execute("INSERT OR REPLACE INTO libur VALUES(?,?)", (tgl, ket))

    def hapus_libur(self, tgl: str) -> bool:
        return self._ubah("DELETE FROM libur WHERE tgl=?", tgl)

    def panel(self) -> dict[int, int]:
        """{channel: pesan standby}"""
        return {b["channel_id"]: b["message_id"] for b in self.kon.execute("SELECT * FROM panel")}

    def simpan_panel(self, channel_id: int, message_id: int):
        self.kon.execute("INSERT OR REPLACE INTO panel VALUES(?,?)", (channel_id, message_id))

    def hapus_panel(self, channel_id: int):
        self.kon.execute("DELETE FROM panel WHERE channel_id=?", (channel_id,))

    def ada_tanda(self, kunci: str) -> bool:
        return self._satu("SELECT 1 AS x FROM tanda WHERE kunci=?", kunci) is not None

    def daftar_tanda(self, awalan: str) -> list[list[str]]:
        """'dm:' -> [['2026-12-23', '3', '1'], ...], isi tanda yang berawalan itu."""
        return [b[0].removeprefix(awalan).split(":") for b in self.kon.execute(
            "SELECT kunci FROM tanda WHERE substr(kunci,1,?)=? ORDER BY rowid", (len(awalan), awalan))]

    def pasang_tanda(self, kunci: str) -> bool:
        """True kalau baru dipasang, False kalau sudah ada."""
        return self._ubah("INSERT OR IGNORE INTO tanda VALUES(?)", kunci)

    def hapus_tanda(self, kunci: str):
        self.kon.execute("DELETE FROM tanda WHERE kunci=?", (kunci,))

    def rekap_bulan(self, bulan: str) -> dict:
        """bulan = '2026-12'"""
        baris = [dict(b) for b in self.kon.execute(
            "SELECT menu, harga, status, tgl, ditagih, pembeli_id FROM pesanan WHERE substr(tgl,1,7)=?", (bulan,))]
        return {"baris": baris, "hari": len({b["tgl"] for b in baris})}

    def cadangkan(self, tujuan: Path):
        tujuan.parent.mkdir(parents=True, exist_ok=True)
        sementara = tujuan.with_suffix(".tmp")
        sementara.unlink(missing_ok=True)
        salinan = sqlite3.connect(sementara)
        try:
            self.kon.backup(salinan)
        finally:
            salinan.close()
        sementara.replace(tujuan)
