package tkpd;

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
import com.github.unidbg.linux.android.dvm.array.ArrayObject;
import com.github.unidbg.linux.android.dvm.array.ByteArray;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import com.github.unidbg.linux.android.dvm.jni.ProxyDvmObject;
import com.github.unidbg.memory.Memory;

import java.io.File;
import java.util.HashMap;
import java.util.Map;

public class RunnerTest extends AbstractJni {
    private final Map<String, String> prefs = new HashMap<>();

    @Override
    public DvmObject<?> callStaticObjectMethodV(BaseVM vm, DvmClass dvmClass, String signature, VaList vaList) {
        if (signature.equals("java/lang/Boolean->valueOf(Z)Ljava/lang/Boolean;")) {
            return ProxyDvmObject.createObject(vm, Boolean.valueOf(vaList.getIntArg(0) != 0));
        }
        if (signature.equals("java/lang/Integer->valueOf(I)Ljava/lang/Integer;")) {
            return ProxyDvmObject.createObject(vm, Integer.valueOf(vaList.getIntArg(0)));
        }
        if (signature.equals("java/lang/Long->valueOf(J)Ljava/lang/Long;")) {
            return ProxyDvmObject.createObject(vm, Long.valueOf(vaList.getLongArg(0)));
        }
        if (signature.equals("java/lang/System->getProperty(Ljava/lang/String;)Ljava/lang/String;")) {
            String key = String.valueOf(vaList.getObjectArg(0).getValue());
            System.out.println("  [System.getProperty] " + key);
            if ("http.agent".equals(key)) return new StringObject(vm, "Dalvik/2.1.0 (Linux; U; Android 13; NX511J Build/TQ3A.230805.001)");
            if ("java.vm.version".equals(key)) return new StringObject(vm, "2.1.0");
            return new StringObject(vm, "");
        }
        if (signature.equals("java/lang/Thread->currentThread()Ljava/lang/Thread;")) {
            return vm.resolveClass("java/lang/Thread").newObject(Thread.currentThread());
        }
        if (signature.equals("java/lang/Class->forName(Ljava/lang/String;)Ljava/lang/Class;")) {
            String cname = String.valueOf(vaList.getObjectArg(0).getValue());
            System.out.println("  [Class.forName] " + cname);
            if (cname.startsWith("android.") || cname.startsWith("java.")) {
                return vm.resolveClass(cname.replace(".", "/"));
            }
            return null;
        }
        if (signature.equals("android/net/Uri->parse(Ljava/lang/String;)Landroid/net/Uri;")) {
            return vm.resolveClass("android/net/Uri").newObject(vaList.getObjectArg(0).getValue());
        }
        if (signature.equals("android/provider/Settings$Secure->getString(Landroid/content/ContentResolver;Ljava/lang/String;)Ljava/lang/String;")) {
            return new StringObject(vm, "30621d091f632310");
        }
        if (signature.endsWith("->b(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;")) {
            int i = vaList.getIntArg(0);
            int i2 = vaList.getIntArg(1);
            long j = vaList.getLongArg(2);
            DvmObject<?> sObj = vaList.getObjectArg(3);
            DvmObject<?> obj = vaList.getObjectArg(4);
            String s = sObj != null ? String.valueOf(sObj.getValue()) : null;
            if (i == 65537) return new StringObject(vm, "45.0.3");
            if (i == 65538) return new StringObject(vm, "com.tokopedia.tkpd");
            if (i == 65539) return new StringObject(vm, "/tmp/msdata");
            if (i == 16777241) return ProxyDvmObject.createObject(vm, Boolean.TRUE);
            if (i == 16777250) {
                String key = obj != null ? String.valueOf(obj.getValue()) : "";
                String val = prefs.get(s + "|" + key);
                System.out.println("  [SP GET] " + key + " -> " + val);
                return new StringObject(vm, val != null ? val : "");
            }
            if (i == 16777251) {
                String val = obj != null ? String.valueOf(obj.getValue()) : "";
                prefs.put(s, val);
                System.out.println("  [SP PUT] " + s + " = " + val);
                return null;
            }
            if (i == 196609) {
                try {
                    DvmObject<?>[] arr = ((ArrayObject) obj).getValue();
                    byte[] body = (byte[]) arr[0].getValue();
                    String tag = arr.length > 1 && arr[1] != null ? String.valueOf(arr[1].getValue()) : "";
                    System.out.println("  [HTTP POST] url=" + s + " bodyLen=" + body.length + " tag=" + tag);
                    HttpURLConnection conn = (HttpURLConnection) new URL(s).openConnection();
                    conn.setRequestMethod("POST");
                    conn.setDoOutput(true);
                    conn.setConnectTimeout(5000);
                    conn.setReadTimeout(5000);
                    conn.setRequestProperty("Content-Type", "application/octet-stream");
                    try (OutputStream os = conn.getOutputStream()) { os.write(body); }
                    int code = conn.getResponseCode();
                    InputStream is = code < 400 ? conn.getInputStream() : conn.getErrorStream();
                    byte[] resp = is != null ? is.readAllBytes() : new byte[0];
                    System.out.println("  [HTTP RESP] code=" + code + " len=" + resp.length + (s.contains("sdi/get_token") ? " hex=" + java.util.HexFormat.of().formatHex(resp) : ""));
                    return new ArrayObject(new StringObject(vm, String.valueOf(code)), new ByteArray(vm, resp));
                } catch (Exception e) {
                    System.out.println("  [HTTP ERR] " + e);
                    return null;
                }
            }
            if (i == 16777279) return new StringObject(vm, "0");
            System.out.println("  [CB b] i=" + i + " (0x" + Integer.toHexString(i) + ") i2=" + i2 + " j=" + j + " str=" + s + " obj=" + obj);
            return null;
        }
        return super.callStaticObjectMethodV(vm, dvmClass, signature, vaList);
    }

    @Override
    public DvmObject<?> newObjectV(BaseVM vm, DvmClass dvmClass, String signature, VaList vaList) {
        if (signature.equals("android/media/MediaDrm-><init>(Ljava/util/UUID;)V")) {
            return dvmClass.newObject(null);
        }
        if (signature.equals("java/util/UUID-><init>(JJ)V")) {
            return dvmClass.newObject(new java.util.UUID(vaList.getLongArg(0), vaList.getLongArg(1)));
        }
        return super.newObjectV(vm, dvmClass, signature, vaList);
    }

    @Override
    public void callVoidMethodV(BaseVM vm, DvmObject<?> dvmObject, String signature, VaList vaList) {
        if (signature.startsWith("android/media/MediaDrm->")) {
            return;
        }
        super.callVoidMethodV(vm, dvmObject, signature, vaList);
    }

    @Override
    public DvmObject<?> getStaticObjectField(BaseVM vm, DvmClass dvmClass, String signature) {
        if (signature.equals("android/media/MediaDrm->PROPERTY_DEVICE_UNIQUE_ID:Ljava/lang/String;")) return new StringObject(vm, "deviceUniqueId");
        if (signature.startsWith("android/provider/Settings$") && signature.endsWith(":Ljava/lang/String;")) {
            String f = signature.substring(signature.indexOf("->") + 2, signature.indexOf(":")).toLowerCase();
            return new StringObject(vm, f);
        }
        if (signature.startsWith("android/content/Context->") && signature.endsWith("_SERVICE:Ljava/lang/String;")) {
            String f = signature.substring(signature.indexOf("->") + 2, signature.indexOf("_SERVICE:")).toLowerCase();
            return new StringObject(vm, f);
        }
        if (signature.equals("android/content/Context->CAMERA_SERVICE:Ljava/lang/String;")) {
            return new StringObject(vm, "camera");
        }
        if (signature.equals("android/provider/Settings$Secure->ACCESSIBILITY_ENABLED:Ljava/lang/String;")) {
            return new StringObject(vm, "accessibility_enabled");
        }
        if (signature.equals("android/provider/Settings$Secure->ANDROID_ID:Ljava/lang/String;")) {
            return new StringObject(vm, "android_id");
        }
        if (signature.equals("android/provider/Settings$Secure->ENABLED_ACCESSIBILITY_SERVICES:Ljava/lang/String;")) {
            return new StringObject(vm, "enabled_accessibility_services");
        }
        return super.getStaticObjectField(vm, dvmClass, signature);
    }

    @Override
    public int callStaticIntMethodV(BaseVM vm, DvmClass dvmClass, String signature, VaList vaList) {
        if (signature.startsWith("android/provider/Settings$")) {
            return 0;
        }
        return super.callStaticIntMethodV(vm, dvmClass, signature, vaList);
    }

    @Override
    public DvmObject<?> getObjectField(BaseVM vm, DvmObject<?> dvmObject, String signature) {
        if (signature.equals("android/content/pm/ApplicationInfo->sourceDir:Ljava/lang/String;") ||
            signature.equals("android/content/pm/ApplicationInfo->publicSourceDir:Ljava/lang/String;")) {
            return new StringObject(vm, "/data/app/com.tokopedia.tkpd/base.apk");
        }
        if (signature.equals("android/content/pm/ApplicationInfo->dataDir:Ljava/lang/String;")) {
            return new StringObject(vm, "/data/data/com.tokopedia.tkpd");
        }
        return super.getObjectField(vm, dvmObject, signature);
    }

    @Override
    public int getIntField(BaseVM vm, DvmObject<?> dvmObject, String signature) {
        if (signature.equals("android/content/pm/ApplicationInfo->flags:I")) {
            return 0;
        }
        return super.getIntField(vm, dvmObject, signature);
    }

    @Override
    public DvmObject<?> callObjectMethodV(BaseVM vm, DvmObject<?> dvmObject, String signature, VaList vaList) {
        if (signature.equals("android/media/MediaDrm->getPropertyByteArray(Ljava/lang/String;)[B")) {
            return new ByteArray(vm, new byte[32]);
        }
        if (signature.equals("java/util/UUID->toString()Ljava/lang/String;")) {
            return new StringObject(vm, String.valueOf(dvmObject.getValue()));
        }
        if (signature.equals("java/lang/Thread->getStackTrace()[Ljava/lang/StackTraceElement;")) {
            return new ArrayObject();
        }
        if (signature.equals("android/app/Application->getApplicationInfo()Landroid/content/pm/ApplicationInfo;") ||
            signature.equals("android/content/Context->getApplicationInfo()Landroid/content/pm/ApplicationInfo;")) {
            return vm.resolveClass("android/content/pm/ApplicationInfo").newObject(null);
        }
        if (signature.equals("android/app/Application->getContentResolver()Landroid/content/ContentResolver;") ||
            signature.equals("android/content/Context->getContentResolver()Landroid/content/ContentResolver;")) {
            return vm.resolveClass("android/content/ContentResolver").newObject(null);
        }
        if (signature.equals("android/content/ContentResolver->call(Landroid/net/Uri;Ljava/lang/String;Ljava/lang/String;Landroid/os/Bundle;)Landroid/os/Bundle;")) {
            return null;
        }
        if (signature.equals("java/lang/Class->getMethod(Ljava/lang/String;[Ljava/lang/Class;)Ljava/lang/reflect/Method;") ||
            signature.equals("java/lang/Class->getDeclaredMethod(Ljava/lang/String;[Ljava/lang/Class;)Ljava/lang/reflect/Method;")) {
            return null;
        }
        if (signature.equals("java/lang/reflect/Method->invoke(Ljava/lang/Object;[Ljava/lang/Object;)Ljava/lang/Object;")) {
            return null;
        }
        if (signature.equals("android/app/Application->getSystemService(Ljava/lang/String;)Ljava/lang/Object;") ||
            signature.equals("android/content/Context->getSystemService(Ljava/lang/String;)Ljava/lang/Object;")) {
            return null;
        }
        if (signature.equals("android/app/Application->getFilesDir()Ljava/io/File;") ||
            signature.equals("android/content/Context->getFilesDir()Ljava/io/File;") ||
            signature.equals("android/app/Application->getCacheDir()Ljava/io/File;") ||
            signature.equals("android/content/Context->getCacheDir()Ljava/io/File;")) {
            return vm.resolveClass("java/io/File").newObject(new File("/tmp/msdata"));
        }
        if (signature.equals("java/io/File->getAbsolutePath()Ljava/lang/String;") ||
            signature.equals("java/io/File->getPath()Ljava/lang/String;")) {
            return new StringObject(vm, "/tmp/msdata");
        }
        if (signature.equals("android/app/Application->getPackageName()Ljava/lang/String;") ||
            signature.equals("android/content/Context->getPackageName()Ljava/lang/String;")) {
            return new StringObject(vm, "com.tokopedia.tkpd");
        }
        return super.callObjectMethodV(vm, dvmObject, signature, vaList);
    }

    public static void main(String[] args) throws Exception {
        AndroidEmulator emulator = AndroidEmulatorBuilder.for32Bit()
                .setProcessName("com.tokopedia.tkpd")
                .addBackendFactory(new Unicorn2Factory(true))
                .build();
        
        Memory memory = emulator.getMemory();
        memory.setLibraryResolver(new AndroidResolver(23));
        VM vm = emulator.createDalvikVM();
        vm.setJni(new RunnerTest());
        vm.setVerbose(true);

        DvmClass kClass = vm.resolveClass("ms/bd/o/k");
        DvmClass a0Class = vm.resolveClass("ms/bd/o/a0", kClass);
        vm.resolveClass("com/bytedance/mobsec/metasec/ov/MS", a0Class);

        DalvikModule cpp = vm.loadLibrary(SignerPaths.libFile("libc++_shared.so"), false);
        cpp.callJNI_OnLoad(emulator);

        DalvikModule dm = vm.loadLibrary(SignerPaths.libFile("libmetasec_ov.so"), true);
        dm.callJNI_OnLoad(emulator);
        emulator.getSyscallHandler().setEnableThreadDispatcher(true);

        DvmClass ctxCls = vm.resolveClass("android/content/Context");
        DvmObject<?> appCtx = vm.resolveClass("android/app/Application", ctxCls).newObject(null);
        kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 16777219, 0, 0L, null, appCtx);

        String lic = "9m01Y9qtzrj+gbegV51iQE9+WC3nBYkeXKlM+8fPcfAh4SR8WhXhehX82JrdiKcMlxnwmp0ELlJo9KE+a31DSA0srRzkIVj3g4bppqG5aGm/9Se7ZYrZO1tuvJ6q2ujcm78paKwnwKeRmifnf3pwmD6aKhbBUaKCq8wRux3zPj0gJqxj82VlgKw/e9jYN1/ZyiOCnqNBsqHAK0e2TL6F4OvxcBPpmbyh1WswO62faMtgqfYwdzJsUOVBq+V8g3Byi3gH0K0OE8v6CUkQSk5rLCGEuRanf0AanDPp8XONP57q3Hq634tfpedn9m9nqDjpoe68eiOn0x8rMmc/p8e7qXHQepHXxwuzgiV0JQ6eEqHTr7iUD/iYt4t0taIJEodiyVdHKQ==";
        String settings = "5d3a57922d5da57e49f3625d79d0d4669632612f6582c496d8487843468bbb85fcbe5f71fde92348b08d9efdd9971c3040dcbab55c2b2843";
        String initArr = "[\"573733\",\"\",\"\",\"" + lic + "\",\"v05.02.04-alpha.8-ov-android\",\"googleplay\",\"7715430522273236501\",\"\",\"7715431871979210517\",\"\",\"0\",\"0\",\"5\",[],[\"ms_settings_android\",\"" + settings + "\"]]";
        kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 67108865, 0, 0L, initArr, null);
        DvmObject<?> handleObj = kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 67108866, 0, 0L, "573733", null);
        long handle = ((Number) handleObj.getValue()).longValue();
        kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554441, 2, handle, null, null);
        kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554433, 0, handle, "cold_start", appCtx);

        emulator.getThreadDispatcher().runThreads(3, java.util.concurrent.TimeUnit.SECONDS);
        kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554434, 0, handle, "7715430522273236501", appCtx);
        kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554435, 0, handle, "7715431871979210517", appCtx);
        kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554433, 0, handle, "cold_start", appCtx);
        emulator.getThreadDispatcher().runThreads(5, java.util.concurrent.TimeUnit.SECONDS);
        ArrayObject hdrs = ArrayObject.newStringArray(vm, "x-ss-stub", "D41D8CD98F00B204E9800998ECF8427E");
        System.out.println("--- Calling 50331649 (secFactor) ---");
        DvmObject<?> secRes = kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 50331649, 0, handle, "https://oec16-normal-alisg.tokopediax.com/api/v2/shop/tokopro_pdp/get", hdrs);
        System.out.println("secRes = " + secRes);
        for (com.github.unidbg.memory.MemoryMap r : memory.getMemoryMap()) {
            if ((r.prot & unicorn.UnicornConst.UC_PROT_WRITE) != 0 && r.size <= 0x200000) {
                byte[] b = memory.pointer(r.base).getByteArray(0, (int) r.size);
                String str = new String(b, java.nio.charset.StandardCharsets.ISO_8859_1);
                java.util.regex.Matcher m = java.util.regex.Pattern.compile("A[A-Za-z0-9_-]{24}").matcher(str);
                while (m.find()) {
                    String tok = m.group();
                    if (!tok.contains("AAA") && !tok.startsWith("Android")) {
                        int idx = m.start(); String ctx = str.substring(Math.max(0, idx - 8), Math.min(str.length(), idx + 40)).replaceAll("[^\\x20-\\x7e]", "."); System.out.println("  [HEAP TOK?] " + tok + " ctx=" + ctx);
                    }
                }
            }
        }
        emulator.close();
    }
}
