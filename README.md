# ClearSpend 💳✨

**Personal Finance Web App untuk mahasiswa** — atur uang saku, cegah boncos di akhir bulan, dan catat jajan tanpa ribet. Desain *Quiet Luxury*: tenang, rapi, berkelas.

Dibangun dengan **FastAPI · SQLite (SQLAlchemy) · Jinja2 · Tailwind CSS · Vanilla JS · Chart.js · Plotly.js · Pillow/Tesseract**.

---

## ✨ Fitur

| Fitur | Keterangan |
|---|---|
| **Daily Budget Guard** | Kartu obsidian "Sisa Jatah Jajan Hari Ini" + progress bar. Notifikasi lembut di 80–99%, peringatan tegas saat ≥100%. |
| **4 cara input cepat** | Scan struk/QRIS (Ctrl+V / upload), preset 1-tap, input suara, Quick-Bar `Ctrl+K`. |
| **Tagihan Mendatang** | Hitung mundur H-sekian, total dana yang harus diamankan, tombol *Tandai Lunas* (otomatis tercatat sebagai pengeluaran & dibuatkan tagihan bulan depan). |
| **Rincian Bulanan** | Masuk vs keluar vs sisa, skor finansial, pos pengeluaran, tabel dengan filter (bulan/kategori/mood/jenis/cari), **Export CSV**. |
| **Peta Aliran Uang** | Sankey (Plotly) dari uang saku → pos pengeluaran, pos terboros disorot merah. Plus donut & grafik harian (Chart.js). |
| **Sebelum Checkout** | Harga barang diterjemahkan jadi "berapa hari jatah jajan", % uang saku, dan sisa saldo aman. |
| **Mood & Insight** | Tag `Butuh`, `Lapar Mata`, `Nugas di Kafe`, `Traktir/Nongkrong`, `Stres Tugas` → insight kebocoran otomatis. |
| **Mode Privasi** | Ikon mata / `Alt+P` menyamarkan semua nominal menjadi `Rp ••••••`. |

## 🧰 Kebutuhan

- **Python 3.10 – 3.13** (centang *Add Python to PATH* saat instal di Windows)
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

## ⌨️ Cara Pakai Singkat

| Aksi | Cara |
|---|---|
| Quick-Bar | `Ctrl + K` → ketik `Ayam geprek 20rb #makan @laparmata` → `Enter` |
| Pemasukan via Quick-Bar | `+ kiriman ortu 1,5jt` atau `gaji part-time 750rb` |
| Scan struk / QRIS | Screenshot bukti bayar → buka dashboard → `Ctrl + V` |
| Input suara | Klik **Catat Pakai Suara** → ucapkan *"Beli ayam geprek dua puluh ribu"* (Chrome/Edge). Browser lain: ketik kalimatnya. |
| Mode privasi | `Alt + P` atau ikon mata |

**Tag kategori:** `#makan #kopi #ojol #parkir #print #tugas #kos #wifi #belanja #nonton #nabung`
**Tag mood:** `@butuh @laparmata @nugas @traktir @stres`

## 🗂️ Struktur Proyek

```
clearspend/
├── main.py            # Aplikasi FastAPI: halaman + REST API
├── database.py        # Koneksi SQLite + SQLAlchemy
├── models.py          # Tabel: settings, transactions, bills, presets
├── utils.py           # Seeding, budget, parser NLP, tagihan, OCR, insight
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
| GET | `/api/daily-status` | Status Daily Budget Guard + pesan notifikasi |
| GET/PUT | `/api/settings` | Nama, target jajan harian, uang saku bulanan |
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
| Ingin reset data | Hapus `clearspend.db`, jalankan ulang server. |

## 👥 Tim

Dikembangkan oleh **Kelompok 16 — DDP1**: Vania, Raisya, Philips.
