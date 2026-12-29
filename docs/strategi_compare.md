# Strategi compare otomatis (butir 2 dan 3)

Status: DITERAPKAN (keputusan Anggota 1). Algoritma diff dan parser milik Anggota 2 tidak diubah.

## Pasangan dan pemicu

| Pemicu | Versi dasar | Versi pembanding |
|---|---|---|
| Versi baru dokumen yang sama terbit | versi terbit sebelumnya | versi baru |
| Relasi AMENDS, REVOKES, PARTIALLY_REVOKES, atau SUPERSEDES dikonfirmasi | versi terbit terbaru dokumen target | versi terbit terbaru dokumen sumber |
| Versi terbit pada dokumen sumber atau target relasi terkonfirmasi | sama, dievaluasi ulang dengan versi terbaru | |

- Relasi belum dikonfirmasi, ditolak, serta REFERS_TO dan IMPLEMENTS tidak memicu compare.
- Satu pasangan versi hanya punya satu ChangeSet lintas dokumen.
- Jejak: `CHANGESET_CREATED` dan `CHANGESET_LINKED` menyimpan `relationship_id`. `trigger_type` =
  `RELATIONSHIP_<jenis>` dari relasi pertama; AMENDS menggantikan label jenis lain.
- Karena pasal penetap wajib dari versi terbit, dalam alur API compare hanya tertunda bila target belum terbit.

## Keterbatasan (perlu Anggota 2)

- REVOKES dan SUPERSEDES mendaftar semua pasal induk; PARTIALLY_REVOKES memakai `affected_provisions`. Status selalu
  NEEDS_REVIEW. Teks pengganti pada SUPERSEDES tidak dipasangkan pasal demi pasal.
- Induk yang diubah berkali-kali dibandingkan dengan teks induk, bukan teks konsolidasi.
- Hasil compare tidak disimpan otomatis: `POST /corpus/changesets/{id}/results`.
