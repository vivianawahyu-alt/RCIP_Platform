# Usulan: pemilihan pasangan dokumen untuk compare otomatis (butir 2)

Status: USULAN Anggota 2, menunggu persetujuan Anggota 1. Menggambarkan perilaku kode saat ini.

| Pemicu | Versi dasar | Versi pembanding |
|---|---|---|
| Versi baru dokumen yang sama terbit | versi terbit sebelumnya | versi baru |
| Relasi AMENDS dikonfirmasi | versi terbit terakhir dokumen yang diubah | versi terbit terakhir dokumen pengubah |
| Dokumen terbit setelah relasi AMENDS dikonfirmasi | sama seperti baris AMENDS, hanya bila pasangan belum pernah dibandingkan | |

Relasi yang belum dikonfirmasi tidak memicu compare.

Perlu diputuskan:
1. Bila induk terbit versi baru, apakah dibandingkan ulang dengan peraturan pengubah? Saat ini tidak.
2. Apakah REVOKES, PARTIALLY_REVOKES, dan SUPERSEDES juga memicu compare? Saat ini tidak.
3. Bila satu induk diubah beberapa kali, apakah dasar compare harus teks konsolidasi? Saat ini teks induk.
