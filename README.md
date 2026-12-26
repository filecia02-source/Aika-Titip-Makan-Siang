# Bot Titip Makan Siang

Mengurus titipan makan siang di Discord dari awal sampai lunas:
pesan → beli → isi harga asli → tagih → bayar → konfirmasi.

- Beberapa orang bisa berangkat beli di hari yang sama. Tagihan masing-masing terpisah.
- Bayar lewat transfer, QRIS, atau tunai. Lunas hanya kalau yang punya tagihan sudah klik **Terima**.
- Pesan dari tombol Discord, atau dari halaman web di HP.

**Status: masih dibuat dan dites.** Lihat [preview semua fitur](#preview-fitur).

## Menyalakan di PC

Butuh Windows dan Python 3.11 ke atas.

1. Salin `.env.example` jadi `.env`. Di [Discord Developer Portal](https://discord.com/developers/applications), buka aplikasinya → **Bot** → **Reset Token**. Tempel ke `DISCORD_TOKEN` di `.env`. Jangan dibagikan ke siapa pun.
2. **OAuth2 → URL Generator**: centang `bot` dan `applications.commands`, lalu izin **View Channels, Send Messages, Embed Links, Attach Files, Read Message History, Mention Everyone**. Buka link-nya untuk mengundang bot.
3. Buat channel `#tes-nitip` di server. Bawaannya bot dalam mode tes: semua pesan masuk ke sana, tanpa `@here`.
4. Klik dua kali `jalankan.bat`.

Tagihan (invoice) semua pembeli masuk ke `TAGIHAN_CHANNEL`. Kalau kosong, ikut `TITIPAN_CHANNEL`.

### Pindah ke server lain

1. Undang bot ke server itu, dan pastikan bot boleh melihat dan mengirim pesan (termasuk Embed Links) di channel-channelnya.
2. Ubah di `.env`: `GUILD_ID` (ID server), `NITIP_CHANNEL`, `TITIPAN_CHANNEL`, `TAGIHAN_CHANNEL`. Ubah `MODE_TES=false`. Kode tidak perlu diubah.
3. Matikan bot, ganti nama folder `data` jadi `data-tes` supaya tagihan percobaan tidak ikut. Rekening dan QRIS perlu diisi lagi.
4. Jalankan `jalankan.bat`. Tidak boleh ada tulisan "tidak ketemu" atau "izin bot kurang".

Sudah cocok? Ubah di `.env`: `NITIP_CHANNEL=general`, `TITIPAN_CHANNEL=titipan-masuk`, `PING_HERE=true`, lalu jalankan ulang.

Bot hanya hidup selama jendelanya terbuka, dan web-nya hanya bisa dibuka dari Wi-Fi yang sama. Kalau Windows Firewall bertanya, pilih **Allow** untuk Private network.

## Preview fitur

Gambar Discord di bawah digambar ulang dari isi pesan bot yang sebenarnya, jadi tampilannya bisa sedikit berbeda dari aplikasi Discord. Semua nama, rekening, QRIS, dan bukti transfer adalah contoh.

### 1. Pesan harian

Muncul otomatis jam 09:00. Titipan dikelompokkan per menu. Klik **Pesen** di sebuah menu untuk ikut memesan menu itu.

Gambar paling atas diambil dari `desain/header.png`.

![Pesan harian](docs/gambar/01-pesan-harian.png)

### 2. Nitip lewat Discord

Klik **Nitip / Ubah**. Pilih menu, isi pesanan, dan batal nitip semuanya ada di satu popup. Link **Buka menu lengkap** membuka halaman web.

![Nitip lewat Discord](docs/gambar/02-nitip.png)

Selain pesan harian, ada satu pesan standby di channel nitip. Tombolnya selalu berlaku untuk hari ini. Setelah titipan ditutup, pesan ini pindah ke bawah rekap supaya tidak tenggelam. Kalau terhapus, bot memasangnya lagi waktu dinyalakan.

![Pesan standby](docs/gambar/15-pesan-standby.png)

### 3. Jadi yang beli

Klik **Aku yang beli**, lalu pilih menunya. Pembeli lain bisa mengambil sisanya.

![Jadi yang beli](docs/gambar/03-aku-yang-beli.png)

### 4. Rekap dan daftar belanja

Titipan tutup jam 11:40. Tiap pembeli dapat rekap di channel dan daftar belanja di DM.

![Rekap dan daftar belanja](docs/gambar/04-rekap-dan-daftar-belanja.png)

### 5. Lepas titipan ke pembeli lain

Titipan yang dilepas diumumkan, lalu bisa diambil pembeli lain.

![Lepas titipan ke pembeli lain](docs/gambar/05-lepas-titipan.png)

### 6. Isi harga asli

Pembeli mengisi harga setelah belanja dan mengecek totalnya sebelum tagihan dikirim.

![Isi harga asli](docs/gambar/06-isi-harga.png)

### 7. Invoice

Semua invoice masuk ke satu channel. Kiri: masih ada yang belum bayar. Kanan: lunas semua.

![Invoice](docs/gambar/07-invoice.png)

### 8. Bukti transfer sampai lunas

Klik **Sudah transfer** di DM tagihan atau di channel invoice, lalu upload screenshotnya. Bot meneruskannya ke pembeli yang bersangkutan, dan statusnya jadi lunas setelah pembeli klik **Terima**. Utang ke beberapa orang dibayar satu per satu, lewat tagihannya masing-masing atau `/bayar`.

![Bukti transfer sampai lunas](docs/gambar/08-bukti-dan-konfirmasi.png)

### 9. Rekening dan QRIS

Cukup diisi sekali, lalu ikut di semua tagihan.

![Rekening dan QRIS](docs/gambar/09-rekening-qris.png)

### 10. Bayar semua tagihan dan siapa yang belum bayar

Ketik `/bayar` atau klik **Tagihanku**. Tagihan beberapa hari ke orang yang sama bisa dibayar dengan satu bukti transfer.

![Bayar semua tagihan dan siapa yang belum bayar](docs/gambar/10-tagihanku.png)

### 11. Pengingat Jumat dan rekap bulanan

Dikirim otomatis tiap Jumat 16:00 dan tiap tanggal 1.

![Pengingat Jumat dan rekap bulanan](docs/gambar/11-pengingat-dan-rekap-bulanan.png)

### 12. Perintah admin

`/libur` untuk menandai hari libur. `/tes-ulang` hanya ada di mode tes.

![Perintah admin](docs/gambar/12-perintah-admin.png)

### 13. Halaman web

Pilih tempat, pilih lauk, lalu simpan. Bisa diubah, dibatalkan, atau disamakan dengan pesanan teman (**Samain**). Setelah ditagih, halaman yang sama menampilkan rekening, QRIS, dan riwayat.

Di HP: pilih menu, pilih lauk, lalu nota.

![Halaman web di HP](docs/gambar/13-web-hp.png)

Di laptop:

![Halaman web di laptop](docs/gambar/14-web-laptop.png)

## Alur satu hari

| Jam | Yang terjadi |
|---|---|
| 09:00 | Pesan titipan muncul. Klik **Nitip / Ubah** untuk memesan, **Aku yang beli** untuk jadi pembeli |
| 11:40 | Titipan ditutup. Rekap masuk channel, daftar belanja masuk DM tiap pembeli |
| Setelah beli | Pembeli klik **Isi harga**, cek totalnya, lalu **Kirim tagihan** |
| Bayar | Klik **Sudah transfer** lalu upload screenshotnya, atau klik **Bayar tunai** |
| Konfirmasi | Pembeli klik **Terima** atau **Tolak** di DM |

### Lebih dari satu pembeli

Setelah klik **Aku yang beli**, tiap pembeli memilih mau beliin menu apa saja (boleh beberapa), atau **semua yang tidak diambil orang lain**. Titipan yang masuk belakangan otomatis ikut ke pembeli menunya.

- Tiap pembeli punya daftar belanja, harga, rekening/QRIS, dan kartu tagihan sendiri.
- Mau membagi satu menu ke dua orang? Setelah titipan tutup, pembeli pertama klik **Lepas titipan** dan pilih orangnya, lalu pembeli kedua klik **Aku yang beli** untuk mengambilnya.
- Titipan yang belum ada pembelinya diumumkan di channel rekap waktu tutup.
- Kalau seorang pembeli tidak bisa dihubungi, admin bisa klik **Lepas titipan** miliknya.

Harga bisa ditulis `29000`, `29.000`, `29k`, atau `gratis`. Harga masih bisa diubah setelah ditagih, selama orangnya belum bayar.

Status: ⏳ belum bayar · 🔎 menunggu konfirmasi · ✅ lunas

## Perintah

| Perintah | Fungsi |
|---|---|
| `/rekap [tanggal]` | Titipan satu hari |
| `/bayar` | Semua tagihanmu yang belum dibayar, dengan tombol bayar per orang. Beberapa hari ke orang yang sama bisa dibayar sekaligus |
| `/utang` | Seperti `/bayar`, plus siapa yang belum bayar ke kamu |
| `/rekening` | Isi, ganti, atau hapus rekening |
| `/qris [gambar]` | Pasang, lihat, atau hapus QRIS. Gambarnya ikut di tagihan |
| `/ingatkan` | DM semua yang belum bayar ke kamu (sekali sehari) |
| `/nitip-buka`, `/nitip-tutup` | (admin) Buka atau tutup titipan sekarang |
| `/libur [tanggal] [keterangan]` | (admin) Lihat, tambah, atau hapus libur |
| `/tes-ulang` | (admin, hanya mode tes) Ulangi hari ini dari kosong, atau coba pengingat dan rekap bulanan sekarang |

Admin = yang punya izin **Manage Messages**.

Otomatis: pengingat utang tiap Jumat 16:00, dan rekap bulan lalu tiap tanggal 1.

### Mode tes

Dengan `MODE_TES=true` di `.env`, ada perintah `/tes-ulang`. Pilihan **Mulai hari ini dari kosong** mencadangkan data ke `data/cadangan/`, menghapus titipan dan tagihan hari itu, lalu membuka titipan baru. Rekening, QRIS, dan hari lain tetap. Pilihan pengingat mengirim DM sungguhan ke semua yang belum bayar.

## Yang bisa diubah

Restart bot setelah mengubah:

- `menu.txt`: daftar menu (maksimal 22).
- `katalog.json`: lauk dan perkiraan harga untuk web. Nama menunya harus sama dengan di `menu.txt`.
- `libur.txt`: hari libur nasional. Cuti bersama ada di bagian bawah, belum aktif.
- `.env`: jam, channel (nama atau ID), port.

Tanpa restart:

- `desain/header.png`: gambar di atas pesan harian. Ukuran yang pas 1200×420, maksimal 8 MB. Boleh juga `header.jpg`, `header.gif`, atau `header.webp`, asal hanya ada satu. Hapus filenya kalau tidak mau pakai gambar.

## Data

Semua ada di folder `data/`: `titipan.db`, log `bot.log`, dan `cadangan/` (salinan harian, 14 hari terakhir).
Kalau database rusak, bot menolak jalan supaya data tidak tertimpa. Matikan bot, hapus `titipan.db-wal` dan `titipan.db-shm`, lalu salin cadangan terbaru jadi `data/titipan.db`.

## Tes

    python -m unittest discover -s tests

Tes memakai Discord tiruan, jadi tidak butuh token.

Setelah tampilan berubah, buat ulang gambar preview (butuh Microsoft Edge):

    python docs/buat_gambar.py
