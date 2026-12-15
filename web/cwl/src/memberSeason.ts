import type { Season } from "./api";

/** Shared member signup availability; a published/closed season is never open. */
export function memberSignupsOpen(season: Season | undefined): boolean {
  return !!season?.signup_open && season.status === "draft";
}

/** Saved official group state marks the member season as ended. */
export function cwlEnded(season: Season | undefined): boolean {
  return season?.cwl_ended === true;
}
