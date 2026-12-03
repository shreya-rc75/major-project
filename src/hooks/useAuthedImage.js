import { useEffect, useState } from "react";
import api from "../services/api.js";

/** Protected images need the Authorization header, so fetch them as blobs. */
export default function useAuthedImage(path) {
  const [src, setSrc] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!path) return undefined;
    let url;
    let cancelled = false;
    setError(null);
    api
      .fileBlob(path)
      .then((blob) => {
        if (cancelled) return;
        url = URL.createObjectURL(blob);
        setSrc(url);
      })
      .catch((e) => !cancelled && setError(e));
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [path]);

  return { src, error };
}
