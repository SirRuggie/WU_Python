import { useId } from "react";
import type { RosterClan } from "./roster";
import { compactRosterWeight } from "./rosterCompactWeight";
import { comparisonWeightRange } from "./comparePresentation";
import {
  poolChangeReason,
  validateClanRules,
  weightKeystroke,
  type ClanRulesDraft,
} from "./clanSettingsModel";
import RosterMenu from "./rosterUi/Menu";
import { Input } from "./rosterUi/primitives";

export default function ClanRulesFields({
  clan,
  clans,
  draft,
  onChange: setDraft,
  busy,
}: {
  clan: RosterClan;
  clans: RosterClan[];
  draft: ClanRulesDraft;
  onChange: (draft: ClanRulesDraft) => void;
  busy: boolean;
}) {
  const unitId = useId();
  const { min, max, rangeError } = validateClanRules(draft);
  const sharedBoundary =
    draft.pool && !min.error && !max.error
      ? clans.find(
          (other) =>
            other.tag !== clan.tag &&
            !other.archived &&
            !other.awaiting &&
            other.pool === draft.pool &&
            ((max.value !== null && other.min_weight === max.value) ||
              (min.value !== null && other.max_weight === min.value)),
        )
      : null;
  const sharedWeight =
    sharedBoundary && max.value === sharedBoundary.min_weight
      ? max.value
      : min.value;
  return (
    <>
      <RosterMenu
        label="Pool"
        value={draft.pool}
        disabled={busy}
        onValueChange={(pool) => setDraft({ ...draft, pool })}
        options={(["main", "lazy"] as const).map((pool) => ({
          value: pool,
          label: `${pool === "main" ? "Main" : "Lazy"} CWL`,
          disabled: !!poolChangeReason(clan, pool),
          description: poolChangeReason(clan, pool),
        }))}
      />
      <RosterMenu
        label="Clan size"
        value={draft.capacity}
        disabled={busy}
        onValueChange={(capacity) => setDraft({ ...draft, capacity })}
        options={[
          { value: "15", label: "15v15" },
          { value: "30", label: "30v30" },
        ]}
      />
      <span id={unitId} className="sr-only">
        Weights in thousands (k)
      </span>
      <div className="clan-settings-weights">
        <Input
          className="clan-settings-k-input"
          inputMode="decimal"
          error={min.error}
          label="Minimum weight"
          aria-describedby={unitId}
          value={draft.min}
          disabled={busy}
          onChange={(event) =>
            weightKeystroke(event.target.value) &&
            setDraft({ ...draft, min: event.target.value })
          }
        />
        <Input
          className="clan-settings-k-input"
          inputMode="decimal"
          error={max.error || rangeError}
          label="Maximum weight"
          aria-describedby={unitId}
          value={draft.max}
          disabled={busy}
          onChange={(event) =>
            weightKeystroke(event.target.value) &&
            setDraft({ ...draft, max: event.target.value })
          }
        />
      </div>
      {!min.error && !max.error && !rangeError && (
        <div className="clan-settings-range" aria-live="polite">
          <p>
            Range:{" "}
            {comparisonWeightRange({
              min_weight: min.value,
              max_weight: max.value,
            }) || "Any weight"}
          </p>
          {min.value !== null && max.value !== null && (
            <small>
              Includes {compactRosterWeight(min.value)} to{" "}
              {compactRosterWeight(max.value)}.
            </small>
          )}
          {sharedBoundary && sharedWeight !== null && (
            <small>
              {" "}
              {compactRosterWeight(sharedWeight)} fits both {clan.name} and{" "}
              {sharedBoundary.name}.
            </small>
          )}
        </div>
      )}
    </>
  );
}
