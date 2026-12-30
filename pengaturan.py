"""Semua pengaturan dari .env, menu.txt, katalog.json, dan libur.txt."""

import json
import os
import re
from dataclasses import dataclass, field
from datetime import date, time
from pathlib import Path
from zoneinfo import ZoneInfo

FOLDER = Path(__file__).resolve().parent
HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September",
         "Oktober", "November", "Desember"]


def tanggal_cantik(tgl: str) -> str:
    d = date.fromisoformat(tgl)
    return f"{HARI[d.weekday()]}, {d.day} {BULAN[d.month - 1][:3]}"


def _teks(nama: str, bawaan: str = "") -> str:
    return os.getenv(nama, bawaan).strip()


def _ya(nama: str, bawaan: str) -> bool:
    return _teks(nama, bawaan).lower() in ("1", "true", "ya", "yes")


def _angka(nama: str, bawaan: str = "0") -> int:
    nilai = _teks(nama, bawaan) or bawaan
    if not nilai.isdigit():
        raise SystemExit(f"{nama} di .env harus angka, sekarang isinya: {nilai}")
    return int(nilai)


def _jam(nama: str, bawaan: str) -> time:
    nilai = _teks(nama, bawaan) or bawaan
    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", nilai)
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        raise SystemExit(f"{nama} di .env harus seperti 09:00, sekarang isinya: {nilai}")
    return time(int(m[1]), int(m[2]))


def baris_menu(baris: str) -> tuple[str, str] | None:
    """Satu baris menu.txt -> (emoji, nama). Baris tanpa emoji tetap diterima. None untuk komentar dan baris kosong."""
    baris = baris.strip()
    if not baris or baris.startswith("#"):
        return None
    depan, _, sisa = baris.partition(" ")
    emoji, nama = (depan, sisa.strip()) if sisa.strip() and not any(c.isalnum() for c in depan) else ("🍽️", baris)
    return emoji, nama[:60]


def baca_menu(berkas: Path) -> list[tuple[str, str]]:
    """menu.txt -> [(emoji, nama)]"""
    hasil, sudah = [], set()
    for baris in berkas.read_text(encoding="utf-8").splitlines():
        emoji, nama = baris_menu(baris) or ("", "")
        if nama and nama not in sudah and nama != "Lain-lain":
            sudah.add(nama)
            hasil.append((emoji, nama))
    if not hasil:
        raise SystemExit("menu.txt kosong. Isi minimal satu menu.")
    return hasil[:22]


def baca_katalog(berkas: Path) -> dict[str, dict[str, list]]:
    try:
        isi = json.loads(berkas.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SystemExit(f"katalog.json tidak bisa dibaca: {e}") from None
    katalog = {m: v for m, v in isi.items() if not m.startswith("_")}
    for menu, kelompok in katalog.items():
        nama = [n for daftar in kelompok.values() for n, _ in daftar]
        dobel = {n for n in nama if nama.count(n) > 1}
        if dobel:
            raise SystemExit(f"katalog.json: di menu {menu} ada nama dobel: {', '.join(sorted(dobel))}")
        if any(not isinstance(h, int) or h < 0 for daftar in kelompok.values() for _, h in daftar):
            raise SystemExit(f"katalog.json: harga di menu {menu} harus angka bulat")
    return katalog


def baca_pilihan(berkas: Path) -> dict[str, list]:
    """pilihan.json -> {menu: [{"nama": "Sambal", "pilihan": ["Dipisah", "Dicampur"], "hanya": ["ayam"]}]}. Boleh tidak ada."""
    if not berkas.exists():
        return {}
    try:
        isi = {m: v for m, v in json.loads(berkas.read_text(encoding="utf-8")).items() if not m.startswith("_")}
        for menu, daftar in isi.items():
            for p in daftar:
                if not isinstance(p["nama"], str) or len(p["pilihan"]) < 2 or not isinstance(p.get("hanya", []), list):
                    raise ValueError(f"pilihan di menu {menu} tidak lengkap")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise SystemExit(f"pilihan.json tidak bisa dibaca: {e}") from None
    return isi


def baca_libur(berkas: Path) -> dict[str, str]:
    """libur.txt -> {"2026-12-25": "Natal"}"""
    hasil = {}
    if berkas.exists():
        for baris in berkas.read_text(encoding="utf-8").splitlines():
            baris = baris.strip()
            if not baris or baris.startswith("#"):
                continue
            tgl, _, ket = baris.partition(" ")
            try:
                hasil[date.fromisoformat(tgl).isoformat()] = ket.strip() or "Libur"
            except ValueError:
                raise SystemExit(f"libur.txt: tanggal tidak valid: {baris}") from None
    return hasil


@dataclass
class Pengaturan:
    token: str = ""
    guild_id: int = 0
    admin_id: int = 0
    channel_nitip: str = "general"
    channel_rekap: str = "titipan-masuk"
    channel_tagihan: str = ""  # kosong = sama dengan channel_rekap
    ping_here: bool = True
    zona: ZoneInfo = field(default_factory=lambda: ZoneInfo("Asia/Jakarta"))
    jam_buka: time = time(9, 0)
    jam_tutup: time = time(11, 40)
    jam_makan: time = time(12, 0)
    jam_pengingat: time = time(16, 0)
    libur_weekend: bool = True
    mode_tes: bool = False  # true = ada perintah /tes-ulang
    web_host: str = "0.0.0.0"
    web_port: int = 8080
    web_url: str = ""
    folder_data: Path = FOLDER / "data"
    folder_desain: Path = FOLDER / "desain"
    folder_menu: Path = FOLDER  # menu.txt, katalog.json, pilihan.json: tempat /menu menyimpan
    menu: list = field(default_factory=lambda: baca_menu(FOLDER / "menu.txt"))
    katalog: dict = field(default_factory=lambda: baca_katalog(FOLDER / "katalog.json"))
    pilihan: dict = field(default_factory=lambda: baca_pilihan(FOLDER / "pilihan.json"))
    libur: dict = field(default_factory=lambda: baca_libur(FOLDER / "libur.txt"))

    @classmethod
    def dari_env(cls) -> "Pengaturan":
        p = cls(
            token=_teks("DISCORD_TOKEN"),
            guild_id=_angka("GUILD_ID"),
            admin_id=_angka("ADMIN_ID"),
            channel_nitip=_teks("NITIP_CHANNEL", "general").strip("<#>"),  # nama, #nama, ID, atau <#ID>
            channel_rekap=_teks("TITIPAN_CHANNEL", "titipan-masuk").strip("<#>"),
            channel_tagihan=_teks("TAGIHAN_CHANNEL", "").strip("<#>"),
            ping_here=_ya("PING_HERE", "true"),
            zona=ZoneInfo(_teks("TIMEZONE", "Asia/Jakarta")),
            jam_buka=_jam("JAM_BUKA", "09:00"),
            jam_tutup=_jam("JAM_TUTUP", "11:40"),
            jam_makan=_jam("JAM_MAKAN", "12:00"),
            jam_pengingat=_jam("JAM_PENGINGAT", "16:00"),
            libur_weekend=_ya("LIBUR_WEEKEND", "true"),
            mode_tes=_ya("MODE_TES", "false"),
            web_host=_teks("WEB_HOST", "0.0.0.0"),
            web_port=_angka("WEB_PORT", "8080"),
            web_url=_teks("WEB_URL").rstrip("/"),
        )
        if p.jam_buka >= p.jam_tutup:
            raise SystemExit("JAM_BUKA harus lebih awal dari JAM_TUTUP di .env")
        return p
