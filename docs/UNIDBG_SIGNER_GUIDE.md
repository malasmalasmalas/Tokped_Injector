# Panduan Teknis Layanan Signer Unidbg (`unidbg_signer/`)

Komponen `unidbg_signer/` adalah layanan HTTP lokal berbasis **Unidbg (ARM32 + Unicorn2)** dan **JDK 17** untuk mengeksekusi langsung native library ARMv7 (`armeabi-v7a`) milik `com.tokopedia.tkpd` v45.0.3 (`versionCode=320450003`, `aid=573733`) di luar perangkat Android nyata.

---

## 1. Struktur Direktori

```text
unidbg_signer/
├── start_signer.sh                         # Launcher (auto-compile jika kelas belum ada)
├── jars/                                   # 17 dependensi JAR (Unidbg 0.9.10-SNAPSHOT, Unicorn, FastJSON2, dll.)
├── libs/                                   # Binary native target (armeabi-v7a) + base.apk v45.0.3
│   ├── base.apk                            # APK utama untuk verifikasi PackageManager / signatures & hash APK
│   ├── libc++_shared.so
│   ├── libbd-install.so                    # Collector hardware native BDInstall
│   ├── libbdsword.so                       # Pendukung BDInstall
│   ├── libttcrypto.so                      # Primitif kripto BoringSSL/ByteDance
│   ├── libmetasec_ov.so                    # MetaSec SDK v05.02.04-alpha.8-ov-android
│   └── liboecsec_ov.so                     # OECSec SDK v10.01.17-ov-android_V27
└── runner/
    ├── pom.xml                             # Deskriptor Maven Java 17
    └── src/main/java/tkpd/
        ├── SignerPaths.java                # Resolver path portabel via TKPD_SIGNER_HOME / -Dtkpd.signer.home
        ├── AndroidEnvHelper.java           # Spoof /proc, /sys, SystemPropertyHook, Build.*, mapping base.apk
        ├── BdInstallSigner.java            # Wrapper libbd-install.so -> JNIUtils.getInInfos(...)
        ├── MsSigner.java                   # Lifecycle VM libmetasec_ov.so (bootstrap /sdi_token + sign op 50331649)
        ├── MsSignerPool.java               # LRU cache per-device untuk MsSigner (maks 6 VM aktif)
        ├── OecSigner.java                  # Lifecycle VM liboecsec_ov.so (getNativeOecCallbackAddress -> O-BRUC-NTID)
        ├── OecSignerPool.java              # LRU cache per-device untuk OecSigner (maks 6 VM aktif)
        ├── SignerServer.java               # HTTP server (127.0.0.1:18081) + DeviceJni (callback JNI & HTTP proxy)
        ├── RunnerTest.java                 # Harness CLI mandiri untuk debugging MetaSec (libmetasec_ov.so)
        └── OecTest.java                    # Harness CLI mandiri untuk debugging OECSec (liboecsec_ov.so)
```

---

## 2. Cara Kompilasi & Menjalankan

### 2.1 Linux / macOS (`bash`)
```bash
chmod +x unidbg_signer/start_signer.sh
./unidbg_signer/start_signer.sh
```
Script akan otomatis mengompilasi `runner/src/main/java/tkpd/*.java` dengan `javac --release 17` jika `SignerServer.class` belum tersedia, lalu menjalankan server pada `127.0.0.1:18081` (dapat diubah via `TKPD_SIGNER_HOST` dan `TKPD_SIGNER_PORT`).

### 2.2 Kompilasi Manual (`javac` Java 17+)
Di Linux/macOS:
```bash
cd unidbg_signer
mkdir -p runner/target/classes
javac --release 17 -encoding UTF-8 -cp "jars/*" -d runner/target/classes runner/src/main/java/tkpd/*.java
java -Xmx1024m -Dtkpd.signer.home="$(pwd)" \
  -Djdk.http.auth.tunneling.disabledSchemes="" \
  -Djdk.http.auth.proxying.disabledSchemes="" \
  -cp "runner/target/classes:jars/*" tkpd.SignerServer
```
Di Windows (`pwsh`/`cmd`):
```powershell
cd unidbg_signer
New-Item -ItemType Directory -Force runner\target\classes | Out-Null
javac --release 17 -encoding UTF-8 -cp "jars/*" -d runner\target\classes runner\src\main\java\tkpd\*.java
java -Xmx1024m -Dtkpd.signer.home="$PWD" `
  -Djdk.http.auth.tunneling.disabledSchemes="" `
  -Djdk.http.auth.proxying.disabledSchemes="" `
  -cp "runner\target\classes;jars\*" tkpd.SignerServer
```
Catatan flag JVM: `-Djdk.http.auth.tunneling.disabledSchemes=""` dan `-Djdk.http.auth.proxying.disabledSchemes=""` wajib agar `HttpURLConnection` Java tetap mengirim kredensial `Proxy-Authorization` HTTP Basic saat memakai proxy upstream (`user:pass@host:port`).

---

## 3. Penjabaran Kelas & Peran Setiap File Java

| File | Peran Utama | Detail Teknis |
|---|---|---|
| `SignerPaths.java` | Resolusi Direktori Portabel | Membaca `-Dtkpd.signer.home`, env `TKPD_SIGNER_HOME` / `TKPD_UNIDBG_HOME`, atau fallback otomatis mendeteksi folder kerja yang memiliki subdirektori `libs/` + `jars/`. |
| `AndroidEnvHelper.java` | Simulasi Kernel & Properti Android | Memasang `SystemPropertyHook` (`ro.product.*`, `ro.build.*`, `ro.hardware`, `ro.board.platform`, `ro.kernel.qemu=0`, `ro.product.cpu.abi=armeabi-v7a`, operator `51010` Telkomsel, timezone `Asia/Jakarta`), dan mendaftarkan `IOResolver` untuk `/proc/cpuinfo`, `/proc/meminfo`, `/proc/version`, `/proc/self/status`, `/proc/stat`, `/proc/uptime`, `/proc/tty/drivers`, `/sys/devices/system/cpu/*`, `/sys/class/power_supply/battery/*`, serta memetakan `/data/app/com.tokopedia.tkpd/base.apk` ke `libs/base.apk`. |
| `BdInstallSigner.java` | Native Collector `device_register` | Memuat `libc++_shared.so`, `libttcrypto.so`, `libbdsword.so`, `libbd-install.so` dengan DalvikVM terikat ke `base.apk`, menyediakan hook `org/json/JSONObject->{put,optString,has}`, lalu memanggil JNI `com/bytedance/bdinstall/util/JNIUtils->getInInfos(Lorg/json/JSONObject;JLjava/lang/String;)I`. |
| `MsSigner.java` | Bootstrap & Signing MetaSec | Memuat `libmetasec_ov.so`, menginisialisasi kelas `ms/bd/o/k` (`a0`, `MS`), menjalankan init (`16777219`, `67108865`, `67108866`, `33554441`, `33554433` `cold_start`, `33554434` `did`, `33554435` `iid`, `33554433` `foreground`), menjalankan thread background Unidbg hingga `/sdi/get_token` & `/ri/report` selesai, memindai memori heap pola `573733-0-0-sdi":"(A[A-Za-z0-9_-]{24})"` untuk membaca `device_token`, dan memanggil op `50331649` untuk menandatangani request live (`X-Gorgon`, `X-Khronos`, `X-Ladon`, `X-Argus`). |
| `OecSigner.java` | Generator `O-BRUC-NTID` | Memuat `liboecsec_ov.so`, meregistrasi hierarki `CSProxy` -> `cs/bd/o/o` -> `CS`, menjalankan init (`16777219`, `16777220`, `67108865` dengan `OEC_LIC`, `67108866`, `did`/`iid`/`cold_start`), lalu mengambil pointer fungsi native via `CSManagerUtils.getNativeOecCallbackAddress()` dan memanggilnya langsung dengan `(url, headers_crlf, 6, 1000000)` untuk memperoleh string `"O-BRUC-NTID\r\n..."`. |
| `MsSignerPool.java` / `OecSignerPool.java` | Pooling VM per Device | Menyimpan hingga `6` instance emulator LRU per pasangan `device_id|iid` agar request `/ms_sign` dan `/oec_ntid` tidak perlu mengulang cold-start VM di setiap request API. |
| `SignerServer.java` | HTTP Server + `DeviceJni` | Menyediakan `HttpServer` (`FixedThreadPool(8)`) pada `127.0.0.1:18081`, menyuntik `ThreadLocal<PasswordAuthentication>` untuk proxy sticky per-thread tanpa bentrok antarkredensial, memetakan signature APK asli (`vm.getSignatures()` pada callback `16777218`), `SharedPreferences` (`16777250`/`16777251`), jaringan JNI (`196609`), `ConnectivityManager`, `CameraManager`, `MediaDrm`, serta `toReflectedMethod` / `Executable->artMethod`. |

---

## 4. Kontrak Endpoint HTTP JSON (`SignerServer`)

Keempat endpoint menerima `POST` JSON dengan parameter metadata perangkat opsional (`device_id`, `iid`, `openudid`, `user_agent`, `proxy`, `brand`, `manufacturer`, `model`, `os_version`, `os_api`, `width`, `height`, `dpi`, `boot_time`, `last_install_time`, `build_*`, `cpu_model`):

1. **`POST /bd_in_infos`**
   - Input tambahan: `flags` (default `255`), `extra`, `header` (JSON awal).
   - Output: `{"ok": true, "ret": 0, "fields": {...}}` berisi field hardware native yang disisipkan ke body `/service/2/device_register/`.
2. **`POST /sdi_token`**
   - Selalu membuat instance VM baru (`forceFresh=true`) agar bootstrap ke `mssdk-sg.byteoversea.com` berjalan via proxy device terkait.
   - Output: `{"ok": true, "device_id": "...", "iid": "...", "device_token": "A...", "sdi_hex": "..."}`.
3. **`POST /ms_sign`**
   - Input tambahan: `url`, `headers` (map header request tanpa `x-gorgon`/`x-argus`/`x-khronos`/`x-ladon`).
   - Output: `{"ok": true, "headers": {"X-Gorgon": "...", "X-Khronos": "...", "X-Ladon": "...", "X-Argus": "..."}, "device_token": "A..."}`.
4. **`POST /oec_ntid`**
   - Input tambahan: `url`, `headers` (format `k1\r\nv1\r\nk2\r\nv2` lowercase tanpa `host`/`connection`/`o-bruc-ntid`).
   - Output: `{"ok": true, "o_bruc_ntid": "...", "raw_out": "O-BRUC-NTID\r\n..."}`.
