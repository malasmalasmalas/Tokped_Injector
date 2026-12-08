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
import com.github.unidbg.linux.android.dvm.jni.ProxyDvmObject;
import com.github.unidbg.memory.Memory;
import com.github.unidbg.memory.MemoryBlock;
import com.github.unidbg.pointer.UnidbgPointer;
import java.nio.charset.StandardCharsets;

import java.io.File;

public class OecTest extends AbstractJni {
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
        if (signature.equals("java/lang/Thread->currentThread()Ljava/lang/Thread;")) {
            return vm.resolveClass("java/lang/Thread").newObject(Thread.currentThread());
        }
        if (signature.endsWith("->b(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;")) {
            int i = vaList.getIntArg(0);
            DvmObject<?> sObj = vaList.getObjectArg(3);
            DvmObject<?> obj = vaList.getObjectArg(4);
            String s = sObj != null ? String.valueOf(sObj.getValue()) : null;
            if (i == 65537) return new StringObject(vm, "45.0.3");
            if (i == 65538) return new StringObject(vm, "com.tokopedia.tkpd");
            if (i == 65539) return new StringObject(vm, "/tmp/msdata");
            if (i == 16777241 || i == 50331649 || i == 33554433 || i == 33554434) return ProxyDvmObject.createObject(vm, Boolean.TRUE);
            if (i == 16777279) return new StringObject(vm, "0");
            System.out.println("  [OEC CB b] i=" + i + " (0x" + Integer.toHexString(i) + ") str=" + s + " obj=" + obj);
            return null;
        }
        return super.callStaticObjectMethodV(vm, dvmClass, signature, vaList);
    }

    @Override
    public DvmObject<?> callObjectMethodV(BaseVM vm, DvmObject<?> dvmObject, String signature, VaList vaList) {
        if (signature.equals("java/lang/Thread->getStackTrace()[Ljava/lang/StackTraceElement;")) {
            return new ArrayObject();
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
        vm.setJni(new OecTest());

        DvmClass csProxy = vm.resolveClass("com/tts/mobsec/matrix/CSProxy");
        DvmClass csO = vm.resolveClass("cs/bd/o/o", csProxy);
        vm.resolveClass("com/tts/mobsec/oecsec/ov/CS", csO);

        DalvikModule cpp = vm.loadLibrary(SignerPaths.libFile("libc++_shared.so"), false);
        cpp.callJNI_OnLoad(emulator);

        DalvikModule dm = vm.loadLibrary(SignerPaths.libFile("liboecsec_ov.so"), true);
        dm.callJNI_OnLoad(emulator);
        emulator.getSyscallHandler().setEnableThreadDispatcher(true);

        DvmClass ctxCls = vm.resolveClass("android/content/Context");
        DvmObject<?> appCtx = vm.resolveClass("android/app/Application", ctxCls).newObject(null);
        csProxy.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 16777219, 0, 0L, null, appCtx);
        csProxy.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 16777220, 0, 0L, null, null);

        String lic = "eyJhcG4iOiJjb20udG9rb3BlZGlhLnRrcGQiLCJzaSI6IjhmYjg5YTQzYTMxMTk5YWM3OGQxZjFjMmEyNDIzODhiYTFkYjlmYWUifQ==";
        String initArr = "[\"573733\",\"\",\"\",\"" + lic + "\",\"v10.01.17-ov-android\",\"googleplay\",\"7715430522273236501\",\"\",\"7715431871979210517\",\"\",\"0\",\"0\",\"5\",\"oec_dyn_sign\",\"1\",\"480000\",[],[]]";
        DvmObject<?> ok = csProxy.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 67108865, 0, 0L, initArr, null);
        System.out.println("OEC initApp = " + ok);
        DvmObject<?> handleObj = csProxy.callStaticJniMethodObject(emulator, "a(IIJLjava/lang/String;Ljava/lang/Object;)Ljava/lang/Object;", 67108866, 0, 0L, "573733", null);
        System.out.println("OEC handle = " + handleObj);
        DvmClass csMgrUtils = vm.resolveClass("com/tts/mobsec/oecsec/ov/CSManagerUtils");
        long cbAddr = csMgrUtils.callStaticJniMethodLong(emulator, "getNativeOecCallbackAddress()J");
        System.out.println("cbAddr = 0x" + Long.toHexString(cbAddr) + " (off=0x" + Long.toHexString(cbAddr - dm.getModule().base) + ")");
        String url = "https://oec16-normal-alisg.tokopediax.com/linkparse/v1/parse?aid=573733&device_id=7715430522273236501&iid=7715431871979210517";
        String hdr = "cookie\r\ninstall_id=7715431871979210517\r\nx-ss-dp\r\n573733\r\noec-cs-si-a\r\n1\r\noec-cs-sdk-version\r\nv10.01.17-ov-android_V27\r\nx-tt-oec-opaque-enable\r\n1\r\noec-cs-si-b\r\n1\r\noec-vc-sdk-version\r\n3.2.2.i18n";
        byte[] ub = (url + "\0").getBytes(StandardCharsets.UTF_8);
        byte[] hb = (hdr + "\0").getBytes(StandardCharsets.UTF_8);
        MemoryBlock um = memory.malloc(ub.length, true);
        um.getPointer().write(0, ub, 0, ub.length);
        MemoryBlock hm = memory.malloc(hb.length, true);
        hm.getPointer().write(0, hb, 0, hb.length);
        Number ret = dm.getModule().callFunction(emulator, cbAddr - dm.getModule().base, um.getPointer(), hm.getPointer(), 6, 1000000);
        long retPtr = ret.longValue() & 0xffffffffL;
        System.out.println("retPtr = 0x" + Long.toHexString(retPtr));
        if (retPtr != 0) {
            System.out.println("OUT = " + UnidbgPointer.pointer(emulator, retPtr).getString(0));
        }
        um.free();
        hm.free();
        emulator.close();
    }
}
