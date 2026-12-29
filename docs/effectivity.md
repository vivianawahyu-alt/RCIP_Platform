# Metadata & Effectivity Versi Dokumen

## Field (`corpus.document_version`, migrasi 025)
| Field | Isi |
|---|---|
| `effective_date` | Tanggal mulai berlaku (wajib). |
| `end_date` | Tanggal akhir berlaku; kosong = tidak dinyatakan. |
| `effectivity_metadata` | `effective_basis`, `effective_rule`, `effective_evidence`, `effective_date_proposed`, `staged`, `transitional`, `end_evidence`, `revocation_dates`. |

`effective_basis`, `effective_rule`, dan isi metadata lain berasal dari ekstraksi otomatis. PATCH manual hanya
mengubah field yang dikirim. Unggahan manual tidak mengisi metadata.

## Autofetch
- Tanpa `effective_date` pasti, dokumen tidak disimpan (`NEEDS_MANUAL`); tanggal usulan tidak dipakai sebagai tanggal berlaku.
- `end_date` yang lebih awal dari `effective_date` tidak disimpan dan dicatat sebagai peringatan.
- Berkas duplikat (sha256 sama) dilewati; versi yang ada tidak diubah.

## Perubahan & audit
`PATCH /api/v1/corpus/versions/{version_id}` hanya untuk versi `SEGMENTED_DRAFT` / `UNDER_CORRECTION`.
Perubahan nyata wajib menyertakan `reason` dan dicatat sebagai `VERSION_EFFECTIVITY_CHANGED`
(nilai sebelum, sesudah, alasan). Tanpa perubahan nyata tidak ada audit event.

## Penanda masa berlaku
Daftar dokumen, detail, katalog, pencarian pasal, dan tampilan per tanggal mengembalikan `end_date`,
`is_expired`, dan `expiry_label` ("Masa berlaku telah berakhir"). Penanda dihitung saat dibaca:
`end_date` < hari ini (pada hari `end_date` masih berlaku). Status resmi regulasi **tidak** berubah, dan
versi tersebut tetap muncul di pencarian. Di katalog, penanda mengikuti versi terbit yang berlaku hari ini.

## Sinkronisasi korpus
`end_date` dan `effectivity_metadata` ikut diekspor/diimpor. Berkas lama tanpa kedua kunci tidak menghapus
nilai lokal. Versi yang sudah terbit di laptop tujuan tetap imutabel, sehingga metadatanya tidak diisi ulang.
