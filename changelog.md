# Changelog — Tokped Injector

Daftar perubahan terverifikasi pada proyek client Python, antarmuka CLI, bot Telegram, generator wilayah, dan layanan signer native Unidbg untuk target `com.tokopedia.tkpd` versi `45.0.3`.

---

## [2026-12-08] — Bundel Penuh Unidbg, Enrich `My Order`, Force-Purge Worker & Dokumentasi RE Lengkap

### 1. Bundel `unidbg_signer/` & Generator Wilayah `alamat/` Mandiri
- Menyertakan implementasi penuh layanan signer Java **Unidbg** (`unidbg_signer/runner/src/main/java/tkpd/*.java`, `pom.xml`, `start_signer.sh`, dependensi `jars/*.jar`, serta binary target `libs/*.so` & `libs/base.apk`) dengan resolver path portabel (`SignerPaths.java` lewat `TKPD_SIGNER_HOME` / `-Dtkpd.signer.home`) tanpa path host hardcoded.
- Menyertakan modul generator identitas & wilayah administratif Indonesia (`alamat/ngawang_py/` + `alamat/data/regions/*.json`) langsung di dalam repositori agar `tokopedia_client/addressing.py` berjalan mandiri tanpa folder eksternal di luar repo.
- Menambahkan `.env.example`, [docs/UNIDBG_SIGNER_GUIDE.md](docs/UNIDBG_SIGNER_GUIDE.md), dan [docs/CODE_ARCHITECTURE_AND_PROVENANCE.md](docs/CODE_ARCHITECTURE_AND_PROVENANCE.md) berisi penjabaran seluruh file/modul, asal konstanta/kunci/opcode JNI, serta panduan metodologi RE untuk verifikasi ulang.

### 2. Rincian `My Order` via `order_detail/get` & Pembersihan Worker Saat Auto-Purge 24 Jam
- **Enrichment Order Detail ([post_order.py](tokopedia_client/flows/post_order.py), [order_post.py](tokopedia_client/client/order_post.py), [menus.py](tokopedia_client/tg/menus.py), [account.py](tokopedia_client/menu/account.py)):** Menambahkan `build_order_detail_payload()`, `parse_order_detail_response()`, `fetch_order_detail()`, serta `_enrich_order_details()` untuk mengambil nama toko, daftar SKU/varian/qty, status kurir, rincian tagihan, batas batal, dan menampilkannya terformat di Telegram (`_format_order_card_lines`) maupun CLI (`_show_my_orders`).
- **Sinkronisasi Worker & 24h Auto-Purge ([api.py](tokopedia_client/tg/api.py), [cleanup.py](tokopedia_client/tg/cleanup.py), [flows.py](tokopedia_client/tg/flows.py), [order_worker.py](tokopedia_client/tg/order_worker.py), [bot.py](tokopedia_client/tg/bot.py)):** Menambahkan `session_gen`, `force_reset_for_purge()`, `FlowPurgedError`, dan `_assert_worker_active()` agar pembersihan chat 24 jam langsung memutus dan menghentikan worker yang sedang menunggu input tanpa meninggalkan error ke user.

---

## [2026-12-06] — Stabilitas Telegram Bot, Multithread Signer & Rollback DB

### 1. Kebijakan `/start`, Keranjang Persisten & Auto-Purge 24 Jam
- **S&K Pengguna Baru saat `/start` ([bot.py](tokopedia_client/tg/bot.py), [menus.py](tokopedia_client/tg/menus.py)):**
  - Menampilkan panel Syarat & Ketentuan (`show_tos`) sebelum masuk ke menu Home bila `tg_tos_accepted` belum disetujui pada chat tersebut, menegaskan bahwa bot hanya ditujukan untuk daftar, login, dan pantau (order dilakukan di HP dengan set terbaik), sambil tetap mempertahankan seluruh menu yang sudah ada dan menyediakan tombol akses ulang `📜 S&K Bot` (`/sk`).
- **Persistensi Keranjang Saat Klik Back/Batal ([order_post.py](tokopedia_client/client/order_post.py), [order_pdp.py](tokopedia_client/client/order_pdp.py), [sessions_repo.py](tokopedia_client/storage/sessions_repo.py), [order_worker.py](tokopedia_client/tg/order_worker.py), [order_flow.py](tokopedia_client/menu/order_flow.py)):**
  - Menyimpan item hasil `add_to_cart()` secara persisten di `saved_cart` (`native_state_json` SQLite) lewat `save_cart_item()`, `get_saved_cart()`, dan `clear_saved_cart()`.
  - Tombol **Kembali** saat menambah produk kedua, di layar checkout (`order_worker.py`), maupun di CLI (`order_flow.py`) kini kembali ke ringkasan keranjang atau detail akun tanpa menghapus produk yang sudah dimasukkan ke keranjang. Keranjang baru dibersihkan otomatis setelah order sukses (`_finalize_order_success`) atau saat pengguna menekan **Kosongkan**.
- **Auto-Purge Riwayat Chat 24 Jam ([cleanup.py](tokopedia_client/tg/cleanup.py), [api.py](tokopedia_client/tg/api.py)):**
  - Menambahkan `ChatCleanupTracker` yang mencatat ID pesan masuk dan keluar per chat secara persisten ke `_cleanup_state.json`, mengeksekusi penghapusan massal setiap `86400` detik melalui `deleteMessages` (dengan fallback `deleteMessage`), menunda chat yang sedang aktif memproses agar tidak memutus input OTP, lalu mengirim pesan `CLEAN UP DONE`.

### 2. Penanganan Proxy Error, Concurrency & Rollback Sesi Gagal
- **Deteksi `ProxyError` & Prompt Pasang Proxy Sendiri ([transport.py](tokopedia_client/transport.py), [api.py](tokopedia_client/tg/api.py), [flows.py](tokopedia_client/tg/flows.py), [__init__.py](tokopedia_client/menu/__init__.py)):**
  - Membedakan kegagalan HTTP `407` atau transport via proxy sebagai `ProxyError`, menampilkan instruksi agar user memasang proxy sendiri di menu `Pengaturan -> Set Proxy`, menyertakan tombol `🌐 Pasang Proxy Sendiri`, serta menyinkronkan perubahan proxy ke sesi akun aktif.
- **Guard Crash User Blokir Bot ([bot.py](tokopedia_client/tg/bot.py), [flows.py](tokopedia_client/tg/flows.py)):**
  - Membungkus fallback `api.send` (`_safe_err_reply`) dan `_panel` error worker agar error `Forbidden: bot was blocked by the user` tidak menghentikan loop polling bot.
- **Multithread Signer & Antrean Worker Terbatas ([flows.py](tokopedia_client/tg/flows.py)):**
  - Mengganti `Authenticator.setDefault` global pada layanan signer Unidbg menjadi `ThreadLocal<PasswordAuthentication>` agar proxy kredensial sticky `-sid-` antar thread tidak saling tertimpa, menambahkan handler JNI `ConnectivityManager->getActiveNetwork()` / `getNetworkCapabilities()` / `NetworkCapabilities->hasTransport(I)Z` untuk mencegah debugger break Unidbg, serta memangkas sleep blokir `runThreads(11s)` di `MsSigner` dengan early-exit begitu token `sdi/get_token` dan `ri/report` selesai.
  - Membatasi konkurensi tahap penyiapan device di Telegram dengan `BoundedSemaphore` (`TOKOPEDIA_MAX_WORKERS`, default `3`) tanpa menahan user yang menunggu input OTP.
- **Rollback Sesi Registrasi/Login Belum Selesai ([flows.py](tokopedia_client/tg/flows.py), [auth_regis.py](tokopedia_client/menu/auth_regis.py), [menus.py](tokopedia_client/tg/menus.py)):**
  - Menghapus otomatis sesi baru yang gagal atau dibatalkan sebelum `Tokopro-Accounts-Authorization` berhasil disimpan (`_cleanup_unfinished_session`), dan menyaring daftar akun dengan `visible_accounts()` / `is_complete_account()` agar hanya akun terautentikasi (atau akun lama `expired`) yang ditampilkan.
- **Unit Test Tambahan ([test_tg_tos_cart.py](tests/test_tg_tos_cart.py), [test_tg_cleanup_proxy.py](tests/test_tg_cleanup_proxy.py)):**
  - Menambahkan verifikasi S&K `/start`, persistensi keranjang, auto-purge 24 jam, `ProxyError`, batas antrean worker `Semaphore`, serta rollback akun gagal/batal (`64` test lolos).

---

## [2026-12-05] — Akamai Parity, Persistent Uptime, Security Binding & Modular Client

### 1. Privasi Voucher Gagal, PIPO Normal Phone & Debug Device Live
- Menghilangkan kode voucher dan ID tipe voucher pada pesan gagal klaim insentif (`claim_incentive` di [gameplay_flows.py](tokopedia_client/client/gameplay_flows.py), [flows.py](tokopedia_client/tg/flows.py), dan [auth_regis.py](tokopedia_client/menu/auth_regis.py)).
- Memperkaya data `build_probe_sample_info_payload()` ([address_pay.py](tokopedia_client/flows/address_pay.py)) dengan detail hardware realistis (model GPU, inti CPU, kapasitas baterai, resolusi, dan carrier) sesuai profil perangkat aktif.
- Menyeragamkan `host_abi` menjadi `armeabi-v7a` lintas `common_query`, `Fingerprint-Data`, `device_register`, dan `PIPO sample_info`, serta menampilkan panel debug perangkat dinamis (`format_device_debug` di [core.py](tokopedia_client/client/core.py)) di sela-sela registrasi Telegram dan CLI.

### 2. Akamai Sensor Codec & Persistent Uptime
- Menambahkan [akamai_codec.py](tokopedia_client/akamai_codec.py) untuk membangun payload sensor `-117` (touch), `-111`/`-142`/`-144` (orientation + `U8b`/`T7v`), `-109`/`-143`/`-145` (motion 9-axis + `U8b`/`T7v`), `-103` (lifecycle `MOJ`), dan `-115` (`event_tag` Feistel 16 ronde) sesuai dekompilasi `X/U8f`, `X/U8g`, `X/U8h`, `X/U8l`, `X/U8b`, dan `X/T7v`.
- Menyimpan `boot_time` (`ensure_persistent_boot_sec`) dan `last_install_time` persisten per device serta menyelaraskan parameter `Build.*` lintas `storage/devices.py`, `storage/session_cfg.py`, `akamai.py`, dan `AndroidEnvHelper` di Unidbg.

### 3. Parity Sertifikat APK Unidbg, Security Binding & Arsitektur Modular
- Mengikat DalvikVM Unidbg pada `base.apk` agar `PackageInfo->signatures`, `Signature->toByteArray()[B`, dan JNI callback `16777218` mengembalikan sertifikat APK asli, plus melengkapi `toReflectedMethod`, `Executable->artMethod:J`, `KeyProperties`, `KeyPairGenerator`, serta warm-up `OecSigner` (`did` -> `iid` -> `cold_start`) dengan `MsSignerPool` dan `OecSignerPool`.
- Menyelaraskan `device_register` (`header.access`), `send_app_log` (`nt`), urutan eksekusi PIPO `ProbeService` (`bill-render-initial` -> `ensure_pipo_cert` -> `probe-sample` -> `rpc-persist-probe-id` -> `order/create`), dan `SecurityBindingMixin` ([security_binding.py](tokopedia_client/client/security_binding.py)).
- Memecah klien besar dan modul checkout/storage menjadi mixin terfokus maksimal `300` baris per file `.py` (`OVER_300: []`) disertai CLI interaktif (`menu/`) dan bot Telegram (`tg/`).

---

## [2026-12-04] — Initial Bootstrap
- Inisialisasi struktur awal paket `tokopedia_client`, katalog `device_db/` (`18` file brand), signer pure Python (`signatures/`), penyimpanan SQLite terenkripsi (`storage/`), serta fondasi suite unit test di `tests/`.
