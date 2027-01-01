export function cwlDialogReturnTarget(opener: HTMLElement | null) {
  if (
    opener?.isConnected &&
    !opener.matches(":disabled, [aria-disabled='true']") &&
    !opener.closest("[hidden], [inert], [aria-hidden='true']")
  ) {
    return opener;
  }
  const heading = document.querySelector<HTMLElement>("#dashboard-main h1");
  if (heading && !heading.hasAttribute("tabindex")) heading.tabIndex = -1;
  return heading;
}
