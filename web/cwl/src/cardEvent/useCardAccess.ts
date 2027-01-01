import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { CARDS_API, type CardAccess } from "./types";

export default function useCardAccess() {
  const [access, setAccess] = useState<CardAccess>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const sequence = useRef(0);
  const refresh = useCallback(async () => {
    const current = ++sequence.current;
    setBusy(true);
    try {
      const next = await api<CardAccess>(`${CARDS_API}/access`);
      if (current === sequence.current) {
        setAccess(next);
        setError("");
      }
    } catch (cause) {
      if (current === sequence.current) {
        setAccess(undefined);
        setError(
          cause instanceof Error
            ? cause.message
            : "Could not check Clash of Cards access. Try again.",
        );
      }
    } finally {
      if (current === sequence.current) setBusy(false);
    }
  }, []);
  useEffect(() => {
    void refresh();
    const update = () => void refresh();
    window.addEventListener("card-event-changed", update);
    const revoke = () => {
      sequence.current += 1;
      setAccess(undefined);
      setError("Your access changed. Try again.");
      setBusy(false);
    };
    window.addEventListener("dashboard-access-changed", revoke);
    return () => {
      sequence.current += 1;
      window.removeEventListener("card-event-changed", update);
      window.removeEventListener("dashboard-access-changed", revoke);
    };
  }, [refresh]);
  return { access, error, busy, refresh };
}
