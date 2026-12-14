import RefreshControl, { useRefreshTime } from "./RefreshControl";
import HelpButton from "./HelpButton";
import LoadError, { splitReference } from "./LoadError";
import CwlPageHeader from "./CwlPageHeader";
import FilterChips from "./FilterChips";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import { defaultTownHall, type BankBase } from "./baseBank";
import BaseBankCard from "./BaseBankCard";
import useSwipeNavigation, { type SwipeDirection } from "./useSwipeNavigation";
import { loadAccountDisplay } from "./accountDisplay";
import ServerJoinNotice, {
  BASE_BANK_JOIN_TEXT,
  isJoinRequiredError,
} from "./ServerJoinNotice";
import "./BaseBank.css";

export default function BaseBank({
  townHalls,
}: {
  townHalls?: (number | null)[] | null;
}) {
  const [bases, setBases] = useState<BankBase[]>();
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [joinRequired, setJoinRequired] = useState(false);
  const [chosen, setChosen] = useState<number | null>(null);
  const [motion, setMotion] = useState<{
    level: number;
    direction: SwipeDirection;
  } | null>(null);
  const accessLost = useRef(false);
  const denied = useCallback(() => {
    accessLost.current = true;
    setBases(undefined);
    setError("Sign in again to view Base bank.");
  }, []);
  const [linkedHalls, setLinkedHalls] = useState<(number | null)[] | null>(
    null,
  );
  useEffect(() => {
    if (townHalls !== undefined) return;
    let active = true;
    void loadAccountDisplay(
      () => {},
      () => active,
    )
      .then((snapshot) => {
        if (active) setLinkedHalls(snapshot.accounts.map((a) => a.town_hall));
      })
      .catch((err) => {
        if (
          active &&
          err instanceof ApiError &&
          [401, 403].includes(err.status)
        )
          denied();
      });
    return () => {
      active = false;
    };
  }, [townHalls, denied]);
  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    accessLost.current = false;
    setBases(undefined);
    setError("");
    void api<{ bases: BankBase[] }>("/bases", "GET", undefined, {
      signal: controller.signal,
    })
      .then((result) => {
        if (!Array.isArray(result.bases)) throw new Error("Invalid base list");
        if (active && !accessLost.current) setBases(result.bases);
      })
      .catch((err) => {
        if (!active || controller.signal.aborted || accessLost.current) return;
        if (isJoinRequiredError(err, BASE_BANK_JOIN_TEXT))
          setJoinRequired(true);
        else if (err instanceof ApiError && [401, 403].includes(err.status))
          denied();
        else {
          const { reference } = splitReference(
            err instanceof Error ? err.message : "",
          );
          setError(
            `Could not load Base bank.${reference ? ` Reference: ${reference}` : ""}`,
          );
        }
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [retry, denied]);
  const updatedAt = useRefreshTime(
    bases === undefined && !error && !joinRequired,
    bases !== undefined,
    error,
  );
  const levels = [...new Set(bases?.map((b) => b.town_hall))].sort(
    (a, b) => b - a,
  );
  const selected =
    chosen !== null && levels.includes(chosen)
      ? chosen
      : defaultTownHall(
          bases || [],
          townHalls === undefined ? linkedHalls : townHalls,
        );
  const swipe = useSwipeNavigation({
    enabled: !!bases?.length && levels.length > 1 && !error && !joinRequired,
    onSwipe: (direction) => {
      const index = levels.indexOf(selected!);
      const next = levels[index + (direction === "next" ? 1 : -1)];
      if (index < 0 || next === undefined) return;
      setMotion({ level: next, direction });
      setChosen(next);
    },
  });
  useEffect(() => {
    document
      .querySelector<HTMLButtonElement>(
        `.base-bank-levels button[aria-pressed="true"]`,
      )
      ?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [selected]);
  return (
    <section className="base-bank" aria-labelledby="base-bank-heading">
      <CwlPageHeader
        help={
          <HelpButton title="About Base bank">
            <p>
              <strong>Town Hall</strong> Select your Town Hall level.
            </p>
            <p>
              <strong>Base</strong> Review the available FWA base images.
            </p>
            <p>
              <strong>Copy</strong> Copy the base link for the layout you want
              to use.
            </p>
          </HelpButton>
        }
        title={<h1 id="base-bank-heading">Base bank</h1>}
        description="Select your Town Hall. Then copy a FWA base."
      >
        <RefreshControl
          updatedAt={updatedAt}
          busy={bases === undefined && !error && !joinRequired}
          disabled={joinRequired}
          onRefresh={() => setRetry((value) => value + 1)}
          showRefresh={!error && !joinRequired}
        />
      </CwlPageHeader>
      {joinRequired ? (
        <ServerJoinNotice text={BASE_BANK_JOIN_TEXT} />
      ) : error ? (
        <LoadError message={error} onRetry={() => setRetry((n) => n + 1)} />
      ) : !bases ? (
        <p role="status">Loading bases…</p>
      ) : !bases.length ? (
        <p>No bases are available yet. Try again later.</p>
      ) : (
        <>
          <FilterChips<number>
            className="base-bank-levels filter-chips--flow"
            label="Town Hall level"
            options={levels.map((th) => {
              return {
                value: th,
                label: <>{th}</>,
                ariaLabel: `Town Hall ${th}`,
              };
            })}
            value={selected}
            onChange={(th) => {
              setMotion(null);
              setChosen(th);
            }}
            variant="pill"
            role="group"
            revealSelection
          />
          <div className="base-bank-swipe swipe-nav-area" {...swipe}>
            <div
              key={selected}
              className={`base-bank-grid${motion?.level === selected ? ` base-bank-enter-${motion.direction}` : ""}`}
              onAnimationEnd={(event) => {
                if (event.target === event.currentTarget) setMotion(null);
              }}
            >
              {bases
                .filter((b) => b.town_hall === selected)
                .sort(
                  (a, b) =>
                    Number(a.variant !== "merged") -
                    Number(b.variant !== "merged"),
                )
                .map((base) => (
                  <BaseBankCard key={base.key} base={base} onDenied={denied} />
                ))}
            </div>
          </div>
        </>
      )}
    </section>
  );
}
