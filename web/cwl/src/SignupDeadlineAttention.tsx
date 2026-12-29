import type { MouseEvent } from "react";
import AttentionSummary from "./AttentionSummary";
import useSignupAction from "./useSignupAction";
import useSignupDeadline from "./useSignupDeadline";
import type { Season } from "./api";

export default function SignupDeadlineAttention({
  season,
  onChanged,
  focusFallback,
}: {
  season: Season;
  focusFallback?: () => HTMLElement | null;
  onChanged: () => Promise<void>;
}) {
  const passedDeadline = useSignupDeadline(season);
  const signup = useSignupAction(season, onChanged, {
    requireMemberSeason: true,
    focusFallback,
  });
  return (
    <>
      {passedDeadline && (
        <AttentionSummary
          items={[
            {
              title: "Signup deadline passed",
              detail: passedDeadline,
              action: {
                label: "Close signups",
                disabled: signup.busy,
                onClick: (event?: MouseEvent<HTMLButtonElement>) =>
                  void signup.begin("close", event?.currentTarget),
              },
            },
          ]}
        />
      )}
      {passedDeadline && signup.visibilityCheck}
      {signup.error && <p role="alert">{signup.error}</p>}
      {signup.notice && <p role="status">{signup.notice}</p>}
      {signup.dialog}
    </>
  );
}
