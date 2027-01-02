import { useRef } from "react";
import { ClipboardCheck } from "lucide-react";
import PriorWinner, { winnerMonth } from "./PriorWinner";
import AccountCard from "./AccountCard";
import CardTally from "./CardTally";
import ActionMenu, { type ActionMenuItem } from "./rosterUi/ActionMenu";
import { Chip, StatusPill } from "./rosterUi/primitives";
import { discordMessageItem } from "./RosterAccountMenu";
import { infractionChips } from "./InfractionFields";
import {
  outcomeLabels,
  outcomeTone,
  participationOutcome,
} from "./participationOutcome";
import {
  attacksTally,
  bonusCandidateStatus,
  playerReasons,
  type BonusListMode,
  type RaffleAccount,
} from "./bonusRaffle";

type Props = {
  account: RaffleAccount;
  mode: BonusListMode;
  minimum: number | null;
  mainRulesActive?: boolean;
  /** Opens the Infractions panel; absent on read-only lists. */
  onReview?: (account: RaffleAccount, opener: HTMLElement) => void;
  busy?: boolean;
};

/** One bonus candidate, in the same card as Results & participation. */
export default function BonusAccountCard({
  account,
  mode,
  minimum,
  mainRulesActive = false,
  onReview,
  busy = false,
}: Props) {
  const opener = useRef<HTMLButtonElement>(null);
  const missingMainChecks =
    mainRulesActive &&
    !account.main_rules &&
    !account.main_outcome &&
    !account.did_not_join;
  const outcome = missingMainChecks
    ? null
    : participationOutcome(account, minimum);
  // Clan-wide reasons show once in the clan notice, not per card.
  const mainRules = account.main_rules;
  const reasons = account.did_not_join
    ? []
    : missingMainChecks
      ? []
      : account.main_outcome
        ? [
            ...(account.main_exclusion ? ["Excluded by staff"] : []),
            ...account.main_outcome.failures.map((issue) => issue.message),
            ...account.main_outcome.reasons.map((issue) => issue.message),
          ]
        : mainRules
          ? [
              ...(account.main_exclusion ? ["Excluded by staff"] : []),
              ...mainRules.failures.map((reason) => reason.message),
              ...mainRules.reasons.map((reason) => reason.message),
            ]
          : account.exclusion
            ? playerReasons(account)
            : [bonusCandidateStatus(account, mode)].filter(Boolean);
  const items: ActionMenuItem[] = [
    discordMessageItem(account.user_id),
    ...(onReview
      ? [
          {
            id: "review",
            label:
              mainRulesActive || mainRules ? "Bonus exclusion" : "Infractions",
            icon: ClipboardCheck,
            disabled: busy,
            onAction: (trigger: HTMLElement) => onReview(account, trigger),
          },
        ]
      : []),
  ];
  return (
    <AccountCard
      className="bonus-account-card account-card-plain"
      thLevel={account.town_hall}
      name={
        onReview ? (
          <button
            ref={opener}
            type="button"
            className="account-card-open"
            aria-label={`Review ${account.player_name}`}
            disabled={busy}
            onClick={() => opener.current && onReview(account, opener.current)}
          >
            {account.player_name}
          </button>
        ) : (
          account.player_name
        )
      }
      meta={[
        <>TH {account.town_hall ?? "—"}</>,
        account.tag,
        account.manual_candidate ? "Added by staff" : null,
      ]}
      values={
        <CardTally
          attacks={attacksTally(account)}
          stars={account.stars ?? "—"}
          tone={outcome ? outcomeTone(outcome) : null}
        />
      }
      status={
        missingMainChecks
          ? {
              tone: "neutral",
              content: (
                <StatusPill tone="warning">Main checks unavailable</StatusPill>
              ),
            }
          : (account.did_not_join || account.main_outcome) && outcome
            ? {
                tone: "neutral",
                content: (
                  <StatusPill
                    tone={outcomeTone(outcome)}
                    className="bonus-outcome"
                  >
                    {outcomeLabels[outcome]}
                  </StatusPill>
                ),
              }
            : mainRules && mode !== "winners"
              ? {
                  tone: "neutral",
                  content: (
                    <StatusPill
                      tone={
                        mainRules.eligible && !account.main_exclusion
                          ? "success"
                          : "warning"
                      }
                    >
                      {account.main_exclusion
                        ? "Excluded by staff"
                        : mainRules.eligible
                          ? "Meets Main rules"
                          : "Does not meet Main rules"}
                    </StatusPill>
                  ),
                }
              : outcome
                ? {
                    tone: "neutral",
                    content: (
                      <StatusPill
                        tone={outcomeTone(outcome)}
                        className="bonus-outcome"
                      >
                        {outcomeLabels[outcome]}
                      </StatusPill>
                    ),
                  }
                : undefined
      }
      flags={[
        <PriorWinner account={account} />,
        reasons.length > 0 ? (
          <span className="bonus-account-reason">{reasons.join(" · ")}</span>
        ) : null,
        account.attacks_override ? "Staff correction" : null,
        !account.main_draw_chance && account.multiplier === 2
          ? "2× ticket weight"
          : null,
        account.award_type === "top"
          ? `Top ${account.rank ?? "3"}`
          : account.award_type === "draw"
            ? "Draw winner"
            : account.award_type === "everyone"
              ? "Bonus · enough for everyone"
              : null,
        account.main_draw_chance?.tickets === 1 ? (
          <Chip tone="neutral">
            80% lower chance · won{" "}
            {winnerMonth(account.main_draw_chance.prior_winner_cycle)}
          </Chip>
        ) : null,
        typeof (account.destruction ?? mainRules?.destruction) === "number"
          ? `${account.destruction ?? mainRules?.destruction}% total destruction`
          : null,
        account.award_type === "draw" && account.eligible_again
          ? `Draw cooldown · back ${account.eligible_again}`
          : null,
        account.main_cooldown?.three_cycle_cooldown
          ? `Draw cooldown · back ${account.main_cooldown.eligible_again || "later"}; Top 3 still available`
          : null,
        ...infractionChips(account.bonus_review),
      ]}
      action={<ActionMenu name={account.player_name} items={items} />}
    />
  );
}
