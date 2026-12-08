package tkpd;

import com.alibaba.fastjson2.JSONObject;
import com.github.unidbg.AndroidEmulator;
import com.github.unidbg.arm.backend.Unicorn2Factory;
import com.github.unidbg.linux.android.AndroidEmulatorBuilder;
import com.github.unidbg.linux.android.AndroidResolver;
import com.github.unidbg.linux.android.dvm.DalvikModule;
import com.github.unidbg.linux.android.dvm.DvmClass;
import com.github.unidbg.linux.android.dvm.DvmObject;
import com.github.unidbg.linux.android.dvm.VM;
import com.github.unidbg.Emulator;
import com.github.unidbg.file.FileResult;
import com.github.unidbg.file.linux.AndroidFileIO;
import com.github.unidbg.linux.file.SimpleFileIO;
import com.github.unidbg.memory.Memory;
import com.github.unidbg.memory.MemoryBlock;
import com.github.unidbg.pointer.UnidbgPointer;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.TimeUnit;

public class OecSigner {
    private static final String OEC_LIC = "eyJhcG4iOiJjb20udG9rb3BlZGlhLnRrcGQiLCJzaSI6IjhmYjg5YTQzYTMxMTk5YWM3OGQxZjFjMmEyNDIzODhiYTFkYjlmYWUifQ==";

    private AndroidEmulator emulator;
    private Memory memory;
    private DalvikModule dm;
    private long cbOffset;
    private String curDid = "";
    private String curIid = "";

    public OecSigner() {}
    public OecSigner(String unused) {}

    public synchronized void closeCurrent() {
        if (emulator != null) {
            try { emulator.close(); } catch (Exception ignored) {}
            emulator = null;
        }
        curDid = "";
        curIid = "";
    }

    private static int parseIntOr(Object v, int def) {
        if (v == null) return def;
        try { return Integer.parseInt(String.valueOf(v)); } catch (Exception e) { return def; }
    }

    private void ensureInit(JSONObject req, String did, String iid) throws Exception {
        if (emulator != null && did.equals(curDid) && iid.equals(curIid)) {
            return;
        }
        if (emulator != null) {
            try { emulator.close(); } catch (Exception ignored) {}
            emulator = null;
        }
        File dataDir = SignerPaths.dataDir("oecdata", did);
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
        memory = emulator.getMemory();
        AndroidEnvHelper.attach(emulator, memory, openudid, brand, model, osVer, osApi, false, req);
        memory.setLibraryResolver(new AndroidResolver(23));
        VM vm = emulator.createDalvikVM(SignerPaths.libFile("base.apk"));
        vm.setJni(new SignerServer.DeviceJni(openudid, ua, proxy, dataDir, brand, model, osVer, osApi, w, h, dpi).withBuildMeta(req));

        DvmClass csProxy = vm.resolveClass("com/tts/mobsec/matrix/CSProxy");
        DvmClass csO = vm.resolveClass("cs/bd/o/o", csProxy);
        vm.resolveClass("com/tts/mobsec/oecsec/ov/CS", csO);

        vm.loadLibrary(SignerPaths.libFile("libc++_shared.so"), false).callJNI_OnLoad(emulator);
        dm = vm.loadLibrary(SignerPaths.libFile("liboecsec_ov.so"), true);
        dm.callJNI_OnLoad(emulator);
        emulator.getSyscallHandler().setEnableThreadDispatcher(true);

        DvmClass ctxCls = vm.resolveClass("android/content/Context");
        DvmObject<?> appCtx = vm.resolveClass("android/app/Application", ctxCls).newObject(null);
        csProxy.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 16777219, 0, 0L, null, appCtx);
        csProxy.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 16777220, 0, 0L, null, null);

        String initArr = "[\"573733\",\"\",\"\",\"" + OEC_LIC + "\",\"v10.01.17-ov-android\",\"googleplay\",\"" + did + "\",\"\",\"" + iid + "\",\"\",\"0\",\"0\",\"5\",\"oec_dyn_sign\",\"1\",\"480000\",[],[]]";
        csProxy.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 67108865, 0, 0L, initArr, null);
        DvmObject<?> hObj = csProxy.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 67108866, 0, 0L, "573733", null);
        long handle = (hObj != null && hObj.getValue() instanceof Number) ? ((Number) hObj.getValue()).longValue() : 0L;
        if (handle != 0L && handle != -1L) {
            csProxy.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554434, 0, handle, did, appCtx);
            csProxy.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554435, 0, handle, iid, appCtx);
            csProxy.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 33554433, 0, handle, "cold_start", appCtx);
        }

        DvmClass csMgrUtils = vm.resolveClass("com/tts/mobsec/oecsec/ov/CSManagerUtils");
        long cbAddr = csMgrUtils.callStaticJniMethodLong(emulator, "getNativeOecCallbackAddress()J");
        cbOffset = cbAddr - dm.getModule().base;
        curDid = did;
        curIid = iid;
    }

    public synchronized JSONObject sign(JSONObject req) throws Exception {
        String did = req.getString("device_id");
        String iid = req.getString("iid");
        String url = req.getString("url");
        String hdr = req.getString("headers");
        if (did == null || did.isEmpty() || iid == null || iid.isEmpty() || url == null || url.isEmpty()) {
            throw new IllegalArgumentException("device_id, iid, and url required");
        }
        if (hdr == null) hdr = "";

        ensureInit(req, did, iid);

        byte[] ub = (url + "\0").getBytes(StandardCharsets.UTF_8);
        byte[] hb = (hdr + "\0").getBytes(StandardCharsets.UTF_8);
        MemoryBlock um = memory.malloc(ub.length, true);
        MemoryBlock hm = memory.malloc(hb.length, true);
        try {
            um.getPointer().write(0, ub, 0, ub.length);
            hm.getPointer().write(0, hb, 0, hb.length);
            Number ret = dm.getModule().callFunction(emulator, cbOffset, um.getPointer(), hm.getPointer(), 6, 1000000);
            long retPtr = ret.longValue() & 0xffffffffL;
            String rawOut = retPtr != 0 ? UnidbgPointer.pointer(emulator, retPtr).getString(0) : "";
            String token = "";
            if (rawOut.startsWith("O-BRUC-NTID\r\n")) {
                token = rawOut.substring("O-BRUC-NTID\r\n".length()).trim();
            }
            JSONObject out = new JSONObject();
            out.put("ok", !token.isEmpty());
            out.put("o_bruc_ntid", token);
            out.put("raw_out", rawOut);
            return out;
        } finally {
            um.free();
            hm.free();
        }
    }
}
