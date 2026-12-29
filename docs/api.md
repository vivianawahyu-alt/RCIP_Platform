# Dokumentasi API RCIP v1

_Dibangkitkan otomatis (`python -m app.api_docs`) dari kode. Spesifikasi lengkap: [openapi.json](openapi.json); Swagger interaktif saat aplikasi berjalan: http://localhost:8000/docs._

## Konvensi

- Base path `/api/v1`; semua endpoint kecuali `/auth/login` dan `/health` memerlukan `Authorization: Bearer <JWT>`.
- Respons sukses: `{success, message, data, timestamp}`.
- Error (RFC 7807 + field lama): `{success:false, error_code, message, type, title, status, code, detail, instance, correlation_id, offending}`.
- Kirim `X-Correlation-Id` (UUID) untuk menelusuri permintaan; server mengembalikannya di header respons dan mencatatnya di audit.
- Otorisasi ditegakkan di server per peran (matriks FRD §4.2); UI hanya cermin.

## Kode error penting

| Kode | Arti |
|---|---|
| `SOD_VIOLATION` | Checker sama dengan maker / penyunting terakhir / pemilik tindakan |
| `AI_DRAFT_BLOCKED` | Draf AI belum divalidasi tidak boleh dipetakan/ditautkan |
| `APPLICABILITY_NOT_APPROVED` | Ekstraksi butuh keputusan keberlakuan yang disetujui |
| `LOW_CONFIDENCE_REVIEW_REQUIRED` | Draf berkeyakinan rendah wajib dikonfirmasi telah ditinjau |
| `EVIDENCE_REQUIRED` / `CLOSURE_EVIDENCE_REQUIRED` | Butuh bukti berstatus ACCEPTED |
| `EVIDENCE_IMMUTABLE` / `REPORT_IMMUTABLE` / `VERSION_IMMUTABLE` | Objek terkunci setelah diterima/terbit |
| `DUE_DATE_EXCEEDS_WINDOW` | Tenggat melebihi jendela remediasi severity |
| `SCAN_FAILED` | Berkas unggahan ditolak pemeriksaan keamanan |
| `TOO_MANY_ATTEMPTS` | Pembatasan laju login |
| `VALIDATION_ERROR` | Body/parameter tidak valid; lihat `offending.field` |

## applicability

| Metode | Path | Keterangan |
|---|---|---|
| GET | `/api/v1/compliance/applicability` | List Decisions |
| POST | `/api/v1/compliance/applicability` | Create Decision |
| POST | `/api/v1/compliance/applicability/suggest` | Suggest |
| POST | `/api/v1/compliance/applicability/{did}/decision` | Titik kendali #2: penyetuju ≠ pembuat keputusan (juga CHECK di DB). |
| POST | `/api/v1/compliance/applicability/{did}/escalate` | Escalate |
| POST | `/api/v1/compliance/applicability/{did}/legal-answer` | Legal Answer |
| POST | `/api/v1/compliance/applicability/{did}/reopen` | REVIEW_REQUIRED → draf baru IN_ASSESSMENT. Keputusan lama tetap catatan resmi sampai draf baru disetujui. |
| POST | `/api/v1/compliance/applicability/{did}/submit` | Submit |
| GET | `/api/v1/compliance/profiles` | List Profiles |
| PUT | `/api/v1/compliance/profiles/{pid}` | E7.1: perubahan atribut profil → keputusan APPROVED yang bersandar padanya menjadi REVIEW_REQUIRED. |

## auditor

| Metode | Path | Keterangan |
|---|---|---|
| GET | `/api/v1/compliance/auditor/ai-logs` | Inspeksi log panggilan AI, validasi skema, grounding sitasi, dan tinjauan manusia (PDF hal. 18 & 21). |
| GET | `/api/v1/compliance/auditor/completeness` | Completeness |
| GET | `/api/v1/compliance/auditor/evidence` | List Evidence |
| POST | `/api/v1/compliance/auditor/evidence/{eid}/verify` | Hitung ulang SHA-256 berkas tersimpan dan bandingkan dengan hash saat unggah. |
| GET | `/api/v1/compliance/auditor/governance-logs` | Riwayat persetujuan maker-checker & log aktivitas/akses dokumen terkini (PDF hal. 24). |
| GET | `/api/v1/compliance/auditor/overview` | Overview |
| GET | `/api/v1/compliance/auditor/reports` | Reports For Audit |
| GET | `/api/v1/compliance/auditor/trace/provision/{pv_id}` | Arah maju: pasal -> kewajiban -> persetujuan -> kontrol -> asesmen -> bukti -> temuan. |
| GET | `/api/v1/compliance/auditor/trace/report/{rid}` | Arah mundur: butir laporan -> sitasi -> versi dokumen terbit; menandai butir yang tidak lagi terresolusi. |

## compliance

| Metode | Path | Keterangan |
|---|---|---|
| GET | `/api/v1/compliance/assessments` | List Assessments |
| POST | `/api/v1/compliance/assessments/{aid}/signoff` | Titik kendali #4: pemberi sign-off ≠ asesor dan ≠ pengaju. |
| POST | `/api/v1/compliance/assessments/{aid}/submit` | Submit Assessment |
| GET | `/api/v1/compliance/controls` | List Controls |
| POST | `/api/v1/compliance/controls` | Create Control |
| GET | `/api/v1/compliance/controls/{control_id}` | Control Detail |
| POST | `/api/v1/compliance/controls/{control_id}/assessments` | Assess |
| POST | `/api/v1/compliance/controls/{control_id}/evidence` | Upload Evidence |
| POST | `/api/v1/compliance/controls/{control_id}/owner` | Set Control Owner |
| GET | `/api/v1/compliance/legal-queue` | Antrian Peninjau Hukum: semua eskalasi yang menunggu posisi hukum, dikumpulkan di satu tempat |
| GET | `/api/v1/compliance/obligations` | List Obligations |
| POST | `/api/v1/compliance/obligations/extract` | Extract |
| POST | `/api/v1/compliance/obligations/manual` | FR-AOM-004 (d) & krit. 5: Pejabat Kepatuhan menyusun kewajiban sendiri (tanpa AI), lalu kewajiban itu |
| POST | `/api/v1/compliance/obligations/{ob_id}/controls/{control_id}` | Map Control |
| POST | `/api/v1/compliance/obligations/{ob_id}/decision` | Decide |
| POST | `/api/v1/compliance/obligations/{ob_id}/escalate` | W8 (FRD Eksibit 33; TRD AOM.ESCALATED_TO_LEGAL): IN_VALIDATION → PENDING_LEGAL oleh Pejabat Kepatuhan, pertanyaan wajib. |
| POST | `/api/v1/compliance/obligations/{ob_id}/legal-answer` | W8 (FRD Eksibit 33; TRD AOM.LEGAL_POSITION_RECORDED): PENDING_LEGAL → IN_VALIDATION oleh Peninjau Hukum. |
| POST | `/api/v1/compliance/obligations/{ob_id}/reopen` | W8: REVIEW_REQUIRED → IN_VALIDATION. Opsional: arahkan sitasi ke ketentuan yang sama pada versi terbit terbaru. |
| GET | `/api/v1/compliance/obligations/{ob_id}/suggestion` | Draf saran risiko & kontrol (butir 9-10). Baca-saja: tidak menyimpan apa pun. |
| POST | `/api/v1/compliance/obligations/{ob_id}/suggestion/decision` | Mencatat keputusan manusia atas saran. Tidak membuat risiko/kontrol: nilai akhir dibaca dari rekaman |
| GET | `/api/v1/compliance/obligations/{ob_id}/suggestion/decisions` | Suggestion Decisions |
| POST | `/api/v1/compliance/obligations/{ob_id}/validate` | Validate |
| POST | `/api/v1/compliance/profiles` | Create Profile |
| GET | `/api/v1/compliance/risks` | List Risks |
| POST | `/api/v1/compliance/risks` | Create Risk |
| GET | `/api/v1/compliance/templates` | Template standar risiko & kontrol (butir 16). |

## copilot

| Metode | Path | Keterangan |
|---|---|---|
| GET | `/api/v1/copilot/interactions` | FR-COP-004: log interaksi (pertanyaan, pasal yang diambil, model, templat). review=pending → antrean tinjauan. |
| POST | `/api/v1/copilot/interactions/{iid}/request-review` | Request Review |
| POST | `/api/v1/copilot/query` | Query |
| POST | `/api/v1/copilot/reviews/{rid}/verdict` | Verdict |

## corpus

| Metode | Path | Keterangan |
|---|---|---|
| POST | `/api/v1/citations/resolve` | KONTRAK ANTAR-MODUL (dibekukan Minggu 4). |
| GET | `/api/v1/corpus/catalog` | Catalog Search |
| POST | `/api/v1/corpus/changes` | Compute |
| GET | `/api/v1/corpus/documents` | List Documents |
| POST | `/api/v1/corpus/documents` | Create Document |
| DELETE | `/api/v1/corpus/documents/{doc_id}` | Dokumen hanya dapat dihapus bila belum pernah terbit (semua versinya draf) dan tidak dirujuk relasi. |
| GET | `/api/v1/corpus/documents/{doc_id}` | Get Document |
| PATCH | `/api/v1/corpus/documents/{doc_id}` | Perbaiki judul/jenis/penerbit kapan saja; nomor regulasi hanya selama belum pernah terbit |
| GET | `/api/v1/corpus/documents/{doc_id}/as-of` | Document As Of |
| GET | `/api/v1/corpus/documents/{doc_id}/hierarchy` | Hierarchy induk-anak: relasi IMPLEMENTS terkonfirmasi (ancestors = induk, descendants = pelaksana). |
| POST | `/api/v1/corpus/documents/{doc_id}/status` | FR-RKM-010 (b): Analis menetapkan status berbeda dari usulan sistem dengan justifikasi wajib. |
| POST | `/api/v1/corpus/documents/{doc_id}/versions` | Upload Version |
| GET | `/api/v1/corpus/facets` | Catalog Facets |
| PATCH | `/api/v1/corpus/provision-versions/{pv_id}` | Correct Provision |
| POST | `/api/v1/corpus/provision-versions/{pv_id}/confirm-text` | FR-RKM-004: analis menyatakan teks hasil OCR sudah sesuai PDF aslinya (tanpa mengubah teks). |
| GET | `/api/v1/corpus/search` | Search |
| DELETE | `/api/v1/corpus/versions/{version_id}` | Hanya versi DRAF yang dapat dihapus. Versi terbit imutabel (trigger DB) → gunakan 'tarik versi'. |
| PATCH | `/api/v1/corpus/versions/{version_id}` | Perbaiki metadata effectivity versi yang masih draf; perubahan nyata wajib beralasan dan diaudit. |
| GET | `/api/v1/corpus/versions/{version_id}/file` | Berkas asli (PDF/TXT) sebuah versi, untuk dibandingkan dengan teks pasal (mis. memeriksa hasil OCR). |
| PATCH | `/api/v1/corpus/versions/{version_id}/origin-url` | Lengkapi URL asal versi lama yang belum tercatat. Sekali terisi URL http(s), URL dikunci. |
| GET | `/api/v1/corpus/versions/{version_id}/provisions` | List Provisions |
| POST | `/api/v1/corpus/versions/{version_id}/publish` | Publish |
| POST | `/api/v1/corpus/versions/{version_id}/withdraw` | FRD transisi PUBLISHED → WITHDRAWN: Analis MENGAJUKAN penarikan (alasan wajib); versi baru ditarik setelah |
| GET | `/api/v1/corpus/withdrawals` | Daftar permintaan tarik versi (bawaan semua; ?state=PENDING untuk antrian Manajer). |
| POST | `/api/v1/corpus/withdrawals/{wid}/decision` | Manajer Kepatuhan memutuskan penarikan (maker-checker: bukan pengaju). Disetujui → versi WITHDRAWN dan |

## corpus-autofetch

| Metode | Path | Keterangan |
|---|---|---|
| POST | `/api/v1/corpus/autofetch/run` | Menjalankan job pengambilan otomatis sekarang juga (job yang sama dengan jadwal harian). |
| GET | `/api/v1/corpus/autofetch/runs` | Riwayat 30 kejadian terakhir job (berjalan, dokumen masuk, ditolak validasi). |

## corpus-relationship-change

| Metode | Path | Keterangan |
|---|---|---|
| GET | `/api/v1/corpus/relationship-change-requests` | Daftar permintaan retraction/correction, terbaru dulu. |
| GET | `/api/v1/corpus/relationship-change-requests/{request_id}` | Rincian satu permintaan beserta keputusan dan relasi aslinya. |
| PATCH | `/api/v1/corpus/relationship-change-requests/{request_id}` | Analis pembuat menyunting permintaan yang belum diputuskan. |
| POST | `/api/v1/corpus/relationship-change-requests/{request_id}/approve` | Manajer menyetujui; diblokir 409 bila dampak ke status dokumen tidak dapat dibuktikan. |
| POST | `/api/v1/corpus/relationship-change-requests/{request_id}/cancel` | Analis pembuat membatalkan permintaan (alasan wajib). |
| POST | `/api/v1/corpus/relationship-change-requests/{request_id}/legal-note` | Peninjau Hukum memberi catatan hukum tanpa mengubah isi permintaan. |
| POST | `/api/v1/corpus/relationship-change-requests/{request_id}/reject` | Manajer menolak (alasan wajib); relasi asli tidak berubah. |
| POST | `/api/v1/corpus/relationship-change-requests/{request_id}/request-revision` | Peninjau Hukum meminta revisi: PROPOSED → REVISION_REQUESTED. |
| POST | `/api/v1/corpus/relationship-change-requests/{request_id}/resubmit` | Analis pembuat mengajukan ulang setelah revisi diminta. |
| POST | `/api/v1/corpus/relationships/{rid}/change-requests` | Analis mengajukan retraction/correction; header Idempotency-Key (UUID) wajib. |

## corpus-review

| Metode | Path | Keterangan |
|---|---|---|
| POST | `/api/v1/corpus/changes/{cid}/confirm-materiality` | Titik kendali #1: konfirmasi materialitas oleh Manajer Kepatuhan (≠ analis validator). |
| POST | `/api/v1/corpus/changes/{cid}/escalate` | Escalate Change |
| POST | `/api/v1/corpus/changes/{cid}/legal-answer` | Answer Change |
| POST | `/api/v1/corpus/changes/{cid}/validate` | Validate Change |
| GET | `/api/v1/corpus/changesets` | List Changesets |
| GET | `/api/v1/corpus/changesets/{cs_id}` | Get Changeset |
| GET | `/api/v1/corpus/changesets/{cs_id}/affected` | Daftar tinjau: kewajiban dan kontrol yang bersitasi ke pasal yang berubah. Baca-saja, tidak menandai apa pun. |
| GET | `/api/v1/corpus/changesets/{cs_id}/amendment-preview` | Diff per pasal untuk perbandingan lintas dokumen: instruksi "Pasal I" vs peraturan induk. |
| GET | `/api/v1/corpus/changesets/{cs_id}/results` | Get Compare Result |
| POST | `/api/v1/corpus/changesets/{cs_id}/results` | Menyimpan snapshot hasil compare. Hasil yang sama tidak disimpan dua kali. |
| POST | `/api/v1/corpus/changesets/{cs_id}/summary` | Draf ringkasan perubahan. Tidak mengubah status apa pun; isinya dicatat di jejak audit. |
| GET | `/api/v1/corpus/changesets/{cs_id}/untouched` | Pasal induk yang tidak disebut peraturan perubahan (baca-saja). |
| GET | `/api/v1/corpus/documents/{doc_id}/labels` | List Labels |
| POST | `/api/v1/corpus/documents/{doc_id}/labels` | Add Label |
| POST | `/api/v1/corpus/documents/{doc_id}/labels/suggest` | Suggest |
| GET | `/api/v1/corpus/documents/{doc_id}/relationship-candidates` | Saran usulan relasi dari teks dokumen. Baca-saja; pengajuan tetap lewat POST /relationships. |
| POST | `/api/v1/corpus/labels/{lid}/confirm` | Confirm Label |
| POST | `/api/v1/corpus/labels/{lid}/remove` | Remove Label |
| GET | `/api/v1/corpus/relationships` | List Relationships |
| POST | `/api/v1/corpus/relationships` | Propose Relationship |
| DELETE | `/api/v1/corpus/relationships/{rid}` | Relasi regulasi: D = Analis. Hanya usulan (PROPOSED); relasi CONFIRMED sudah mengubah status dokumen → tidak boleh hilang. |
| PATCH | `/api/v1/corpus/relationships/{rid}` | Relasi regulasi: hanya Analis yang menyunting, selama masih diajukan atau sedang direvisi. |
| POST | `/api/v1/corpus/relationships/{rid}/confirm` | Konfirmasi relasi mengubah status dokumen. |
| POST | `/api/v1/corpus/relationships/{rid}/legal-note` | Peninjau Hukum memberi catatan hukum tanpa mengubah relasi; Manajer tetap boleh memutuskan. |
| POST | `/api/v1/corpus/relationships/{rid}/reject` | Manajer menolak usulan relasi (alasan wajib); status dokumen tidak berubah. Pengusul tidak boleh memutuskan. |
| POST | `/api/v1/corpus/relationships/{rid}/request-revision` | Peninjau Hukum minta revisi (catatan wajib): PROPOSED → REVISION_REQUESTED. Manajer menunggu revisi Analis. |
| POST | `/api/v1/corpus/relationships/{rid}/resubmit` | Analis merevisi lalu mengajukan ulang: REVISION_REQUESTED → PROPOSED (kembali menunggu Manajer). |
| GET | `/api/v1/corpus/taxonomy/overview` | Vocabulary terkendali, aturan klasifikasi, dan daftar label lintas dokumen. |
| POST | `/api/v1/corpus/taxonomy/rules` | Create Rule |
| POST | `/api/v1/corpus/taxonomy/rules/{rid}` | Update Rule |

## corpus-sources

| Metode | Path | Keterangan |
|---|---|---|
| GET | `/api/v1/corpus/sources` | List Sources |
| POST | `/api/v1/corpus/sources` | Create Source |
| POST | `/api/v1/corpus/sources/{sid}/approve` | Decide Source |
| POST | `/api/v1/corpus/sources/{sid}/status` | Tangguhkan / aktifkan kembali / pensiunkan. RETIRED memerlukan hak D (hapus lunak) pada registri. |
| POST | `/api/v1/corpus/sources/{sid}/submit` | Ajukan ulang sumber yang dikembalikan (setelah diperbaiki). |

## executive

| Metode | Path | Keterangan |
|---|---|---|
| GET | `/api/v1/compliance/executive/posture` | Posture |
| GET | `/api/v1/compliance/executive/trend` | Tren bulanan dari data transaksi: temuan baru, asesmen sign-off, asesmen sign-off EFFECTIVE, dan |

## findings

| Metode | Path | Keterangan |
|---|---|---|
| POST | `/api/v1/compliance/actions/{aid}/cancel` | Cancel Action |
| POST | `/api/v1/compliance/actions/{aid}/complete` | BR-EVR-005-2: tindakan tidak dapat selesai tanpa bukti penutupan berstatus ACCEPTED. |
| POST | `/api/v1/compliance/actions/{aid}/evidence` | Upload Action Evidence |
| POST | `/api/v1/compliance/actions/{aid}/extend` | BR-EVR-005-3: perpanjangan tidak menimpa tanggal asli; riwayat dipertahankan. |
| POST | `/api/v1/compliance/actions/{aid}/start` | Start Action |
| GET | `/api/v1/compliance/evidence/{eid}/analysis` | Butir 15: saran untuk peninjau. Baca saja; keputusan tetap lewat /review. |
| GET | `/api/v1/compliance/evidence/{eid}/download` | Download Evidence |
| POST | `/api/v1/compliance/evidence/{eid}/review` | FR-EVR-003: penerimaan/penolakan wajib rasional; bukti ACCEPTED menjadi imutabel. |
| GET | `/api/v1/compliance/findings` | List Findings |
| POST | `/api/v1/compliance/findings` | FR-EVR-004: temuan manual wajib tertaut ke kewajiban, memiliki severity dan pemilik. |
| GET | `/api/v1/compliance/findings/{fid}` | Finding Detail |
| POST | `/api/v1/compliance/findings/{fid}/accept-risk` | Accept Risk |
| POST | `/api/v1/compliance/findings/{fid}/close` | FR-EVR-006: validator ≠ pemilik tindakan mana pun, ≠ pemunculan temuan, ≠ pengaju penutupan. |
| POST | `/api/v1/compliance/findings/{fid}/remediation` | Create Action |
| POST | `/api/v1/compliance/findings/{fid}/reopen` | Reopen |
| POST | `/api/v1/compliance/findings/{fid}/submit-closure` | Submit Closure |
| POST | `/api/v1/compliance/gaps/scan` | Scan |

## lain

| Metode | Path | Keterangan |
|---|---|---|
| GET | `/health` | Health |

## owner

| Metode | Path | Keterangan |
|---|---|---|
| POST | `/api/v1/compliance/owner/controls/{cid}/self-assessment` | Submit Self Assessment |
| POST | `/api/v1/compliance/owner/findings/{fid}/plan` | Save Plan |
| GET | `/api/v1/compliance/owner/workspace` | Workspace |

## platform

| Metode | Path | Keterangan |
|---|---|---|
| GET | `/api/v1/admin/jobs` | Admin Jobs |
| POST | `/api/v1/admin/jobs/outbox/run` | Memicu worker terjadwal; tidak memproses job di dalam request HTTP. |
| GET | `/api/v1/admin/users` | Admin List Users |
| POST | `/api/v1/admin/users` | Admin Create User |
| DELETE | `/api/v1/admin/users/{uid}` | D (soft): menonaktifkan akun, melepaskan assignment aktif, dan mempertahankan seluruh rekam historis. |
| PATCH | `/api/v1/admin/users/{uid}` | Admin Update User |
| GET | `/api/v1/audit` | Audit Log |
| GET | `/api/v1/audit/export` | Audit Export |
| POST | `/api/v1/auth/login` | Pembatasan laju: percobaan gagal per (akun, IP) per 60 detik (auth.max_failed_logins_per_minute). |
| GET | `/api/v1/auth/me` | Me |
| GET | `/api/v1/config` | List Config |
| PUT | `/api/v1/config/{key}` | Update Config |
| GET | `/api/v1/metrics` | Metrics |
| GET | `/api/v1/users` | Direktori ringkas (id, username, peran) untuk pemilih pemilik/penanggung jawab di formulir. |

## reporting

| Metode | Path | Keterangan |
|---|---|---|
| GET | `/api/v1/compliance/dashboard` | Dashboard |
| GET | `/api/v1/compliance/reports` | List Reports |
| POST | `/api/v1/compliance/reports` | FR-DBR-006: Pejabat Kepatuhan membangkitkan draf; gagal bila ada angka/sitasi yang tak dapat ditelusuri. |
| GET | `/api/v1/compliance/reports/{rid}` | Get Report |
| POST | `/api/v1/compliance/reports/{rid}/decision` | DRR-10: penerbit harus berbeda dari pembangkit laporan. |
| POST | `/api/v1/compliance/reports/{rid}/regenerate` | Regenerate Report |
| POST | `/api/v1/compliance/reports/{rid}/submit` | Submit Report |
| POST | `/api/v1/compliance/reports/{rid}/withdraw` | Withdraw Report |
| GET | `/api/v1/compliance/trace/obligations/{ob_id}` | Rantai: pasal → versi → dokumen → kewajiban → persetujuan → kontrol → asesmen → bukti → temuan → remediasi. |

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
