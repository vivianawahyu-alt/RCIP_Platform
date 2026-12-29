# Evaluasi compare pada peraturan asli (butir 12 dan 13)

Diperbarui 29 Desember 2026, kode `eea0d30`.

## Hasil

| Dokumen | Yang diukur | Hasil | Perlu diperiksa | Status acuan |
|---|---|---|---|---|
| POJK 20/2024 | Jenis perubahan per butir | 6/6 | belum dicatat | Dicocokkan dengan teks Pasal I hasil ekstraksi |
| POJK 23/2025 | Jenis perubahan per pasal | 59/59 | 22 butir | Belum diverifikasi manusia |
| POJK 25/2025 | Jenis perubahan per pasal | 1/1 | 0 | Belum diverifikasi manusia |
| POJK 29/2025 (uji pertama, data baru) | Jenis perubahan per pasal | 37/37 pasal ditemukan, 3 instruksi palsu (Pasal 141, 173, dan 157 ganda) dari 40 | 6 butir | Disusun sebelum aplikasi membaca; belum diverifikasi manusia |
| POJK 35/2025 | Perubahan bersarang | 2 terbaca | 45 butir | Tidak ada acuan |

Instruksi palsu pada POJK 29/2025 berasal dari rujukan "Pasal N" yang terpotong baris, yang juga memotong teks pasal
sebelumnya. Sudah diperbaiki sesudah uji pertama, sehingga hasil ulang dokumen ini bukan lagi uji pada data baru.

## Cara mengulang

- `python -m scripts.eval_pdf`: PDF di folder `uji_pdf`, acuan di `tests/ai/acuan_pdf.yaml`.
- `python -m scripts.eval_documents`: hasil compare di database, acuan di `tests/ai/dokumen_asli.yaml`.

## Batasan

- Yang diukur adalah jenis perubahan (diubah, ditambah, dihapus, tetap), bukan ketepatan teks baru kata per kata.
- Acuan POJK 23/2025 dan 25/2025 disusun AI dari teks resmi, sehingga belum menjadi bukti independen.
- Parser diperbaiki setelah melihat kegagalan pada POJK 23/2025 dan 25/2025. Angka untuk keduanya adalah hasil pada data
  pengembangan, bukan pada data baru.
- Perubahan bersarang belum didukung; hanya ditandai untuk diperiksa.
- Judul, Bagian, Paragraf, Penjelasan, dan Lampiran tidak dibandingkan per pasal.
- Jumlah dokumen masih jauh di bawah target tim 30-50.

## Langkah berikutnya

Tambah beberapa POJK perubahan yang belum pernah dipakai memperbaiki parser, susun acuannya sebelum menjalankan
aplikasi, lalu laporkan angkanya apa adanya.
