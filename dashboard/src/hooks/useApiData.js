import { useCallback, useEffect, useRef, useState } from "react";

export function useApiData(request, dependencies = []) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const requestRef = useRef(request);
  const activeRequestRef = useRef(0);
  requestRef.current = request;

  const load = useCallback(async () => {
    const requestId = ++activeRequestRef.current;
    setLoading(true);
    setError(null);
    setData(null);
    try {
      const value = await requestRef.current();
      if (requestId === activeRequestRef.current) setData(value);
    } catch (caught) {
      if (requestId === activeRequestRef.current) {
        setData(null);
        setError(caught instanceof Error ? caught : new Error("Request failed"));
      }
    } finally {
      if (requestId === activeRequestRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const requestId = ++activeRequestRef.current;
    setLoading(true);
    setError(null);
    setData(null);
    Promise.resolve(requestRef.current())
      .then((value) => {
        if (requestId === activeRequestRef.current) setData(value);
      })
      .catch((caught) => {
        if (requestId === activeRequestRef.current) {
          setData(null);
          setError(caught instanceof Error ? caught : new Error("Request failed"));
        }
      })
      .finally(() => {
        if (requestId === activeRequestRef.current) setLoading(false);
      });
    return () => {
      if (requestId === activeRequestRef.current) activeRequestRef.current += 1;
    };
  }, dependencies);

  return { data, loading, error, refetch: load };
}
