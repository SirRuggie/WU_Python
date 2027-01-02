"""Read-only staff status words; never changes capture or eligibility data."""
from dataclasses import dataclass
import json
import re


def ended_group_clans(db, season_id: int, cycle: str | None) -> frozenset:
    """Clans whose saved league group has finished; only these prove a no-show."""
    if not cycle:
        return frozenset()
    return frozenset(
        row["clan_tag"] for row in db.execute(
            "SELECT clan_tag,state FROM participation_group_observations "
            "WHERE season_id=? AND cycle=?",
            (season_id, cycle),
        )
        if str(row["state"]).upper().replace("_", "") == "ENDED"
    )


def saved_war_members(war):
    """Parse the captured side without upgrading malformed evidence to a bench."""
    try:
        members = json.loads(war['attacks_json'])
    except (ValueError, TypeError, KeyError, IndexError):
        return None
    if not isinstance(members, dict):
        return None
    for tag, member in members.items():
        if (not isinstance(tag, str) or not re.fullmatch(r'#[0289PYLQGRJCUV]{3,15}', tag)
                or not isinstance(member, dict)):
            return None
        attacks, stars = member.get('attacks'), member.get('stars')
        if attacks is None and stars is None:
            continue
        if (type(attacks) is not int or attacks not in (0, 1)
                or type(stars) is not int or not 0 <= stars <= attacks * 3):
            return None
    return members


def saved_final_group_wars(group, wars, clan_tag, *, group_removed=False, score_evidence=None):
    """Prove one complete ended side in every saved round.

    A removed group without a saved end needs the full seven-round schedule.
    Callers supply that exception only after an official missing-group reply.
    """
    if group is None:
        return frozenset()
    ended = str(group['state']).upper() == 'ENDED'
    if not ended and (not group_removed
                      or str(group['state']).upper() not in {'PREPARATION', 'WAR', 'INWAR'}):
        return frozenset()
    try:
        rounds = json.loads(group['war_tags_json'])
    except (ValueError, TypeError, KeyError):
        return frozenset()
    if (not isinstance(rounds, list) or not 1 <= len(rounds) <= 7
            or (not ended and len(rounds) != 7)):
        return frozenset()
    own_tags = set()
    for tags in rounds:
        if (not isinstance(tags, list) or not 1 <= len(tags) <= 4
                or any(not isinstance(tag, str) or not re.fullmatch(r'#[0289PYLQGRJCUV]{3,15}', tag)
                       for tag in tags)
                or len(set(tags)) != len(tags)):
            return frozenset()
        matches = [wars[(tag, clan_tag)] for tag in tags if (tag, clan_tag) in wars]
        if len(matches) != 1:
            return frozenset()
        war = matches[0]
        if not war['ended'] or str(war['state']).upper() != 'ENDED' or war['war_tag'] in own_tags:
            return frozenset()
        members = saved_war_members(war)
        if not members or any(member.get('attacks') is None for member in members.values()):
            return frozenset()
        if not ended:
            from utils.cwl_bonus_allowance import final_war
            try:
                encoded = (score_evidence or {})[war['war_tag']]
                score = json.loads(encoded) if isinstance(encoded, str) else encoded
                sides = score['sides']
                if not isinstance(sides, list) or len(sides) != 2:
                    return frozenset()
                normalized = final_war({'state': 'ENDED', 'team_size': score['team_size'],
                                        'clan': sides[0], 'opponent': sides[1]})
                if (normalized is None or clan_tag not in {side['tag'] for side in normalized['sides']}
                        or len(members) != normalized['team_size']):
                    return frozenset()
            except (KeyError, TypeError, ValueError):
                return frozenset()
        own_tags.add(war['war_tag'])
    return frozenset(own_tags)


def saved_removed_group_wars(db, season_id, cycle, clan_tag, *, pool=None, score_evidence=None):
    """Revalidate the persisted group-404 proof against a current assignment."""
    from utils.cwl_working_roster import account_token, working_accounts

    group = db.execute(
        'SELECT * FROM participation_group_observations '
        'WHERE season_id=? AND cycle=? AND clan_tag=?',
        (season_id, cycle, clan_tag),
    ).fetchone()
    if group is None or group['season'] != cycle:
        return frozenset()
    identities = working_accounts(db, season_id)
    sources = db.execute(
        "SELECT tag,roster_token FROM participation_source_results "
        "WHERE season_id=? AND cycle=? AND complete=1 AND warning='Final results saved'",
        (season_id, cycle),
    ).fetchall()
    current_marker = any(
        source['tag'] in identities
        and identities[source['tag']]['assigned_clan_tag'] == clan_tag
        and (pool is None or identities[source['tag']]['pool'] == pool)
        and source['roster_token'] == account_token(identities[source['tag']])
        for source in sources
    )
    if not current_marker:
        return frozenset()
    wars = {(row['war_tag'], clan_tag): row for row in db.execute(
        'SELECT * FROM participation_war_observations '
        'WHERE season_id=? AND cycle=? AND clan_tag=?',
        (season_id, cycle, clan_tag),
    )}
    if score_evidence is None:
        try:
            rounds = json.loads(group['war_tags_json'])
            if (not isinstance(rounds, list) or not 1 <= len(rounds) <= 7
                    or any(not isinstance(tags, list) or not 1 <= len(tags) <= 4 for tags in rounds)):
                return frozenset()
            tags = sorted({tag for tags in rounds for tag in tags})
            if not tags or any(not isinstance(tag, str) or not re.fullmatch(
                    r'#[0289PYLQGRJCUV]{3,15}', tag) for tag in tags):
                return frozenset()
        except (ValueError, TypeError):
            return frozenset()
        marks = ','.join('?' for _ in tags)
        score_evidence = {row['war_tag']: row['evidence_json'] for row in db.execute(
            'SELECT war_tag,evidence_json FROM bonus_allowance_wars '
            f'WHERE season_id=? AND cycle=? AND war_tag IN ({marks})',
            (season_id, cycle, *tags))}
    return saved_final_group_wars(group, wars, clan_tag, group_removed=True,
                                  score_evidence=score_evidence)


@dataclass(frozen=True)
class ParticipationEvidence:
    group_state: str | None = None
    group_current: bool = False
    active_wars_current: bool = False
    finalized_wars_usable: bool = False
    round_number: int | None = None
    failure_reason: str | None = None
    last_check_failed: bool = False
    final_results_saved: bool = False


def effective_participation_status(stored_status, *, complete, has_results, evidence, sync_status=None,
                                   did_not_join=False):
    """Interpret existing evidence for display only.

    Callers must retain stored_status/complete for bonus and export decisions.
    Unknown evidence never establishes a successful check. The read adapter
    supplies freshness and confirmed-failure facts from the existing snapshot.
    """
    stored_status = stored_status or 'never'
    def result(code, label, *, warning=None, failed=False):
        status = {'code': code, 'label': label, 'warning': warning,
                  'failed_clan': failed, 'round': evidence.round_number}
        if (evidence.last_check_failed and not evidence.failure_reason
                and stored_status not in ('never', 'missing', 'unassigned', 'waiting', 'historical', 'season_mismatch')
                and sync_status != 'season_mismatch'):
            status['last_check_failed'] = True
        return status

    if sync_status == 'season_mismatch' or stored_status == 'season_mismatch':
        return result('season_mismatch', 'CWL month mismatch',
                      warning='The CWL month from Clash does not match this month.')
    if stored_status == 'waiting':
        return result('waiting', 'CWL has not started')
    if stored_status == 'historical':
        return result('historical', 'Saved history')
    if stored_status in ('never', 'missing', 'unassigned'):
        return result(stored_status, 'No assigned clan' if stored_status == 'unassigned' else 'Not checked')
    if did_not_join:
        # A final result for a finished CWL, never an incomplete one.
        return result('did_not_join', 'Did not join')
    if (stored_status in ('complete', 'stale') and complete and evidence.final_results_saved
            and not evidence.failure_reason):
        return result('complete', 'Final results saved')
    if evidence.failure_reason:
        return result('stale' if has_results else 'unavailable', 'Last saved results' if has_results else 'Results unavailable',
                      warning='This clan could not refresh. Showing its last saved results.' if has_results
                      else 'This clan could not refresh. No saved results are available.', failed=True)
    if stored_status in ('unassigned', 'no_data', 'never', 'missing', 'unavailable'):
        labels = {'unassigned': 'No assigned clan', 'no_data': 'No CWL results',
                  'never': 'Not checked', 'missing': 'Not checked',
                  'unavailable': 'Results unavailable'}
        return result(stored_status, labels[stored_status])
    current = (evidence.group_current and evidence.active_wars_current
               and evidence.finalized_wars_usable)
    if current and evidence.group_state == 'PREPARATION':
        return result('preparation', 'CWL preparation')
    if current and evidence.group_state in ('WAR', 'INWAR'):
        return result('in_progress', 'CWL in progress')
    if current and evidence.group_state == 'ENDED':
        return (result('complete', 'Complete') if complete else
                result('incomplete', 'Incomplete', warning='Finished CWL results are incomplete.'))
    return result('not_recent', 'Results need a check',
                  warning='These results have not been checked recently.')
