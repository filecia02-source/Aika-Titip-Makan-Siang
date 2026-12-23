"""Membaca dan menulis harga rupiah seperti orang mengetiknya."""

import re

MAKS = 10_000_000  # lebih dari ini hampir pasti salah ketik


def rupiah(n: int) -> str:
    return "Rp" + f"{int(n):,}".replace(",", ".")


def baca_harga(teks: str) -> int | None:
    """
    13k, 13rb, 13 ribu -> 13000 | 10,5k -> 10500 | 10.000 -> 10000 | 15000 -> 15000 | 0, gratis -> 0
    Yang meragukan (10.5 tanpa k, 1.2.3) ditolak, karena salah tebak = salah tagih.
    """
    s = re.sub(r"\s+", "", str(teks or "").lower())
    s = re.sub(r"^rp\.?", "", s)
    if s == "gratis":
        return 0
    m = re.fullmatch(r"([0-9][0-9.,]*)(k|rb|ribu)?", s)
    if not m:
        return None
    angka, ribu = m.groups()
    if ribu:
        m = re.fullmatch(r"([0-9]+)(?:[.,]([0-9]{1,3}))?", angka)
        if not m:
            return None
        nilai = int(m[1]) * 1000 + int((m[2] or "0").ljust(3, "0"))
    elif re.search(r"[.,]", angka):
        if not re.fullmatch(r"[0-9]{1,3}([.,][0-9]{3})+", angka):
            return None
        nilai = int(re.sub(r"[.,]", "", angka))
    else:
        nilai = int(angka)
        if 0 < nilai < 100:  # "29" kemungkinan besar maksudnya 29k; jangan ditebak
            return None
    return nilai if nilai <= MAKS else None


def baca_daftar(teks: str, jumlah: int) -> tuple[dict[int, int], list[str]]:
    """
    Baca form "1. Andi (Warteg) = 29000". Return ({nomor: harga}, [baris yang bermasalah]).
    Hanya nomor di depan dan harga setelah '=' terakhir yang dipakai.
    """
    hasil: dict[int, int] = {}
    masalah: list[str] = []
    terlihat: set[int] = set()
    for baris in str(teks or "").splitlines():
        baris = baris.strip()
        if not baris:
            continue
        m = re.match(r"([0-9]{1,3})\s*[.)]", baris)
        no = int(m[1]) if m else 0
        if not 1 <= no <= jumlah or "=" not in baris:
            masalah.append(baris)
            continue
        if no in terlihat:
            hasil.pop(no, None)
            masalah.append(f"{baris}  (nomor {no} dobel)")
            continue
        terlihat.add(no)
        harga = baca_harga(baris.rsplit("=", 1)[1])
        if harga is None:
            masalah.append(baris)
        else:
            hasil[no] = harga
    return hasil, masalah
