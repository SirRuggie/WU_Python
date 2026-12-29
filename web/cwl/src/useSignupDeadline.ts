import { useEffect, useState } from "react";
import type { Season } from "./api";
import { formatDateTime } from "./format";

export function passedSignupDeadline(season: Season | undefined, now: number) {
  if (
    !season?.signup_open ||
    season.status === "archived" ||
    !season.signup_deadline
  )
    return null;
  const deadline = new Date(season.signup_deadline).getTime();
  return Number.isFinite(deadline) && deadline < now ? deadline : null;
}

/** Wake at the deadline and reformat periodically if the viewer changes zones. */
export default function useSignupDeadline(season: Season | undefined) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (
      !season?.signup_open ||
      season.status === "archived" ||
      !season.signup_deadline ||
      !Number.isFinite(new Date(season.signup_deadline).getTime())
    )
      return;
    let timer: ReturnType<typeof setTimeout>;
    const tick = () => {
      const current = Date.now();
      setNow(current);
      const deadline = season?.signup_deadline
        ? new Date(season.signup_deadline).getTime()
        : NaN;
      const wait =
        Number.isFinite(deadline) && deadline >= current
          ? Math.min(60_000, deadline - current + 1)
          : 60_000;
      timer = setTimeout(tick, wait);
    };
    tick();
    return () => clearTimeout(timer);
  }, [
    season?.id,
    season?.signup_open,
    season?.status,
    season?.signup_deadline,
  ]);
  const deadline = passedSignupDeadline(season, now);
  return deadline === null ? null : formatDateTime(deadline);
}
