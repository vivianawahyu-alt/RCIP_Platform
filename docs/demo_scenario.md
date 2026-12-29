# Skenario Demonstrasi Akhir (Gate G6)

Durasi ±20 menit. Persiapan: database demo dari `python -m seed.generate --seed 42` (lihat `synthetic_data.md`), API + frontend berjalan, satu jendela browser per akun atau gunakan tombol Keluar. Password tiap akun = nama pengguna + `123` (mis. `analyst123`, `manager123`).

**Pesan utama:** setiap angka dan setiap kewajiban dapat ditelusuri mundur sampai pasal pada versi peraturan yang melahirkannya — dan tidak ada satu orang pun yang dapat menyetujui pekerjaannya sendiri.

| # | Akun | Langkah | Yang ditunjukkan |
|---|---|---|---|
| 1 | `executive` | Beranda | Postur kepatuhan, draf AI tidak dihitung, temuan kritis & gap material bersitasi pasal, tren bulanan |
| 2 | `analyst` | Pusat Regulasi → Korpus | 30 dokumen (OJK/BI/JDIH), label taksonomi, relasi pencabutan POJK S-12/2024 → S-09/2016 |
| 3 | `analyst` | Perubahan → SEOJK S-29/2022 v1→v2 | Diff per kata (uji penetrasi 1→2 kali), indikasi material ≠ keputusan; validasi materialitas + alasan |
| 3a | `legal` | Antrian hukum → **Buka** perubahan yang dieskalasi analis → isi posisi hukum + pilih pasal sitasi → **Kirim** | Posisi hukum wajib bersitasi dan berversi (tabel `legal_position`); Peninjau Hukum tidak dapat memvalidasi atau menyetujui |
| 3b | `analyst` → `legal` → `analyst` | Korpus → Relasi dokumen → **Usulkan relasi** (mis. SUPERSEDES) → legal **Minta revisi** → analis **Ajukan ulang** | Alur revisi relasi; dokumen yang dicabut/digantikan hanya boleh diberi REFERS_TO |
| 4 | `manager` | Perubahan → konfirmasi; Relasi → Setujui | **Titik kendali 1**; status dokumen target relasi berubah otomatis; permukaan dampak dicatat; lihat juga POJK 11 (24→12 jam) yang sudah dikonfirmasi |
| 5 | `officer` | Kepatuhan → Keberlakuan → Susun | Saran aturan + kode alasan untuk PBI S-22/2020; keputusan manusia "Berlaku" (izin PJP) berbeda dari saran; sitasi pasal |
| 6 | `manager` | Keberlakuan → Setujui | **Titik kendali 2**; coba setujui sebagai penyusun → ditolak |
| 7 | `officer` | Korpus → Ekstrak Pasal 15 → Kewajiban | Draf AI, "Mengapa AI mengusulkan ini?" (frasa disorot, model, grounding), keyakinan rendah wajib dikonfirmasi |
| 8 | `manager` | Kewajiban → Setujui | **Titik kendali 3** |
| 9 | `officer` | Kewajiban → tab Perlu ditinjau | Kewajiban dari pasal yang berubah material; buka kembali & arahkan sitasi ke versi baru |
| 10 | `owner` → `officer` | Kontrol saya → Risiko & kontrol | Pemilik mengunggah bukti dan mengisi self-assessment; Pejabat menerima bukti dengan rasional (bukti jadi imutabel); asesmen desain vs operasional → temuan otomatis |
| 11 | `manager` | Asesmen & sign-off | **Titik kendali 4** |
| 12 | `owner` → `officer` → `owner` | Temuan & Remediasi | Tindakan, perpanjangan (tanggal asli tetap), bukti penutupan, ajukan penutupan |
| 13 | `manager` | Temuan → validasi | **Titik kendali 5**; tunjukkan temuan yang tindakannya dimiliki manajer → `SOD_VIOLATION`; risiko diterima ≠ terselesaikan |
| 14 | `officer` → `manager` | Laporan | Draf 10 bagian (kutipan pasal verbatim, penafian berisi angka korpus) → **titik kendali 6** → laporan lama otomatis Digantikan |
| 15 | `auditor` | Ruang auditor | Telusuri laporan → pasal sumber dan pasal → temuan; **Verifikasi hash** bukti; **Jalankan pemeriksaan** kelengkapan jejak audit; log AI; ekspor CSV tersamarkan; auditor tidak punya tombol aksi |
| 16 | semua | Tanya regulasi | Pertanyaan bersumber (bersitasi) vs "tarif pajak penghasilan" → INSUFFICIENT_BASIS |
| 17 | `admin` | Administrasi | Ubah SLA reviu dengan justifikasi → muncul di jejak audit; coba beri `auditor` peran Pejabat Kepatuhan → ditolak `SOD_ROLE_CONFLICT`; tidak ada saklar untuk mematikan audit/SoD |

## Bukti pendukung yang disiapkan
- `pytest -q` hijau (tunjukkan jumlah test), `python -m seed.validate` → semua invarian terpenuhi.
- `docs/ai_evaluation_report.md` — hasil evaluasi AI terhadap target.
- Rencana cadangan: bila jaringan/LLM tidak tersedia, seluruh demo berjalan dengan `rule-based-v2` dan copilot retrieval-only.

## Pertanyaan yang mungkin diajukan penguji
| Pertanyaan | Jawaban singkat & bukti |
|---|---|
| Bagaimana jika AI salah? | Draf tidak pernah resmi tanpa validator & penyetuju bernama; grounding menolak frasa karangan (laporan evaluasi §2) |
| Bisakah admin mengubah data lama? | Trigger DB menolak perubahan rekaman terbit/diterima; audit append-only |
| Mengapa skor rendah? | Skor hanya menghitung kontrol yang asesmen terakhirnya *bersign-off* efektif; draf & "belum terbukti" tidak dihitung (DRR-04) |
| Data dari mana? | Sintetis dan reproducible (`--seed 42`), tidak ada data pribadi/klien |

## Skenario G7.2: cabut dan koreksi relasi (RA → LR → CM)

Belum ada halaman UI untuk permintaan ini, jadi dijalankan lewat Swagger (`/docs`). Kontrak lengkap: [api.md](api.md).

### Persiapan (database demo terpisah, bukan database utama)

API yang dijalankan biasa menerapkan migrasi ke database di `.env`. Jalankan API demo dengan database lain (PowerShell, Postgres sudah menyala):

```powershell
docker compose stop api worker
docker compose exec postgres sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" createdb -U "$POSTGRES_USER" rcip_demo_g72'
docker compose run --rm --no-deps -p 8000:8000 -e CORPUS_SYNC_AUTO=false --entrypoint sh api -c 'export DATABASE_URL="${DATABASE_URL%/*}/rcip_demo_g72"; alembic upgrade head && python -m seed.run && uvicorn app.main:app --host 0.0.0.0 --port 8000'
```

`CORPUS_SYNC_AUTO=false` mencegah dokumen demo terekspor ke `data/korpus`. Akun: `analyst`, `legal`, `manager`, `auditor`, `admin`; password = nama akun + `123`. Ganti akun di Swagger dengan `POST /api/v1/auth/login`, lalu **Authorize** memakai `access_token`.

Buat dua pasang dokumen (T1 ← S1, T2 ← S2), masing-masing dengan nomor yang belum dipakai:

1. `analyst`: `POST /api/v1/corpus/documents` `{"canonical_number": "901/POJK.03/2026", "title_id": "Target 1"}` (ulangi dengan 902, 903, 904 untuk S1, T2, S2).
2. `analyst`: `POST /api/v1/corpus/documents/{id}/versions`, berkas TXT berisi `Pasal 1` dan satu kalimat yang berbeda tiap berkas; `effective_date` = hari ini, `origin_url` = `https://www.ojk.go.id/id/regulasi/uji`, `retrieved_at` = hari ini.
3. `analyst`: `POST /api/v1/corpus/versions/{version_id}/publish`, lalu ambil `provision_version_id` dari `GET .../provisions`.
4. `analyst`: `POST /api/v1/corpus/relationships` `{"source_document_id": S, "target_document_id": T, "relation_type": "AMENDS", "citing_provision_version_id": <pasal S>}`.
5. `manager`: `POST /api/v1/corpus/relationships/{rid}/confirm`. Status T menjadi `AMENDED`. Sebut hasilnya R1 dan R2.

Path pada tabel berikut berawalan `/api/v1/corpus`; `{id}` = permintaan.

### A. Pencabutan R1 dengan revisi (disetujui)

| # | Akun | Langkah | Hasil yang diharapkan |
|---|---|---|---|
| A1 | `analyst` | `POST /relationships/{R1}/change-requests`, header `Idempotency-Key: 11111111-1111-4111-8111-111111111111`, body `{"request_type":"RETRACTION","reason":"Relasi salah dokumen"}` | 200, `PROPOSED` |
| A2 | `analyst` | Kirim ulang A1 persis sama | `id` yang sama, tidak ada permintaan ganda |
| A3 | `legal` | `.../{id}/legal-note` `{"note":"Periksa pasal penutup"}` | tetap `PROPOSED` |
| A4 | `legal` | `.../{id}/request-revision` `{"note":"Lengkapi alasan"}` | `REVISION_REQUESTED` |
| A5 | `manager` | `.../{id}/approve` | 409 `REVISION_PENDING` |
| A6 | `analyst` | `.../{id}/resubmit` `{"reason":"Pasal penutup tidak mengubah T1"}` | `PROPOSED` |
| A7 | `analyst` | `.../{id}/approve` | 403 `FORBIDDEN` (RBAC) |
| A8 | `manager` | `.../{id}/approve` | `APPROVED`; relasi `RETRACTED` |
| A9 | `analyst` | `GET /documents/{T1}` | status kembali `IN_FORCE` |

### B. Maker-checker dan penolakan pada R2

| # | Akun | Langkah | Hasil yang diharapkan |
|---|---|---|---|
| B1 | `admin` | `POST /api/v1/admin/users` `{"username":"ra_cm","email":"ra_cm@demo.local","password":"DemoG72-pass123","roles":["REGULATORY_ANALYST","COMPLIANCE_MANAGER"],"justification":"Demo maker-checker"}` | akun dua peran dibuat |
| B2 | `ra_cm` | Ajukan `RETRACTION` atas R2 (Idempotency-Key baru) | `PROPOSED` |
| B3 | `ra_cm` | `.../{id}/approve` | 403 `SOD_VIOLATION` |
| B4 | `manager` | `.../{id}/reject` `{"reason":"R2 benar, hanya jenisnya yang keliru"}` | `REJECTED`; R2 tetap `CONFIRMED`, T2 tetap `AMENDED` |

### C. Koreksi R2 (disetujui)

| # | Akun | Langkah | Hasil yang diharapkan |
|---|---|---|---|
| C1 | `analyst` | Ajukan atas R2 dengan key baru: `{"request_type":"CORRECTION","reason":"Seharusnya pencabutan","proposed_values":{"relation_type":"REVOKES"}}` | `PROPOSED` |
| C2 | `manager` | `.../{id}/approve` | R2 `SUPERSEDED_BY_CORRECTION`, `result_relationship_id` terisi |
| C3 | `analyst` | `GET /documents/{T2}` | status `REVOKED` |

### D. Jejak audit (`auditor`)

1. `GET /api/v1/audit?object_type=relationship_change_request&object_id={id A}`: `PROPOSED`, `LEGAL_NOTE`, `REVISION_REQUESTED`, `RESUBMITTED`, `APPROVED` (semua berawalan `RELATIONSHIP_CHANGE_`), masing-masing sekali.
2. `GET /api/v1/audit?object_type=document&object_id={T1}`: ada `DOCUMENT_STATUS_CHANGED` menuju `IN_FORCE`.
3. `GET /api/v1/compliance/auditor/governance-logs`: approval titik kendali 7 untuk A (`APPROVED`), B (`REJECTED`), dan C (`APPROVED`); pemutusnya `manager`.

Setelah demo: hentikan API demo (Ctrl+C), lalu `docker compose start api worker` (ingat: start `api` menjalankan `alembic upgrade head` pada database utama; jangan lakukan sebelum migrasi 024 disetujui).
