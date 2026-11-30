import { useCallback, useEffect, useRef, useState } from "react";

// Calls `fetcher` now and then every `intervalMs`. Re-starts when `deps` change.
// Never runs two requests at the same time; keeps the last good data on errors.
export default function usePolling(fetcher, intervalMs, deps = []) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const busy = useRef(false);
  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;

  const refresh = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    try {
      setData(await fetcherRef.current());
      setError(null);
    } catch (err) {
      setError(err.message);
    } finally {
      busy.current = false;
    }
  }, []);

  useEffect(() => {
    setData(null);
    refresh();
    const id = setInterval(refresh, intervalMs);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { data, error, refresh };
}
