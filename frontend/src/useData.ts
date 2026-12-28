import { useState, useEffect } from "react";
import { api } from "./data";
export function useData<T>(url: string, tick: number) {
  const [state, set] = useState<{ url: string; data: T }>();
  const [error, fail] = useState("");
  useEffect(() => {
    if (!url) return;
    let alive = true;
    api<T>(url)
      .then((data) => {
        if (alive) {
          set({ url, data });
          fail("");
        }
      })
      .catch((e) => {
        if (alive) {
          fail(e.message);
          if (e.status === 404 || e.status === 401 || e.status === 403)
            set(undefined);
        }
      });
    return () => {
      alive = false;
    };
  }, [url, tick]);
  return { data: state?.url === url ? state.data : undefined, error };
}
