export type AssignmentAttempt = {
  seasonId: string;
  tags: string[];
  destination: string | null;
  rejected?: boolean;
  reason?: string;
  pending: boolean;
  settled: Promise<void>;
  settle: () => void;
};

export function beginAssignmentAttempt(
  seasonId: string,
  tags: string[],
  destination: string | null,
): AssignmentAttempt {
  let resolve!: () => void;
  const settled = new Promise<void>((done) => {
    resolve = done;
  });
  const attempt: AssignmentAttempt = {
    seasonId,
    tags,
    destination,
    pending: true,
    settled,
    settle: () => {
      attempt.pending = false;
      resolve();
    },
  };
  return attempt;
}
