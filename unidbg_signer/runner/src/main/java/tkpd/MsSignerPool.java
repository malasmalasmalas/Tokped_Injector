package tkpd;

import com.alibaba.fastjson2.JSONObject;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

public class MsSignerPool {
    private static final class Entry {
        final MsSigner signer = new MsSigner();
        final AtomicInteger inUse = new AtomicInteger(0);
    }

    private final int maxSize;
    private final LinkedHashMap<String, Entry> cache = new LinkedHashMap<>(16, 0.75f, true);

    public MsSignerPool(int maxSize) {
        this.maxSize = Math.max(1, maxSize);
    }

    private Entry acquire(String key) {
        synchronized (this) {
            Entry e = cache.get(key);
            if (e == null) {
                if (cache.size() >= maxSize) {
                    Iterator<Map.Entry<String, Entry>> it = cache.entrySet().iterator();
                    while (it.hasNext()) {
                        Map.Entry<String, Entry> cand = it.next();
                        if (cand.getValue().inUse.get() == 0) {
                            cand.getValue().signer.closeCurrent();
                            it.remove();
                            break;
                        }
                    }
                }
                e = new Entry();
                cache.put(key, e);
            }
            e.inUse.incrementAndGet();
            return e;
        }
    }

    private void release(Entry e) {
        e.inUse.decrementAndGet();
    }

    public JSONObject sdiToken(JSONObject req) throws Exception {
        String key = req.getString("device_id") + "|" + req.getString("iid");
        Entry e = acquire(key);
        try {
            return e.signer.sdiToken(req);
        } finally {
            release(e);
        }
    }

    public JSONObject sign(JSONObject req) throws Exception {
        String key = req.getString("device_id") + "|" + req.getString("iid");
        Entry e = acquire(key);
        try {
            return e.signer.sign(req);
        } finally {
            release(e);
        }
    }
}
