import "./MainBonusRules.css";

type Props = { minimumAttacks?: number | null; headingLevel?: 3 | 4 };

export default function MainBonusRules({
  minimumAttacks,
  headingLevel = 4,
}: Props) {
  const Heading = headingLevel === 3 ? "h3" : "h4";
  const minimum =
    Number.isInteger(minimumAttacks) &&
    minimumAttacks !== null &&
    minimumAttacks !== undefined &&
    minimumAttacks >= 0 &&
    minimumAttacks <= 7
      ? minimumAttacks
      : null;
  const fullSeason = minimum === 7;
  const attacks = fullSeason
    ? "Attack in all 7 wars."
    : minimum === null
      ? "Use all your attacks. Make the clan's minimum number of attacks."
      : minimum === 0
        ? "Use all your attacks."
        : `Use all your attacks. Make ${minimum} ${minimum === 1 ? "attack" : "attacks"} or more.`;
  return (
    <div className="main-bonus-rules">
      <Heading>1. Follow these rules to get any bonus</Heading>
      <ul>
        <li>{attacks}</li>
        <li>
          Attack a base near your number on the war map. The limit is 3 numbers
          up or down.
        </li>
        <li>Example: You are #8. You can attack #5 to #11.</li>
      </ul>
      <p>
        {fullSeason
          ? "You get no bonus if you miss an attack, if you are not in one of the wars, or if you attack outside the limit."
          : "You get no bonus if you miss an attack or if you attack outside the limit."}
      </p>
      {!fullSeason && (
        <p>If you are not in a war, it is not a missed attack.</p>
      )}
      <Heading>2. The Top 3 players get a bonus</Heading>
      <ul>
        <li>The players with the most stars win.</li>
        <li>If the stars are the same, the higher total destruction % wins.</li>
        <li>
          If the % is also the same, all of these players get a bonus. If there
          are not enough bonuses, a random draw selects the winners.
        </li>
      </ul>
      <Heading>3. A random draw gives the other bonuses</Heading>
      <ul>
        <li>All other players who followed the rules are in the draw.</li>
        <li>
          The number of bonuses depends on the league and on how many wars we
          win.
        </li>
        <li>If there are enough bonuses for everyone, there is no draw.</li>
        <li>
          If you win the draw, your chance is 80% lower in the next 2 CWL draws.
          Then it is normal again.
        </li>
        <li>You can still win a Top 3 bonus in those CWLs.</li>
        <li>
          Example: You win the draw in January. Your chance is 80% lower in
          February and March. It is normal in April.
        </li>
      </ul>
      <Heading>4. More information</Heading>
      <ul>
        <li>You can win a bonus in every CWL.</li>
        <li>If you have 2 or more accounts, each account counts separately.</li>
        <li>We post the results in your clan's Discord chat.</li>
        <li>
          Leaders can remove a player who harms the clan or ignores the war plan
          many times.
        </li>
      </ul>
    </div>
  );
}
