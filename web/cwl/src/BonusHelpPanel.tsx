import HelpButton from "./HelpButton";
import { LAZY_RULE_SHORT } from "./lazyRule";

export default function BonusHelpPanel() {
  return (
    <HelpButton title="How bonuses work" className="bonus-help-panel">
      <h3>Bonus count</h3>
      <p>It comes from the CWL league, plus 1 for each war win.</p>
      <h3>Main CWL bonuses</h3>
      <p>From January 2027.</p>
      <h4>Who can get a bonus</h4>
      <ul>
        <li>Use every attack you get. A day on the bench is not a miss.</li>
        <li>
          Attack only within 3 spots of your own spot on that war's map.
          Example: #8 can attack #5 to #11.
        </li>
        <li>Make at least the clan's minimum number of attacks.</li>
      </ul>
      <p>Miss one rule and you get no bonus this CWL.</p>
      <h4>Top 3</h4>
      <p>
        The 3 eligible players with the most stars get a bonus. Destruction %
        breaks a tie. A random draw breaks a full tie.
      </p>
      <h4>Random draw</h4>
      <p>
        All other eligible players go into a random draw for the bonuses that
        are left.
      </p>
      <p>
        If you win the draw, you sit out the draw for the next 2 CWLs. You can
        still get a Top 3 spot.
      </p>
      <p>Example: win in January, sit out February and March, back in April.</p>
      <p>Results are posted in your clan's Discord chat.</p>
      <p>
        Leaders can remove a player from bonuses for sabotage, ignoring war
        plans again and again, or behavior that hurts the clan.
      </p>
      <h3>Who qualifies for Lazy</h3>
      <p>{LAZY_RULE_SHORT}. One bonus per account each month.</p>
      <h3>Infractions (Lazy)</h3>
      <p>
        Missed sync, Lingering or Left family removes the account this month. A
        staff reason can put it back.
      </p>
      <h3>Sit-out after a win (Lazy)</h3>
      <p>
        A winner sits out for a set number of months. Each clan sets its number
        in Settings. Default 3. Example: October win, 3 months → can win again
        in February. FWA Rep accounts do not sit out.
      </p>
      <h3>Draw (Lazy)</h3>
      <p>
        Winners are drawn at random. FWA Rep accounts (1 per member, selected in
        Settings) have 2× the chance in Lazy.
      </p>
    </HelpButton>
  );
}
