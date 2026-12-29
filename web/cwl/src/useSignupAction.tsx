import { useEffect, useRef, useState } from "react";
import { api, type Season } from "./api";
import ConfirmDialog from "./ConfirmDialog";
import { useDashboardPermission } from "./DashboardPermissions";
import {
  applySignupPlan,
  signupPlan,
  type SeasonState,
  type SignupAction,
} from "./seasonFlow";

export default function useSignupAction(
  season: Season | undefined,
  onChanged: () => Promise<void>,
  {
    requireMemberSeason = false,
    focusFallback,
  }: {
    requireMemberSeason?: boolean;
    focusFallback?: () => HTMLElement | null;
  } = {},
) {
  const allowed = useDashboardPermission("cwl_settings");
  const [state, setState] = useState<SeasonState | null>(null);
  const [review, setReview] = useState<{
    season: Season;
    state: SeasonState;
    action: SignupAction;
  } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [checkFailed, setCheckFailed] = useState(false);
  const [checkAttempt, setCheckAttempt] = useState(0);
  const submitting = useRef(false);
  const opener = useRef<HTMLElement | null>(null);
  const restoreFocus = useRef(false);
  const returnFocus = () =>
    opener.current?.isConnected && !opener.current.matches(":disabled")
      ? opener.current
      : (focusFallback?.() ?? null);
  useEffect(() => {
    if (!focusFallback || !restoreFocus.current || review || busy) return;
    const frame = requestAnimationFrame(() => {
      restoreFocus.current = false;
      const active = document.activeElement;
      if (
        active === document.body ||
        active === opener.current ||
        active === focusFallback()
      )
        returnFocus()?.focus({ preventScroll: true });
    });
    return () => cancelAnimationFrame(frame);
  }, [review, busy, focusFallback]);
  const generation = useRef(0);
  const noticeSeason = useRef(season?.id);
  const noticeSignup = useRef<{ id: number; open: boolean } | null>(null);
  function acceptState(value: SeasonState) {
    setState(value);
    const expected = noticeSignup.current;
    if (
      expected &&
      value.seasons.find((row) => row.id === expected.id)?.signup_open !==
        expected.open
    ) {
      setNotice("");
      noticeSignup.current = null;
    }
  }
  useEffect(() => {
    const expected = noticeSignup.current;
    if (
      expected &&
      (season?.id !== expected.id || season.signup_open !== expected.open)
    ) {
      setNotice("");
      noticeSignup.current = null;
    }
  }, [season?.id, season?.signup_open]);
  useEffect(() => {
    const id = ++generation.current;
    setState(null);
    setCheckFailed(false);
    setReview(null);
    setError("");
    if (noticeSeason.current !== season?.id) setNotice("");
    noticeSeason.current = season?.id;
    void api<SeasonState>("/seasons")
      .then((value) => {
        if (id === generation.current) acceptState(value);
      })
      .catch(() => {
        if (id === generation.current) setCheckFailed(true);
      });
    return () => {
      generation.current++;
    };
  }, [season?.id, season?.signup_open, checkAttempt]);
  async function begin(action: SignupAction, trigger?: HTMLElement) {
    if (
      !season ||
      !allowed ||
      busy ||
      submitting.current ||
      season.status === "archived"
    )
      return;
    if (focusFallback) restoreFocus.current = true;
    if (focusFallback)
      opener.current =
        trigger ??
        (document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null);
    submitting.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    const id = generation.current;
    try {
      const fresh = await api<SeasonState>("/seasons");
      if (id !== generation.current) return;
      setState(fresh);
      setCheckFailed(false);
      const selected = fresh.seasons.find((item) => item.id === season.id);
      if (!selected || selected.status === "archived")
        throw new Error("Season is unavailable or archived. Refresh the page.");
      if (
        requireMemberSeason &&
        fresh.member_season.season_id !== selected.id
      ) {
        await onChanged();
        throw new Error(
          "The member season changed. Review the current season before closing signups.",
        );
      }
      if (action === "fix" && fresh.member_season.season_id === selected.id) {
        setReview(null);
        await onChanged();
        setNotice("Already visible to members.");
        return;
      }
      setReview({ season: selected, state: fresh, action });
    } catch (cause) {
      if (id === generation.current)
        setError(
          cause instanceof Error ? cause.message : "Could not check season.",
        );
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }
  async function confirm() {
    if (!review || !allowed || submitting.current) return;
    submitting.current = true;
    setBusy(true);
    setError("");
    const captured = review;
    restoreFocus.current = true;
    setReview(null);
    try {
      if (requireMemberSeason) {
        const fresh = await api<SeasonState>("/seasons");
        if (fresh.member_season.season_id !== captured.season.id)
          throw new Error(
            "The member season changed. Review the current season before closing signups.",
          );
      }
      await applySignupPlan(captured.season, captured.state, captured.action);
      noticeSignup.current =
        captured.action === "fix" && captured.season.signup_open
          ? null
          : { id: captured.season.id, open: captured.action !== "close" };
      setNotice(
        captured.action === "fix" && captured.season.signup_open
          ? "Season shown to members."
          : `Signups ${captured.action === "close" ? "closed" : "opened"}.`,
      );
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "Could not change signups.",
      );
    } finally {
      // Includes 409 and partial success: read only, never retry either write.
      try {
        acceptState(await api<SeasonState>("/seasons"));
        await onChanged();
      } catch {
        setError(
          (current) =>
            `${current ? `${current} ` : ""}Could not refresh season status. Refresh before trying again.`,
        );
      }
      submitting.current = false;
      setBusy(false);
    }
  }
  const hiddenOpen =
    !!season?.signup_open &&
    !!state &&
    state.member_season.season_id !== season.id;
  return {
    busy,
    error,
    notice,
    hiddenOpen,
    visibilityCheck: checkFailed ? (
      <p className="muted" role="status">
        Could not check signup visibility ·{" "}
        <button
          disabled={busy}
          onClick={() => setCheckAttempt((value) => value + 1)}
        >
          Retry
        </button>
      </p>
    ) : null,
    begin,
    dialog: review ? (
      <ConfirmDialog
        returnFocus={focusFallback ? returnFocus : undefined}
        heading="Signup visibility"
        text={signupPlan(review.season, review.state, review.action).text}
        confirmLabel={
          signupPlan(review.season, review.state, review.action).label
        }
        onCancel={() => {
          restoreFocus.current = true;
          setReview(null);
        }}
        onConfirm={() => void confirm()}
        disabled={busy || !allowed}
      />
    ) : null,
  };
}
