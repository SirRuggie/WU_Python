import HelpButton from "./HelpButton";

export default function DeclarationHelp() {
  return (
    <HelpButton title="About readiness" className="declaration-help-panel">
      <h3>Ready</h3>
      <p>
        Ready: all rostered players are in the clan, and the clan has its 15 or
        30 players. Checked in the last 5 minutes.
      </p>
    </HelpButton>
  );
}
