# Klasifikasi Regulasi & Pencarian

## Taksonomi
| Dimensi | Sumber nilai |
|---|---|
| THEME, POPULATION | Nilai dari aturan aktif (dikelola Administrator Sistem) |
| OBLIGATION_CHARACTER, MATERIALITY | Daftar tetap di kode |

- Label baru dan konfirmasi hanya menerima nilai yang ada di taksonomi (`422 LABEL_NOT_IN_TAXONOMY`).
- Menambah label yang sudah ada tidak membuat duplikat; saran atau label terhapus disahkan kembali.
- Nilai aturan dirapikan spasinya dan memakai ejaan yang sudah ada (maksimal 100 karakter).

## Filter pencarian
Berlaku pada `GET /api/v1/corpus/catalog` (peraturan) dan `GET /api/v1/corpus/search` (pasal terbit).

| Parameter | Arti |
|---|---|
| `theme`, `population` | Dapat diulang. Satu dimensi = OR, antar dimensi = AND |
| `label_state` | `CONFIRMED` atau `SUGGESTED`. Tanpa parameter ini: semua label kecuali REMOVED |
| `label` | (katalog saja) nilai label dari dimensi mana pun |

Contoh: `/api/v1/corpus/catalog?theme=Tata%20kelola&population=Bank%20umum&label_state=CONFIRMED`

Nilai yang tidak dikenal menghasilkan daftar kosong, bukan galat, agar label lama tetap dapat dicari.

## Hak akses
| Tindakan | Peran |
|---|---|
| Melihat overview dan label dokumen | Semua yang punya `taxonomy:R` (bukan Pemilik Bisnis/Eksekutif) |
| Menambah dan mengonfirmasi label | Analis, Compliance Officer, Administrator |
| Menghapus label, mengelola aturan | Administrator Sistem |

## Keterbatasan
- Mengubah atau menonaktifkan aturan tidak mengubah label yang sudah menempel.
- Aturan tidak ikut disinkronkan antarlaptop.
- Katalog, detail, dan facets menampilkan label kepada semua peran `corpus_search` (perilaku lama).
