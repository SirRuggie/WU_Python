import type { HomeSnapshot } from "../api";
import { formatDate } from "../format";

export default function HomeSnapshotStatus({
  snapshot,
}: {
  snapshot?: HomeSnapshot | null;
}) {
  if (snapshot?.status === "saved")
    return (
      <p className="muted">
        Home snapshot saved {formatDate(snapshot.saved_at)}
      </p>
    );
  if (snapshot?.status === "failed")
    return <p className="muted">Home snapshot failed</p>;
  return null;
}
