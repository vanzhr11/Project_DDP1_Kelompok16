# ClearSpend 💳✨

**Personal Finance Web App untuk mahasiswa** — atur uang saku, cegah boncos di akhir bulan, dan catat jajan tanpa ribet. Desain *Quiet Luxury*: tenang, rapi, berkelas.

Dibangun dengan **FastAPI · SQLite (SQLAlchemy) · Jinja2 · Tailwind CSS · Vanilla JS · Chart.js · Plotly.js · Pillow/Tesseract**.

---

## ✨ Fitur

| Fitur | Keterangan |
|---|---|
| **🎯 Limit Adaptif** | Limit harian otomatis menyesuaikan saldo & sisa hari sampai tanggal kiriman. Contoh: *"Uangmu diprediksi habis tgl 20 Des, kiriman tgl 1 Jan → kurang 12 hari. Limit harian disesuaikan dari Rp 50.000 ke Rp 30.500."* |
| **🌙 Peringatan Jam Rawan** | Jam transaksi ikut dianalisis. Belanja jam 22.00–05.00 diberi peringatan *"putuskan besok pagi"*, plus grafik pengeluaran per jam & insight jam rawan. |
| **🔐 Login Google** | Masuk dengan akun Google, setiap akun punya data sendiri. Tanpa login tetap bisa dipakai (mode tamu). |
| **Daily Budget Guard** | Kartu obsidian "Sisa Jatah Jajan Hari Ini" + progress bar. Notifikasi lembut di 80–99%, peringatan tegas saat ≥100%. |
| **4 cara input cepat** | Scan struk/QRIS (Ctrl+V / upload), preset 1-tap, input suara, Quick-Bar `Ctrl+K`. |
| **Tagihan Mendatang** | Hitung mundur H-sekian, total dana yang harus diamankan, tombol *Tandai Lunas* (otomatis tercatat sebagai pengeluaran & dibuatkan tagihan bulan depan). |
| **Rincian Bulanan** | Masuk vs keluar vs sisa, skor finansial, pos pengeluaran, tabel dengan filter (bulan/kategori/mood/jenis/cari), **Export CSV**. |
| **Peta Aliran Uang** | Sankey (Plotly) dari uang saku → pos pengeluaran, pos terboros disorot merah. Plus donut & grafik harian (Chart.js). |
| **Sebelum Checkout** | Harga barang diterjemahkan jadi "berapa hari jatah jajan", % uang saku, dan sisa saldo aman. |
| **Mood & Insight** | Tag `Butuh`, `Lapar Mata`, `Nugas di Kafe`, `Traktir/Nongkrong`, `Stres Tugas` → insight kebocoran otomatis. |
| **Mode Privasi** | Ikon mata / `Alt+P` menyamarkan semua nominal menjadi `Rp ••••••`. |

## 🧰 Kebutuhan

- **Python 3.10 atau lebih baru** (centang *Add Python to PATH* saat instal di Windows)
- Koneksi internet saat membuka halaman (untuk font, Tailwind, Chart.js, Plotly via CDN). Data tetap tersimpan lokal.
- *(Opsional)* **Tesseract OCR** untuk membaca struk sungguhan. Tanpa Tesseract, fitur scan tetap jalan memakai **mode simulasi cerdas** (menebak e-wallet dari warna screenshot & nominal dari nama file, lalu meminta konfirmasi).

## 🚀 Instalasi & Menjalankan

```bash
# 1. Masuk ke folder proyek
cd clearspend

# 2. Buat & aktifkan virtual environment
python -m venv venv
venv\Scripts\activate            # Windows (Command Prompt / PowerShell)
# source venv/bin/activate       # macOS / Linux

# 3. Install dependensi
pip install -r requirements.txt

# 4. Jalankan server
uvicorn main:app --reload
```

Buka **http://127.0.0.1:8000** → klik **Buka Dashboard**.

Saat pertama kali jalan, file `clearspend.db` dibuat otomatis dan diisi **data dummy kehidupan mahasiswa** (2 bulan terakhir + bulan ini, tagihan, preset). Ingin mulai dari nol lagi? Matikan server, hapus `clearspend.db`, jalankan ulang.

> Dokumentasi API interaktif tersedia di **http://127.0.0.1:8000/docs**.

### (Opsional) Memasang Tesseract OCR

- **Windows:** unduh installer dari <https://github.com/UB-Mannheim/tesseract/wiki>, instal ke lokasi default (`C:\Program Files\Tesseract-OCR`). Centang bahasa *Indonesian* jika ada. ClearSpend mendeteksinya otomatis.
- **macOS:** `brew install tesseract tesseract-lang`
- **Ubuntu/Debian:** `sudo apt install tesseract-ocr tesseract-ocr-ind`

## 🔐 Login Google (opsional, ±10 menit, gratis)

Tanpa langkah ini aplikasi tetap jalan dalam **mode tamu**. Untuk mengaktifkan tombol **Masuk dengan Google**:

1. Buka **https://console.cloud.google.com** → login → buat project baru, mis. `ClearSpend`.
2. Buka menu **APIs & Services → OAuth consent screen** (di tampilan baru bernama **Google Auth Platform**) → **Get started**:
   - App name: `ClearSpend`, User support email: email kamu
   - Audience: **External**
   - Contact email: email kamu → **Create**
3. Masih di menu itu, buka **Audience → Test users → Add users** → tambahkan email Google semua orang yang akan login (anggota kelompok, asdos, dosen).
4. Buka **Clients** (atau **Credentials → Create credentials → OAuth client ID**):
   - Application type: **Web application**
   - **Authorized redirect URIs** → tambahkan **dua** alamat ini:
     - `http://127.0.0.1:8000/auth/google/callback`
     - `http://localhost:8000/auth/google/callback`
   - **Create** → salin **Client ID** dan **Client secret**.
5. Di folder proyek, salin `.env.example` menjadi **`.env`**, lalu isi:
   ```
   GOOGLE_CLIENT_ID=xxxxxxxx.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=xxxxxxxx
   ```
6. Matikan server (Ctrl+C) lalu jalankan lagi `uvicorn main:app --reload`, buka **http://127.0.0.1:8000** → **Masuk dengan Google**.

Catatan:
- Data tetap tersimpan di database lokal (`clearspend.db`) di laptop yang menjalankan server; login memisahkan data **per akun**.
- Data yang dicatat sebelum login (mode tamu) otomatis pindah ke **akun Google pertama** yang login di laptop itu.
- File `.env` dan `.secret_key` **tidak** ikut ke GitHub (sudah ada di `.gitignore`). Jangan pernah meng-upload Client Secret.

## ⌨️ Cara Pakai Singkat

| Aksi | Cara |
|---|---|
| Quick-Bar | `Ctrl + K` → ketik `Ayam geprek 20rb #makan @laparmata` → `Enter` |
| Pemasukan via Quick-Bar | `+ kiriman ortu 1,5jt` atau `gaji part-time 750rb` |
| Scan struk / QRIS | Screenshot bukti bayar → buka dashboard → `Ctrl + V` |
| Input suara | Klik **Catat Pakai Suara** → ucapkan *"Beli ayam geprek dua puluh ribu"* (Chrome/Edge). Browser lain: ketik kalimatnya. |
| Mode privasi | `Alt + P` atau ikon mata |
| Limit Adaptif | ⚙️ Pengaturan → isi **Tanggal kiriman** → centang **Limit Adaptif** |
| Peringatan jam rawan | ⚙️ Pengaturan → centang **Peringatan Jam Rawan** (22.00–05.00) |
| Data demo | ⚙️ Pengaturan → **Isi Data Contoh (Demo)** |

**Tag kategori:** `#makan #kopi #ojol #parkir #print #tugas #kos #wifi #belanja #nonton #nabung`
**Tag mood:** `@butuh @laparmata @nugas @traktir @stres`

## 🗂️ Struktur Proyek

```
clearspend/
├── main.py            # Aplikasi FastAPI: halaman + REST API
├── auth.py            # Login Google (OAuth 2.0) + cookie sesi
├── .env.example       # Contoh konfigurasi Login Google (salin jadi .env)
├── database.py        # Koneksi SQLite + SQLAlchemy + migrasi kolom otomatis
├── models.py          # Tabel: users, settings, transactions, bills, presets
├── utils.py           # Limit Adaptif, jam rawan, parser NLP, tagihan, OCR, insight
├── requirements.txt
├── templates/
│   ├── base.html       # Layout, font, tema Tailwind
│   ├── landing.html    # Halaman depan
│   └── dashboard.html  # Dashboard + seluruh interaksi (Vanilla JS)
└── clearspend.db      # (otomatis, diabaikan Git)
```

## 🔌 Ringkasan Endpoint

| Method | Endpoint | Fungsi |
|---|---|---|
| GET | `/api/overview` | Data dashboard (budget harian, ringkasan bulan, transaksi terbaru) |
| GET | `/api/daily-status` | Status Daily Budget Guard + Limit Adaptif + status jam rawan |
| GET | `/auth/google/login` · `/auth/google/callback` · `/auth/logout` | Login / logout Google |
| GET | `/api/me` | Akun yang sedang login (atau tamu) |
| GET/PUT | `/api/settings` | Nama, target harian, uang saku, tanggal kiriman, Limit Adaptif, peringatan jam rawan |
| GET/POST | `/api/transactions` | Daftar (filter `month, category, mood, type, q`) / tambah transaksi |
| DELETE | `/api/transactions/{id}` | Hapus transaksi |
| GET | `/api/monthly-summary?month=YYYY-MM` | Rincian bulanan + skor finansial |
| GET | `/api/export/csv` | Export CSV (pemisah `;`, langsung rapi di Excel) |
| GET/POST/DELETE | `/api/presets` | Kelola preset 1-tap |
| POST | `/api/presets/{id}/use` | Catat dari preset |
| POST | `/api/parse/quick` · `/api/quick-add` | Parser & simpan Quick-Bar |
| POST | `/api/parse/voice` | Parser kalimat suara (angka kata → nominal) |
| GET/POST/DELETE | `/api/bills` | Tagihan mendatang |
| POST | `/api/bills/{id}/pay` | Tandai lunas |
| POST | `/api/scan-receipt` | Scan struk/QRIS (multipart `file`) |
| GET | `/api/cashflow` · `/api/insights` | Data Sankey & insight |
| POST | `/api/checkout-calc` | Kalkulator Sebelum Checkout |

## 🩺 Troubleshooting

| Masalah | Solusi |
|---|---|
| `'uvicorn' is not recognized` | Aktifkan venv dulu, atau jalankan `python -m uvicorn main:app --reload` |
| `running scripts is disabled` (PowerShell) | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, lalu aktifkan ulang venv. Atau pakai Command Prompt. |
| Port 8000 terpakai | `uvicorn main:app --reload --port 8001` |
| Tampilan polos tanpa gaya | Pastikan internet aktif (Tailwind dimuat dari CDN). |
| Ingin reset data | ⚙️ Pengaturan → **Kosongkan Semua Data**, atau hapus `clearspend.db` lalu jalankan ulang server. |
| Klik "Masuk dengan Google" muncul *"Login Google belum disetel"* | File `.env` belum ada/belum diisi. Ikuti bagian **Login Google**, lalu restart server. |
| Google: `Error 400: redirect_uri_mismatch` | Redirect URI di Google Cloud harus persis `http://127.0.0.1:8000/auth/google/callback` (dan buka aplikasi lewat alamat yang sama). |
| Google: `Access blocked` / `access_denied` | Email belum ditambahkan di **Test users** (Audience). |

## 👥 Tim

Dikembangkan oleh **Kelompok 16 — DDP1**: Vania, Raisya, Philips.
