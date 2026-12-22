import { cwlStrikeLabel } from "./cwlStrikeLabel";
import DeclarationMisses, {
  RemovedDeclarationMisses,
} from "./DeclarationMisses";
import {
  isDeclarationMisses,
  type DeclarationMisses as DeclarationSummary,
} from "./declarationMisses";
import { useEffect, useRef, useState } from "react";
import { ApiError, api } from "./api";
import { formatDateTime } from "./format";
import { countNoun } from "./countLabel";
import { strikeMemberReminders } from "./strikeHelp";
import "./MyStrikesCard.css";

type ActiveStrike = {
  source?: string | null;
  cwl_cycle?: string | null;
  cwl_day?: number | null;
  occurred_at: string | null;
  clan_tag: string | null;
  clan_name: string | null;
  reason: string | null;
  expires_at: string | null;
};
type AccountSummary = {
  declaration_misses?: DeclarationSummary;
  tag: string;
  name: string;
  town_hall?: number | null;
  current_clan_tag?: string | null;
  current_clan_name?: string | null;
  link_status: "linked" | "partial";
  active_strikes: number;
  active: ActiveStrike[];
  streak: {
    wars_played: number;
    next_milestone: number;
    wars_remaining: number;
  };
};
type MyStrikesResponse = {
  accounts: AccountSummary[];
  disputed_accounts: { tag: string; link_status: "disputed" }[];
  links_partial: boolean;
  link_warning?: string | null;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isOptionalText(value: unknown) {
  return value == null || typeof value === "string";
}

function isActiveStrike(value: unknown): value is ActiveStrike {
  return (
    isRecord(value) &&
    [
      "occurred_at",
      "clan_tag",
      "clan_name",
      "reason",
      "expires_at",
      "source",
      "cwl_cycle",
    ].every((field) => isOptionalText(value[field])) &&
    (value.cwl_day == null || Number.isInteger(value.cwl_day))
  );
}

function isAccountSummary(value: unknown): value is AccountSummary {
  return (
    isRecord(value) &&
    typeof value.tag === "string" &&
    typeof value.name === "string" &&
    (value.declaration_misses === undefined ||
      isDeclarationMisses(value.declaration_misses)) &&
    (value.link_status === "linked" || value.link_status === "partial") &&
    (value.town_hall == null || Number.isInteger(value.town_hall)) &&
    isOptionalText(value.current_clan_tag) &&
    isOptionalText(value.current_clan_name) &&
    Number.isInteger(value.active_strikes) &&
    Number(value.active_strikes) >= 0 &&
    Array.isArray(value.active) &&
    value.active.every(isActiveStrike) &&
    value.active.length === value.active_strikes &&
    isRecord(value.streak) &&
    Number.isInteger(value.streak.wars_played) &&
    Number.isInteger(value.streak.next_milestone) &&
    Number.isInteger(value.streak.wars_remaining)
  );
}

function isMyStrikesResponse(value: unknown): value is MyStrikesResponse {
  return (
    isRecord(value) &&
    Array.isArray(value.accounts) &&
    value.accounts.every(isAccountSummary) &&
    Array.isArray(value.disputed_accounts) &&
    value.disputed_accounts.every(
      (account) =>
        isRecord(account) &&
        typeof account.tag === "string" &&
        account.link_status === "disputed",
    ) &&
    typeof value.links_partial === "boolean" &&
    isOptionalText(value.link_warning)
  );
}

function safeDate(value: string | null) {
  return value ? formatDateTime(value) : "Date unavailable";
}

export default function MyStrikesCard({
  userKey,
}: {
  /** Remount when the authenticated identity or session changes. */
  userKey: string;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (location.hash !== "#my-strikes-title") return;
    heading.current?.scrollIntoView({ block: "start", behavior: "auto" });
    heading.current?.focus({ preventScroll: true });
  }, [userKey]);
  const [result, setResult] = useState<MyStrikesResponse | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [retry, setRetry] = useState(0);
  const [showClearAccounts, setShowClearAccounts] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let current = true;
    setResult(null);
    setShowClearAccounts(false);
    setError("");
    setLoading(true);
    void api<unknown>("/me/strikes", "GET", undefined, {
      signal: controller.signal,
    })
      .then(
        (data) => {
          if (!current) return;
          if (isMyStrikesResponse(data)) setResult(data);
          else setError("Your strike status could not be checked. Try again.");
        },
        (failure: unknown) => {
          if (!current || controller.signal.aborted) return;
          setError(
            failure instanceof ApiError
              ? failure.message
              : "Your strike status could not be checked. Try again.",
          );
        },
      )
      .finally(() => {
        if (current) setLoading(false);
      });
    return () => {
      current = false;
      controller.abort();
    };
  }, [userKey, retry]);

  const struckAccounts = (result?.accounts || [])
    .filter(
      (account) =>
        account.active_strikes > 0 ||
        (account.declaration_misses?.count || 0) > 0,
    )
    .sort(
      (a, b) =>
        b.active_strikes - a.active_strikes || a.name.localeCompare(b.name),
    );
  const clearAccounts = (result?.accounts || []).filter(
    (account) =>
      account.active_strikes === 0 && !account.declaration_misses?.count,
  );
  const accountCard = (account: AccountSummary) => (
    <article className="my-strikes-account" key={account.tag}>
      <div className="my-strikes-account-heading">
        <div>
          <h3>{account.name}</h3>
          <p>
            {account.tag}
            {account.town_hall ? ` · TH${account.town_hall}` : ""}
            {account.current_clan_name ? ` · ${account.current_clan_name}` : ""}
          </p>
        </div>
        {account.link_status === "partial" && (
          <span className="my-strikes-status">Partially checked</span>
        )}
      </div>

      <div className="my-strikes-metrics">
        <div>
          <strong
            className={
              account.active_strikes === 0 ? "my-strikes-zero" : undefined
            }
          >
            {account.active_strikes}
          </strong>
          <span>
            active strike
            {account.active_strikes === 1 ? "" : "s"}
          </span>
        </div>
        <div>
          <strong>{account.streak.wars_played}</strong>
          <span>
            {countNoun(account.streak.wars_played, "war")} in a row ·{" "}
            {account.streak.wars_remaining} to next milestone
          </span>
        </div>
      </div>

      <DeclarationMisses data={account.declaration_misses} />
      <RemovedDeclarationMisses data={account.declaration_misses} />
      {account.active.length > 0 && (
        <ul className="my-strikes-ledger">
          {account.active.map((strike, index) => (
            <li key={`${strike.occurred_at || "unknown"}:${index}`}>
              <span>
                {strike.clan_name || strike.clan_tag || "Clan unavailable"}
                {strike.reason ? ` · ${cwlStrikeLabel(strike)}` : ""}
              </span>
              <span>
                {safeDate(strike.occurred_at)} · expires{" "}
                {safeDate(strike.expires_at)}
              </span>
            </li>
          ))}
        </ul>
      )}
      {account.active_strikes === 0 && account.active.length === 0 && (
        <p className="my-strikes-clear">No active strikes.</p>
      )}
    </article>
  );

  return (
    <section className="my-strikes-card" aria-labelledby="my-strikes-title">
      <div className="my-strikes-heading">
        <div>
          <h2 id="my-strikes-title" ref={heading} tabIndex={-1}>
            My strikes
          </h2>
        </div>
        {result && !error && (
          <span className="my-strikes-account-count">
            {result.accounts.length} linked account
            {result.accounts.length === 1 ? "" : "s"}
          </span>
        )}
      </div>

      {loading && <p role="status">Checking your linked accounts…</p>}
      {!loading && error && (
        <div className="my-strikes-error" role="alert">
          <p>{error}</p>
          <button type="button" onClick={() => setRetry((value) => value + 1)}>
            Retry My strikes
          </button>
        </div>
      )}

      {!loading && !error && result && (
        <>
          {result.links_partial && (
            <p className="my-strikes-warning" role="status">
              {result.link_warning ||
                "Some account links could not be verified. The totals may be incomplete."}
            </p>
          )}
          {result.disputed_accounts.length > 0 && (
            <p className="my-strikes-warning" role="status">
              {result.disputed_accounts.length} account link
              {result.disputed_accounts.length === 1 ? " is" : "s are"} under
              review. Strike details are hidden until ownership is confirmed.
            </p>
          )}
          {result.accounts.length === 0 &&
          result.disputed_accounts.length === 0 ? (
            <p className="my-strikes-empty">
              {result.links_partial
                ? "Account links could not be fully checked. Retry before treating this as an empty account list."
                : "No linked Clash accounts were found. Link an account in Discord to see its strike status."}
            </p>
          ) : (
            <div className="my-strikes-accounts">
              {struckAccounts.length === 0 && clearAccounts.length > 0 && (
                <p className="my-strikes-clear">No strikes.</p>
              )}
              {struckAccounts.map(accountCard)}
              {clearAccounts.length > 0 && (
                <div className="my-strikes-clear-disclosure">
                  <span>
                    {clearAccounts.length}{" "}
                    {countNoun(clearAccounts.length, "account")} with no strikes
                  </span>
                  <button
                    type="button"
                    aria-expanded={showClearAccounts}
                    onClick={() => setShowClearAccounts((value) => !value)}
                  >
                    {showClearAccounts ? "Hide" : "Show"}
                  </button>
                </div>
              )}
              {showClearAccounts && clearAccounts.map(accountCard)}
            </div>
          )}
          <div className="notice my-strikes-reminder-note" role="note">
            <ul className="my-strikes-reminders" aria-label="Strike rules">
              {strikeMemberReminders.map((reminder) => (
                <li key={reminder}>{reminder}</li>
              ))}
            </ul>
          </div>
        </>
      )}
    </section>
  );
}
