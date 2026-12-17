import { useEffect, useState } from "react";
import StrikeDmSettings from "./StrikeDmSettings";
import StrikeSettingsEditor from "../StrikeSettingsEditor";
import type { Settings } from "./types";

export default function StrikesSettingsTab({
  settings,
  error,
  onSaved,
  onDirty,
  onBusy,
}: {
  settings: Settings | null;
  error: string;
  onSaved: (settings: Settings) => void;
  onDirty: (dirty: boolean) => void;
  onBusy: (busy: boolean) => void;
}) {
  const [rolesDirty, setRolesDirty] = useState(false);
  const [dmDirty, setDmDirty] = useState(false);
  const [rolesBusy, setRolesBusy] = useState(false);
  const [dmBusy, setDmBusy] = useState(false);
  useEffect(() => {
    onDirty(rolesDirty || dmDirty);
    return () => onDirty(false);
  }, [rolesDirty, dmDirty, onDirty]);
  useEffect(() => {
    onBusy(rolesBusy || dmBusy);
    return () => onBusy(false);
  }, [rolesBusy, dmBusy, onBusy]);
  return settings ? (
    <>
      <StrikeSettingsEditor
        settings={settings}
        onSaved={onSaved}
        onDirty={setRolesDirty}
        onBusy={setRolesBusy}
      />
      <StrikeDmSettings onDirty={setDmDirty} onBusy={setDmBusy} />
    </>
  ) : (
    !error && <p role="status">Loading settings…</p>
  );
}
