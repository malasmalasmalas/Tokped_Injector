# Tokped Injector — Client, Telegram Bot & Signer Architecture (`45.0.3`)

Client Python modular dan antarmuka CLI / Telegram Bot untuk alur perangkat, autentikasi, pemantauan akun, klaim voucher, dan checkout (`com.tokopedia.tkpd` versi `45.0.3`, `versionCode=320450003`, `aid=573733`, `lc_id=608303368`).

- Penjabaran seluruh modul, asal konstanta & metodologi RE: [docs/CODE_ARCHITECTURE_AND_PROVENANCE.md](docs/CODE_ARCHITECTURE_AND_PROVENANCE.md)
- Panduan lengkap layanan Unidbg native signer: [docs/UNIDBG_SIGNER_GUIDE.md](docs/UNIDBG_SIGNER_GUIDE.md)
- Analisa teknis native `.so` & kelas Java/Smali: [docs/NATIVE_AND_JAVA_ANALYSIS.md](docs/NATIVE_AND_JAVA_ANALYSIS.md)
- Daftar perubahan terverifikasi: [changelog.md](changelog.md)

---

## 1. Struktur Proyek

Seluruh kode berada mandiri di dalam repositori ini (`<= 300` baris per file `.py`):

```text
.
├── tokopedia_cli.py            # Entrypoint menu CLI interaktif & subcommand
├── tokopedia_tg.py             # Entrypoint Telegram Bot (long-polling + multi-user DB)
├── requirements.txt            # Dependensi runtime Python
├── .env.example                # Contoh variabel environment (bot & signer)
├── README.md                   # Dokumentasi arsitektur, alur, header/body, dan signer
├── changelog.md                # Catatan perubahan terverifikasi
├── docs/
│   ├── CODE_ARCHITECTURE_AND_PROVENANCE.md  # Penjabaran semua modul, asal konstanta & cara RE
│   ├── UNIDBG_SIGNER_GUIDE.md                 # Panduan build, API, & JNI layanan Unidbg
│   └── NATIVE_AND_JAVA_ANALYSIS.md            # Ringkasan analisa .so & kelas Java/Smali
├── alamat/                     # Generator identitas & data wilayah administratif Indonesia (ngawang_py)
├── device_db/                  # Katalog profil perangkat Android per brand (18 JSON)
├── unidbg_signer/              # Layanan HTTP Unidbg ARMv7 + JNI hooks + .so + JAR dependensi
│   ├── start_signer.sh         # Launcher portabel (auto-compile & jalankan SignerServer)
│   ├── jars/                   # Dependensi JAR Unidbg 0.9.10-SNAPSHOT, Unicorn2, FastJSON2
│   ├── libs/                   # base.apk + libmetasec_ov.so, liboecsec_ov.so, libbd-install.so, dll.
│   └── runner/                 # Source Java SignerServer, MsSigner, OecSigner, BdInstallSigner, AndroidEnvHelper
├── tests/                      # Suite unit test terisolasi (unittest)
└── tokopedia_client/
    ├── transport.py            # HTTP client (gzip/deflate, Set-Cookie merge, ProxyError)
    ├── proxy.py                # Parser & opener HTTP/HTTPS/SOCKS + sticky -sid-
    ├── addressing.py           # Adapter identitas & wilayah Indonesia
    ├── akamai.py               # Generator & enskripsi Akamai X-acf-sensor-data (BMP 3.1.0)
    ├── akamai_codec.py         # Codec tag -115/-117/-111/-109/-103 + hardware resolver
    ├── cli.py                  # Parser argumen CLI
    ├── signatures/             # Implementasi signer pure Python
    │   ├── argus.py            # X-Argus (v05.02.04-alpha.8-ov-android) + protobuf
    │   ├── aes_proto.py        # Primitif AES-128-CBC & protobuf encoder/decoder
    │   ├── simon_sm3.py        # Cipher Simon-128/256 & hash SM3
    │   ├── legacy.py           # X-Gorgon, X-Ladon, X-Khronos, X-SS-STUB, TKPDROID, OEC-CS
    │   └── tt_encrypt.py       # Wire cipher libEncryptor.so (tc\x05\x10\x00\x00)
    ├── storage/                # Persistensi SQLite terisolasi & profil perangkat
    │   ├── schema.py           # Schema & migrasi tabel SQLite
    │   ├── crypto.py           # Proteksi secret lokal
    │   ├── devices.py          # Loader katalog device_db/ & generator identitas perangkat
    │   ├── session_cfg.py      # Sinkronisasi Device Profile <-> Common Query <-> Fingerprint-Data
    │   ├── sessions_repo.py    # CRUD akun, state keranjang (saved_cart), log request
    │   └── settings_repo.py    # Settings aplikasi, default proxy/password, cache wilayah
    ├── flows/                  # Pembangun payload & parser respons server (pure functions)
    │   ├── gql_crypto.py       # Template GQL + RSA-OAEP-SHA256 enkripsi password + parser link PDP
    │   ├── address_pay.py      # Ekstraktor PDP/SKU, PIPO pay_risk_control_param, alamat
    │   ├── bill_shops.py       # Konstruktor bill_info get/refresh multi-shop
    │   ├── bill_render.py      # Parser chunked bill_info & pembentuk bill_info/render
    │   ├── order_create.py     # Konstruktor order/create dari snapshot server bill_info
    │   ├── post_order.py       # Ed25519 CSR PIPO cert, pay_result, dan order_list
    │   └── vouchers_gameplay.py# Klaim insentif, voucher checkout, seasonal gameplay
    ├── client/                 # Mixin klien berurutan
    │   ├── core.py             # DEFAULT_COMMON_QUERY, classify_host_profile, guard challenge
    │   ├── security_binding.py # Atomic binding state keamanan & pemanggil Unidbg signer
    │   ├── transport_base.py   # build_url, build_headers, gql, dispatch
    │   ├── device_flows.py     # flow_device_register, flow_sdi_token, send_app_log
    │   ├── auth_register.py    # check_register_email, flow_register, refreshtoken
    │   ├── auth_login.py       # flow_auth (loginemailv2, otpmodelist/request/validate, loginaftersq)
    │   ├── profile_flows.py    # fetch_account_profile, flow_profile, simpan alamat
    │   ├── gameplay_flows.py   # flow_seasonal_gameplay, claim_incentive, fetch_vouchers
    │   ├── order_pdp.py        # inspect_pdp, add_to_cart, checkout_cart_items, buy_link
    │   ├── order_checkout.py   # pay/auth/get, bill get/render/refresh, PIPO probe, order/create
    │   └── order_post.py       # saved_cart persistence, ensure_pipo_cert, order_list & order_detail/get
    ├── menu/                   # Antarmuka terminal CLI interaktif
    │   ├── __init__.py         # Loop menu utama & error handling
    │   ├── ui.py               # Input/output helper & redaksi output sensitif
    │   ├── account.py          # Dashboard akun, detail akun, konfigurasi proxy/device
    │   ├── auth_regis.py       # Login/registrasi interaktif dengan rollback sesi gagal
    │   ├── order_addr.py       # Setup device bersih & pengisian alamat otomatis
    │   └── order_flow.py       # Keranjang persisten multi-produk & checkout CLI
    └── tg/                     # Antarmuka Telegram Bot
        ├── api.py              # Wrapper Telegram Bot API, tracking pesan, mask_user_error
        ├── bot.py              # Router update/callback, per-chat SQLite DB, S&K gate
        ├── menus.py            # Panel Home, S&K, List Akun (filter akun lengkap), Detail, My Order
        ├── flows.py            # Worker Login/Registrasi + antrean Semaphore + rollback DB
        ├── order_worker.py     # Worker keranjang persisten & checkout via inline button
        ├── addr_wizard.py      # Wizard pemilihan provinsi/kota/kecamatan/desa
        └── cleanup.py          # Auto-purge riwayat chat setiap 24 jam (CLEAN UP DONE)
```

---

## 2. Alur Eksekusi Sistem

1. **Bootstrap Perangkat & Identitas Native (`menu/order_addr.py`, `client/device_flows.py`)**
   - Memilih profil perangkat (`random_device_profile()` dari `device_db/*.json`), menjaga `boot_time` dan `last_install_time` persisten per sesi, lalu menyelaraskan `common_query`, `headers`, dan `Fingerprint-Data` lewat `apply_device_to_cfg()`.
   - `flow_device_register()` mengambil field hardware native dari Unidbg `/bd_in_infos`, mengompres payload JSON (`gzip`), mengenkripsinya dengan `tt_encrypt()`, dan mengirim ke `POST /service/2/device_register/` untuk memperoleh `device_id` dan `install_id` (`iid`).
   - `flow_sdi_token()` memanggil `/sdi_token` pada Unidbg signer untuk menuntaskan handshake ke `mssdk-sg.byteoversea.com` hingga memperoleh `device_token` (`sdi_registered=True`), diikuti `send_app_log("launch_app")` untuk event awal.
   - Di bot Telegram, tahap setup device dibatasi antrean `threading.BoundedSemaphore` (`TOKOPEDIA_MAX_WORKERS`, default `3`) agar beban CPU emulator tetap stabil saat banyak pengguna bersamaan.

2. **Registrasi / Login, OTP, Profil & Voucher (`client/auth_register.py`, `client/auth_login.py`, `tg/flows.py`)**
   - `generatekey` mengambil public key RSA dari server; password di-hash `SHA-256` lalu dienkripsi dengan `RSA/ECB/OAEPWithSHA-256AndMGF1Padding` (`rsa_encrypt_password`).
   - Validasi akun (`validateuserdata` / `loginemailv2`), pemilihan metode OTP (`otpmodelist` dengan `AuthenticitySignature = SHA256(time_ms)`), kirim OTP (`otprequest`), verifikasi kode (`otpvalidate` menghasilkan `validateToken`), hingga finalisasi `register` atau `loginaftersq` + `refreshtoken`.
   - Jika alur registrasi/login baru batal atau gagal sebelum token akun (`Tokopro-Accounts-Authorization`) terbit, sesi sementara dihapus otomatis dari SQLite (`_cleanup_unfinished_session`); hanya akun yang terautentikasi (atau akun lama `expired`) yang tampil di daftar akun (`visible_accounts`).
   - Setelah auth sukses, dapat melanjutkan isi biodata & alamat (`profile_flows.py`), gameplay musiman, dan klaim insentif (`gameplay_flows.py`).

3. **PDP, Keranjang Persisten, Checkout & PIPO (`client/order_pdp.py`, `client/order_checkout.py`, `tg/order_worker.py`)**
   - `inspect_pdp()` memanggil `linkparse/v1/parse` + `tokopro_pdp/get` untuk mengambil `sku_id`, `seller_id`, `warehouse_id`, `logistics_service_id`, dan `bill_info_server_params`.
   - `add_to_cart()` memanggil `tokopro_cart/add_item_to_cart` dan langsung menyimpan item ke `saved_cart` (`native_state_json` di SQLite) melalui `save_cart_item()`. Jika pengguna klik **Kembali** atau **Batal** saat menambah produk lanjutan maupun saat di checkout, produk yang sudah masuk keranjang tidak hilang. `saved_cart` hanya dibersihkan setelah order sukses (`_finalize_order_success`) atau saat pengguna menekan **Kosongkan**.
   - Checkout berurutan mengeksekusi: `pay/auth/get` -> `bill_info/get` -> `bill_info/render` -> `ensure_pipo_cert()` (`/payment/v1/cert`) & `probe-sample` (`/security/v1/psd/sample_info` menghasilkan `rpc-persist-probe-id`) -> pilih pembayaran & voucher -> `bill_info/get` (refresh) -> `bill_info/render` -> konfirmasi -> `trade/order/create` -> `pay_result/get`.

4. **Fitur Khusus Bot Telegram (`tg/bot.py`, `tg/menus.py`, `tg/cleanup.py`)**
   - Isolasi database SQLite per `chat_id`, plus gerbang **Syarat & Ketentuan (S&K)** saat pengguna baru pertama kali menjalankan `/start` (menegaskan bot ditujukan untuk daftar, login, dan pantau, sementara order disarankan di HP; seluruh menu tetap dipertahankan).
   - **Auto-Purge 24 Jam**: `ChatCleanupTracker` mencatat `message_id` masuk/keluar per chat ke state JSON dan menghapus riwayat chat idle setiap `86400` detik lewat `deleteMessages` (fallback `deleteMessage`), lalu mengirim `CLEAN UP DONE`.
   - **Penanganan `ProxyError`**: HTTP `407` atau kegagalan koneksi proxy terdeteksi spesifik (`ProxyError`) dan menampilkan arahan memasang proxy sendiri dengan tombol shortcut ke `Pengaturan -> Set Proxy`.

---

## 3. Cara Menghasilkan Setiap Header, Body Request, dan Unidbg Native

`classify_host_profile(url)` di [core.py](tokopedia_client/client/core.py) memetakan setiap URL ke 5 profil request di `build_headers()` ([transport_base.py](tokopedia_client/client/transport_base.py)):

### 3.1 Pembangkitan Header per Host Profile

1. **Host `gql.tokopedia.com` (profil `gql`: auth, OTP, profil, wilayah, alamat)**
   - **`Authorization`, `Content-MD5`, `Date`**: Dibentuk oleh `tkpdroid_auth()` ([legacy.py](tokopedia_client/signatures/legacy.py)). `Content-MD5` adalah MD5 hex body; `Date` memakai format HTTP zona WIB (`+0700`); `Authorization` berisi HMAC-SHA256 (`TKPDROID_HMAC_KEY = "Akfiew834298POinv"`) atas string kanonik `METHOD\nMD5_HEX\nCONTENT_TYPE\nDATE_STR\nPATH` berformat `TKPDROID <hmac_b64_atau_hex>`.
   - **`X-TKPD-AKAMAI` & `X-acf-sensor-data`**: Hanya disisipkan pada path yang masuk pemetaan `akamai_marker()` (`registercheck -> rgsc`, `loginemailv2 -> login`, `otprequest -> otp`, `otpvalidate -> otp`, `loginaftersq -> login`, `register -> register`). Sensor `AkamaiSensor.build()` ([akamai.py](tokopedia_client/akamai.py) & [akamai_codec.py](tokopedia_client/akamai_codec.py)) menyusun string `3.1.0-1,2,-94,...` lengkap dengan tag `-100`, `-103`, `-109`, `-111`, `-115` (`event_tag` Feistel 16 ronde), `-117`, dan `-142..-145`, lalu mengenkripsi AES-128-CBC + HMAC-SHA256 menggunakan kunci sesi acak yang dibungkus RSA PKCS#1 v1.5.
   - **`Fingerprint-Data` & `Fingerprint-Hash`**: Dibentuk di [session_cfg.py](tokopedia_client/storage/session_cfg.py) dari profil perangkat aktif (`androidId`, `brand`, `device_model`, `cpuAbi`, `board`, `product`, `install_time`, `update_time`, `screen_resolution`, `wideVineId`, dll.), di-encode Base64 JSON + hash MD5-nya.
   - **`x-tkpd-clc` & `x-tkpd-gql-query`**: Format `<op_key>-<template_md5>,` diambil dari `GQL_TEMPLATES` ([gql_crypto.py](tokopedia_client/flows/gql_crypto.py)).
   - **`oec-cs-si-a` & `oec-cs-sdk-version`**: Dibentuk di `signatures/legacy.py`.
   - **Header Tetap App**: `User-Agent: TokopediaPro/45.0.3 (Android; zh_CN) Cronet`, `X-Device: android-45.0.3`, `X-APP-VERSION: 320450003`, `X-Tkpd-App-Name: com.tokopedia.tkpd`.

2. **Host `oec16-normal-alisg.tokopediax.com` (`tokopediax_oec`) & `tiktokv` / `accounts`**
   - Sebelum header dibentuk, `_validate_security_binding()` ([security_binding.py](tokopedia_client/client/security_binding.py)) memvalidasi kecocokan atomik antara `device_profile`, `common_query`, `X-Argus`, `Cookie`, `Tokopro-Accounts-Authorization`, `O-BRUC-NTID`, dan `Tokopro-SessionId`.
   - **`X-SS-STUB`**: MD5 uppercase (`hexdigest().upper()`) dari body POST (`ss_stub(body)`).
   - **`X-Khronos` & `X-SS-REQ-TICKET`**: Unix timestamp detik (`kh`) dan milidetik (`kh * 1000`).
   - **`X-Gorgon`**: Prefix `0404` + seed 4 byte + transformasi RC4/keystream & bit-reverse/nibble-swap atas 4 byte awal MD5 query, MD5 `X-SS-STUB`, cookie MD5, `GORGON_VERSION_45` (`0x05020420` LE), dan timestamp big-endian.
   - **`X-Ladon`**: Blok random + timestamp/license/aid (`LC_ID_TOKOPEDIA`, `AID_TOKOPEDIA`) dienkripsi 34 ronde cipher 64-bit (`_ladon_encrypt_block`).
   - **`X-Argus`**: Payload Protobuf berisi `magic`, `version=2`, `device_id`, `model`, `channel`, `app_version`, `device_token`, hash SM3 atas query & stub, checksum (`_calc_vm_checksum`), dsb., dibungkus enkripsi Simon-128/256 ECB + AES-128-CBC + header biner ([argus.py](tokopedia_client/signatures/argus.py)).
   - **`x-tt-trace-id`**: Trace ID request TTNet (`make_tt_trace_id()`).
   - **`oec-cs-si-b`, `x-tt-oec-opaque-enable: 1`, `X-SS-DP: 573733`**: Penanda trafik OEC e-commerce.
   - **Refresh Native Otomatis (`_maybe_attach_native_signs`)**: Pada `dispatch()` untuk sesi terdaftar, client memanggil Unidbg `/ms_sign` (untuk menyegarkan `X-Khronos`, `X-Gorgon`, `X-Ladon`, `X-Argus` native; jika `X-Khronos` berubah, `X-SS-REQ-TICKET`, `X-Ladon`, dan `X-Argus` ikut disinkronkan) serta `/oec_ntid` untuk menghasilkan header **`O-BRUC-NTID`** dinamis per URL + header.

3. **Host `pay.tokopediax.com` (`pipo_probe`)**
   - Membawa `Cookie`, `Tokopro-Accounts-Authorization`, `Tokopro-SessionId`, `oec-cs-si-a`, `oec-cs-sdk-version`, `oec-vc-sdk-version`, dan `User-Agent` perangkat; pada `order/create`, hasil `/security/v1/psd/sample_info` menyisipkan header **`rpc-persist-probe-id`**.

### 3.2 Pembangkitan Body Request

- **`POST /service/2/device_register/`**: JSON `{"magic_tag":"ss_app_log","header":{...},"_gen_time":...}` (digabung field native `/bd_in_infos` dan `access` dari `common_query.ac`) -> dikompres `gzip` -> dienkripsi oleh `tt_encrypt()` (`tc\x05\x10\x00\x00` + random 32 byte + double SHA-512 KDF + AES-128-CBC atas `SHA512(plain) || plain`).
- **`POST /ttgraphql/<op_key>`**: Array JSON 1 elemen `[{"additionalHeaders":null,"md5":"<template_md5>","operationName":null,"query":"...","variables":{...}}]`. Field sensitif `password` pada `validateuserdata`, `loginemailv2`, dan `register` terlebih dahulu di-SHA-256 hex lalu dienkripsi RSA-OAEP-SHA256 memakai public key hasil `generatekey`.
- **`POST /api/v2/shop/bill_info/get` & `/api/v1/trade/order/create`**: Memproyeksikan field kontekstual PDP (`sku_id`, `cart_item_id`, `chain_key`, `bill_info_server_params`, `pay_risk_control_param` dengan public `browser_ip` tersinkron) serta menyalin parameter server dari chunk `bill_info` ke payload `order/create` (`flows/order_create.py`).
- **`POST /payment/v1/cert` & `/security/v1/psd/sample_info`**: Membentuk pasangan kunci **Ed25519**, X.509 CSR (`CN=<merchant_id>_sep_<muid>`), JWT `HS256` dengan klaim `risk_info` (`flows/post_order.py`), serta JSON telemetry PIPO device/baterai/layar/jaringan (`build_probe_sample_info_payload` di `flows/address_pay.py`).

### 3.3 Peran Layanan Unidbg Native (`SignerServer`)

Layanan HTTP lokal Java Unidbg (default dikonfigurasi lewat env `TOKOPEDIA_UNIDBG_URL`, fallback `http://127.0.0.1:18081`) mengemulasikan library ARMv7 (`armeabi-v7a`) dengan verifikasi sertifikat APK utuh dan profil JNI perangkat:
- `POST /bd_in_infos`: Memuat `libbd-install.so` (`JNIUtils.getInInfos`) untuk mengisi field hardware native ke payload `device_register`.
- `POST /sdi_token`: Mengemulasikan `libmetasec_ov.so` (`MsSignerPool`) menuju `mssdk-sg.byteoversea.com` (`/common_config/v1/info`, `/sdi/get_token`, `/ms/get_seed`, `/ri/report`) untuk memperoleh `device_token` dan `sdi_hex`, lengkap dengan `ThreadLocal` proxy authenticator agar aman di multithread.
- `POST /ms_sign`: Memanggil JNI MetaSec op `50331649` pada instance VM device aktif untuk menghasilkan header native `X-Gorgon`, `X-Khronos`, `X-Ladon`, dan `X-Argus`.
- `POST /oec_ntid`: Memuat `liboecsec_ov.so` (`OecSignerPool`) dengan urutan warm-up `did` -> `iid` -> `cold_start` untuk menghasilkan token `O-BRUC-NTID` per request.

---

## 4. Instalasi, Menjalankan & Pengujian

1. **Menjalankan Layanan Signer Unidbg (`JDK 17+`)**:
   ```bash
   cd unidbg_signer
   ./start_signer.sh
   ```
   *(Detail kompilasi Windows/Linux & endpoint JSON tersedia di [docs/UNIDBG_SIGNER_GUIDE.md](docs/UNIDBG_SIGNER_GUIDE.md).)*

2. **Instalasi dependensi Python (`Python 3.10+`)**:
   ```bash
   pip install -r requirements.txt
   ```
   *(Paket wajib: `requests`, `pycryptodome`, dan `cryptography`.)*

3. **Konfigurasi environment** (lihat `.env.example`):
   ```bash
   export TOKOPEDIA_UNIDBG_URL="http://127.0.0.1:18081"
   export TOKOPEDIA_MAX_WORKERS="3"
   export TELEGRAM_BOT_TOKEN="<bot_token>"
   # Opsional: batasi akses chat tertentu (kosongkan untuk semua chat)
   export TELEGRAM_ALLOWED_IDS="<chat_id_1>,<chat_id_2>"
   ```

4. **Menjalankan CLI atau Telegram Bot**:
   ```bash
   python tokopedia_cli.py
   python tokopedia_tg.py
   ```

5. **Menjalankan unit test**:
   ```bash
   python -m compileall -q tokopedia_cli.py tokopedia_tg.py tokopedia_client alamat tests
   python -m unittest discover -s tests -t . -v
   ```
