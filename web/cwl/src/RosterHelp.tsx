import HelpButton from "./HelpButton";

export default function RosterHelp() {
  return (
    <HelpButton title="How Auto-place works">
      <h3>Auto-place</h3>
      <p>
        Auto-place puts unassigned accounts in a hosting clan. It does not move
        assigned accounts.
      </p>
      <p>Locked accounts do not move. Assign locks an account.</p>
      <p>
        An account that is Leader or Co-leader of a hosting clan goes to that
        clan. It ignores the weight range. If the clan is full, it stays
        unassigned.
      </p>
      <p>Leader roles update every 2 minutes.</p>
      <h3>One member, many accounts</h3>
      <p>
        Auto-place keeps a member's accounts in the same clan when it can. Main
        and Lazy stay separate.
      </p>
      <p>
        If the member already has accounts in a clan, new accounts go there.
        Unranked clans come first. Locked accounts decide the clan first.
      </p>
      <p>Clan size and weight rules come first.</p>
      <p>
        If the accounts do not fit, Auto-place uses as few clans as possible.
        The preview marks each split account.
      </p>
      <h3>Order</h3>
      <p>
        Unranked clans fill first, one at a time. The highest weights go in
        first.
      </p>
      <p>
        Then clans with a weight range fill. Clans with Any weight fill last.
      </p>
      <p>A member's accounts go together when their weights fit the clan.</p>
      <p>
        Weight ranges are hard limits. Lower the minimum if an unranked clan has
        open places.
      </p>
      <p>Other accounts with no weight stay unplaced.</p>
      <h3>Balance</h3>
      <p>
        Balance moves only the accounts you select. It does not keep a member's
        accounts together.
      </p>
    </HelpButton>
  );
}
