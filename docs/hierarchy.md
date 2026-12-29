# Hierarchy Induk-Anak Peraturan

## Definisi
Hierarchy dibaca dari `corpus.relationship` dengan `relation_type = IMPLEMENTS` dan `state = CONFIRMED`.
`source_document_id` adalah **anak** (peraturan pelaksana), `target_document_id` adalah **induk**.
Satu peraturan boleh punya beberapa induk dan beberapa anak. Tidak ada tabel atau migrasi tambahan.

Tidak termasuk hierarchy: `AMENDS`, `REVOKES`, `PARTIALLY_REVOKES`, `SUPERSEDES`, `REFERS_TO`, dan susunan
Bab/Pasal di dalam satu dokumen. Catatan: di modul amandemen, "peraturan induk" berarti peraturan yang
*diubah*; itu konsep lain.

Tingkatan jenis instrumen (mis. UU di atas POJK) tidak divalidasi otomatis; Manajer yang memastikannya saat konfirmasi.

## Pengelolaan
Lewat endpoint relasi yang sudah ada (usul, revisi, konfirmasi, koreksi, pencabutan) dengan RBAC, maker-checker,
dan audit yang sama. Pencabutan atau koreksi yang disetujui langsung tercermin di hierarchy.

## Validasi
- Dokumen sumber dan target harus ada; relasi ke diri sendiri ditolak.
- Siklus `IMPLEMENTS` di tingkat mana pun ditolak (`409 RELATION_CYCLE`) saat usul, ubah, ajukan ulang,
  konfirmasi, dan koreksi. Usulan yang masih aktif ikut diperhitungkan; saat konfirmasi hanya yang `CONFIRMED`.
- Relasi identik (pasal penetap sama) ditolak (`DUPLICATE_RELATION`). Pasal penetap berbeda tetap boleh dan
  tampil sebagai satu sisi (*edge*) dengan beberapa relasi.

## API
`GET /api/v1/corpus/documents/{doc_id}/hierarchy?max_depth=10` (1-20). RBAC: `corpus_search` R, sama dengan
detail peraturan.

Respons: `document`, `ancestors` dan `descendants` (masing-masing dengan `depth` = jarak terpendek), `edges`
(`parent_document_id`, `child_document_id`, `relationships`), dan `truncated` (masih ada tingkat di luar `max_depth`).
