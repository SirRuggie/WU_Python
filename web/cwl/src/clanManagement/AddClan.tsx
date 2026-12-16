import { identifierInputProps } from "../inputProps";
import { useRef, useState } from "react";
import { api } from "../api";
import ConfirmDialog from "../ConfirmDialog";
import ActionPanel from "../ActionPanel";
import { Button } from "../rosterUi/primitives";
import type { Clan } from "./types";
import "./FamilyClanToolbar.css";

type Lookup =
  | { state: "existing"; clan: Clan }
  | {
      state: "found" | "removed";
      tag: string;
      name: string;
      members: number;
      removal_id: string | null;
      reminder_revision: string | null;
    };

export default function AddClan({
  disabled,
  onBusy,
  beforeAdd,
  onOpen,
  onCancel,
}: {
  disabled: boolean;
  onCancel?: () => void;
  beforeAdd?: () => Promise<boolean>;
  onBusy: (value: boolean) => void;
  onOpen: (clan: Clan, warning: string) => void;
}) {
  const [tag, setTag] = useState("");
  const [found, setFound] = useState<Lookup | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState<"restore" | "fresh" | null>(null);
  const running = useRef(false);
  const trigger = useRef(
    document.activeElement instanceof HTMLElement
      ? document.activeElement
      : null,
  );
  async function run(action: () => Promise<void>) {
    if (running.current || disabled) return;
    running.current = true;
    setBusy(true);
    onBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not update clan.");
    } finally {
      running.current = false;
      setBusy(false);
      onBusy(false);
    }
  }
  function lookup() {
    void run(async () => {
      setFound(null);
      const result = await api<Lookup>(
        `/manage/clans/${encodeURIComponent(tag.trim())}/lookup`,
      );
      setFound(result);
    });
  }
  function add(mode?: "fresh" | "restore") {
    if (!found || found.state === "existing") return;
    const snapshot = found;
    setConfirm(null);
    void run(async () => {
      if (beforeAdd && !(await beforeAdd())) return;
      if (mode === "restore") {
        const result = await api<{ clan: Clan; message: string }>(
          `/manage/clan-history/${encodeURIComponent(snapshot.removal_id!)}/restore`,
          "POST",
          { confirm_tag: snapshot.tag },
        );
        onOpen(result.clan, result.message);
      } else {
        const result = await api<{ clan: Clan; warning: string }>(
          "/manage/clans",
          "POST",
          {
            tag: snapshot.tag,
            ...(mode === "fresh"
              ? {
                  mode,
                  removal_id: snapshot.removal_id,
                  reminder_revision: snapshot.reminder_revision,
                }
              : {}),
          },
        );
        onOpen(result.clan, result.warning);
      }
    });
  }
  const content = (
    <section
      className={"card clan-add" + (onCancel ? " clan-add-panel" : "")}
      aria-label="Add a family clan"
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          lookup();
        }}
      >
        <label>
          Clan tag
          <input
            {...identifierInputProps}
            required
            placeholder="#CLANTAG"
            autoComplete="off"
            inputMode="text"
            disabled={disabled || busy}
            value={tag}
            onChange={(e) => {
              setTag(e.target.value);
              setFound(null);
              setConfirm(null);
            }}
          />
        </label>
        <Button
          type="submit"
          variant={!found ? "primary" : "secondary"}
          aria-busy={busy || undefined}
          disabled={disabled || busy}
        >
          {busy ? "Working…" : "Look up clan"}
        </Button>
      </form>
      {error && (
        <p role="alert" className="notice error">
          {error}
        </p>
      )}
      {found?.state === "existing" ? (
        <p>
          Already in the family · {found.clan.name}{" "}
          <Button
            variant="primary"
            disabled={disabled || busy}
            onClick={() =>
              void run(async () => {
                if (!beforeAdd || (await beforeAdd())) onOpen(found.clan, "");
              })
            }
          >
            Open
          </Button>
        </p>
      ) : (
        found && (
          <>
            <div className="clan-add-preview">
              <p>
                Found: {found.name} · {found.members} members
              </p>
              <p>{found.tag}</p>
            </div>
            {found.state === "removed" ? (
              <div className="clan-tabs">
                <Button
                  disabled={disabled || busy}
                  onClick={() => setConfirm("restore")}
                >
                  Restore old settings
                </Button>
                <Button
                  disabled={disabled || busy}
                  onClick={() => setConfirm("fresh")}
                >
                  Start fresh
                </Button>
              </div>
            ) : (
              <Button
                variant="primary"
                disabled={disabled || busy}
                onClick={() => add()}
              >
                Add clan
              </Button>
            )}
          </>
        )
      )}
      {confirm && found && found.state !== "existing" && (
        <ConfirmDialog
          text={
            confirm === "fresh"
              ? `Start fresh for ${found.name}? This clears its previous clan and reminder settings. Delivery history is kept.`
              : `Restore old settings for ${found.name}? Review its roles, channels and artwork after restoring.`
          }
          confirmLabel={
            confirm === "fresh" ? "Start fresh" : "Restore old settings"
          }
          onConfirm={() => add(confirm)}
          onCancel={() => setConfirm(null)}
        />
      )}
    </section>
  );
  return onCancel ? (
    <ActionPanel
      title="Add clan"
      variant="side"
      trigger={trigger.current}
      busy={busy}
      onClose={onCancel}
      onHistoryClose={onCancel}
      footer={
        <Button disabled={busy} onClick={onCancel}>
          Cancel
        </Button>
      }
    >
      {content}
    </ActionPanel>
  ) : (
    content
  );
}
