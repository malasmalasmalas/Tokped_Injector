package tkpd;

import com.alibaba.fastjson2.JSON;
import com.alibaba.fastjson2.JSONObject;
import com.github.unidbg.AndroidEmulator;
import com.github.unidbg.arm.backend.Unicorn2Factory;
import com.github.unidbg.linux.android.AndroidEmulatorBuilder;
import com.github.unidbg.linux.android.AndroidResolver;
import com.github.unidbg.linux.android.dvm.AbstractJni;
import com.github.unidbg.linux.android.dvm.BaseVM;
import com.github.unidbg.linux.android.dvm.DalvikModule;
import com.github.unidbg.linux.android.dvm.DvmClass;
import com.github.unidbg.linux.android.dvm.DvmObject;
import com.github.unidbg.linux.android.dvm.StringObject;
import com.github.unidbg.linux.android.dvm.VM;
import com.github.unidbg.linux.android.dvm.VaList;
import com.github.unidbg.linux.android.dvm.api.PackageInfo;
import com.github.unidbg.linux.android.dvm.api.Signature;
import com.github.unidbg.linux.android.dvm.array.ArrayObject;
import com.github.unidbg.linux.android.dvm.array.ByteArray;
import com.github.unidbg.linux.android.dvm.array.FloatArray;
import com.github.unidbg.linux.android.dvm.array.IntArray;
import com.github.unidbg.linux.android.dvm.jni.ProxyDvmObject;
import com.github.unidbg.linux.android.dvm.wrapper.DvmBoolean;
import com.github.unidbg.linux.android.dvm.wrapper.DvmInteger;
import com.github.unidbg.linux.android.dvm.wrapper.DvmLong;
import com.github.unidbg.memory.Memory;
import com.github.unidbg.memory.MemoryMap;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import unicorn.UnicornConst;

import java.io.File;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.Authenticator;
import java.net.HttpURLConnection;
import java.net.InetSocketAddress;
import java.net.PasswordAuthentication;
import java.net.Proxy;
import java.net.URI;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.HexFormat;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public class SignerServer {
    private static final String LIC = "9m01Y9qtzrj+gbegV51iQE9+WC3nBYkeXKlM+8fPcfAh4SR8WhXhehX82JrdiKcMlxnwmp0ELlJo9KE+a31DSA0srRzkIVj3g4bppqG5aGm/9Se7ZYrZO1tuvJ6q2ujcm78paKwnwKeRmifnf3pwmD6aKhbBUaKCq8wRux3zPj0gJqxj82VlgKw/e9jYN1/ZyiOCnqNBsqHAK0e2TL6F4OvxcBPpmbyh1WswO62faMtgqfYwdzJsUOVBq+V8g3Byi3gH0K0OE8v6CUkQSk5rLCGEuRanf0AanDPp8XONP57q3Hq634tfpedn9m9nqDjpoe68eiOn0x8rMmc/p8e7qXHQepHXxwuzgiV0JQ6eEqHTr7iUD/iYt4t0taIJEodiyVdHKQ==";
    private static final String SETTINGS = "5d3a57922d5da57e49f3625d79d0d4669632612f6582c496d8487843468bbb85fcbe5f71fde92348b08d9efdd9971c3040dcbab55c2b2843";
    private static final OecSignerPool OEC_POOL = new OecSignerPool(6);
    private static final BdInstallSigner BD_SIGNER = new BdInstallSigner();
    private static final MsSignerPool MS_POOL = new MsSignerPool(6);
    private static final Pattern SDI_JSON_PAT = Pattern.compile("573733-0-0-sdi\":\"(A[A-Za-z0-9_-]{24})\"");
    private static final ThreadLocal<PasswordAuthentication> THREAD_PROXY_AUTH = new ThreadLocal<>();
    static {
        Authenticator.setDefault(new Authenticator() {
            @Override
            protected PasswordAuthentication getPasswordAuthentication() {
                return getRequestorType() == RequestorType.PROXY ? THREAD_PROXY_AUTH.get() : null;
            }
        });
    }

    static class DeviceJni extends AbstractJni {
        final Map<String, String> prefs = new HashMap<>();
        final String androidId;
        final String userAgent;
        final String proxyUrl;
        final File dataDir;
        final String brand;
        final String model;
        final String osVersion;
        final int osApi;
        final int widthPx;
        final int heightPx;
        final int dpi;
        JSONObject buildMeta = null;
        volatile String sdiRespHex = "";
        volatile boolean riReported = false;

        DeviceJni withBuildMeta(JSONObject req) {
            this.buildMeta = req;
            return this;
        }

        DeviceJni(String androidId, String userAgent, String proxyUrl, File dataDir) {
            this(androidId, userAgent, proxyUrl, dataDir, "realme", "RMX2189", "13", 33, 1080, 2280, 440);
        }

        DeviceJni(String androidId, String userAgent, String proxyUrl, File dataDir,
                  String brand, String model, String osVersion, int osApi, int widthPx, int heightPx, int dpi) {
            this.dataDir = dataDir;
            this.androidId = androidId;
            this.userAgent = userAgent;
            this.proxyUrl = proxyUrl;
            this.brand = (brand != null && !brand.isEmpty()) ? brand : "realme";
            this.model = (model != null && !model.isEmpty()) ? model : "RMX2189";
            this.osVersion = (osVersion != null && !osVersion.isEmpty()) ? osVersion : "13";
            this.osApi = osApi > 0 ? osApi : 33;
            this.widthPx = widthPx > 0 ? widthPx : 1080;
            this.heightPx = heightPx > 0 ? heightPx : 2280;
            this.dpi = dpi > 0 ? dpi : 440;
        }

        private PasswordAuthentication proxyCreds() {
            if (proxyUrl == null || proxyUrl.isEmpty()) return null;
            URI u = URI.create(proxyUrl);
            String userInfo = u.getUserInfo();
            if (userInfo != null && userInfo.contains(":")) {
                String[] parts = userInfo.split(":", 2);
                return new PasswordAuthentication(parts[0], parts[1].toCharArray());
            }
            return null;
        }

        private HttpURLConnection openConn(String urlStr) throws Exception {
            URL url = new URL(urlStr);
            if (proxyUrl != null && !proxyUrl.isEmpty()) {
                URI u = URI.create(proxyUrl);
                Proxy proxy = new Proxy(Proxy.Type.HTTP, new InetSocketAddress(u.getHost(), u.getPort()));
                return (HttpURLConnection) url.openConnection(proxy);
            }
            return (HttpURLConnection) url.openConnection();
        }

        @Override
        public DvmObject<?> newObjectV(BaseVM vm, DvmClass dvmClass, String signature, VaList vaList) {
            if (signature.equals("android/media/MediaDrm-><init>(Ljava/util/UUID;)V")) return dvmClass.newObject(null);
            if (signature.equals("java/util/UUID-><init>(JJ)V")) {
                return dvmClass.newObject(new UUID(vaList.getLongArg(0), vaList.getLongArg(1)));
            }
            if (signature.equals("android/net/NetworkRequest$Builder-><init>()V")) return dvmClass.newObject(null);
            return super.newObjectV(vm, dvmClass, signature, vaList);
        }

        @Override
        public boolean callBooleanMethodV(BaseVM vm, DvmObject<?> dvmObject, String signature, VaList vaList) {
            if (signature.equals("java/lang/Boolean->booleanValue()Z")) return Boolean.TRUE.equals(dvmObject.getValue());
            if (signature.equals("android/net/NetworkCapabilities->hasTransport(I)Z")) return true;
            return super.callBooleanMethodV(vm, dvmObject, signature, vaList);
        }

        @Override
        public DvmObject<?> toReflectedMethod(BaseVM vm, DvmClass dvmClass, String signature) {
            return vm.resolveClass("java/lang/reflect/Method", vm.resolveClass("java/lang/reflect/Executable")).newObject(signature);
        }

        @Override
        public int callIntMethodV(BaseVM vm, DvmObject<?> dvmObject, String signature, VaList vaList) {
            if (signature.equals("java/lang/reflect/Method->getModifiers()I")) {
                String sig = String.valueOf(dvmObject.getValue());
                return sig.contains("MS->") || sig.contains("a0->") || sig.contains("CS->") || sig.contains("o->") ? (java.lang.reflect.Modifier.PUBLIC | java.lang.reflect.Modifier.STATIC | java.lang.reflect.Modifier.FINAL) : java.lang.reflect.Modifier.PUBLIC;
            }
            return super.callIntMethodV(vm, dvmObject, signature, vaList);
        }

        @Override
        public void callVoidMethodV(BaseVM vm, DvmObject<?> dvmObject, String signature, VaList vaList) {
            if (signature.startsWith("android/media/MediaDrm->")) return;
            if (signature.endsWith("->Francies()V")) return;
            super.callVoidMethodV(vm, dvmObject, signature, vaList);
        }

        @Override
        public void callStaticVoidMethodV(BaseVM vm, DvmClass dvmClass, String signature, VaList vaList) {
            if (signature.equals("com/bytedance/mobsec/metasec/ov/MS->Louis()V") ||
                signature.equals("com/bytedance/mobsec/metasec/ov/MS->Bill()V") ||
                signature.equals("com/bytedance/mobsec/metasec/ov/MS->Zeoy()V") ||
                signature.equals("ms/bd/o/a0->Louis()V") ||
                signature.equals("ms/bd/o/a0->Bill()V") ||
                signature.equals("ms/bd/o/a0->Zeoy()V") ||
                signature.equals("com/tts/mobsec/oecsec/ov/CS->Louis()V") ||
                signature.equals("com/tts/mobsec/oecsec/ov/CS->Bill()V") ||
                signature.equals("com/tts/mobsec/oecsec/ov/CS->Zeoy()V") ||
                signature.equals("cs/bd/o/o->Louis()V") ||
                signature.equals("cs/bd/o/o->Bill()V") ||
                signature.equals("cs/bd/o/o->Zeoy()V") ||
                signature.equals("ms/bd/o/c5->a(Ljava/lang/reflect/Method;)V")) {
                return;
            }
            super.callStaticVoidMethodV(vm, dvmClass, signature, vaList);
        }

        @Override
        public int getStaticIntField(BaseVM vm, DvmClass dvmClass, String signature) {
            if (signature.equals("android/os/Build$VERSION->SDK_INT:I")) return osApi;
            if (signature.endsWith("->REQUEST_AVAILABLE_CAPABILITIES_MANUAL_SENSOR:I")) return 1;
            if (signature.endsWith("->LENS_FACING_FRONT:I")) return 0;
            if (signature.endsWith("->LENS_FACING_BACK:I")) return 1;
            return super.getStaticIntField(vm, dvmClass, signature);
        }

        @Override
        public DvmObject<?> getStaticObjectField(BaseVM vm, DvmClass dvmClass, String signature) {
            if (signature.startsWith("android/hardware/camera2/CameraCharacteristics->")) {
                String fn = signature.substring(signature.indexOf("->") + 2, signature.indexOf(":"));
                return vm.resolveClass("android/hardware/camera2/CameraCharacteristics").newObject(fn);
            }
            if (signature.equals("android/os/Build->MODEL:Ljava/lang/String;")) return new StringObject(vm, model);
            if (signature.equals("android/os/Build->BRAND:Ljava/lang/String;") ||
                signature.equals("android/os/Build->MANUFACTURER:Ljava/lang/String;")) return new StringObject(vm, brand);
            if (signature.equals("android/os/Build->DEVICE:Ljava/lang/String;")) return new StringObject(vm, AndroidEnvHelper.pickMeta(buildMeta, "build_device", AndroidEnvHelper.cleanCodename(model)));
            if (signature.equals("android/os/Build->PRODUCT:Ljava/lang/String;")) return new StringObject(vm, AndroidEnvHelper.pickMeta(buildMeta, "build_product", AndroidEnvHelper.cleanCodename(model)));
            if (signature.equals("android/os/Build->HARDWARE:Ljava/lang/String;")) return new StringObject(vm, AndroidEnvHelper.pickMeta(buildMeta, "build_hardware", AndroidEnvHelper.resolveSoc(androidId, brand)[0]));
            if (signature.equals("android/os/Build->BOARD:Ljava/lang/String;")) return new StringObject(vm, AndroidEnvHelper.pickMeta(buildMeta, "build_board", AndroidEnvHelper.resolveSoc(androidId, brand)[1]));
            if (signature.equals("android/os/Build->BOOTLOADER:Ljava/lang/String;")) return new StringObject(vm, AndroidEnvHelper.pickMeta(buildMeta, "build_bootloader", AndroidEnvHelper.buildBootloader(brand, model, androidId)));
            if (signature.equals("android/os/Build->ID:Ljava/lang/String;") ||
                signature.equals("android/os/Build->DISPLAY:Ljava/lang/String;")) return new StringObject(vm, AndroidEnvHelper.pickMeta(buildMeta, "build_id", "TQ2A.230305.008"));
            if (signature.equals("android/os/Build->TAGS:Ljava/lang/String;")) return new StringObject(vm, "release-keys");
            if (signature.equals("android/os/Build->TYPE:Ljava/lang/String;")) return new StringObject(vm, "user");
            if (signature.equals("android/os/Build->USER:Ljava/lang/String;")) return new StringObject(vm, "android-build");
            if (signature.equals("android/os/Build->HOST:Ljava/lang/String;")) return new StringObject(vm, AndroidEnvHelper.pickMeta(buildMeta, "build_host", "abfarm-release-build01"));
            if (signature.equals("android/os/Build->FINGERPRINT:Ljava/lang/String;")) return new StringObject(vm, AndroidEnvHelper.pickMeta(buildMeta, "build_fingerprint", AndroidEnvHelper.buildFingerprint(brand, model, osVersion, androidId)));
            if (signature.equals("android/os/Build$VERSION->INCREMENTAL:Ljava/lang/String;")) return new StringObject(vm, AndroidEnvHelper.pickMeta(buildMeta, "build_incremental", "1670000001"));
            if (signature.equals("android/os/Build->SUPPORTED_ABIS:[Ljava/lang/String;")) return new ArrayObject(new StringObject(vm, "arm64-v8a"), new StringObject(vm, "armeabi-v7a"), new StringObject(vm, "armeabi"));
            if (signature.equals("android/os/Build$VERSION->RELEASE:Ljava/lang/String;")) return new StringObject(vm, osVersion);
            if (signature.equals("android/media/MediaDrm->PROPERTY_DEVICE_UNIQUE_ID:Ljava/lang/String;")) return new StringObject(vm, "deviceUniqueId");
            if (signature.equals("android/security/keystore/KeyProperties->KEY_ALGORITHM_EC:Ljava/lang/String;")) return new StringObject(vm, "EC");
            if (signature.equals("android/security/keystore/KeyProperties->KEY_ALGORITHM_RSA:Ljava/lang/String;")) return new StringObject(vm, "RSA");
            if (signature.equals("android/security/keystore/KeyProperties->KEY_ALGORITHM_AES:Ljava/lang/String;")) return new StringObject(vm, "AES");
            if (signature.startsWith("android/provider/Settings$") && signature.endsWith(":Ljava/lang/String;")) {
                return new StringObject(vm, signature.substring(signature.indexOf("->") + 2, signature.indexOf(":")).toLowerCase());
            }
            if (signature.startsWith("android/content/Context->") && signature.endsWith("_SERVICE:Ljava/lang/String;")) {
                return new StringObject(vm, signature.substring(signature.indexOf("->") + 2, signature.indexOf("_SERVICE:")).toLowerCase());
            }
            return super.getStaticObjectField(vm, dvmClass, signature);
        }

        @Override
        public long callStaticLongMethodV(BaseVM vm, DvmClass dvmClass, String signature, VaList vaList) {
            if (signature.equals("java/lang/System->currentTimeMillis()J")) return System.currentTimeMillis();
            if (signature.equals("java/lang/System->nanoTime()J")) return System.nanoTime();
            if (signature.equals("android/os/SystemClock->uptimeMillis()J") ||
                signature.equals("android/os/SystemClock->elapsedRealtime()J")) {
                long bootSec = AndroidEnvHelper.resolveBootSec(androidId, buildMeta);
                return Math.max(60_000L, (System.currentTimeMillis() / 1000L - bootSec) * 1000L);
            }
            if (signature.equals("android/os/SystemClock->elapsedRealtimeNanos()J")) {
                long bootSec = AndroidEnvHelper.resolveBootSec(androidId, buildMeta);
                return Math.max(60_000L, (System.currentTimeMillis() / 1000L - bootSec) * 1000L) * 1_000_000L;
            }
            return super.callStaticLongMethodV(vm, dvmClass, signature, vaList);
        }

        @Override
        public int callStaticIntMethodV(BaseVM vm, DvmClass dvmClass, String signature, VaList vaList) {
            if (signature.startsWith("android/provider/Settings$")) return 0;
            return super.callStaticIntMethodV(vm, dvmClass, signature, vaList);
        }

        @Override
        public DvmObject<?> getObjectField(BaseVM vm, DvmObject<?> dvmObject, String signature) {
            if (dvmObject instanceof PackageInfo) {
                if ("android/content/pm/PackageInfo->versionName:Ljava/lang/String;".equals(signature)) return new StringObject(vm, "45.0.3");
                return super.getObjectField(vm, dvmObject, signature);
            }
            if (signature.equals("android/content/pm/ApplicationInfo->sourceDir:Ljava/lang/String;") ||
                signature.equals("android/content/pm/ApplicationInfo->publicSourceDir:Ljava/lang/String;")) {
                return new StringObject(vm, "/data/app/com.tokopedia.tkpd/base.apk");
            }
            if (signature.equals("android/content/pm/PackageInfo->versionName:Ljava/lang/String;")) return new StringObject(vm, "45.0.3");
            if (signature.equals("android/content/pm/ApplicationInfo->dataDir:Ljava/lang/String;")) {
                return new StringObject(vm, "/data/data/com.tokopedia.tkpd");
            }
            return super.getObjectField(vm, dvmObject, signature);
        }

        @Override
        public int getIntField(BaseVM vm, DvmObject<?> dvmObject, String signature) {
            if (signature.equals("android/content/pm/PackageInfo->versionCode:I")) return 320450003;
            if (signature.equals("android/content/pm/ApplicationInfo->flags:I")) return 0;
            return super.getIntField(vm, dvmObject, signature);
        }

        @Override
        public long getLongField(BaseVM vm, DvmObject<?> dvmObject, String signature) {
            if ("java/lang/reflect/Executable->artMethod:J".equals(signature) ||
                "java/lang/reflect/AbstractMethod->artMethod:J".equals(signature)) {
                return 0L;
            }
            if ("android/content/pm/PackageInfo->firstInstallTime:J".equals(signature) ||
                "android/content/pm/PackageInfo->lastUpdateTime:J".equals(signature)) {
                return AndroidEnvHelper.resolveInstallSec(androidId, buildMeta) * 1000L;
            }
            return super.getLongField(vm, dvmObject, signature);
        }

        @Override
        public long callLongMethodV(BaseVM vm, DvmObject<?> dvmObject, String signature, VaList vaList) {
            if (signature.equals("java/lang/Long->longValue()J") && dvmObject.getValue() instanceof Number) {
                return ((Number) dvmObject.getValue()).longValue();
            }
            return super.callLongMethodV(vm, dvmObject, signature, vaList);
        }

        @Override
        public DvmObject<?> callStaticObjectMethodV(BaseVM vm, DvmClass dvmClass, String signature, VaList vaList) {
            if (signature.equals("java/lang/Boolean->valueOf(Z)Ljava/lang/Boolean;")) return ProxyDvmObject.createObject(vm, Boolean.valueOf(vaList.getIntArg(0) != 0));
            if (signature.equals("java/lang/Integer->valueOf(I)Ljava/lang/Integer;")) return ProxyDvmObject.createObject(vm, Integer.valueOf(vaList.getIntArg(0)));
            if (signature.equals("java/lang/Long->valueOf(J)Ljava/lang/Long;")) return DvmLong.valueOf(vm, vaList.getLongArg(0));
            if (signature.equals("java/lang/System->getProperty(Ljava/lang/String;)Ljava/lang/String;")) {
                String key = String.valueOf(vaList.getObjectArg(0).getValue());
                if ("http.agent".equals(key)) return new StringObject(vm, userAgent);
                if ("java.vm.version".equals(key)) return new StringObject(vm, "2.1.0");
                return new StringObject(vm, "");
            }
            if (signature.equals("java/lang/Thread->currentThread()Ljava/lang/Thread;")) return vm.resolveClass("java/lang/Thread").newObject(Thread.currentThread());
            if (signature.equals("java/lang/Class->forName(Ljava/lang/String;)Ljava/lang/Class;")) {
                String cname = String.valueOf(vaList.getObjectArg(0).getValue());
                return (cname.startsWith("android.") || cname.startsWith("java.")) ? vm.resolveClass(cname.replace(".", "/")) : null;
            }
            if (signature.equals("android/net/Uri->parse(Ljava/lang/String;)Landroid/net/Uri;")) return vm.resolveClass("android/net/Uri").newObject(vaList.getObjectArg(0).getValue());
            if (signature.equals("android/provider/Settings$Secure->getString(Landroid/content/ContentResolver;Ljava/lang/String;)Ljava/lang/String;")) return new StringObject(vm, androidId);
            if (signature.equals("java/security/KeyPairGenerator->getInstance(Ljava/lang/String;Ljava/lang/String;)Ljava/security/KeyPairGenerator;")) return null;
            if (signature.endsWith("->b(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;")) {
                int i = vaList.getIntArg(0);
                DvmObject<?> sObj = vaList.getObjectArg(3);
                DvmObject<?> obj = vaList.getObjectArg(4);
                String s = sObj != null ? String.valueOf(sObj.getValue()) : null;
                if (i == 65537) return new StringObject(vm, "45.0.3");
                if (i == 65538) return new StringObject(vm, "com.tokopedia.tkpd");
                if (i == 65539) return new StringObject(vm, dataDir.getAbsolutePath());
                if (i == 16777241 || i == 33554433 || i == 33554434 || i == 50331649) {
                    return ProxyDvmObject.createObject(vm, Boolean.TRUE);
                }
                if (i == 16777250) {
                    String key = obj != null ? String.valueOf(obj.getValue()) : "";
                    String val = prefs.get(s + "|" + key);
                    return val != null ? new StringObject(vm, val) : null;
                }
                if (i == 16777251) {
                    String pk = s != null ? s.replace(":", "|") : "";
                    prefs.put(pk, obj != null ? String.valueOf(obj.getValue()) : "");
                    return null;
                }
                if (i == 196609) {
                    DvmObject<?>[] arr = ((ArrayObject) obj).getValue();
                    byte[] body = (byte[]) arr[0].getValue();
                    THREAD_PROXY_AUTH.set(proxyCreds());
                    try {
                        for (int attempt = 0; attempt < 2; attempt++) {
                            try {
                                HttpURLConnection conn = openConn(s);
                                conn.setRequestMethod("POST");
                                conn.setDoOutput(true);
                                conn.setConnectTimeout(8000);
                                conn.setReadTimeout(8000);
                                conn.setRequestProperty("Content-Type", "application/octet-stream");
                                conn.setRequestProperty("User-Agent", userAgent);
                                try (OutputStream os = conn.getOutputStream()) { os.write(body); }
                                int code = conn.getResponseCode();
                                InputStream is = code < 400 ? conn.getInputStream() : conn.getErrorStream();
                                byte[] resp = is != null ? is.readAllBytes() : new byte[0];
                                System.err.println("[196609] " + s + " -> " + code + " (" + resp.length + "B)");
                                if (s != null && s.contains("sdi/get_token") && code == 200) {
                                    sdiRespHex = HexFormat.of().formatHex(resp);
                                }
                                if (s != null && s.contains("ri/report") && code == 200) {
                                    riReported = true;
                                }
                                return new ArrayObject(new StringObject(vm, String.valueOf(code)), new ByteArray(vm, resp));
                            } catch (Exception e) {
                                System.err.println("[196609 ERR attempt " + attempt + "] " + s + " -> " + e);
                            }
                        }
                    } finally {
                        THREAD_PROXY_AUTH.remove();
                    }
                    return null;
                }
                if (i == 16777221) return new StringObject(vm, String.valueOf(dpi));
                if (i == 16777225) return new StringObject(vm, "Asia/Jakarta,7");
                if (i == 16777239) return new StringObject(vm, String.valueOf(45 + Math.abs(androidId.hashCode()) % 40));
                if (i == 16777253) return new StringObject(vm, UUID.randomUUID().toString());
                if (i == 16777268) return DvmBoolean.valueOf(vm, false);
                if (i == 16777266) return DvmBoolean.valueOf(vm, true);
                if (i == 16777269) {
                    java.util.concurrent.ThreadLocalRandom r = java.util.concurrent.ThreadLocalRandom.current();
                    return new FloatArray(vm, new float[]{
                        0.10f + (float) r.nextDouble(-0.08, 0.08),
                        -0.04f + (float) r.nextDouble(-0.08, 0.08),
                        9.78f + (float) r.nextDouble(-0.06, 0.06),
                        (float) r.nextDouble(-0.03, 0.03),
                        (float) r.nextDouble(-0.03, 0.03),
                        (float) r.nextDouble(-0.02, 0.02)
                    });
                }
                if (i == 16777223) return DvmInteger.valueOf(vm, 2);
                if (i == 16777232) return new StringObject(vm, "320450003");
                if (i == 16777233) return new StringObject(vm, "45.0.3");
                if (i == 16777238) return new StringObject(vm, "com.tokopedia.tkpd");
                if (i == 16777242) return new StringObject(vm, "in_ID");
                if (i == 16777244) return new StringObject(vm, "[\"8.8.8.8\",\"8.8.4.4\"]");
                if (i == 16777245) return DvmBoolean.valueOf(vm, true);
                if (i == 16777246) return DvmInteger.valueOf(vm, 62 + Math.abs(androidId.hashCode()) % 36);
                if (i == 67108865) return DvmBoolean.valueOf(vm, true);
                if (i == 268435457) return new StringObject(vm, widthPx + "*" + heightPx);
                if (i == 268435467) return new IntArray(vm, new int[]{1, 1});
                if (i == 16777279) return null;
                if (i == 16777217) return new StringObject(vm, "/data/app/com.tokopedia.tkpd/base.apk");
                if (i == 16777218) {
                    var metas = vm.getSignatures();
                    if (metas != null && metas.length > 0) {
                        return new ByteArray(vm, new Signature(vm, metas[0]).toByteArray());
                    }
                    return null;
                }
                if (i == 16777280) {
                    long tsOffset = 1000L + (Math.abs(androidId.hashCode()) % 50000L);
                    return DvmLong.valueOf(vm, tsOffset);
                }
                if (i == 131073) return new StringObject(vm, "OK");
                if (i == 131074 || i == 16777243 || i == 16777267 || i == 268435481 || i == 65543) return null;
                System.err.println("[b-miss] i=" + i + " (0x" + Integer.toHexString(i) + ") s=" + s);
                return null;
            }
            return super.callStaticObjectMethodV(vm, dvmClass, signature, vaList);
        }

        @Override
        public DvmObject<?> callObjectMethodV(BaseVM vm, DvmObject<?> dvmObject, String signature, VaList vaList) {
            if (signature.equals("android/content/Context->getPackageName()Ljava/lang/String;") ||
                signature.equals("android/app/Application->getPackageName()Ljava/lang/String;")) return new StringObject(vm, "com.tokopedia.tkpd");
            if (signature.equals("android/content/Context->getPackageManager()Landroid/content/pm/PackageManager;") ||
                signature.equals("android/app/Application->getPackageManager()Landroid/content/pm/PackageManager;")) return vm.resolveClass("android/content/pm/PackageManager").newObject(null);
            if (signature.startsWith("android/net/NetworkRequest$Builder->add")) return dvmObject;
            if (signature.equals("android/net/NetworkRequest$Builder->build()Landroid/net/NetworkRequest;")) return vm.resolveClass("android/net/NetworkRequest").newObject(null);
            if (signature.equals("android/net/ConnectivityManager->getActiveNetwork()Landroid/net/Network;")) return vm.resolveClass("android/net/Network").newObject(null);
            if (signature.equals("android/net/ConnectivityManager->getNetworkCapabilities(Landroid/net/Network;)Landroid/net/NetworkCapabilities;")) return vm.resolveClass("android/net/NetworkCapabilities").newObject(null);
            if (signature.equals("android/net/ConnectivityManager->getActiveNetworkInfo()Landroid/net/NetworkInfo;")) return vm.resolveClass("android/net/NetworkInfo").newObject(null);
            if (signature.equals("android/content/Context->getSystemService(Ljava/lang/String;)Ljava/lang/Object;") ||
                signature.equals("android/app/Application->getSystemService(Ljava/lang/String;)Ljava/lang/Object;")) {
                String svc = String.valueOf(vaList.getObjectArg(0).getValue());
                if ("camera".equals(svc)) return vm.resolveClass("android/hardware/camera2/CameraManager").newObject(null);
                if ("telephony".equals(svc)) return null;
            }
            if (signature.equals("android/hardware/camera2/CameraManager->getCameraIdList()[Ljava/lang/String;")) return new ArrayObject(new StringObject(vm, "0"), new StringObject(vm, "1"));
            if (signature.equals("android/hardware/camera2/CameraManager->getCameraCharacteristics(Ljava/lang/String;)Landroid/hardware/camera2/CameraCharacteristics;")) return vm.resolveClass("android/hardware/camera2/CameraCharacteristics").newObject(String.valueOf(vaList.getObjectArg(0).getValue()));
            if (signature.startsWith("android/hardware/camera2/CameraCharacteristics->get(")) {
                String cid = String.valueOf(dvmObject.getValue());
                String k = String.valueOf(vaList.getObjectArg(0).getValue());
                if ("LENS_FACING".equals(k)) return DvmInteger.valueOf(vm, "0".equals(cid) ? 1 : 0);
                if ("REQUEST_AVAILABLE_CAPABILITIES".equals(k)) return new IntArray(vm, new int[]{0});
                return null;
            }
            if (signature.equals("android/media/MediaDrm->getPropertyByteArray(Ljava/lang/String;)[B")) {
                byte[] b = new byte[32];
                byte[] idb = androidId.getBytes(StandardCharsets.UTF_8);
                for (int k = 0; k < 32; k++) b[k] = idb[k % idb.length];
                return new ByteArray(vm, b);
            }
            if (signature.equals("java/util/UUID->toString()Ljava/lang/String;")) return new StringObject(vm, String.valueOf(dvmObject.getValue()));
            if (signature.equals("java/lang/Thread->getStackTrace()[Ljava/lang/StackTraceElement;")) return new ArrayObject();
            if (signature.equals("android/app/Application->getApplicationInfo()Landroid/content/pm/ApplicationInfo;") ||
                signature.equals("android/content/Context->getApplicationInfo()Landroid/content/pm/ApplicationInfo;")) {
                return vm.resolveClass("android/content/pm/ApplicationInfo").newObject(null);
            }
            if (signature.equals("android/app/Application->getContentResolver()Landroid/content/ContentResolver;") ||
                signature.equals("android/content/Context->getContentResolver()Landroid/content/ContentResolver;")) {
                return vm.resolveClass("android/content/ContentResolver").newObject(null);
            }
            if (signature.equals("android/content/ContentResolver->call(Landroid/net/Uri;Ljava/lang/String;Ljava/lang/String;Landroid/os/Bundle;)Landroid/os/Bundle;")) return null;
            if (signature.equals("java/lang/Class->getMethod(Ljava/lang/String;[Ljava/lang/Class;)Ljava/lang/reflect/Method;") ||
                signature.equals("java/lang/Class->getDeclaredMethod(Ljava/lang/String;[Ljava/lang/Class;)Ljava/lang/reflect/Method;")) return null;
            if (signature.equals("java/lang/reflect/Method->invoke(Ljava/lang/Object;[Ljava/lang/Object;)Ljava/lang/Object;")) return null;
            if (signature.equals("java/lang/reflect/Method->getName()Ljava/lang/String;")) {
                String sig = String.valueOf(dvmObject.getValue());
                int a = sig.indexOf("->");
                int b = sig.indexOf("(");
                return new StringObject(vm, (a >= 0 && b > a) ? sig.substring(a + 2, b) : "method");
            }
            if (signature.equals("java/lang/reflect/Method->getDeclaringClass()Ljava/lang/Class;")) {
                String sig = String.valueOf(dvmObject.getValue());
                int a = sig.indexOf("->");
                String cls = a > 0 ? sig.substring(0, a) : "java/lang/Object";
                return vm.resolveClass(cls);
            }
            if (signature.equals("android/app/Application->getFilesDir()Ljava/io/File;") ||
                signature.equals("android/content/Context->getFilesDir()Ljava/io/File;")) {
                return vm.resolveClass("java/io/File").newObject(dataDir);
            }
            if (signature.equals("java/io/File->getAbsolutePath()Ljava/lang/String;")) return new StringObject(vm, dataDir.getAbsolutePath());
            return super.callObjectMethodV(vm, dvmObject, signature, vaList);
        }
    }

    private static synchronized JSONObject runSdiToken(JSONObject req) throws Exception {
        String did = req.getString("device_id");
        String iid = req.getString("iid");
        String openudid = req.getString("openudid");
        String ua = req.getString("user_agent");
        String proxy = req.getString("proxy");
        if (did == null || did.isEmpty() || iid == null || iid.isEmpty()) {
            throw new IllegalArgumentException("device_id and iid required");
        }
        if (openudid == null || openudid.isEmpty()) openudid = "30621d091f632310";
        if (ua == null || ua.isEmpty()) ua = "Dalvik/2.1.0 (Linux; U; Android 13; NX511J Build/TQ3A.230805.001)";

        File dataDir = java.nio.file.Files.createTempDirectory("msdata_").toFile();
        AndroidEmulator emulator = AndroidEmulatorBuilder.for32Bit()
                .setProcessName("com.tokopedia.tkpd")
                .addBackendFactory(new Unicorn2Factory(true))
                .build();
        try {
            Memory memory = emulator.getMemory();
            AndroidEnvHelper.attach(emulator, memory, openudid, "realme", "RMX2189", "13", 33, false);
            memory.setLibraryResolver(new AndroidResolver(23));
            VM vm = emulator.createDalvikVM(SignerPaths.libFile("base.apk"));
            DeviceJni jni = new DeviceJni(openudid, ua, proxy, dataDir);
            vm.setJni(jni);

            DvmClass kClass = vm.resolveClass("ms/bd/o/k");
            DvmClass a0Class = vm.resolveClass("ms/bd/o/a0", kClass);
            vm.resolveClass("com/bytedance/mobsec/metasec/ov/MS", a0Class);

            vm.loadLibrary(SignerPaths.libFile("libc++_shared.so"), false).callJNI_OnLoad(emulator);
            vm.loadLibrary(SignerPaths.libFile("libmetasec_ov.so"), true).callJNI_OnLoad(emulator);
            emulator.getSyscallHandler().setEnableThreadDispatcher(true);

            DvmClass ctxCls = vm.resolveClass("android/content/Context");
            DvmObject<?> appCtx = vm.resolveClass("android/app/Application", ctxCls).newObject(null);
            kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 16777219, 0, 0L, null, appCtx);

            String initArr = "[\"573733\",\"\",\"\",\"" + LIC + "\",\"v05.02.04-alpha.8-ov-android\",\"googleplay\",\"" + did + "\",\"\",\"" + iid + "\",\"\",\"0\",\"0\",\"5\",[],[\"ms_settings_android\",\"" + SETTINGS + "\"]]";
            kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 67108865, 0, 0L, initArr, null);
            DvmObject<?> handleObj = kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 67108866, 0, 0L, "573733", null);
            long handle = ((Number) handleObj.getValue()).longValue();
            kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554441, 2, handle, null, null);
            kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554433, 0, handle, "cold_start", appCtx);
            emulator.getThreadDispatcher().runThreads(3, TimeUnit.SECONDS);
            kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554434, 0, handle, did, appCtx);
            kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554435, 0, handle, iid, appCtx);
            kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554433, 0, handle, "cold_start", appCtx);
            emulator.getThreadDispatcher().runThreads(5, TimeUnit.SECONDS);

            String deviceToken = "";
            for (MemoryMap r : memory.getMemoryMap()) {
                if ((r.prot & UnicornConst.UC_PROT_WRITE) != 0 && r.size <= 0x200000) {
                    byte[] b = memory.pointer(r.base).getByteArray(0, (int) r.size);
                    String str = new String(b, StandardCharsets.ISO_8859_1);
                    Matcher m = SDI_JSON_PAT.matcher(str);
                    if (m.find()) {
                        deviceToken = m.group(1);
                        break;
                    }
                }
            }
            JSONObject out = new JSONObject();
            out.put("ok", !deviceToken.isEmpty() && !jni.sdiRespHex.isEmpty());
            out.put("device_id", did);
            out.put("iid", iid);
            out.put("device_token", deviceToken);
            out.put("sdi_hex", jni.sdiRespHex);
            return out;
        } finally {
            emulator.close();
            org.apache.commons.io.FileUtils.deleteQuietly(dataDir);
        }
    }


    @FunctionalInterface
    interface JsonHandler {
        JSONObject handle(JSONObject req) throws Exception;
    }

    private static void registerJson(HttpServer server, String path, JsonHandler fn) {
        server.createContext(path, (HttpExchange ex) -> {
            byte[] resp;
            int status = 200;
            try {
                String body = new String(ex.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
                JSONObject req = JSON.parseObject(body);
                resp = fn.handle(req).toJSONString().getBytes(StandardCharsets.UTF_8);
            } catch (Exception e) {
                status = 500;
                JSONObject err = new JSONObject();
                err.put("ok", false);
                err.put("error", String.valueOf(e));
                resp = err.toJSONString().getBytes(StandardCharsets.UTF_8);
            }
            ex.getResponseHeaders().set("Content-Type", "application/json");
            ex.sendResponseHeaders(status, resp.length);
            try (OutputStream os = ex.getResponseBody()) { os.write(resp); }
        });
    }

    public static void main(String[] args) throws Exception {
        String host = System.getenv().getOrDefault("TKPD_SIGNER_HOST", "127.0.0.1");
        int port = Integer.parseInt(System.getenv().getOrDefault("TKPD_SIGNER_PORT", "18081"));
        HttpServer server = HttpServer.create(new InetSocketAddress(host, port), 0);
        registerJson(server, "/sdi_token", MS_POOL::sdiToken);
        registerJson(server, "/ms_sign", MS_POOL::sign);
        registerJson(server, "/oec_ntid", OEC_POOL::sign);
        registerJson(server, "/bd_in_infos", BD_SIGNER::getInInfos);
        server.setExecutor(java.util.concurrent.Executors.newFixedThreadPool(8));
        server.start();
        System.out.println("SignerServer listening on " + host + ":" + port);
    }
}
