package tkpd;

import com.alibaba.fastjson2.JSONObject;
import com.github.unidbg.AndroidEmulator;
import com.github.unidbg.Emulator;
import com.github.unidbg.file.FileResult;
import com.github.unidbg.file.linux.AndroidFileIO;
import com.github.unidbg.file.linux.StatStructure;
import com.github.unidbg.linux.android.SystemPropertyHook;
import com.github.unidbg.linux.android.SystemPropertyProvider;
import com.github.unidbg.linux.file.ByteArrayFileIO;
import com.github.unidbg.linux.file.DirectoryFileIO;
import com.github.unidbg.linux.file.SimpleFileIO;
import com.github.unidbg.memory.Memory;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;
import java.util.zip.CRC32;

public final class AndroidEnvHelper {
    private AndroidEnvHelper() {}

    public static long hashSeed(String seed, String salt) {
        CRC32 crc = new CRC32();
        crc.update(((seed != null ? seed : "default") + "|" + salt).getBytes(StandardCharsets.UTF_8));
        return crc.getValue();
    }

    public static String cleanCodename(String model) {
        if (model == null || model.isEmpty()) return "RMX2189";
        return model.replaceAll("[^A-Za-z0-9_]", "");
    }

    public static String pickMeta(JSONObject req, String key, String defVal) {
        if (req != null) {
            String v = req.getString(key);
            if (v != null && !v.isEmpty()) return v;
        }
        return defVal;
    }

    public static long resolveBootSec(String seed, JSONObject req) {
        long nowSec = System.currentTimeMillis() / 1000L;
        if (req != null && req.get("boot_time") != null) {
            try {
                long b = Long.parseLong(String.valueOf(req.get("boot_time")));
                if (b > 1600000000L && b <= nowSec - 1800L && (nowSec - b) <= 30L * 86400L) {
                    return b;
                }
            } catch (Exception ignored) {}
        }
        return nowSec - (6L * 3600L + (hashSeed(seed, "boot") % (5L * 86400L)));
    }

    public static long resolveInstallSec(String seed, JSONObject req) {
        long nowSec = System.currentTimeMillis() / 1000L;
        if (req != null && req.get("last_install_time") != null) {
            try {
                long inst = Long.parseLong(String.valueOf(req.get("last_install_time")));
                if (inst > 1600000000L && inst <= nowSec - 600L) {
                    return inst;
                }
            } catch (Exception ignored) {}
        }
        return nowSec - (7L * 86400L + (hashSeed(seed, "inst") % (45L * 86400L)));
    }

    public static String buildFingerprint(String brand, String model, String osVer, String seed) {
        String b = (brand != null && !brand.isEmpty()) ? brand.toLowerCase().replaceAll("[^a-z0-9]", "") : "realme";
        String dev = cleanCodename(model);
        String v = (osVer != null && !osVer.isEmpty()) ? osVer : "13";
        String pfx = "10".equals(v) ? "QQ3A." : ("12".equals(v) ? "SKQ1." : ("14".equals(v) ? "UKQ1." : "TP1A."));
        String id = pfx + (220101 + (hashSeed(seed, "bid") % 9000)) + ".001";
        return b + "/" + dev + "/" + dev + ":" + v + "/" + id + "/S." + (1670000000L + (hashSeed(seed, "inc") % 9999999L)) + ":user/release-keys";
    }

    public static String[] resolveSoc(String seed, String brand) {
        String b = (brand != null) ? brand.toLowerCase() : "";
        if (b.contains("samsung")) {
            return new String[]{"exynos", "s5e8825", "Samsung Exynos 1280", "mali"};
        }
        String[][] socs = {
            {"qcom", "lahaina", "Qualcomm Technologies, Inc SM7325", "adreno"},
            {"qcom", "taro", "Qualcomm Technologies, Inc SM8450", "adreno"},
            {"qcom", "kalama", "Qualcomm Technologies, Inc SM8550", "adreno"},
            {"qcom", "bengal", "Qualcomm Technologies, Inc SM6225", "adreno"},
            {"mtk", "mt6877", "MT6877V/ZA", "mali"}
        };
        int socIdx = (int) (hashSeed(seed, "soc") % socs.length);
        return socs[socIdx];
    }

    public static String buildBootloader(String brand, String model, String seed) {
        String dev = cleanCodename(model).toUpperCase();
        if (dev.length() > 8) dev = dev.substring(0, 8);
        return dev + "XXU" + (1 + (hashSeed(seed, "bl") % 9)) + "AW" + String.format("%04X", hashSeed(seed, "bl2") & 0xFFFFL);
    }

    public static void attach(AndroidEmulator emulator, Memory memory, String seed,
                              String brand, String model, String osVer, int osApi, boolean withDataDirResolver) {
        attach(emulator, memory, seed, brand, model, osVer, osApi, withDataDirResolver, null);
    }

    public static void attach(AndroidEmulator emulator, Memory memory, String seed,
                              String brand, String model, String osVer, int osApi, boolean withDataDirResolver,
                              JSONObject req) {
        String b = (brand != null && !brand.isEmpty()) ? brand : "realme";
        String m = (model != null && !model.isEmpty()) ? model : "RMX2189";
        String dev = pickMeta(req, "build_device", cleanCodename(m));
        String prod = pickMeta(req, "build_product", dev);
        String v = (osVer != null && !osVer.isEmpty()) ? osVer : "13";
        int api = osApi > 0 ? osApi : 33;
        String fp = pickMeta(req, "build_fingerprint", buildFingerprint(b, m, v, seed));

        Map<String, String> props = new HashMap<>();
        props.put("ro.kernel.qemu", "0");
        props.put("ro.boot.qemu", "0");
        String[] soc = resolveSoc(seed, b);
        String hwName = pickMeta(req, "build_hardware", soc[0]);
        String platName = pickMeta(req, "build_board", soc[1]);
        String cpuHw = pickMeta(req, "cpu_model", soc[2]);
        String gpuDrv = soc[3];
        props.put("ro.hardware", hwName);
        props.put("ro.boot.hardware", hwName);
        props.put("ro.product.board", platName);
        props.put("ro.board.platform", platName);
        props.put("ro.product.brand", b);
        props.put("ro.product.manufacturer", pickMeta(req, "manufacturer", b));
        props.put("ro.product.model", m);
        props.put("ro.product.device", dev);
        props.put("ro.product.name", prod);
        props.put("ro.build.version.release", v);
        props.put("ro.build.version.sdk", String.valueOf(api));
        String buildId = pickMeta(req, "build_id", "");
        if (!buildId.isEmpty()) props.put("ro.build.id", buildId);
        String buildInc = pickMeta(req, "build_incremental", "");
        if (!buildInc.isEmpty()) props.put("ro.build.version.incremental", buildInc);
        props.put("ro.build.tags", "release-keys");
        props.put("ro.build.type", "user");
        props.put("ro.build.user", "android-build");
        props.put("ro.build.host", pickMeta(req, "build_host", "abfarm-release-build01"));
        props.put("ro.build.fingerprint", fp);
        props.put("ro.debuggable", "0");
        props.put("ro.secure", "1");
        props.put("ro.adb.secure", "1");
        props.put("init.svc.adbd", "stopped");
        props.put("ro.hardware.egl", gpuDrv);
        props.put("ro.hardware.vulkan", gpuDrv);
        props.put("ro.opengles.version", "196610");
        props.put("ro.bootloader", pickMeta(req, "build_bootloader", buildBootloader(b, m, seed)));
        props.put("ro.product.first_api_level", String.valueOf(Math.max(29, api - 1)));
        props.put("sys.usb.state", "none");
        props.put("sys.usb.config", "none");
        props.put("ro.product.cpu.abi", "armeabi-v7a");
        props.put("ro.product.cpu.abilist", "arm64-v8a,armeabi-v7a,armeabi");
        props.put("gsm.sim.operator.numeric", "51010");
        props.put("gsm.operator.numeric", "51010");
        props.put("gsm.sim.operator.alpha", "Telkomsel");
        props.put("persist.sys.timezone", "Asia/Jakarta");

        SystemPropertyHook propHook = new SystemPropertyHook(emulator);
        propHook.setPropertyProvider(key -> props.get(key));
        memory.addHookListener(propHook);

        long nowSec = System.currentTimeMillis() / 1000L;
        long bootSec = resolveBootSec(seed, req);
        long installSec = resolveInstallSec(seed, req);
        long uptimeSec = Math.max(3600L, nowSec - bootSec);
        String serialHex = String.format("%016x", hashSeed(seed, "serial") | 0x1000000000000000L);
        StringBuilder cpu = new StringBuilder();
        for (int idx = 0; idx < 8; idx++) {
            cpu.append("processor\t: ").append(idx).append("\n")
               .append("BogoMIPS\t: 38.40\n")
               .append("Features\t: fp asimd evtstrm aes pmull sha1 sha2 crc32 atomics\n")
               .append("CPU implementer\t: 0x41\n")
               .append("CPU architecture: 8\n")
               .append("CPU variant\t: 0x1\n")
               .append("CPU part\t: 0xd05\n")
               .append("CPU revision\t: 0\n\n");
        }
        cpu.append("Hardware\t: ").append(cpuHw).append("\nSerial\t\t: ").append(serialHex).append("\n");
        byte[] cpuBytes = cpu.toString().getBytes(StandardCharsets.UTF_8);

        long totalMemKb = (6L + (hashSeed(seed, "ram") % 3L) * 2L) * 1024L * 1024L - 262144L;
        String memInfo = "MemTotal:       " + totalMemKb + " kB\n"
                + "MemFree:         1423180 kB\n"
                + "MemAvailable:    4182940 kB\n"
                + "Buffers:          124560 kB\n"
                + "Cached:          2641200 kB\n";
        byte[] memBytes = memInfo.getBytes(StandardCharsets.UTF_8);
        byte[] verBytes = "Linux version 5.10.168-android12-9-00001-g8a1b2c3d4e5f (build-user@build-host) (Android (8490178, based on r450784d) clang version 14.0.6) #1 SMP PREEMPT\n".getBytes(StandardCharsets.UTF_8);
        byte[] statusBytes = "Name:\tcom.tokopedia.tkpd\nState:\tR (running)\nTgid:\t14820\nPid:\t14820\nPPid:\t712\nTracerPid:\t0\nUid:\t10234\t10234\t10234\t10234\nGid:\t10234\t10234\t10234\t10234\n".getBytes(StandardCharsets.UTF_8);
        byte[] statBytes = ("cpu  12345 123 4567 890123 456 0 78 0 0 0\nintr 123456\nctxt 987654\nbtime " + bootSec + "\nprocesses 12345\nprocs_running 2\nprocs_blocked 0\n").getBytes(StandardCharsets.UTF_8);
        byte[] uptimeBytes = (uptimeSec + ".00 " + (uptimeSec * 7L) + ".00\n").getBytes(StandardCharsets.UTF_8);
        byte[] cpuOnlineBytes = "0-7\n".getBytes(StandardCharsets.UTF_8);
        byte[] batCapBytes = (String.valueOf(62 + (hashSeed(seed, "bat") % 35)) + "\n").getBytes(StandardCharsets.UTF_8);
        byte[] batStatBytes = "Discharging\n".getBytes(StandardCharsets.UTF_8);
        byte[] ttyBytes = "/dev/tty             /dev/tty        5       0 system:/dev/tty\n/dev/console         /dev/console    5       1 system:console\n".getBytes(StandardCharsets.UTF_8);

        emulator.getSyscallHandler().addIOResolver((Emulator<AndroidFileIO> emu, String pathname, int oflags) -> {
            if ("/data/app/com.tokopedia.tkpd/base.apk".equals(pathname)) {
                return FileResult.success(new SimpleFileIO(oflags, SignerPaths.libFile("base.apk"), pathname));
            }
            if ("/proc/cpuinfo".equals(pathname)) return FileResult.success(new ByteArrayFileIO(oflags, pathname, cpuBytes));
            if ("/proc/meminfo".equals(pathname)) return FileResult.success(new ByteArrayFileIO(oflags, pathname, memBytes));
            if ("/proc/version".equals(pathname)) return FileResult.success(new ByteArrayFileIO(oflags, pathname, verBytes));
            if ("/proc/self/status".equals(pathname)) return FileResult.success(new ByteArrayFileIO(oflags, pathname, statusBytes));
            if ("/proc/stat".equals(pathname)) return FileResult.success(new ByteArrayFileIO(oflags, pathname, statBytes));
            if ("/proc/uptime".equals(pathname)) return FileResult.success(new ByteArrayFileIO(oflags, pathname, uptimeBytes));
            if ("/proc/tty/drivers".equals(pathname)) return FileResult.success(new ByteArrayFileIO(oflags, pathname, ttyBytes));
            if ("/sys/devices/system/cpu/online".equals(pathname) ||
                "/sys/devices/system/cpu/possible".equals(pathname) ||
                "/sys/devices/system/cpu/present".equals(pathname)) {
                return FileResult.success(new ByteArrayFileIO(oflags, pathname, cpuOnlineBytes));
            }
            if ("/sys/class/power_supply/battery/capacity".equals(pathname)) return FileResult.success(new ByteArrayFileIO(oflags, pathname, batCapBytes));
            if ("/sys/class/power_supply/battery/status".equals(pathname)) return FileResult.success(new ByteArrayFileIO(oflags, pathname, batStatBytes));
            if (withDataDirResolver && pathname.startsWith("/data/") && !pathname.endsWith("base.apk")) {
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
    }
}
