# ZEN Control Center v0.4 — Full Frontend Preview

## Scope
Paket ini adalah frontend statis lokal. Fitur yang tersedia:
- Overview dengan metrik ilustratif, resource allocation, aktivitas, dan workspace summary.
- Workspace list, pencarian, filter status, dan detail workspace.
- Terminal simulasi dengan allowlist perintah display-only.
- Preview file demo, tab output, dan artifacts.
- Execution activity timeline, template catalog, security center, resources & cost, audit trail, dan settings.
- Navigasi responsif desktop/mobile.

## Batasan penting
- Semua workspace, event, metrik, resource, dan biaya adalah data demo.
- Terminal TIDAK menjalankan shell, Python, atau kode pengguna.
- Tidak ada koneksi runtime, API/control plane, scheduler, autentikasi, API key, persistence, telemetry, metering, atau billing.
- Kontrol keamanan berstatus UNKNOWN karena tidak ada sumber evidence runtime yang terhubung.
- UI tidak membuktikan isolasi, cleanup, atau enforcement resource.
- Tidak ada dependensi JavaScript eksternal. Font menggunakan system font stack; tidak memerlukan Google Fonts atau akses internet.

## Menjalankan secara lokal
Dari direktori hasil ekstrak:

```bash
python -m http.server 4173 --bind 127.0.0.1
```

Buka `http://127.0.0.1:4173`.

## Validasi
Validasi struktur dan sintaks dilakukan saat paket dibuat:
- `node --check app.js`
- Parse HTML dan pemeriksaan ID duplikat.
- Pemeriksaan referensi asset lokal.
- Pemeriksaan ZIP integrity.

Browser rendering lintas perangkat dan integrasi runtime: NOT TESTED.
