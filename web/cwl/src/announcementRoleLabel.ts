type RoleLookup = {
  items: readonly { id: string; name: string }[];
  loading: boolean;
  error: string;
};

/** Keep the saved role's name consistent in the card and both send reviews. */
export function announcementRoleLabel(id: string, roles: RoleLookup): string {
  const role = roles.items.find((item) => item.id === id);
  if (role) return role.name;
  if (roles.loading) return "Checking role…";
  if (roles.error) return "Role name unavailable";
  return "Deleted role";
}
