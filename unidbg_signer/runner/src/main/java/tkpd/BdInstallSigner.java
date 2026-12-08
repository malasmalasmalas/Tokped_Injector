package tkpd;

import com.alibaba.fastjson2.JSONObject;
import com.github.unidbg.AndroidEmulator;
import com.github.unidbg.Emulator;
import com.github.unidbg.arm.backend.Unicorn2Factory;
import com.github.unidbg.file.FileResult;
import com.github.unidbg.file.linux.AndroidFileIO;
import com.github.unidbg.file.linux.StatStructure;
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
import com.github.unidbg.linux.android.dvm.jni.ProxyDvmObject;
import com.github.unidbg.linux.file.ByteArrayFileIO;
import com.github.unidbg.linux.file.DirectoryFileIO;
import com.github.unidbg.memory.Memory;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.util.zip.CRC32;

public class BdInstallSigner {
    private static class BdJni extends AbstractJni {
        private final JSONObject target;

        BdJni(JSONObject target) {
            this.target = target;
        }

        @Override
        public DvmObject<?> callObjectMethodV(BaseVM vm, DvmObject<?> dvmObject, String signature, VaList vaList) {
            if (signature.startsWith("org/json/JSONObject->put(Ljava/lang/String;")) {
                String key = String.valueOf(vaList.getObjectArg(0).getValue());
                if (signature.endsWith("Ljava/lang/Object;)Lorg/json/JSONObject;")) {
                    DvmObject<?> valObj = vaList.getObjectArg(1);
                    target.put(key, valObj != null ? valObj.getValue() : null);
                } else if (signature.endsWith("J)Lorg/json/JSONObject;")) {
                    target.put(key, vaList.getLongArg(1));
                } else if (signature.endsWith("I)Lorg/json/JSONObject;")) {
                    target.put(key, vaList.getIntArg(1));
                } else if (signature.endsWith("D)Lorg/json/JSONObject;")) {
                    target.put(key, vaList.getDoubleArg(1));
                } else if (signature.endsWith("Z)Lorg/json/JSONObject;")) {
                    target.put(key, vaList.getIntArg(1) != 0);
                }
                return dvmObject;
            }
            if (signature.equals("org/json/JSONObject->optString(Ljava/lang/String;)Ljava/lang/String;")) {
                String key = String.valueOf(vaList.getObjectArg(0).getValue());
                Object v = target.get(key);
                return new StringObject(vm, v != null ? String.valueOf(v) : "");
            }
            return super.callObjectMethodV(vm, dvmObject, signature, vaList);
        }

        @Override
        public boolean callBooleanMethodV(BaseVM vm, DvmObject<?> dvmObject, String signature, VaList vaList) {
            if (signature.equals("org/json/JSONObject->has(Ljava/lang/String;)Z")) {
                String key = String.valueOf(vaList.getObjectArg(0).getValue());
                return target.containsKey(key);
            }
            return super.callBooleanMethodV(vm, dvmObject, signature, vaList);
        }

        @Override
        public DvmObject<?> callStaticObjectMethodV(BaseVM vm, DvmClass dvmClass, String signature, VaList vaList) {
            if (signature.equals("java/lang/Long->valueOf(J)Ljava/lang/Long;")) {
                return ProxyDvmObject.createObject(vm, Long.valueOf(vaList.getLongArg(0)));
            }
            if (signature.equals("java/lang/Integer->valueOf(I)Ljava/lang/Integer;")) {
                return ProxyDvmObject.createObject(vm, Integer.valueOf(vaList.getIntArg(0)));
            }
            return super.callStaticObjectMethodV(vm, dvmClass, signature, vaList);
        }
    }

    private static long hashSeed(String seed, String salt) {
        CRC32 crc = new CRC32();
        crc.update((seed + "|" + salt).getBytes(StandardCharsets.UTF_8));
        return crc.getValue();
    }

    public synchronized JSONObject getInInfos(JSONObject req) throws Exception {
        long flags = 255L;
        if (req != null && req.get("flags") != null) {
            flags = Long.parseLong(String.valueOf(req.get("flags")));
        }
        String extra = req != null ? req.getString("extra") : null;
        String seed = req != null && req.getString("openudid") != null ? req.getString("openudid") : "default_seed";
        JSONObject target = new JSONObject();
        if (req != null && req.getJSONObject("header") != null) {
            target.putAll(req.getJSONObject("header"));
        }

        String brand = AndroidEnvHelper.pickMeta(req, "brand", "realme");
        String model = AndroidEnvHelper.pickMeta(req, "model", "RMX2189");
        String osVer = AndroidEnvHelper.pickMeta(req, "os_version", "13");
        int osApi = 33;
        if (req != null && req.get("os_api") != null) {
            try { osApi = Integer.parseInt(String.valueOf(req.get("os_api"))); } catch (Exception ignored) {}
        }
        long installSec = AndroidEnvHelper.resolveInstallSec(seed, req);

        AndroidEmulator emulator = AndroidEmulatorBuilder.for32Bit()
                .setProcessName("com.tokopedia.tkpd")
                .addBackendFactory(new Unicorn2Factory(true))
                .build();
        try {
            AndroidEnvHelper.attach(emulator, emulator.getMemory(), seed, brand, model, osVer, osApi, false, req);
            emulator.getSyscallHandler().addIOResolver((Emulator<AndroidFileIO> emu, String pathname, int oflags) -> {
                if (pathname.startsWith("/data/") && !pathname.endsWith("base.apk")) {
                    long ino = 10000L + (hashSeed(seed, pathname) % 900000L);
                    long mtimeMs = installSec * 1000L;
                    return FileResult.success(new DirectoryFileIO(oflags, pathname) {
                        @Override
                        public int fstat(Emulator<?> e, StatStructure stat) {
                            stat.st_mode = 0040755;
                            stat.st_dev = 65024;
                            stat.st_size = 4096;
                            stat.st_blksize = 4096;
                            stat.st_ino = ino;
                            stat.setLastModification(mtimeMs);
                            stat.pack();
                            return 0;
                        }
                    });
                }
                return null;
            });

            Memory memory = emulator.getMemory();
            memory.setLibraryResolver(new AndroidResolver(23));
            VM vm = emulator.createDalvikVM(SignerPaths.libFile("base.apk"));
            vm.setJni(new BdJni(target));

            vm.loadLibrary(SignerPaths.libFile("libc++_shared.so"), false).callJNI_OnLoad(emulator);
            vm.loadLibrary(SignerPaths.libFile("libttcrypto.so"), false);
            vm.loadLibrary(SignerPaths.libFile("libbdsword.so"), true).callJNI_OnLoad(emulator);
            DalvikModule dm = vm.loadLibrary(SignerPaths.libFile("libbd-install.so"), true);
            dm.callJNI_OnLoad(emulator);

            DvmClass jniUtils = vm.resolveClass("com/bytedance/bdinstall/util/JNIUtils");
            DvmObject<?> jsonObj = vm.resolveClass("org/json/JSONObject").newObject(target);
            int ret = jniUtils.callStaticJniMethodInt(
                    emulator,
                    "getInInfos(Lorg/json/JSONObject;JLjava/lang/String;)I",
                    jsonObj,
                    flags,
                    extra != null ? new StringObject(vm, extra) : null
            );
            JSONObject out = new JSONObject();
            out.put("ok", ret >= 0);
            out.put("ret", ret);
            out.put("fields", target);
            return out;
        } finally {
            emulator.close();
        }
    }
}