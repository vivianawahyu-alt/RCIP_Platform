# Document Status Provenance (G7.1)

## Tujuan

G7.1 mencatat penyebab setiap transisi `corpus.document.status` sebagai data domain yang terhubung langsung dengan kondisi dokumen saat ini. Ini melengkapi `platform.audit_event`: audit mencatat aktivitas, sedangkan `corpus.document_status_history` menyimpan snapshot status sebelum/sesudah, basis, justifikasi, catatan transisi, aktor, waktu, pemicu, dan referensi domain.

## Skema

- `corpus.document_status_history` adalah tabel riwayat append-only; trigger PostgreSQL menolak UPDATE dan DELETE dengan fungsi `platform.forbid_append_only()` yang sudah tersedia.
- `corpus.document.status_provenance_id` menunjuk event yang saat ini menjadi dasar status. Kolom nullable untuk kompatibilitas data sebelum G7.1; tidak ada backfill historis.
- `previous_event_id` membentuk rantai per dokumen.
- Composite FK `(previous_event_id, document_id) -> (id, document_id)` mencegah rantai melompat ke dokumen lain.
- Composite FK `(status_provenance_id, id) -> (id, document_id)` memastikan pointer Document menunjuk event milik dokumen itu sendiri.
- FK opsional menghubungkan event dengan `corpus.relationship` dan `corpus.document_version`.
- Kolom database `metadata` dipetakan ke atribut ORM `metadata_json` karena `metadata` merupakan nama reserved pada Declarative SQLAlchemy.

## Change source dan status basis

`change_source` menyatakan pemicu perubahan, sedangkan `basis_after` tetap mengikuti kosakata `corpus.document.status_basis` yang sudah ada (`RELATIONSHIP`, `DATE`, `MANUAL_OVERRIDE`) dan boleh NULL.

| change_source | Makna | basis_after lazim |
|---|---|---|
| `RELATIONSHIP` | Konfirmasi relationship mengubah status target. | `RELATIONSHIP` |
| `DATE` | Publish atau automatic activation berdasarkan tanggal efektif. | `DATE` |
| `MANUAL_OVERRIDE` | Analis menetapkan status dengan justifikasi. | `MANUAL_OVERRIDE` |
| `WITHDRAWAL` | Seluruh versi terbit ditarik melalui workflow withdrawal. | NULL |
| `SYNC` | Sinkronisasi menerapkan fakta versi/effectivity dari sumber. | `DATE` atau NULL untuk status turunan withdrawal |
| `RESTORE` | Persetujuan retraction/correction memulihkan status dasar (G7.2 tahap 4). | `DATE` atau `MANUAL_OVERRIDE` |

## Helper dan transaksi

`app/corpus/status_provenance.py::record_document_status_change()` adalah satu-satunya helper pencatatan transisi. Helper:

1. flush perubahan pemanggil yang sudah tertunda;
2. mengunci baris Document dengan `SELECT ... FOR UPDATE` dan memuat ulang snapshot terbaru;
3. membandingkan status/basis/justifikasi/note, change source, referensi, dan metadata untuk mendeteksi no-op;
4. menyimpan event baru dengan `previous_event_id` dari pointer saat ini;
5. flush event untuk memperoleh ID, lalu memperbarui Document dan pointer;
6. flush kembali agar constraint diverifikasi sebelum caller melanjutkan.

Helper tidak melakukan `commit()` atau `rollback()`. Caller tetap mengendalikan transaksi, sehingga status, provenance, approval, dan audit dapat rollback bersama.

## Jalur yang terintegrasi

- Confirm Relationship: `RELATIONSHIP`, menyimpan `relationship_id`.
- Manual status override: `MANUAL_OVERRIDE`, menyimpan justifikasi dan transitional note.
- Withdrawal decision: `WITHDRAWAL` hanya ketika tidak ada lagi versi berstatus `PUBLISHED`; menyimpan versi dan withdrawal yang memicu.
- Publish version: `DATE`, menyimpan versi serta `effective_date`; actor berasal dari pengguna yang memublikasikan.
- Automatic activation: `DATE`, menyimpan versi efektif; actor sistem (`NULL`). Job hanya memproses dokumen `NOT_YET_IN_FORCE` dengan basis `DATE`, sehingga override manual tidak tertimpa.
- Corpus sync: `SYNC`; hanya dapat mengevaluasi ulang status yang provenance-nya membuktikan basis tanggal (`DATE` atau `SYNC` dengan `basis_after=DATE`). Status Relationship, manual override, withdrawal, event yang tidak dikenal, dan dokumen existing tanpa pointer diperlakukan fail-closed. Dokumen yang baru dibuat dalam import dapat diinisialisasi dari versi terbit dengan memperhitungkan `effective_date`.

Sync tidak menyimpulkan `IN_FORCE` hanya karena ada versi `PUBLISHED`: versi terbaru yang terbit dibandingkan dengan tanggal efektif. Fakta bahwa semua versi terbit telah ditarik dicatat sebagai `UNKNOWN` dengan `change_source=SYNC`, metadata `protected_origin=WITHDRAWAL`, dan tidak ditimpa pada import berikutnya.

## Data legacy dan pemulihan

Dokumen lama tetap memiliki `status_provenance_id = NULL`; pembacaan dokumen tidak memerlukan event. Event pertama setelah G7.1 memakai `previous_event_id = NULL` dan snapshot status yang benar-benar terlihat pada saat transisi. Migration tidak membuat sejarah palsu.

G7.1 belum menyediakan workflow pemulihan. G7.2 harus memverifikasi pointer masih menjadi dasar status, urutan perubahan, Relationship aktif lain, manual override, dan effectivity terkini. Nilai `status_before` tidak boleh dipakai sebagai perintah restore tanpa validasi tersebut. Jika bukti tidak cukup, pemulihan otomatis harus ditolak dan memerlukan rekonsiliasi manual.

## Retraction dan correction (G7.2 tahap 4)

Diputuskan `app/corpus/status_consequence.py` saat Manajer menyetujui, dalam transaksi yang sama. Tidak ada migration baru.

| Keadaan | Hasil |
|---|---|
| Jenis relasi tidak mengubah status, sebelum dan sesudah | Tidak ada perubahan |
| Koreksi tanpa mengubah jenis; relasi adalah dasar status | Status tetap; event baru menunjuk relasi hasil koreksi |
| Relasi bukan dasar status dan efeknya hilang | Tidak ada perubahan |
| Dasar status; jenis baru mengubah status | Diterapkan bila semua relasi aktif lain sejalan |
| Dasar status; efek hilang; relasi aktif lain sejalan dan urutannya tercatat | Status relasi lain; pointer pindah ke relasi itu |
| Dasar status; efek hilang; tidak ada relasi aktif lain | `RESTORE` ke keputusan manual sebelumnya, atau dihitung ulang dari tanggal berlaku |
| Status saat ini dari override manual atau penarikan | Tidak ditimpa |
| Status dari tanggal; koreksi menambah/mengganti efek | Diterapkan seperti konfirmasi relasi, bila tidak ada relasi aktif lain yang bertentangan |

Ditolak (`409 STATUS_OUTCOME_UNPROVEN`, dicatat `RELATIONSHIP_CHANGE_BLOCKED`): tanpa provenance, status tidak cocok dengan event, rantai terputus, relasi aktif lain bertentangan atau urutannya tidak terbukti, tidak ada status dasar, atau status dasar berasal dari penarikan. Bila Analis menetapkan status lewat override manual, permintaan yang sama dapat disetujui tanpa mengubah status tersebut.

## Migration

`023_document_status_provenance` mengikuti `022_relationship_maker_checker`. Migration membuat tabel history lebih dahulu, kemudian menambahkan kolom pointer dan composite FK pada Document. Migration tidak melakukan backfill, tidak mengubah state Relationship, dan tidak membuat tabel/endpoint G7.2.

## API dan integrasi frontend

Tidak ada endpoint publik baru pada G7.1. Perubahan status yang sudah ada tetap memakai kontrak API yang sama. ID event provenance tersedia pada model/database dan audit event; endpoint riwayat status dapat dipertimbangkan terpisah bila diperlukan UI/auditor.
