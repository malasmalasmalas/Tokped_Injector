package tkpd;

import com.alibaba.fastjson2.JSONObject;
import com.github.unidbg.AndroidEmulator;
import com.github.unidbg.arm.backend.Unicorn2Factory;
import com.github.unidbg.linux.android.AndroidEmulatorBuilder;
import com.github.unidbg.linux.android.AndroidResolver;
import com.github.unidbg.linux.android.dvm.DvmClass;
import com.github.unidbg.linux.android.dvm.DvmObject;
import com.github.unidbg.linux.android.dvm.StringObject;
import com.github.unidbg.linux.android.dvm.VM;
import com.github.unidbg.linux.android.dvm.array.ArrayObject;
import com.github.unidbg.Emulator;
import com.github.unidbg.file.FileResult;
import com.github.unidbg.file.linux.AndroidFileIO;
import com.github.unidbg.linux.file.SimpleFileIO;
import com.github.unidbg.memory.Memory;
import com.github.unidbg.memory.MemoryMap;
import unicorn.UnicornConst;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public class MsSigner {
    private static final String LIC = "9m01Y9qtzrj+gbegV51iQE9+WC3nBYkeXKlM+8fPcfAh4SR8WhXhehX82JrdiKcMlxnwmp0ELlJo9KE+a31DSA0srRzkIVj3g4bppqG5aGm/9Se7ZYrZO1tuvJ6q2ujcm78paKwnwKeRmifnf3pwmD6aKhbBUaKCq8wRux3zPj0gJqxj82VlgKw/e9jYN1/ZyiOCnqNBsqHAK0e2TL6F4OvxcBPpmbyh1WswO62faMtgqfYwdzJsUOVBq+V8g3Byi3gH0K0OE8v6CUkQSk5rLCGEuRanf0AanDPp8XONP57q3Hq634tfpedn9m9nqDjpoe68eiOn0x8rMmc/p8e7qXHQepHXxwuzgiV0JQ6eEqHTr7iUD/iYt4t0taIJEodiyVdHKQ==";
    private static final String SETTINGS = "5d3a57922d5da57e49f3625d79d0d4669632612f6582c496d8487843468bbb85fcbe5f71fde92348b08d9efdd9971c3040dcbab55c2b2843";
    private static final Pattern SDI_JSON_PAT = Pattern.compile("573733-0-0-sdi\":\"(A[A-Za-z0-9_-]{24})\"");

    private AndroidEmulator emulator;
    private VM vm;
    private DvmClass kClass;
    private long handle;
    private String curKey = "";
    private String deviceToken = "";
    private String sdiHex = "";

    public synchronized void closeCurrent() {
        if (emulator != null) {
            try { emulator.close(); } catch (Exception ignored) {}
            emulator = null;
        }
        curKey = "";
        deviceToken = "";
        sdiHex = "";
    }

    private static int parseIntOr(Object v, int def) {
        if (v == null) return def;
        try { return Integer.parseInt(String.valueOf(v)); } catch (Exception e) { return def; }
    }

    private void ensureInit(JSONObject req, String did, String iid, boolean forceFresh) throws Exception {
        String key = did + "|" + iid;
        if (!forceFresh && emulator != null && key.equals(curKey)) {
            return;
        }
        closeCurrent();
        File dataDir = SignerPaths.dataDir("data", did);
        dataDir.mkdirs();

        String openudid = req.getString("openudid");
        String ua = req.getString("user_agent");
        String proxy = req.getString("proxy");
        if (openudid == null || openudid.isEmpty()) openudid = "30621d091f632310";
        if (ua == null || ua.isEmpty()) ua = "Dalvik/2.1.0 (Linux; U; Android 13; RMX2189 Build/TQ2A.230305.008)";
        String brand = req.getString("brand");
        String model = req.getString("model");
        String osVer = req.getString("os_version");
        int osApi = parseIntOr(req.get("os_api"), 33);
        int w = parseIntOr(req.get("width"), 1080);
        int h = parseIntOr(req.get("height"), 2280);
        int dpi = parseIntOr(req.get("dpi"), 440);

        emulator = AndroidEmulatorBuilder.for32Bit()
                .setProcessName("com.tokopedia.tkpd")
                .addBackendFactory(new Unicorn2Factory(true))
                .build();
        Memory memory = emulator.getMemory();
        AndroidEnvHelper.attach(emulator, memory, openudid, brand, model, osVer, osApi, false, req);
        memory.setLibraryResolver(new AndroidResolver(23));
        vm = emulator.createDalvikVM(SignerPaths.libFile("base.apk"));
        SignerServer.DeviceJni jni = new SignerServer.DeviceJni(openudid, ua, proxy, dataDir, brand, model, osVer, osApi, w, h, dpi).withBuildMeta(req);
        vm.setJni(jni);

        kClass = vm.resolveClass("ms/bd/o/k");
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
        handle = ((Number) handleObj.getValue()).longValue();
        kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554441, 2, handle, null, null);
        kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554433, 0, handle, "cold_start", appCtx);
        emulator.getThreadDispatcher().runThreads(500, TimeUnit.MILLISECONDS);
        kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554434, 0, handle, did, appCtx);
        kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554435, 0, handle, iid, appCtx);
        kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554433, 0, handle, "cold_start", appCtx);
        for (int step = 0; step < 12; step++) {
            emulator.getThreadDispatcher().runThreads(500, TimeUnit.MILLISECONDS);
            if (!jni.sdiRespHex.isEmpty() && jni.riReported) break;
        }
        kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554441, 10, handle, null, null);
        kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554433, 0, handle, "foreground", appCtx);
        if (jni.sdiRespHex.isEmpty() || !jni.riReported) {
            for (int step = 0; step < 8; step++) {
                emulator.getThreadDispatcher().runThreads(500, TimeUnit.MILLISECONDS);
                if (!jni.sdiRespHex.isEmpty() && jni.riReported) break;
            }
        } else {
            emulator.getThreadDispatcher().runThreads(300, TimeUnit.MILLISECONDS);
        }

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
        sdiHex = jni.sdiRespHex;
        curKey = key;
    }

    public synchronized JSONObject sdiToken(JSONObject req) throws Exception {
        String did = req.getString("device_id");
        String iid = req.getString("iid");
        if (did == null || did.isEmpty() || iid == null || iid.isEmpty()) {
            throw new IllegalArgumentException("device_id and iid required");
        }
        ensureInit(req, did, iid, true);
        JSONObject out = new JSONObject();
        out.put("ok", !deviceToken.isEmpty() && !sdiHex.isEmpty());
        out.put("device_id", did);
        out.put("iid", iid);
        out.put("device_token", deviceToken);
        out.put("sdi_hex", sdiHex);
        return out;
    }

    public synchronized JSONObject sign(JSONObject req) throws Exception {
        String did = req.getString("device_id");
        String iid = req.getString("iid");
        String url = req.getString("url");
        if (did == null || did.isEmpty() || iid == null || iid.isEmpty() || url == null || url.isEmpty()) {
            throw new IllegalArgumentException("device_id, iid, and url required");
        }
        ensureInit(req, did, iid, false);

        List<StringObject> pairs = new ArrayList<>();
        JSONObject hdrs = req.getJSONObject("headers");
        if (hdrs != null) {
            for (Map.Entry<String, Object> e : hdrs.entrySet()) {
                if (e.getKey() != null && e.getValue() != null) {
                    String k = e.getKey().toLowerCase();
                    String v = String.valueOf(e.getValue());
                    if (!v.isEmpty() && !k.equals("x-argus") && !k.equals("x-gorgon") && !k.equals("x-khronos") && !k.equals("x-ladon")) {
                        pairs.add(new StringObject(vm, k));
                        pairs.add(new StringObject(vm, v));
                    }
                }
            }
        }
        ArrayObject arr = new ArrayObject(pairs.toArray(new DvmObject<?>[0]));
        DvmObject<?> res = kClass.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 50331649, 0, handle, url, arr);
        JSONObject signed = new JSONObject();
        if (res instanceof ArrayObject) {
            DvmObject<?>[] items = ((ArrayObject) res).getValue();
            for (int i = 0; i + 1 < items.length; i += 2) {
                signed.put(String.valueOf(items[i].getValue()), String.valueOf(items[i + 1].getValue()));
            }
        }
        JSONObject out = new JSONObject();
        out.put("ok", !signed.isEmpty());
        out.put("headers", signed);
        out.put("device_token", deviceToken);
        return out;
    }
}
