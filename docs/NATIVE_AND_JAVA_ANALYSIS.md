# Hasil Analisa Native Libraries (`.so`) & Java/Smali (`com.tokopedia.tkpd` v45.0.3)

Dokumen ini merangkum temuan analisa statis, dekompilasi Ghidra / JADX / Smali, disassembly ARMv7/Thumb-2 (`llvm-objdump`), dan verifikasi runtime terhadap `com.tokopedia.tkpd` versi `45.0.3` (`versionCode=320450003`, `aid=573733`, `lc_id=608303368`).

---

## 1. Analisa Native Libraries (`.so` — `armeabi-v7a`)

### 1.1 SDK Keamanan, Signing & Anti-Fraud

| Library | Versi / Identitas | Fungsi & Temuan Kunci | Implementasi di Project |
|---|---|---|---|
| **`libmetasec_ov.so`** | `v05.02.04-alpha.8-ov-android` (`sdk_ver_code=84018208`), SHA-256 `d43a2f7b...0586`, `5,135` fungsi | Hanya mengekspor 2 fungsi di `.dynsym`: `JNI_OnLoad` (`0x026f20`) & `call_function_ptr` (`0x0a4154`); seluruh metode Java didaftarkan via `RegisterNatives` (`com.bytedance.mobsec.metasec.ov.MSB` / `ms.bd.o.h2`). Mengandung `144` konstruktor di `.init_array` (`0x12a3b4`), switch runtime (`main_switch`, `dyn_sign_switch`, `task_pull_switch`), dan bootstrap async ke `https://mssdk-sg.byteoversea.com` (`/ms/get_seed` → `dynSeed`, `/sdi/get_token` → `deviceToken`, `/ri/report`). Menyimpan state ke `SharedPreferences` via `ms.bd.o.k1` / `i1` (`mssdk_setting`). | Pure Python (`X-Gorgon` `0404`, `X-Ladon` 34 ronde Feistel, `X-Argus` Simon-128/256 + AES-128-CBC + SM3) di `signatures/`; bootstrap & native sign via Unidbg `/sdi_token`, `/ms_sign`, `/bd_in_infos` di `MsSigner.java` + `MsSignerPool.java`. |
| **`liboecsec_ov.so`** | `v10.01.17-ov-android_V27`, SHA-256 `7df7dd94...c956` | Mengekspor `JNI_OnLoad` (`0x0511b8` VA / `0x0411b9` Thumb) dan `_ZN6oecsec24GECCS0_SubstringManager2...`. Mengikat `CSManagerUtils.getNativeOecCallbackAddress()` ke Cronet (`Cronet_Engine_SetOecOpaque`), menyuntik header `oec-cs-si-a`, `oec-cs-si-b`, `oec-cs-sdk-version`, serta menghasilkan token anti-fraud **`O-BRUC-NTID`** setelah urutan `did` (`33554434`) → `iid` (`33554435`) → `cold_start` (`33554433`). Memvalidasi sertifikat APK via callback `cs/bd/o/b0` op `16777218` (`0x1000002`). | `oec_cs_si_a/b` di `signatures/legacy.py`; `O-BRUC-NTID` live via Unidbg `OecSigner.java` + `OecSignerPool.java` (`/oec_ntid`). |
| **`libpipo-security-sdk.so`** | ELF32 ARMv7, `.data` pointer indirection (23 slot) | Mengekspor JNI `com.bytedance.pipo.piposecuritysdk.Signature` (`nativeGenerateKeyPairAndCSR` @ `0x1e98`, `nativeGenerateSignature` @ `0x20c4`, `nativeVerifySignature` @ `0x21c4`). Memakai `EVP_PKEY_CTX_new_id(949)` (`NID_ED25519` dari `libttcrypto.so`), membentuk `CN=<merchant_id>_sep_<muid>` (`concatWithSep`), membuat CSR X.509 Ed25519 ke `POST pay.tokopediax.com/payment/v1/cert` → menghasilkan sertifikat bertanda tangan `CN=PIPO Intermediate CA` (`365` hari). | Implementasi Python Ed25519 + CSR di `flows/post_order.py` (`build_pipo_cert_payload`) & `client/order_post.py` (`ensure_pipo_cert`). |
| **`libEncryptor.so`** | ByteDance wire cipher v45.0.3 | Mengenkripsi payload JSON/gzip `device_register` dengan header tetap `tc\x05\x10\x00\x00` + `32` byte random + KDF SHA-512 ganda (`SHA512(SHA512(rand32) || secret64)`) → `AES-128-CBC` atas `SHA512(plain) || plain`. | Implementasi identik di `signatures/tt_encrypt.py` (`tt_encrypt`). |
| **`liborbuculum.so`** | SHA-256 `7e54862c...4d9e` | Validator/sandbox network native (`TTPOrbuNetworkCaller_initializeNativeValidator`, `updateNativeValidator`, `setNativeActivationState`, `processPredefinedFlow`, `_ZN14OrbuCodeEngine15verifyCodeBlockEjj`). | Validator alur data-flow dikontrol dari interceptor Java Orbu (`OrbuSandboxOkHttpInterceptor`). |
| **`libbd-install.so` & `libbdsword.so`** | ByteDance BDInstall & BdSword | Mengumpulkan parameter identifikasi perangkat native untuk `BdInstall` / `device_register`. | Dimuat di Unidbg (`BdInstallSigner.java`) untuk endpoint `/bd_in_infos`. |
| **`libpsiencrypt.so`** | PSI/AEAD PNS | Enkripsi privasi & utilitas `murmur3_32`, `sha256Hash`, `breakdownUrl`. | Dianalisa komparatif terhadap fungsi native target untuk verifikasi keselarasan hash & enkripsi. |

### 1.2 Stack Jaringan, TLS & Library Pendukung
- **`libsscronet.so`** (TTNet/Cronet `107.0.5273.2`, SHA-256 `eb4d79e1...b9ed7`): memasang BoringSSL custom verify (`SSL_CTX_set_custom_verify` @ `0x225ba0`), mengekspor `Cronet_CertVerify_DoVerifyV2` (`0x122e58`), `Cronet_Engine_SetOecOpaque` (`0x122988`), dan `Cronet_Engine_SetOecOpaqueFree`. Verifikasi sertifikat didelegasikan ke Android `X509TrustManagerExtensions`; dengan `overridePins="true"` di `res/xml/s.xml`, trafik TLS dapat diamati jika CA terpasang.
- **`libttboringssl.so` & `libttcrypto.so`**: mesin TLS & primitif kriptografi BoringSSL (`EVP_*`, `X509_verify_cert` RVA `0x660c4`, `SHA256_*`).
- **`libttmverify.so` & `libvcnverify.so`**: adapter custom TLS verifier media/VCN yang mendelegasikan verifikasi ke `Cronet_CertVerify_DoVerifyV2`.
- **`libpumbaa-network.so`, `liblynxsecurity.so`, `libfileprotect.so`, `libpns_crypto.so`, `libapplog_rust.so`, `libnpth_tls_monitor.so`**: observability `SandboxBridge`, verifikasi RSA-SHA256 bundle Lynx, enkripsi file lokal, kriptografi ECIES/ML-KEM-1024/X25519, prioritas AppLog Rust, dan monitor `pthread_key` (`libbytehook.so`).

---

## 2. Analisa Kelas Java & Smali Penting

### 2.1 Pipeline GraphQL & Akamai Bot Manager (`gql.tokopedia.com`)
| Kelas / File | Peran & Fakta Hasil Inspeksi |
|---|---|
| **`X/C55849LvS.java`** (`GqlAkamaiBotInterceptorTTNet`) & **`X/M05.smali`** | Menentukan operasi GQL mana yang wajib menyertakan `X-TKPD-AKAMAI` dan `X-acf-sensor-data`: `registercheck` (`rgsc`), `loginemailv2` (`login`), `otprequest` (`otp`), `otpvalidate` (`otp`), `loginaftersq` (`login`), `register` (`register`). Operasi seperti `validate_user_data` dan `generate_key` tidak masuk `X/M05.smali`. |
| **`X/Lzd.smali`** (`L931`) | Membangun `User-Agent` GQL persis berformat `"TokopediaPro/" + ver + " (Android; zh_CN) Cronet"` (`TokopediaPro/45.0.3 (Android; zh_CN) Cronet`). |
| **`X/M0H.smali`** | Menyimpan kunci `TKPDROID_HMAC_KEY = "Akfiew834298POinv"` untuk menghitung header `Authorization: TKPDROID ...` beserta `Content-MD5` dan `Date` zona WIB (`+07:00`). |
| **`X/U8X.java`** (`CYFMonitor`) | Mengumpulkan profil perangkat sistem ke string `"-1,uaend,-1,..."` (`heightPixels`, `widthPixels`, baterai, rotasi, locale, `android_id`, `adb_enabled`, properti `Build.*`) dan mendaftarkan listener touch/motion/orientasi. |
| **`X/C76735U8m.java` & `X/U8o`** | Membuat kunci sesi acak **AES-128** dan **HmacSHA256-256**, lalu mengenkripsi kedua kunci tersebut dengan `RSA/ECB/PKCS1PADDING` memakai public key tertanam. |
| **`X/U8f.smali`** (`C76728U8f.java`, `L788-L1127`) | Menyusun payload `3.1.0-1,2,-94,-100,...` hingga `-115` (`event_tag` 16 field: `key_sum, touch_sum, orient_sum, motion_sum, sum_0_3, elapsed_ms, key_cnt, touch_cnt, orient_cnt, motion_cnt, sensor_batch_us, build_us, -1, feistel_tag, started_ms, 0`), menghitung cipher Feistel 16 ronde (`v2 = sum timestamps`, `v10 = sum counts`), lalu mengenkripsi dengan `AES/CBC/PKCS5Padding` + `HmacSHA256` dengan separator `$` diakhiri `$$`. |
| **`VerificationFragment.smali`** (`L9567-L9580`) | Alur email `OTPValidateV2` mengirimkan string kosong `""` untuk `fpData`, `getSL`, `signature`, dan `timeUnix`. |

### 2.2 Telemetry Jaringan, PIPO Probe, Captcha & Orbu
| Kelas / File | Peran & Fakta Hasil Inspeksi |
|---|---|
| **`LX/V1j.smali`** (`NetworkUtils$NetworkType`) | Mendefinisikan konstanta integer `nt` untuk `ss_app_log`: `NONE=0`, `MOBILE=1`, `MOBILE_2G=2`, `MOBILE_3G=3`, `WIFI=4`, `MOBILE_4G=5`. |
| **`X/Yat.smali`** (`L940-L1040`) & **`X/307.smali`** (`PipoProbeInterceptor`) | `ProbeService` (`toko_cashier`) dipanggil saat `PaymentMethodsData` datang di `bill_info` awal (`POST pay.tokopediax.com/security/v1/psd/sample_info`), lalu `PipoProbeInterceptor` menempelkan header `rpc-persist-probe-id` pada request `/api/v1/trade/order/create` dan `/api/v1/trade/order/pay`. |
| **`com.bytedance.bdturing.verify.RiskControlService`** & **`com.tts.oecverify.verify.RiskControlService`** | Menangani challenge tipe `1`/`2`/`12` (`bdturing`) serta `2`/`15` (`oecverify`), membuka dialog WebView `DialogC148882oqg` / `DialogC148885oqj`, dan memicu header `Oec-Verify` / `X-Vc-Bdturing-Parameters` saat skor risk tinggi. |
| **`OrbuSandboxOkHttpInterceptor.java`** | Menghapus `x-tt-dataflow-id` dan mengirim metadata request ke `TTKOrbu.shouldInterceptTTKRequest()`, memblokir dengan `IOException` jika verdict block. |
| **`TkpdAuthInterceptorTTNet`** | Bug di aplikasi saat `accessToken == ""`: mengirim `Accounts-Authorization: Bearer ` (spasi di akhir), yang menyebabkan kegagalan `HTTP/2` di proxy MITM ketat jika HTTP/2 tidak dimatikan (`--set http2=false --set validate_inbound_headers=false`). |

---

## 3. Catatan Penting Unidbg & Verifikasi Sertifikat APK

Saat menjalankan `libmetasec_ov.so` dan `liboecsec_ov.so` di luar Android melalui Unidbg:
1. Kedua `.so` mengecek tanda tangan APK pemanggil lewat `PackageManager->getPackageInfo(..., 64)` (`GET_SIGNATURES`) dan JNI helper op `16777218` (`ms/bd/o/n0` & `cs/bd/o/b0`). Jika DalvikVM dibuat tanpa file `base.apk` atau `getPackageInfo` di-stub kosong, `sdi/get_token` atau generasi `O-BRUC-NTID` dapat gagal/terdeteksi anomali.
2. Method reflection (`toReflectedMethod`), field `Executable->artMethod:J`, `PackageInfo->firstInstallTime/lastUpdateTime:J`, `KeyProperties->KEY_ALGORITHM_*`, `KeyPairGenerator->getInstance`, dan `getSystemService("telephony")` harus ditangani konsisten di `SignerServer.DeviceJni` agar eksekusi native berjalan bersih tanpa `BackendException`.
