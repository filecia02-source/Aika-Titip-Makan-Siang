<p align="center"><img src="docs/gambar/banner.png" width="100%" alt="Aika, bot Discord untuk titip makan siang"></p>

<h1 align="center">Aika</h1>

<p align="center">Bot Discord untuk titip makan siang. Aika mencatat pesanan, membagi siapa yang beli, menagih, dan mengecek siapa yang sudah bayar.</p>

<p align="center"><a href="#fitur">Fitur</a> · <a href="#perintah">Perintah</a> · <a href="#halaman-web-masih-mentah">Halaman web</a> · <a href="#pasang-di-pc">Pasang di PC</a></p>

> Masih dites. Halaman web-nya [masih mentah](#halaman-web-masih-mentah).

| Jam | Yang terjadi |
|---|---|
| 09:00 | Titipan dibuka |
| 11:20 | Kalau ada titipan yang belum ada pembelinya, Aika men-tag orangnya di channel |
| 11:40 | Titipan ditutup, pembeli dapat daftar belanja |
| Setelah beli | Pembeli isi harga asli, Aika mengirim tagihan |
| Setelah bayar | Pembeli klik **Terima**, tagihan lunas |

Gambar di halaman ini dibuat dari isi pesan Aika yang asli, bukan screenshot Discord. Nama orang, rekening, QRIS, dan bukti transfernya contoh. Gambar Aika dibuat oleh @iheartlinkk.

## Fitur

### Pesan harian

Muncul jam 09:00 di hari kerja. Klik **Pesen** kalau mau ikut menu yang sudah dipesan orang.

<img src="docs/gambar/fitur-pesan-harian.png" width="736" alt="Pesan harian">

### Pesan standby

Selalu ada di channel titipan, jadi tagihan dan rekening bisa dibuka kapan saja. Setelah titipan ditutup, pesan ini pindah ke bawah rekap.

<img src="docs/gambar/fitur-pesan-standby.png" width="736" alt="Pesan standby">

### Nitip

Klik **Nitip / Ubah** dan pilih tempatnya. Popup berisi menu dan harga tempat itu langsung terbuka. Yang diketik cuma catatan, dan itu boleh kosong. Tombol **Pesen** di pesan harian langsung membuka menu tempatnya.

Kalau sudah ada yang beli, yang muncul cuma menu tempat pilihan mereka, jadi pembeli nggak perlu mampir ke tempat lain. Pembelinya ke dua tempat? Boleh pesan dari dua-duanya. Kalau catatannya beda, tulis nama tempatnya: `Bunkan: pedas; Nescafe: tanpa es`. Kalau menunya kebanyakan untuk satu popup, tempatnya dipilih satu-satu. Yang terlanjur nitip di tempat lain dikabari lewat DM.

Untuk mengubah atau membatalkan, klik **Nitip / Ubah** lagi. Tombol **Atur jumlah** muncul setelah pesananmu dicatat, maksimal 20 porsi per menu.

<img src="docs/gambar/fitur-nitip.png" width="934" alt="Nitip">

<img src="docs/gambar/fitur-nitip-pembeli.png" width="934" alt="Nitip setelah ada yang beli">

<img src="docs/gambar/fitur-jumlah-porsi.png" width="934" alt="Atur jumlah porsi">

### Kayak kemarin

Klik **Kayak kemarin** di pesan harian, pesanan terakhirmu langsung dicatat lagi. Harganya ikut yang sekarang. Menu yang sudah nggak ada, atau tempat yang nggak didatangi pembeli hari ini, dilewati dan disebut.

<img src="docs/gambar/fitur-kayak-kemarin.png" width="516" alt="Kayak kemarin">

### Aku yang beli

Pembeli memilih menu yang mau dibeliin. Yang nitip cuma bisa pesan dari tempat yang dipilih di sini, kecuali ada yang memilih **Semua yang tidak diambil orang lain**. Boleh lebih dari satu pembeli dalam sehari, tagihannya terpisah.

<img src="docs/gambar/fitur-aku-yang-beli.png" width="954" alt="Aku yang beli">

Belum ada yang beli? Aika menyebut siapa yang paling jarang beli di antara yang nitip hari itu. Urutan lengkapnya di [`/giliran`](#giliran).

### Batas belanja

Takut uangnya kurang? Pembeli klik **Batas belanja** dan isi maksimalnya, misalnya `150k`. Batasnya kepakai terus sampai diganti.

- Yang nitip duluan didahulukan. Makanan pembeli sendiri ikut dihitung.
- Yang nggak muat tetap tercatat, tapi belum ada yang beli. Orangnya dikabari, dan pembeli lain bisa ambil.
- Ada yang batal atau batasnya dinaikin? Yang tadi nggak muat otomatis masuk.
- Hitungannya dari harga di daftar menu. Pesanan yang diketik sendiri belum ada harganya, jadi belum ikut dihitung.

<img src="docs/gambar/fitur-batas-belanja.png" width="1492" alt="Batas belanja">

### Rekap dan daftar belanja

Jam 11:40 titipan ditutup. Rekap masuk channel.

<img src="docs/gambar/fitur-rekap.png" width="636" alt="Rekap">

Daftar belanja masuk DM pembeli, jumlah per lauk sudah dihitung.

<img src="docs/gambar/fitur-daftar-belanja.png" width="496" alt="Daftar belanja">

### Lepas titipan

Batal membelikan seseorang? Lepas titipannya, lalu pembeli lain bisa mengambil.

<img src="docs/gambar/fitur-lepas-titipan.png" width="974" alt="Lepas titipan">

### Isi harga

Harga ditulis `29000`, `29.000`, `29k`, atau `gratis`. Tagihan baru dikirim setelah totalnya dicek. Selama belum dibayar, harga masih bisa diubah. Kalau tagihannya belum dikirim, pembeli diingatkan lewat DM jam 13:00 dan 15:00.

<img src="docs/gambar/fitur-isi-harga.png" width="974" alt="Isi harga">

### Invoice

Satu kartu per pembeli di channel invoice. Kiri belum lunas, kanan lunas semua.

<img src="docs/gambar/fitur-invoice.png" width="954" alt="Invoice">

### Tagihan dan bukti transfer

Tagihan juga masuk DM. Klik **Sudah transfer**, lalu upload screenshotnya.

<img src="docs/gambar/fitur-tagihan.png" width="934" alt="Tagihan">

### Terima pembayaran

Buktinya dikirim ke pembeli yang bersangkutan. Tagihan lunas setelah pembeli klik **Terima**. Salah klik? Tekan **Salah klik, batalin** di pesan yang sama, lalu putuskan lagi.

<img src="docs/gambar/fitur-terima.png" width="954" alt="Terima">

### Bayar tunai dan tolak

Bayar tunai juga menunggu konfirmasi pembeli. Kalau ditolak, tagihannya kembali jadi belum bayar.

<img src="docs/gambar/fitur-tunai-dan-tolak.png" width="954" alt="Tunai dan tolak">

### Kirim bukti langsung ke DM

Screenshot boleh dikirim ke DM Aika tanpa klik tombol. Aika tanya dulu itu bayar ke siapa.

<img src="docs/gambar/fitur-bukti-lewat-dm.png" width="516" alt="Bukti lewat dm">

### Tandai lunas

Untuk pembeli yang sudah terima uangnya di luar Aika. Kalau salah pilih orang, klik **Tandai lunas** lagi, lalu **Batalin yang udah lunas**. Kalau kartunya sudah lunas semua, tombolnya **Batalin lunas**.

<img src="docs/gambar/fitur-tandai-lunas.png" width="496" alt="Tandai lunas">

### Siapa belum bayar

<img src="docs/gambar/fitur-siapa-belum-bayar.png" width="476" alt="Siapa belum bayar">

### Pengingat Jumat

Tiap Jumat jam 16:00, yang belum bayar dapat DM. Kalau Jumatnya libur, dilewati.

<img src="docs/gambar/fitur-pengingat-jumat.png" width="556" alt="Pengingat jumat">

### Rekap bulanan

Tiap tanggal 1, isinya bulan sebelumnya.

<img src="docs/gambar/fitur-rekap-bulanan.png" width="596" alt="Rekap bulanan">

## Perintah

| Semua orang | Admin |
|---|---|
| [`/bayar`](#bayar) lihat dan bayar semua tagihan | [`/nitip-buka`](#nitip-buka) buka titipan |
| [`/utang`](#utang) tagihanmu dan utang orang ke kamu | [`/nitip-tutup`](#nitip-tutup) tutup titipan |
| [`/rekening`](#rekening) isi rekening | [`/libur`](#libur) atur hari libur |
| [`/qris`](#qris) pasang QRIS | [`/menu`](#menu) ubah tempat, menu, dan harga |
| [`/rekap`](#rekap) titipan satu hari | [`/tes-ulang`](#tes-ulang) hanya di mode tes |
| [`/ingatkan`](#ingatkan) tagih yang belum bayar | |
| [`/giliran`](#giliran) siapa yang paling jarang beli | |

Admin adalah yang punya izin **Manage Messages**.

### /bayar

Semua tagihan yang belum dibayar, dikelompokkan per orang. Tagihan beberapa hari ke orang yang sama cukup satu kali transfer dan satu bukti.

<img src="docs/gambar/perintah-bayar.png" width="954" alt="/bayar">

### /utang

Seperti `/bayar`, ditambah siapa yang belum bayar ke kamu.

<img src="docs/gambar/perintah-utang.png" width="556" alt="/utang">

### /rekening

Diisi sekali, dipakai di semua tagihan. Kosongkan semua untuk menghapus.

<img src="docs/gambar/perintah-rekening.png" width="516" alt="/rekening">

### /qris

Gambarnya ikut di setiap tagihan. Ketik `/qris` tanpa gambar untuk melihat atau menghapus.

<img src="docs/gambar/perintah-qris.png" width="556" alt="/qris">

### /rekap

Tanpa tanggal berarti hari ini. Hari lain: `/rekap tanggal:2026-12-22`.

<img src="docs/gambar/perintah-rekap.png" width="636" alt="/rekap">

### /ingatkan

DM ke semua yang belum bayar ke kamu. Sekali sehari.

<img src="docs/gambar/perintah-ingatkan.png" width="954" alt="/ingatkan">

### /giliran

Dihitung per hari, dari 30 hari terakhir. Beli makanan sendiri nggak dihitung. Cuma saran, siapa aja boleh beli.

<img src="docs/gambar/perintah-giliran.png" width="556" alt="/giliran">

### /nitip-buka

Buka titipan di hari libur, atau kirim ulang pesan hari ini.

<img src="docs/gambar/perintah-nitip-buka.png" width="676" alt="/nitip-buka">

### /nitip-tutup

Tutup sebelum 11:40. Rekap langsung dikirim.

<img src="docs/gambar/perintah-nitip-tutup.png" width="596" alt="/nitip-tutup">

### /libur

Di hari libur Aika tidak membuka titipan. Ketik tanggal yang sama sekali lagi untuk membatalkannya.

<img src="docs/gambar/perintah-libur.png" width="596" alt="/libur">

### /menu

Tambah, ubah, atau hapus tempat, menu, dan harga. Satu baris satu menu, misalnya `Es teh = 5000`. Langsung kepakai tanpa restart, dan yang lama disalin dulu ke `data/cadangan`. Tempat yang masih dipakai hari ini baru bisa dihapus setelah titipan ditutup.

<img src="docs/gambar/perintah-menu.png" width="100%" alt="/menu">

### /tes-ulang

Hanya ada kalau `MODE_TES=true`. Menghapus titipan dan tagihan hari ini, setelah datanya dicadangkan. Bisa juga untuk mencoba pengingat Jumat dan rekap bulanan. Pengingatnya DM sungguhan.

<img src="docs/gambar/perintah-tes-ulang.png" width="636" alt="/tes-ulang">

## Halaman web (masih mentah)

> **Masih mentah.** Hanya bisa dibuka dari WiFi yang sama dengan PC yang menjalankan Aika, dan belum dites di HP asli. Bayarnya tetap lewat Discord.

Buka dari **Nitip / Ubah**, pilih tempat, lalu **Buka menu lengkap**, atau dari **Tagihanku** lalu **Lihat di web**. Linknya khusus untuk satu orang dan ganti tiap hari.

| Menu | Isinya |
|---|---|
| Nitip / Pesananmu | Pilih tempat, cari menu, atur jumlah, ubah atau batalkan |
| Yang nitip | Pesanan semua orang, daftar belanja yang sudah dijumlah, tombol **Samain** |
| Tagihan | Yang harus kamu bayar, rekening, QRIS, dan siapa yang belum bayar ke kamu |
| Riwayat | Pesanan yang sudah ditagih dan pengeluaran 6 bulan terakhir |

Menu utama:

<img src="docs/gambar/web-laptop.png" width="900" alt="Menu utama di laptop">

Di HP: menu utama, pilih menu, pesanan masuk:

<img src="docs/gambar/web-hp.png" width="900" alt="Menu utama, pilih menu, dan pesanan masuk di HP">

Setelah ditagih:

<img src="docs/gambar/web-tagihan.png" width="900" alt="Tagihan di laptop">

Contoh desain sebelum dipasang ada di [docs/preview-web](docs/preview-web).

## Pasang di PC

Butuh Windows dan Python 3.11 ke atas.

1. Salin `.env.example` jadi `.env`.
2. Buka [Discord Developer Portal](https://discord.com/developers/applications), pilih aplikasinya, lalu **Bot** dan **Reset Token**. Tempel token ke `DISCORD_TOKEN` di `.env`. Jangan dibagikan ke siapa pun.
3. Di **OAuth2 → URL Generator**, centang `bot` dan `applications.commands`. Izinnya: View Channels, Send Messages, Embed Links, Attach Files, Read Message History, Mention Everyone. Buka link-nya untuk mengundang bot.
4. Isi channel di `.env`: `NITIP_CHANNEL`, `TITIPAN_CHANNEL` (rekap), dan `TAGIHAN_CHANNEL` (invoice). Boleh nama atau ID.
5. Klik dua kali `jalankan.bat`.

Aika hidup selama jendelanya terbuka. Kalau crash, dia nyala lagi sendiri dalam 10 detik. Kalau Windows Firewall bertanya, pilih **Allow** untuk Private network.

### Pindah ke server lain

1. Undang bot ke server itu.
2. Ganti `GUILD_ID` dan ketiga channel di `.env`. Ubah `MODE_TES=false`.
3. Matikan bot, lalu ganti nama folder `data` jadi `data-tes` supaya tagihan percobaan tidak ikut. Rekening dan QRIS perlu diisi lagi.
4. Jalankan lagi. Pastikan tidak ada tulisan "tidak ketemu" atau "izin bot kurang".

### Yang bisa diubah

Tempat, menu, dan harga paling gampang diubah lewat [`/menu`](#menu). Kalau mengubah file ini langsung, restart Aika setelahnya:

| File | Isi |
|---|---|
| `menu.txt` | Daftar tempat, maksimal 22 |
| `katalog.json` | Lauk dan perkiraan harga. Nama tempatnya harus sama dengan `menu.txt` |
| `pilihan.json` | Pilihan tambahan di web, misalnya jenis sambal |
| `libur.txt` | Hari libur nasional |
| `.env` | Jam, channel, dan port |

Gambar pesan harian ada di `desain/header.png`, ukuran 1200×420, bisa diganti tanpa restart.

### Data

Semua ada di folder `data/`: `titipan.db`, `bot.log`, dan `cadangan/` (14 hari terakhir). Folder ini tidak ikut ke GitHub.

Kalau database rusak, Aika tidak mau menyala supaya datanya tidak tertimpa. Hapus `titipan.db-wal` dan `titipan.db-shm`, lalu salin cadangan terbaru jadi `data/titipan.db`.

## Tes

    python -m unittest discover -s tests

Tidak butuh token. Untuk membuat ulang gambar di halaman ini (butuh Microsoft Edge):

    python docs/buat_gambar.py
