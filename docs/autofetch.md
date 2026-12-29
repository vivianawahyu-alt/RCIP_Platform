# Official Source Discovery & Autofetch

## Alur
1. Sumber didaftarkan (Analis/Admin) dan disetujui Manajer Kepatuhan hingga `ACTIVE`.
2. Daftar pantau `data/autofetch_watchlist.json` berisi `download_url` dan `origin_url`.
3. Keduanya harus berada di bawah awalan URL sumber ACTIVE yang sama, begitu pula setiap redirect.
4. Berkas diperiksa (PDF, maksimal 30 MB), diekstrak, lalu disimpan sebagai `SEGMENTED_DRAFT`.

## Aturan unduhan
- Hanya `https` port 443, tanpa kredensial, tanpa segmen `.`/`..`.
- Host harus domain publik; semua alamat hasil DNS harus publik; koneksi dipaku ke alamat tersebut.
- Sertifikat TLS diverifikasi terhadap nama host. Maksimal 5 redirect.
- Variabel proxy lingkungan diabaikan.

## Status dan audit
| Status | Audit | Arti |
|---|---|---|
| INGESTED | AUTOFETCH_INGESTED | Versi draf dibuat |
| NEEDS_MANUAL | AUTOFETCH_REJECTED | Metadata perlu diperiksa analis |
| SKIPPED | AUTOFETCH_SKIPPED | Sumber tidak ada, duplikat, atau bukan PDF |
| SKIPPED | AUTOFETCH_BLOCKED | Ditolak aturan keamanan |
| FAILED | AUTOFETCH_FAILED | DNS, koneksi, TLS, timeout, HTTP, penyimpanan, atau entri rusak |

## Keterbatasan
- Tidak ada penelusuran (crawling) portal; daftar pantau diisi manual.
- Daftar domain tepercaya tidak dipatok di kode; kepercayaan ditentukan persetujuan Manajer atas sumber.
- Lock hanya berlaku antarproses autofetch. Unggahan manual yang berbarengan belum ikut terkunci.
- Server dengan rantai sertifikat tidak lengkap akan ditolak.
- Jaringan yang mewajibkan proxy keluar tidak didukung.
- Ukuran dibatasi, tetapi jumlah halaman dan waktu OCR tidak.
