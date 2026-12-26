"""
Memindahkan menu dari Siggy ke bot ini. Tanpa --tulis, hanya menampilkan hasilnya.

  python impor_menu.py food-menus.json --tulis
  python impor_menu.py naspad.txt --nama Naspad --tulis

.json = file data/food-menus.json dari server Siggy.
.txt  = teks yang disalin dari kotak menu Siggy di Discord:
          # Lauk
          Rendang 18k
          ? Sambal [ayam, lele]: Dipisah, Dicampur
"""

import argparse
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

from harga import baca_harga, rupiah
from pengaturan import FOLDER, baca_katalog, baca_menu, baca_pilihan

# nama di Siggy -> nama di menu.txt
SAMA = {"Naspad": "Nasi Padang"}
BAWAAN = ("Naspad", "Ayam Geprek")  # tempat milik server Kyou; yang lain hanya ikut kalau --semua


def baca_teks(teks: str) -> dict:
    isi, pilihan, kategori, salah = [], [], None, []
    for baris in filter(None, map(str.strip, teks.splitlines())):
        if baris.startswith("#"):
            kategori = baris[1:].strip()
        elif baris.startswith("?"):
            m = re.fullmatch(r"\?\s*([^:\[]+?)\s*(?:\[([^\]]*)\]\s*)?:\s*(.+)", baris)
            if not m:
                salah.append(baris)
                continue
            pilihan.append({"name": m[1], "choices": m[3].split(","), "only": (m[2] or "").split(",")})
        else:
            m = re.fullmatch(r"(.*?\S)\s+((?:rp\.?\s*)?\d[\d.,]*\s*(?:k|rb|ribu)?)", baris, re.I)
            harga = baca_harga(m[2]) if m else None
            if harga is None:
                salah.append(baris)
            else:
                isi.append({"name": m[1], "price": harga, "category": kategori})
    if salah:
        raise SystemExit("Baris ini tidak terbaca, belum ada yang disimpan:\n  " + "\n  ".join(salah))
    return {"items": isi, "options": pilihan}


def ubah(menu: dict, tempat: str) -> tuple[dict, list]:
    """Bentuk Siggy -> (isi katalog.json, isi pilihan.json) untuk satu tempat."""
    kelompok, sudah = {}, set()
    for x in menu.get("items") or []:
        nama, harga = " ".join(str(x.get("name") or "").split()), x.get("price")
        if not nama or type(harga) is not int or harga < 0:
            raise SystemExit(f"{tempat}: nama atau harga tidak valid: {x}")
        if nama.lower() in sudah:
            raise SystemExit(f"{tempat}: ada nama dobel: {nama}")
        sudah.add(nama.lower())
        kelompok.setdefault(str(x.get("category") or "Menu").replace("|", "/"), []).append([nama, harga])
    if not kelompok:
        raise SystemExit(f"{tempat}: menunya kosong")
    rapi = lambda daftar: [t for t in (str(d).replace(";", ",").strip() for d in daftar or []) if t]
    pilihan = [{"nama": str(o["name"]).replace(";", ",").strip(), "pilihan": rapi(o["choices"]), "hanya": rapi(o.get("only"))}
               for o in menu.get("options") or []]
    return kelompok, pilihan


def tulis_json(berkas: Path, isi: dict):
    sementara = berkas.with_suffix(".baru")
    teks = json.dumps(isi, ensure_ascii=False, indent=2)
    # satu lauk satu baris, supaya gampang diedit tangan
    teks = re.sub(r'\[\s+("(?:[^"\\]|\\.)*"),\s+(\d+)\s+\]', r"[\1, \2]", teks)
    sementara.write_text(teks + "\n", encoding="utf-8")
    sementara.replace(berkas)


def main(argumen=None, folder: Path = FOLDER):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("berkas", type=Path)
    p.add_argument("--nama", help="nama tempat, wajib untuk .txt")
    p.add_argument("--semua", action="store_true", help="ambil semua tempat di .json, bukan hanya " + " dan ".join(BAWAAN))
    p.add_argument("--tulis", action="store_true", help="simpan hasilnya")
    a = p.parse_args(argumen)
    teks = a.berkas.read_text(encoding="utf-8-sig")
    if a.berkas.suffix.lower() == ".json":
        sumber = json.loads(teks)
        if not a.semua:
            pilih = (a.nama,) if a.nama else BAWAAN
            kurang = [n for n in pilih if n not in sumber]
            if kurang:
                raise SystemExit(f"Tidak ada di file: {', '.join(kurang)}. Yang ada: {', '.join(sumber)}")
            sumber = {n: sumber[n] for n in pilih}
    elif a.nama:
        sumber = {a.nama: baca_teks(teks)}
    else:
        raise SystemExit("Untuk .txt, tambahkan --nama, misalnya --nama Naspad")

    f_katalog, f_pilihan, f_menu = folder / "katalog.json", folder / "pilihan.json", folder / "menu.txt"
    lama = baca_katalog(f_katalog)
    katalog = json.loads(f_katalog.read_text(encoding="utf-8"))
    pilihan = baca_pilihan(f_pilihan)
    ada, baru = {n for _, n in baca_menu(f_menu)}, []
    for tempat, menu in sumber.items():
        nama = SAMA.get(tempat, tempat)[:60]
        kelompok, opsi = ubah(menu, tempat)
        dulu = {n: h for d in lama.get(nama, {}).values() for n, h in d}
        kini = {n: h for d in kelompok.values() for n, h in d}
        print(f"\n{nama}: {len(kini)} menu, {len(opsi)} pilihan")
        for n in kini:
            if n not in dulu:
                print(f"  + {n} {rupiah(kini[n])}")
            elif dulu[n] != kini[n]:
                print(f"  ~ {n} {rupiah(dulu[n])} -> {rupiah(kini[n])}")
        for n in dulu.keys() - kini.keys():
            print(f"  - {n} {rupiah(dulu[n])}")
        katalog[nama] = kelompok
        pilihan.pop(nama, None)
        if opsi:
            pilihan[nama] = opsi
        if nama not in ada:
            baru.append(nama)
    if len(ada) + len(baru) > 22:
        raise SystemExit("menu.txt jadi lebih dari 22 menu. Hapus yang tidak dipakai dulu.")
    if not a.tulis:
        print("\nBelum disimpan. Kalau sudah benar, ulangi dengan --tulis")
        return
    cadangan = folder / "data" / "cadangan" / f"menu-{datetime.now():%Y%m%d-%H%M%S}"
    cadangan.mkdir(parents=True)
    for f in (f_katalog, f_pilihan, f_menu):
        if f.exists():
            shutil.copy2(f, cadangan)
    tulis_json(f_katalog, katalog)
    tulis_json(f_pilihan, pilihan)
    if baru:
        isi = f_menu.read_text(encoding="utf-8").rstrip("\n")
        f_menu.write_text(isi + "".join(f"\n🍽️ {n}" for n in baru) + "\n", encoding="utf-8")
    print(f"\nTersimpan. File lama ada di {cadangan}. Restart bot supaya menu baru kepakai.")


if __name__ == "__main__":
    main()
