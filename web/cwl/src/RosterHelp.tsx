import HelpButton from "./HelpButton";

export default function RosterHelp() {
  return (
    <HelpButton title="How Auto-place works">
      <h3>Auto-place</h3>
      <p>
        Use Auto-place beside Needs attention when accounts are unplaced.
        Unplaced and no weight filters are in Filters.
      </p>
      <p>
        Auto-place puts unassigned accounts in a hosting clan. It does not move
        assigned accounts.
      </p>
      <p>Assign locks an account.</p>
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
        Existing placements help keep a member’s accounts together. Unranked
        priority can place fitting accounts in another clan. Locked accounts
        anchor the member’s group.
      </p>
      <p>Clan size and weight rules are hard limits.</p>
      <p>
        If the accounts do not fit, Auto-place uses as few clans as possible.
        The preview marks each split account.
      </p>
      <h3>Order</h3>
      <ol>
        <li>Leaders go to their own clan.</li>
        <li>Locked and assigned accounts stay.</li>
        <li>Unranked clans, one at a time, highest weights first.</li>
        <li>Clans with a weight range.</li>
        <li>Clans with Any weight.</li>
      </ol>
      <p>An unranked clan with no minimum fills by weight only.</p>
      <p>A member's accounts go together when their weights fit the clan.</p>
      <p>
        Weight ranges are hard limits. Lower the minimum if an unranked clan has
        open places.
      </p>
      <p>
        Main: accounts with no weight go in last, highest Town Hall first, only
        in clans with no weight range. Lazy: other accounts with no weight stay
        unplaced.
      </p>
      <h3>Balance</h3>
      <p>
        Balance moves only the accounts you select. It does not keep a member's
        accounts together.
      </p>
    </HelpButton>
  );
}
