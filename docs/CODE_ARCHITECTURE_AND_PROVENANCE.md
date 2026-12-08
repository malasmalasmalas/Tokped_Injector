# Penjabaran Seluruh Kode, Asal-Usul Konstanta, & Metodologi Pencarian (RE Guide)

Dokumen ini menjelaskan secara rinci **apa fungsi setiap file/modul dalam proyek**, **dari mana asal setiap konstanta, algoritma, header, endpoint, dan opcode JNI berasal** (`com.tokopedia.tkpd` v45.0.3, `versionCode=320450003`, `aid=573733`, `lc_id=608303368`, ABI `armeabi-v7a`), serta **bagaimana cara mencarinya ulang** jika melakukan verifikasi atau porting ke versi aplikasi berikutnya.

---

## Bagian 1 — Penjabaran Detail Seluruh Kode

### 1.1 Entrypoint & Konfigurasi Root
- [`tokopedia_cli.py`](../tokopedia_cli.py): Entrypoint tipis yang memanggil `tokopedia_client.cli:main`.
- [`tokopedia_tg.py`](../tokopedia_tg.py): Entrypoint Telegram Bot. Membaca `TELEGRAM_BOT_TOKEN` & `TELEGRAM_ALLOWED_IDS` dari argumen CLI, environment variable, atau tabel `settings` SQLite (`tg_bot_token`, `tg_allowed_ids`), lalu menjalankan loop `run_telegram_bot()`.
- [`requirements.txt`](../requirements.txt): Dependensi runtime Python (`requests`, `pycryptodome`, `cryptography`).
- [`device_db/`](../device_db): 18 file katalog JSON profil perangkat Android nyata per brand (`samsung.json`, `xiaomi.json`, `vivo.json`, `oppo.json`, `realme.json`, dll.) berformat ringkas `{"m": model, "k": marketing_name, "d": codename}`.
- [`alamat/`](../alamat): Generator identitas & wilayah administratif Indonesia offline ([`ngawang_py/`](../alamat/ngawang_py) + `data/mp_address_data.json` + `data/regions/*.json` per provinsi + `config.json`).

### 1.2 Transport HTTP, Proxy & Wilayah (`tokopedia_client/`)
- [`tokopedia_client/transport.py`](../tokopedia_client/transport.py):
  - `HttpClient` berbasis `urllib.request`: menangani kompresi `gzip`/`deflate`, penulisan header per-request, penggabungan `Set-Cookie` (`merge_cookies`), retry terkontrol (`max_retries`), serta deteksi spesifik `ProxyError` (HTTP `407 Proxy Authentication Required`, `Tunnel connection failed`, kegagalan socket via proxy) agar user mendapat arahan memasang proxy sendiri.
- [`tokopedia_client/proxy.py`](../tokopedia_client/proxy.py):
  - `normalize_proxy()` menerima format `http://user:pass@ip:port`, `ip:port:user:pass`, `socks5://...`, atau bare `ip:port`.
  - `assign_sticky_sid()` menyisipkan suffix `-sid-<8 digit>` pada username proxy provider yang mendukung sticky session (memastikan satu akun/alur mempertahankan IP keluar yang sama).
  - `mask_proxy()` menyembunyikan password (`***`) pada log dan tampilan UI.
- [`tokopedia_client/addressing.py`](../tokopedia_client/addressing.py):
  - Menghubungkan paket [`alamat/ngawang_py`](../alamat/ngawang_py) dengan normalisasi nama wilayah Indonesia (`Kabupaten`/`Kota Administrasi`) dan `sanitize_tokopedia_name()` (hanya huruf ASCII & spasi sesuai aturan endpoint profil Tokopedia).

### 1.3 Akamai Bot Manager (`akamai.py` & `akamai_codec.py`)
- [`tokopedia_client/akamai.py`](../tokopedia_client/akamai.py):
  - `akamai_marker(path)` memetakan endpoint GQL yang mewajibkan header `X-TKPD-AKAMAI` + `X-acf-sensor-data` (`registercheck -> rgsc`, `loginemailv2 -> login`, `otprequest -> otp`, `otpvalidate -> otp`, `loginaftersq -> login`, `register -> register`).
  - `_RSA_PUBLIC_KEY_DER_B64`: public key RSA-1024 Akamai SDK tertanam untuk membungkus kunci sesi acak `AES-128` dan `HMAC-SHA256` dengan skema `RSA/ECB/PKCS1PADDING`.
  - `_feistel_tag()`: cipher Feistel 16-ronde atas `event_count`, `event_duration`, dan `elapsed_ms`.
  - `AkamaiSensor.build()`: merakit plaintext `3.1.0-1,2,-94,-100,...` hingga tag `-115` / `-103`, mengenkripsi dengan AES-128-CBC + HMAC-SHA256, dan menghasilkan payload final dipisah `$` diakhiri `$$`.
- [`tokopedia_client/akamai_codec.py`](../tokopedia_client/akamai_codec.py):
  - `resolve_soc_tuple()` & `resolve_device_hardware()`: pembuat `build_id`, `build_fingerprint`, `build_bootloader`, `cpu_model`, `gpu_model` yang deterministik terhadap `openudid` — **identik persis** dengan `AndroidEnvHelper.java` di Unidbg agar sinyal Java Akamai dan sinyal JNI native selalu seragam.
  - `ensure_persistent_boot_sec()`: menjaga `boot_time` persisten di `device_profile` sehingga uptime realistis (6 jam–5 hari).
  - `t7v_crc32()`, `u8b_encode()`, `build_touch_events()`, `build_orientation_events()`, `build_motion_events()`: encoder sensor touch (`-117`), orientation (`-111`, `-142`, `-144`), dan 9-axis motion (`-109`, `-143`, `-145`) dengan kompresi RLE `2;min;max;crc;rle`.

### 1.4 Signer Pure-Python (`tokopedia_client/signatures/`)
- [`signatures/legacy.py`](../tokopedia_client/signatures/legacy.py):
  - `ss_stub(body)`: MD5 uppercase body request (`X-SS-STUB`).
  - `khronos()`: Unix epoch detik (`X-Khronos`).
  - `x_gorgon()`: prefix `0404` + 4 byte seed + keystream modifikasi RC4 (tanpa swap `S[i]=S[j]`, key `[0x1E, b4, 0xE0, b3, 0x93, 0x45, b5, b2]`) atas `MD5(query)[:4] + X-SS-STUB[:4] + cookie_md5_4 + GORGON_VERSION_45 + BE(khronos)` diikuti nibble-swap, bit-reverse (`_rbit8`), XOR `20`, dan bitwise NOT.
  - `x_ladon()`: cipher Feistel 64-bit 34-ronde berbasis `MD5(rand4 + aid)` atas `<khronos>-<lc_id>-<aid>` (`Base64`, tepat 36 byte raw).
  - `tkpdroid_auth()`: menghitung header `Authorization: TKPDROID AndroidApps:<b64>`, `Date` (`+0700` WIB), dan `Content-MD5` menggunakan `HMAC-SHA1` dan kunci `TKPDROID_HMAC_KEY = "Akfiew834298POinv"` untuk `gql.tokopedia.com`.
  - `oec_cs_si_a()`, `oec_cs_si_b()`, `oec_cs_sdk_version()` (`v10.01.17-ov-android_V27`), `make_tt_trace_id()`.
- [`signatures/simon_sm3.py`](../tokopedia_client/signatures/simon_sm3.py) & [`signatures/aes_proto.py`](../tokopedia_client/signatures/aes_proto.py):
  - Implementasi murni `Simon-128/256` (72 ronde, konstanta `_SIMON_Z4`), hash `SM3`, `AES-128-CBC`, serta `ProtoWriter` & `vm_checksum`.
- [`signatures/argus.py`](../tokopedia_client/signatures/argus.py):
  - `TOKOPEDIA_ARGUS_KEYS`: menyimpan `sign_key`, `aes_key`, `aes_iv`, `header`, dan `trailer` khusus `libmetasec_ov.so` v05.02.04-alpha.8.
  - `build_argus_protobuf()`, `encrypt_argus()`, `decrypt_argus()`, `extract_argus_state()`: membangun, mengenkripsi, dan menginspeksi token `X-Argus` termasuk ekstrak `device_token` (`field 16`), `dyn_seed` (`field 24`), `device_id` (`field 5`), `model`, dan `channel`.
- [`signatures/tt_encrypt.py`](../tokopedia_client/signatures/tt_encrypt.py):
  - `tt_encrypt()`: membungkus payload JSON terkompres `gzip` untuk `/service/2/device_register/` memakai magic `tc\x05\x10\x00\x00` + 32-byte salt acak + double SHA-512 KDF (`SHA512(SHA512(salt) || _TT_SECRET_64)`) + `AES-128-CBC` atas `SHA512(plain) || plain`.

### 1.5 Penyimpanan & Profil Sesi (`tokopedia_client/storage/`)
- [`storage/crypto.py`](../tokopedia_client/storage/crypto.py): Proteksi secret lokal (`dpapi:v1:` memakai Windows `crypt32!CryptProtectData` di Windows; `fernet:v1:` memakai kunci file `.tkpd_secret.key` berizin `0600` di Linux).
- [`storage/schema.py`](../storage/schema.py): Inisialisasi & migrasi skema SQLite (`devices`, `proxies`, `sessions`, `settings`, `request_logs`) dengan `PRAGMA secure_delete = ON`, termasuk kolom `checkout_context_json` dan `native_state_json`.
- [`storage/devices.py`](../tokopedia_client/storage/devices.py): Memuat `device_db/*.json` dan merakit profil perangkat lengkap (`device_id`, `iid`, `cdid`, `openudid`, `tokopro_session_id`, `widevine_id`, `user_agent` Cronet TTNet).
- [`storage/session_cfg.py`](../tokopedia_client/storage/session_cfg.py): `apply_device_to_cfg()` menyinkronkan profil perangkat ke `common_query`, `headers`, `gql_headers`, dan `Fingerprint-Data` (Base64 JSON) + `Fingerprint-Hash` (MD5).
- [`storage/sessions_repo.py`](../tokopedia_client/storage/sessions_repo.py) & [`storage/settings_repo.py`](../tokopedia_client/storage/settings_repo.py): CRUD akun, transaksi atomik `save_security_bundle()`, penyimpanan keranjang persisten (`saved_cart`), cache wilayah, serta pengaturan default proxy/password/device/alamat.

### 1.6 Pure Payload Builders & Parsers (`tokopedia_client/flows/`)
- [`flows/gql_crypto.py`](../tokopedia_client/flows/gql_crypto.py): Berisi 14 operasi `GQL_TEMPLATES` (`registercheck`, `generatekey`, `loginemailv2`, `otpmodelist`, `otprequest`, `otpvalidate`, `loginaftersq`, `changename`, `changegender`, `addbod`, `userProfileInfo`, `validateuserdata`, `register`, `refreshtoken`) lengkap dengan MD5 query template, fungsi RSA-OAEP-SHA256 (`rsa_encrypt_password`) yang meng-hash `SHA-256(password).hexdigest()` sebelum enkripsi, serta resolver link/slug produk (`parse_product_link_details`).
- [`flows/address_pay.py`](../tokopedia_client/flows/address_pay.py): Payload `shipping_address/save` & `district/list`, ekstraktor SKU/konteks GODA dari `tokopro_pdp/get`, serta konstruktor `pay_risk_control_param` & `build_probe_sample_info_payload` (`/security/v1/psd/sample_info`).
- [`flows/bill_shops.py`](../tokopedia_client/flows/bill_shops.py) & [`flows/bill_render.py`](../tokopedia_client/flows/bill_render.py): Proyeksi `OrderShopDigest` & `CreateOrderSku` dari chunk `bill_info`, serta konstruktor `bill_info/refresh`, `bill_info/render`, dan `discount/list`.
- [`flows/order_create.py`](../tokopedia_client/flows/order_create.py): Dekoder chunk `parse_bill_info_chunks()`, ekstraktor metode pembayaran (`extract_payment_methods()`), pembangun payload `/api/v1/trade/order/create` dari snapshot `create_order_info_from_bill`, serta validator hasil order.
- [`flows/post_order.py`](../tokopedia_client/flows/post_order.py):
  - Ekstraksi IP publik edge dari JWT `nonce` `pay/auth/get` maupun `pre_risk_param.forwarded` (`sync_risk_browser_ip`).
  - Pembuatan keypair **Ed25519** + **X.509 CSR** (`CN=<merchant_id>_sep_<muid>`) untuk `POST pay.tokopediax.com/payment/v1/cert` (`build_pipo_cert_payload`).
  - Builder/parser `pay_result/get`, `order_list/get` (`unpay_list` + riwayat kartu order multi-toko), dan **`order_detail/get`** (`build_order_detail_payload` & `parse_order_detail_response` untuk mengekstrak nama toko, daftar SKU + varian + qty, kurir pengiriman, rincian tagihan, serta batas batal).
- [`flows/vouchers_gameplay.py`](../tokopedia_client/flows/vouchers_gameplay.py): Ekstraktor daftar voucher & format tabel ASCII, builder `claim_incentive`, alur `seasonal_gameplay` (`landing_page`, `claim_visit`, `popup/prize`), serta `check_and_refresh_token`.

### 1.7 Client Mixins (`tokopedia_client/client/`)
Gabungan mixin disatukan di [`client/__init__.py`](../tokopedia_client/client/__init__.py) sebagai kelas `TokopediaClient`:
- [`core.py`](../tokopedia_client/client/core.py): `DEFAULT_COMMON_QUERY`, `classify_host_profile()`, `ChallengeBlockedError`, `FlowStepError`, `_check_response_guard()` (deteksi header `Oec-Verify` / `X-Vc-Bdturing-Parameters` & marker challenge), `_redact_output()`, dan `format_device_debug()`.
- [`security_binding.py`](../tokopedia_client/client/security_binding.py): Validasi atomik bundle keamanan (`_security_state_digest`) dan klien HTTP ke Unidbg signer (`_unidbg_base_url`, `_post_unidbg`, `_unidbg_device_meta`, serta `_maybe_attach_native_signs()` yang menyegarkan `X-Gorgon`/`X-Khronos`/`X-Ladon`/`X-Argus` via `/ms_sign` dan `O-BRUC-NTID` via `/oec_ntid`).
- [`transport_base.py`](../tokopedia_client/client/transport_base.py): `TokopediaClientBase` (`build_url`, `build_headers`, `dispatch`, retry/refresh token otomatis saat HTTP `401`, pemanggilan `send_app_log` & `_maybe_attach_native_signs`).
- [`device_flows.py`](../tokopedia_client/client/device_flows.py): `flow_device_register()` (ambil field `/bd_in_infos` + `tt_encrypt` -> `device_register`), `flow_sdi_token()` (panggil `/sdi_token` Unidbg), dan `send_app_log()`.
- [`auth_register.py`](../tokopedia_client/client/auth_register.py) & [`auth_login.py`](../tokopedia_client/client/auth_login.py): Alur lengkap `registercheck` -> `generatekey` -> `validateuserdata`/`loginemailv2` -> `otpmodelist` -> `otprequest` -> `otpvalidate` -> `register`/`loginaftersq` -> `refresh_account_token()`.
- [`profile_flows.py`](../tokopedia_client/client/profile_flows.py) & [`gameplay_flows.py`](../tokopedia_client/client/gameplay_flows.py): Pengisian biodata (`changename`, `changegender`, `addbod`), resolusi wilayah `district/list` + simpan alamat, game musiman, dan klaim voucher.
- [`order_pdp.py`](../tokopedia_client/client/order_pdp.py), [`order_checkout.py`](../tokopedia_client/client/order_checkout.py), & [`order_post.py`](../tokopedia_client/client/order_post.py): Alur PDP -> `add_to_cart` -> keranjang persisten `saved_cart` -> `pay/auth/get` -> `bill_info` -> `ensure_pipo_cert` + `sample_info` (`rpc-persist-probe-id`) -> `order/create` -> `pay_result/get` -> `fetch_order_list(include_details=True)` + `fetch_order_detail()`.

### 1.8 Antarmuka CLI & Telegram Bot (`menu/` & `tg/`)
- `tokopedia_client/menu/`: Antarmuka terminal interaktif (`__init__.py` loop utama, `ui.py` warna & redaksi output, `account.py` dashboard & `_show_my_orders` rinci, `auth_regis.py` alur login/daftar dengan rollback sesi gagal, `order_addr.py` setup device + alamat otomatis, `order_flow.py` keranjang persisten & checkout).
- `tokopedia_client/tg/`:
  - `api.py`: Wrapper Bot HTTP API (`TgApi`), `ChatState` dengan `session_gen` & `force_reset_for_purge()`, exception `FlowPurgedError`, serta deteksi `is_proxy_error()`.
  - `bot.py`: Long-polling `getUpdates`, isolasi database per `chat_id` di `db_users/<chat_id>.db`, gerbang S&K awal, dan router tombol inline.
  - `menus.py`: Layar Home (`banner.jpg`), S&K (`/sk`), List Akun (`visible_accounts`), Detail Akun, Pengaturan, serta `show_my_orders` + `_format_order_card_lines()` lengkap dengan rincian toko, kurir, SKU, dan tagihan (otomatis menjaga batas karakter pesan Telegram).
  - `flows.py`: Worker thread untuk login/registrasi/klaim voucher, antrean `BoundedSemaphore` (`TOKOPEDIA_MAX_WORKERS`), `_assert_worker_active()` untuk penghentian senyap saat chat terkena purge, serta rollback akun yang batal/gagal sebelum token terbit.
  - `order_worker.py` & `addr_wizard.py`: Checkout multi-produk lewat inline button & wizard pilih wilayah 4 tingkat.
  - `cleanup.py`: `ChatCleanupTracker` dengan auto-purge setiap `86400` detik dan notifikasi `CLEAN UP DONE`.

### 1.9 Layanan Emulasi Native (`unidbg_signer/`)
Dijelaskan lengkap pada [docs/UNIDBG_SIGNER_GUIDE.md](UNIDBG_SIGNER_GUIDE.md).

---

## Bagian 2 — Darimana Asal Setiap Konstanta, Protokol & Signature?

| Artefak / Konstanta di Kode | Asal Sumber di Target APK (`com.tokopedia.tkpd` v45.0.3) | Bukti Spesifik |
|---|---|---|
| `aid=573733`, `lc_id=608303368`, `version_code=450003`, `manifest_version_code=320450003`, `app_name=tokopediapro`, `sig_hash=ff10eb5063f596c84b810b289161702f` | `AndroidManifest.xml`, build config APK, dan argumen inisialisasi AppLog / BDInstall / MetaSec di DEX (`classes*.dex`). | Terkonfirmasi sama di request live `/service/2/device_register/`, `/service/2/app_log/`, dan `mssdk-sg.byteoversea.com`. |
| `LIC` (`9m01Y9...`) & `SETTINGS` (`5d3a57...`) di `MsSigner.java` | Dipanggil Java saat inisialisasi `com.bytedance.mobsec.metasec.ov.MS` / `ms.bd.o.a0` meneruskan JSON array ke `ms.bd.o.k.a(67108865, ...)` (`v05.02.04-alpha.8-ov-android`). | Terlihat di caller Java pembuat `Config` MetaSec sebelum registrasi ke native `libmetasec_ov.so`. |
| `OEC_LIC` (`eyJhcG4i...`) di `OecSigner.java` | Decode Base64: `{"apn":"com.tokopedia.tkpd","si":"8fb89a43a31199ac78d1f1c2a242388ba1db9fae"}` (`si` = digest sertifikat penandatangan APK); diteruskan ke `CSProxy.a(67108865, ...)` untuk `liboecsec_ov.so` (`v10.01.17-ov-android`). | Dipakai di inisialisasi `com.tts.mobsec.oecsec.ov.CS` / `CSManagerUtils`. |
| Opcode JNI MetaSec & OEC (`16777219`, `67108865`, `67108866`, `33554433..41`, `50331649`, serta callback `65537..268435467` & `196609`) | Kontrak dispatcher tunggal native->Java & Java->native (`ms/bd/o/k.a` -> `k.b` dan `CSProxy.a` -> `CSProxy.b`) yang didaftarkan via `RegisterNatives` dalam `JNI_OnLoad`. | Contoh hex mask: `0x4000001` (`67108865` init app), `0x4000002` (`67108866` get handle), `0x2000001` (`33554433` event lifecycle), `0x3000001` (`50331649` sign headers), `0x30001` (`196609` HTTP network POST), `0x1000002` (`16777218` APK certificate bytes). |
| `O-BRUC-NTID` + `oec-cs-si-a/b` | Dihasilkan oleh fungsi pointer yang dikembalikan `CSManagerUtils.getNativeOecCallbackAddress()` di `liboecsec_ov.so` dan didaftarkan ke TTNet/Cronet lewat `Cronet_Engine_SetOecOpaque`. | Tanda tangan panggilan ARM ABI `(const char *url, const char *crlf_headers, 6, 1000000)` mengembalikan string `"O-BRUC-NTID\r\n<token>"`. |
| `X-Gorgon` (`0404...`, `GORGON_VERSION_45=0x05020420`), `X-Ladon` (Feistel 34 ronde), `X-Argus` (`Simon-128/256` + `SM3` + `AES-128-CBC` + `TOKOPEDIA_ARGUS_KEYS`) | Dekompilasi Ghidra `libmetasec_ov.so` ELF32 ARMv7 (`ImageBase 0x0` / Ghidra `0x10000`): fungsi signing `0x057a30` / `0x058e65` / `0x0292b9` (`X-Gorgon`), `0x05a774` / `0x05abd0` (`X-Ladon`), serta `0x05a0a4` / `0x0a7c98` / `0x0a609c` / `0x057088` (`X-Argus`). | Diverifikasi byte-per-byte terhadap capture live (`631/631` `X-Gorgon`, `599/599` `X-Ladon`) dan round-trip `encrypt_argus`/`decrypt_argus`. |
| `_TT_SECRET_64` & envelope `tc\x05\x10\x00\x00` (`signatures/tt_encrypt.py`) | Dekompilasi `libEncryptor.so` v45.0.3 (lapisan enkripsi payload gzip `/service/2/device_register/`). | Format KDF `SHA512(SHA512(rand32) || secret64)` menghasilkan ciphertext yang diterima langsung oleh server `device_register`. |
| `NID_ED25519 = 949`, `"_sep_"`, CSR `CN=<merchant_id>_sep_<muid>` | Dekompilasi `libpipo-security-sdk.so` (`nativeGenerateKeyPairAndCSR` ELF RVA `0x1e98`, `generate_key_pair` `0x22a0` dengan `movw r0, #949`, `concatWithSep` `0x1ff0`, `generate_csr` `0x2520`). | Output CSR PEM diverifikasi langsung ke `POST pay.tokopediax.com/payment/v1/cert` hingga terbit sertifikat `CN=PIPO Intermediate CA`. |
| `TKPDROID_HMAC_KEY = "Akfiew834298POinv"`, `User-Agent` GQL, marker `X-TKPD-AKAMAI` | Dekompilasi DEX/Smali: `X/M0H.smali` (HMAC key), `X/Lzd.smali` (`TokopediaPro/45.0.3 (Android; zh_CN) Cronet`), `X/C55849LvS.java` (`GqlAkamaiBotInterceptorTTNet`) & `X/M05.smali`. | Diverifikasi `72/72` request `gql.tokopedia.com` pada capture live. |
| Akamai BMP `3.1.0-...`, kunci RSA `MIGfMA0...IDAQAB`, Feistel `-115`, RLE `U8b`, CRC32 `T7v` | Dekompilasi kelas Java terobfuskasi: `X/U8X.java` (`CYFMonitor`), `X/C76735U8m.java` & `X/U8o` (RSA key init), `X/C76728U8f.java` (`L788-L1127`), `X/C76734U8l` (touch), `X/C76729U8g` (orientation), `X/C76730U8h` (motion), `X/U8b` & `X/T7v`. | Dikonfirmasi langsung via endpoint auth sensitif (`/ttgraphql/loginaftersq`, `/ttgraphql/register`) tanpa `ErrorLoginAkamai`. |
| `GQL_TEMPLATES` (14 query & MD5 hash), `rsa_encrypt_password` (`SHA256 + RSA/OAEP`), `OTPModeList` `AuthenticitySignature` | Kelas auth Tokopedia di DEX (`VerificationFragment.smali`, `M6Y`, `C54594LbD`, dan template string GQL dalam aset/kode login & registrasi). | Cocok dengan payload live `gql.tokopedia.com/ttgraphql/*`. |
| Endpoint Checkout, PIPO Probe, `order_list/get`, `order_detail/get` | Rekaman traffic `oec16-normal-alisg.tokopediax.com` & `pay.tokopediax.com` + Smali `X/Yat.smali` & `X/307.smali` (`PipoProbeInterceptor`). | Struktur GODA PDP, `bill_info` chunked JSON, snapshot `create_order_info_from_bill`, `pay_result/get`, dan `trade/bff/order_detail/get`. |

---

## Bagian 3 — Metodologi Pencarian ("Gimana Mencarinya Sendiri")

Jika ingin mengaudit ulang atau memperbarui proyek untuk versi APK Tokopedia yang lebih baru:

### 3.1 Membongkar APK & Memeriksa Konfigurasi Keamanan Jaringan
1. Ekstrak bundel XAPK (`unzip Tokopedia.xapk -d unpacked/`). Ambil `com.tokopedia.tkpd.apk` (berisi DEX & manifest) serta `config.armeabi_v7a.apk` (atau `config.arm64_v8a.apk`) yang menyimpan file `.so`.
2. Dekompilasi DEX memakai `jadx -d decompiled com.tokopedia.tkpd.apk` dan bongkar resource memakai `apktool d com.tokopedia.tkpd.apk`.
3. Periksa `res/xml/` (seperti `s.xml`) untuk melihat `network-security-config`: bila `overridePins="true"` aktif untuk store `system`, traffic TLS dari `libsscronet.so` tidak di-pin keras terhadap CA system.

### 3.2 Menangkap Traffic Live (Sniffing HTTPS Tanpa Patch APK)
1. Aplikasi Tokopedia v45.0.3 memakai `TkpdAuthInterceptorTTNet` & `TkpdAuthenticatorGqlTTNet` yang mengirim header `Accounts-Authorization: "Bearer "` (ada trailing whitespace saat token kosong). Parser ketat HTTP/2 (`hyper-h2` RFC 9113) akan memutus koneksi seketika.
2. Jalankan `mitmdump` dalam mode HTTP/1.1 toleran header:
   ```bash
   mitmdump --listen-host 127.0.0.1 -p 8080 \
     --set http2=false --set validate_inbound_headers=false --set keep_host_header=true \
     -w capture.mitm
   ```
3. Pada perangkat uji, arahkan `adb reverse tcp:8080 tcp:8080`, pasang sertifikat CA proxy ke `/system/etc/security/cacerts/` (mount `tmpfs`), lalu set `settings put global http_proxy 127.0.0.1:8080`. Pastikan domain `mssdk-sg.byteoversea.com` **tidak** terblokir DNS.

### 3.3 Mencari Kelas Java/Smali Penting di Hasil Dekompilasi (`jadx`)
Gunakan pencarian teks (`rg -n`) pada folder hasil `jadx`:
- **Auth GQL & HMAC `TKPDROID`:** cari `"TKPDROID"`, `"Akfiew"`, `"Accounts-Authorization"`, `"TokopediaPro/"`, `"X-TKPD-AKAMAI"`, dan `"GqlAkamaiBotInterceptorTTNet"`.
- **Akamai Sensor BMP:** cari `"3.1.0-1,2,-94"`, `"X-acf-sensor-data"`, `"CYFMonitor"`, `"default_performance"`, atau `"RSA/ECB/PKCS1PADDING"`.
- **Enkripsi Password Login/Regis:** cari `"RSA/ECB/OAEP"`, `"validate_user_data"`, `"login_token_v2"`, dan `"OTPValidateV2"`.
- **PIPO Probe & Risk:** cari `"rpc-persist-probe-id"`, `"PipoProbeInterceptor"`, `"/security/v1/psd/sample_info"`, dan `"/payment/v1/cert"`.
- **MetaSec & OEC Java Wrappers:** cari `com.bytedance.mobsec.metasec.ov.MS`, `ms.bd.o.k`, `com.tts.mobsec.matrix.CSProxy`, `getNativeOecCallbackAddress`, dan `com.bytedance.bdinstall.util.JNIUtils` (di callsite inilah `LIC`, `SETTINGS`, dan `OEC_LIC` diteruskan sebagai string/array argumen init!).

### 3.4 Analisa Statis & Dinamis Binary `.so` (Ghidra + `llvm-objdump` + Frida)
1. Muat `.so` (`armeabi-v7a`) ke **Ghidra** atau **IDA**. Untuk ELF32 PIE, Ghidra biasanya memakai `ImageBase = 0x00010000`, sehingga $\text{ELF RVA} = \text{Ghidra VA} - \texttt{0x10000}$. Cek tabel `.dynsym` dan `DT_NEEDED` memakai `llvm-readelf --dyn-syms -d libtarget.so`.
2. **Melacak `libmetasec_ov.so` / `liboecsec_ov.so`:**
   - Kedua `.so` tidak mengekspor fungsi `Java_*`; semua metode JNI (`a(...)` & `b(...)`) didaftarkan via `RegisterNatives` dari `JNI_OnLoad`.
   - Temukan tabel registrasi `RegisterNatives` atau pasang Frida hook pada `libart.so` (`RegisterNatives`) saat app start untuk mencatat alamat RVA fungsi C `a(IIJLjava/lang/String;Ljava/lang/Object;)`.
   - Di dalam kode Java atau hook Frida atas `ms.bd.o.k.a` / `k.b` dan `CSProxy.a` / `CSProxy.b`, log setiap nilai `opcode` integer (`i` pertama) beserta input/output-nya — dari situlah tabel lengkap `16777219`, `67108865`, `67108866`, `33554433..41`, `50331649`, dan callback `196609` (HTTP POST ke `mssdk-sg.byteoversea.com`) dipetakan.
   - Untuk melihat isi `device_token` (`573733-0-0-sdi`) hasil dekripsi `libmetasec_ov.so`, pindai heap `SharedPreferences` (`k.b` op `16777251` PUT atau memory scan pola `"573733-0-0-sdi"`).
3. **Menemukan Protokol & Kunci Kripto (`X-Gorgon`, `X-Ladon`, `X-Argus`, `tt_encrypt`, `PIPO`):**
   - Pada `libmetasec_ov.so`, lacak xrefs ke string `"x-gorgon"`, `"x-ladon"`, `"x-argus"`, `"x-khronos"`, atau hook fungsi signing di RVA yang ditemukan dari `RegisterNatives` op `50331649` untuk mendump `sign_key`, `aes_key`, `aes_iv`, `header`, dan `trailer` secara runtime.
   - Pada `libEncryptor.so`, cari konstanta header `"tc\x05\x10"` atau trace input buffer fungsi enkripsi sebelum request `POST /service/2/device_register/`.
   - Pada `libpipo-security-sdk.so`, fungsi diekspor jelas (`nativeGenerateKeyPairAndCSR`, `concatWithSep`) sehingga call graph langsung terbaca dari disassembly Thumb-2 (`EVP_PKEY_CTX_new_id(949)` = `NID_ED25519`).

### 3.5 Pengembangan & Debugging Harness `unidbg_signer/`
1. Jalankan `RunnerTest` / `OecTest` dengan `vm.setVerbose(true)` agar semua JNI call yang belum ditangani tercetak ke stdout.
2. Pada `DeviceJni` (`SignerServer.java`), callback tak dikenal pada `->b(...)` dicetak sebagai `[b-miss] i=... (0x...) s=...` — gunakan log tersebut untuk menambah handler opcode baru jika SDK MetaSec/OEC diperbarui.
3. Pastikan file target `/data/app/com.tokopedia.tkpd/base.apk` tetap dipetakan di `AndroidEnvHelper` dan `DalvikVM` dibuat memakai `base.apk` agar pengecekan tanda tangan APK (`16777218` / `PackageManager->getPackageInfo`) selalu valid.
