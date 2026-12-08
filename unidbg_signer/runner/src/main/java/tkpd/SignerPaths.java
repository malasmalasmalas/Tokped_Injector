package tkpd;

import java.io.File;

/** Resolves Signer runtime directories portably without hardcoded host paths. */
public final class SignerPaths {
    private SignerPaths() {}

    public static File homeDir() {
        String[] propsAndEnv = new String[]{
            System.getProperty("tkpd.signer.home"),
            System.getenv("TKPD_SIGNER_HOME"),
            System.getenv("TKPD_UNIDBG_HOME"),
        };
        for (String candidate : propsAndEnv) {
            if (candidate != null && !candidate.isBlank()) {
                File dir = new File(candidate.trim());
                if (dir.isDirectory()) {
                    return dir;
                }
            }
        }
        String[] probes = new String[]{".", "..", "unidbg_signer"};
        for (String probe : probes) {
            File dir = new File(probe);
            if (new File(dir, "libs").isDirectory() && new File(dir, "jars").isDirectory()) {
                return dir.getAbsoluteFile();
            }
        }
        return new File(".").getAbsoluteFile();
    }

    public static File libFile(String fileName) {
        return new File(new File(homeDir(), "libs"), fileName);
    }

    public static File dataDir(String subDir, String key) {
        String safe = (key == null || key.isEmpty()) ? "default" : key.replaceAll("[^0-9A-Za-z_-]", "_");
        return new File(new File(homeDir(), subDir), safe);
    }
}
