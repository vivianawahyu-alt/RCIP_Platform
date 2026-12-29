## Kontrak rinci: Relationship Change Request (G7.2)

Pencabutan (`RETRACTION`) atau koreksi (`CORRECTION`) atas relasi yang sudah `CONFIRMED`. Relasi asli tidak pernah dihapus.
Semua path di bawah berawalan `/api/v1/corpus`.

### Endpoint dan peran

| # | Metode | Path | Peran | State asal → hasil |
|---|---|---|---|---|
| 1 | POST | `/relationships/{rid}/change-requests` | Analis Regulasi | relasi `CONFIRMED` → permintaan `PROPOSED` |
| 2 | GET | `/relationship-change-requests` | Analis, Pejabat Kepatuhan, Peninjau Hukum, Manajer, Auditor | baca saja |
| 3 | GET | `/relationship-change-requests/{id}` | sama dengan #2 | baca saja |
| 4 | PATCH | `/relationship-change-requests/{id}` | Analis **pembuat** | `PROPOSED` / `REVISION_REQUESTED`, state tetap |
| 5 | POST | `/relationship-change-requests/{id}/resubmit` | Analis **pembuat** | `REVISION_REQUESTED` → `PROPOSED` |
| 6 | POST | `/relationship-change-requests/{id}/cancel` | Analis **pembuat** | `PROPOSED` / `REVISION_REQUESTED` → `CANCELLED` |
| 7 | POST | `/relationship-change-requests/{id}/legal-note` | Peninjau Hukum | `PROPOSED`, state tetap |
| 8 | POST | `/relationship-change-requests/{id}/request-revision` | Peninjau Hukum | `PROPOSED` → `REVISION_REQUESTED` |
| 9 | POST | `/relationship-change-requests/{id}/approve` | Manajer Kepatuhan | `PROPOSED` → `APPROVED` |
| 10 | POST | `/relationship-change-requests/{id}/reject` | Manajer Kepatuhan | `PROPOSED` → `REJECTED` |

Pemilik Kontrol, Eksekutif, dan Administrator Sistem tidak punya akses ke endpoint ini.

```mermaid
stateDiagram-v2
    [*] --> PROPOSED: create
    PROPOSED --> REVISION_REQUESTED: request-revision
    REVISION_REQUESTED --> PROPOSED: resubmit
    PROPOSED --> APPROVED: approve
    PROPOSED --> REJECTED: reject
    PROPOSED --> CANCELLED: cancel
    REVISION_REQUESTED --> CANCELLED: cancel
```

`APPROVED`, `REJECTED`, dan `CANCELLED` bersifat final. Satu relasi hanya boleh punya satu permintaan terbuka.

### Request

| # | Body | Catatan |
|---|---|---|
| 1 | `{"request_type", "reason", "proposed_values"?}` + header `Idempotency-Key` | `proposed_values` dilarang untuk `RETRACTION`, wajib untuk `CORRECTION` |
| 4 | `{"reason"?, "proposed_values"?}` | `proposed_values` **mengganti seluruh** nilai koreksi sebelumnya |
| 5 | body opsional, bentuk sama dengan #4 | |
| 6, 10 | `{"reason"}` | tidak boleh kosong |
| 7, 8 | `{"note"}` | tidak boleh kosong; menimpa catatan hukum sebelumnya |
| 9 | tanpa body | |

Field di luar daftar ditolak (422). `proposed_values` hanya menerima `relation_type` (`AMENDS`, `REVOKES`, `PARTIALLY_REVOKES`, `SUPERSEDES`, `REFERS_TO`, `IMPLEMENTS`), `citing_provision_version_id` (pasal terbit dari dokumen **sumber**), `note`, dan `affected_provisions` (pasal terbit dari dokumen **target**; wajib untuk `PARTIALLY_REVOKES`). Dokumen sumber dan target tidak dapat dikoreksi. Filter #2: `relationship_id`, `state`; tanpa paginasi.

Contoh koreksi:

```json
{"request_type": "CORRECTION", "reason": "Pasal penetap mencabut seluruhnya, bukan mengubah",
 "proposed_values": {"relation_type": "REVOKES"}}
```

### Response

Sukses selalu HTTP 200 dengan `{success, message, data, timestamp}`; `data` berisi satu permintaan (#2: daftar). Field: `id`, `relationship_id`, `request_type`, `state`, `reason`, `proposed_values`, `maker_id`, `maker`, `last_editor_id`, `last_editor`, `legal_note`, `legal_reviewer`, `cancel_reason`, `approval_id`, `result_relationship_id`, `created_at`, `decision` (`null` sebelum diputuskan), dan `relationship` (relasi asli beserta state terkininya). Skema lengkap ada di `openapi.json`.

### Maker-checker

- Pemutus (#9, #10) tidak boleh pembuat maupun penyunting terakhir: 403 `SOD_VIOLATION`. Berlaku juga untuk akun yang memegang peran Analis dan Manajer sekaligus.
- Akun tanpa hak memutuskan sudah ditolak lebih dulu dengan 403 `FORBIDDEN`.
- Peninjau Hukum tidak menyetujui, menolak, atau mengubah isi permintaan. Catatan hukum tidak wajib sebelum keputusan Manajer.

### Idempotency-Key

- Wajib pada #1, berupa UUID. Berlaku per pembuat.
- Kunci dan payload sama (`relationship_id`, `request_type`, `reason`, `proposed_values`): permintaan lama dikembalikan dengan state terkininya, tanpa audit baru, walau sudah diputuskan.
- Kunci sama tetapi payload berbeda: 409 `IDEMPOTENCY_CONFLICT`. Penyuntingan (#4, #5) tidak mengubah payload pembanding.
- Frontend: buat satu UUID per formulir dan pakai lagi saat mencoba ulang.

### Akibat persetujuan

- `RETRACTION`: relasi asli menjadi `RETRACTED`.
- `CORRECTION`: relasi asli menjadi `SUPERSEDED_BY_CORRECTION`; relasi baru `CONFIRMED` dibuat (`result_relationship_id`), dan changeset lintas dokumen dibuat atau ditautkan bila jenisnya pengubah status.
- Status dokumen target dihitung dari rantai provenance. Bila hasilnya tidak dapat dibuktikan: 409 `STATUS_OUTCOME_UNPROVEN`, permintaan tetap `PROPOSED`, status dan relasi tidak berubah, dan jejak `RELATIONSHIP_CHANGE_BLOCKED` disimpan. Tampilkan `message` kepada pengguna.
- Keterbatasan: changeset dari relasi yang dicabut atau digantikan **tidak** ditandai usang.

### Kode error

Selain tabel ini: 401 `UNAUTHENTICATED`, 403 `FORBIDDEN`, 422 `VALIDATION_ERROR`, 500 `INTERNAL_ERROR`.

| HTTP | Kode | Endpoint | Arti |
|---|---|---|---|
| 403 | `OUT_OF_SCOPE` | 4-6 | bukan pembuat permintaan |
| 403 | `SOD_VIOLATION` | 9, 10 | pemutus sama dengan pembuat/penyunting |
| 404 | `NOT_FOUND` | 1, 3-10 | relasi atau permintaan tidak ada |
| 409 | `INVALID_STATE` | 1, 4-10 | state permintaan atau relasi tidak mengizinkan |
| 409 | `REVISION_PENDING` | 7-10 | menunggu Analis mengajukan ulang |
| 409 | `OPEN_REQUEST_EXISTS` | 1 | relasi masih punya permintaan terbuka |
| 409 | `IDEMPOTENCY_CONFLICT` | 1 | kunci dipakai untuk payload lain |
| 409 | `STATUS_OUTCOME_UNPROVEN` | 9 | dampak status tidak dapat dibuktikan |
| 409 | `INVALID_STATUS_TRANSITION`, `RELATION_CYCLE`, `DUPLICATE_RELATION`, `VERSION_WITHDRAWN`, `VERSION_NOT_PUBLISHED` | 1, 4, 5, 9 | koreksi melanggar aturan relasi |
| 422 | `REASON_REQUIRED` | 1, 4-8, 10 | alasan atau catatan kosong |
| 422 | `BAD_REQUEST_TYPE`, `BAD_IDEMPOTENCY_KEY` | 1 | |
| 422 | `BAD_PROPOSED_VALUES`, `FIELD_NOT_CORRECTABLE`, `BAD_RELATION_TYPE` | 1, 4, 5 | bentuk nilai koreksi salah |
| 422 | `NO_CHANGES`, `CITATION_REQUIRED`, `CITATION_INVALID`, `CITATION_UNRESOLVED`, `CITATION_NOT_IN_SOURCE`, `AFFECTED_NOT_IN_TARGET`, `SCOPE_REQUIRED` | 1, 4, 5, 9 | isi koreksi tidak sah |

### Audit

Setiap tindakan yang mengubah data dicatat dalam transaksi yang sama.

| Aksi | `object_type` | `action` |
|---|---|---|
| create / patch / resubmit / cancel | `relationship_change_request` | `RELATIONSHIP_CHANGE_PROPOSED` / `_UPDATED` / `_RESUBMITTED` / `_CANCELLED` |
| catatan hukum / minta revisi | `relationship_change_request` | `RELATIONSHIP_CHANGE_LEGAL_NOTE` / `_REVISION_REQUESTED` |
| setuju / tolak / diblokir | `relationship_change_request` | `RELATIONSHIP_CHANGE_APPROVED` / `_REJECTED` / `_BLOCKED` |
| keputusan (setuju atau tolak) | `approval` | `APPROVAL_RECORDED` (titik kendali 7, append-only) |
| relasi dicabut / digantikan | `relationship` | `RELATIONSHIP_RETRACTED` / `RELATIONSHIP_SUPERSEDED_BY_CORRECTION` |
| status target berubah atau sumbernya berpindah | `document` | `DOCUMENT_STATUS_CHANGED` |

Baca lewat `GET /api/v1/audit?object_type=...&object_id=...`: Peninjau Hukum, Manajer, dan Auditor melihat semua; Analis dan Pejabat Kepatuhan hanya tindakannya sendiri. Auditor juga punya `GET /api/v1/compliance/auditor/governance-logs` untuk daftar approval.
