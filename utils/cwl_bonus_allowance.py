"""CWL allowance rules and durable evidence owner. See docs/cwl-bonus-allowance.md."""
import json
import math
import re

from utils.cwl_map_spots import cwl_map_spots

RULES_VERSION = '2026-05-v1'
SCHEMA = '''
CREATE TABLE IF NOT EXISTS bonus_allowance_leagues (
 season_id INTEGER NOT NULL REFERENCES seasons(id), cycle TEXT NOT NULL,
 clan_tag TEXT NOT NULL, league TEXT NOT NULL, captured_at TEXT NOT NULL,
 PRIMARY KEY(season_id,cycle,clan_tag)
);
CREATE TABLE IF NOT EXISTS bonus_allowance_wars (
 season_id INTEGER NOT NULL REFERENCES seasons(id), cycle TEXT NOT NULL,
 war_tag TEXT NOT NULL, evidence_json TEXT NOT NULL,
 PRIMARY KEY(season_id,cycle,war_tag)
);
CREATE TABLE IF NOT EXISTS bonus_main_war_details (
 season_id INTEGER NOT NULL REFERENCES seasons(id), cycle TEXT NOT NULL,
 war_tag TEXT NOT NULL, evidence_json TEXT NOT NULL,
 PRIMARY KEY(season_id,cycle,war_tag)
);
'''


def base_allowance(league, size, cycle):
    # Older seasons used different formats/rewards. Never apply today's table to them.
    if not isinstance(cycle, str) or not re.fullmatch(r'20\d\d-(?:0[1-9]|1[0-2])', cycle) or cycle < '2026-05':
        return None
    if not isinstance(league, str):
        return None
    match = re.fullmatch(r'(Bronze|Silver|Gold|Crystal|Master|Champion|Titan) League (I|II|III)', league or '')
    tier = match[1] if match else 'Legend' if league == 'Legend League' else None
    base = {'Bronze': 1, 'Silver': 1, 'Gold': 2, 'Crystal': 2, 'Master': 3,
            'Champion': 4, 'Titan': 5, 'Legend': 6}.get(tier)
    if base is None or type(size) is not int or size not in (15, 30):
        return None
    if size == 30:
        return base * 2 if base <= 3 else None
    return base


def final_war(war):
    """Retain only validated final clan scores; player attack sums are not war scores."""
    if not isinstance(war, dict) or war.get('state') not in ('ENDED', 'warEnded'):
        return None
    size = war.get('team_size')
    if type(size) is not int or size not in (15, 30):
        return None
    sides = []
    for key in ('clan', 'opponent'):
        side = war.get(key, {})
        if not isinstance(side, dict):
            return None
        tag, stars, destruction = side.get('tag'), side.get('stars'), side.get('destruction')
        if not isinstance(tag, str) or not re.fullmatch(r'#[0289PYLQGRJCUV]+', tag):
            return None
        if type(stars) is not int or not 0 <= stars <= 3 * size:
            return None
        if type(destruction) not in (int, float) or not math.isfinite(destruction) or not 0 <= destruction <= 100:
            return None
        sides.append({'tag': tag, 'stars': stars, 'destruction': destruction})
    if sides[0]['tag'] == sides[1]['tag']:
        return None
    return {'team_size': size, 'sides': sides}


def final_war_details(war):
    """Normalize final lineups for Main rules; unknown attack fields stay unknown.

    This also accepts injected provider fixtures. Defender positions are always
    resolved from the other lineup, never trusted from an attack's cached value.
    The read-only December preview can use incomplete results to explain checks.
    Only a complete result is suitable for durable capture.
    """
    if not isinstance(war, dict) or war.get('state') not in ('ENDED', 'warEnded'):
        return None
    size = war.get('team_size')
    if type(size) is not int or size not in (15, 30):
        return None
    result = {'state': 'ENDED', 'team_size': size, 'complete': True}
    for key in ('clan', 'opponent'):
        side = war.get(key)
        if (not isinstance(side, dict) or not _valid_tag(side.get('tag'))
                or not isinstance(side.get('members'), list)):
            return None
        spots = cwl_map_spots(side['members'], size)
        members = []
        for member in side['members']:
            if not isinstance(member, dict) or not _valid_tag(member.get('tag')):
                return None
            position = spots.get(member['tag'])
            attacks = member.get('attacks')
            normalized = None
            if isinstance(attacks, list):
                normalized = []
                for attack in attacks:
                    if not isinstance(attack, dict):
                        return None
                    stars = attack.get('stars')
                    if type(stars) is not int or not 0 <= stars <= 3:
                        stars = None
                    destruction = attack.get('destruction_percentage')
                    if (type(destruction) not in (int, float)
                            or not math.isfinite(destruction)
                            or not 0 <= destruction <= 100):
                        destruction = None
                    defender = attack.get('defender_tag')
                    normalized.append({'stars': stars,
                                       'destruction_percentage': destruction,
                                       'defender_tag': defender if _valid_tag(defender) else None})
            members.append({'tag': member['tag'], 'name': member.get('name'),
                            'map_position': position, 'attacks': normalized})
        tags = [member['tag'] for member in members]
        if len(tags) != len(set(tags)):
            return None
        # A partial lineup cannot establish the rank or prove a missing player
        # was benched. Equal raw positions are ordered by the canonical tag.
        if not spots:
            result['complete'] = False
        result[key] = {'tag': side['tag'], 'name': side.get('name'), 'members': members}
    if result['clan']['tag'] == result['opponent']['tag']:
        return None
    if {member['tag'] for member in result['clan']['members']} & {
            member['tag'] for member in result['opponent']['members']}:
        return None
    for key, opposite in (('clan', 'opponent'), ('opponent', 'clan')):
        positions = {member['tag']: member['map_position'] for member in result[opposite]['members']}
        for member in result[key]['members']:
            if member['attacks'] is None:
                result['complete'] = False
                continue
            for attack in member['attacks']:
                attack['defender_map_position'] = positions.get(attack['defender_tag'])
                if any(value is None for value in attack.values()):
                    result['complete'] = False
    return result


def _valid_tag(value):
    return isinstance(value, str) and re.fullmatch(r'#[0289PYLQGRJCUV]{3,15}', value) is not None


def _evidence_clan_tags(value):
    if not isinstance(value, dict):
        return set()
    sides = value.get('sides')
    sides = (sides if isinstance(sides, list) else []) + [value.get('clan'), value.get('opponent')]
    return {side['tag'] for side in sides
            if isinstance(side, dict) and isinstance(side.get('tag'), str)}


class AllowanceStore:
    def __init__(self, db, sid, cycle):
        self.db, self.sid, self.cycle = db, sid, cycle

    def saved_leagues(self):
        """Read only season/cycle-bound league evidence; never a current profile."""
        return {row['clan_tag']: row['league'] for row in self.db.execute(
            'SELECT clan_tag,league FROM bonus_allowance_leagues WHERE season_id=? AND cycle=?',
            (self.sid, self.cycle))}

    def capture_league(self, clan_tag, league, stamp):
        if base_allowance(league, 15, self.cycle) is not None:
            self.db.execute('INSERT OR IGNORE INTO bonus_allowance_leagues VALUES (?,?,?,?,?)',
                            (self.sid, self.cycle, clan_tag, league, stamp))

    def capture_war(self, war_tag, war, *, main_hosts=None):
        self.capture_war_details(war_tag, war, main_hosts=main_hosts)
        evidence = final_war(war)
        if evidence is not None:
            self.db.execute('INSERT INTO bonus_allowance_wars VALUES (?,?,?,?) '
                            'ON CONFLICT(season_id,cycle,war_tag) DO UPDATE SET evidence_json=excluded.evidence_json',
                            (self.sid, self.cycle, war_tag, json.dumps(evidence, sort_keys=True)))

    def capture_war_details(self, war_tag, war, *, main_hosts=None, require_saved_score=False):
        """Retain complete Main details without changing saved scores or results."""
        if main_hosts is None:
            main_hosts = self.main_host_tags()
        if require_saved_score:
            row = self.db.execute(
                'SELECT evidence_json FROM bonus_allowance_wars '
                'WHERE season_id=? AND cycle=? AND war_tag=?',
                (self.sid, self.cycle, war_tag)).fetchone()
            try:
                score = json.loads(row['evidence_json']) if row is not None else {}
                self.validate_war_details(
                    war_tag, {**war, 'tag': war.get('tag', war_tag)},
                    expected_side_tags=tuple(side['tag'] for side in score['sides']),
                    expected_team_size=score['team_size'])
            except (ValueError, KeyError, TypeError):
                return False
        details = final_war_details(war)
        if (details is not None and details['complete'] and _valid_tag(war_tag)
                and war.get('tag', war_tag) == war_tag
                and main_hosts.intersection(
                    details[key]['tag'] for key in ('clan', 'opponent'))):
            # A partial reply must never erase a previously complete lineup.
            self.db.execute('INSERT INTO bonus_main_war_details VALUES (?,?,?,?) '
                            'ON CONFLICT(season_id,cycle,war_tag) DO UPDATE SET evidence_json=excluded.evidence_json',
                            (self.sid, self.cycle, war_tag, json.dumps(details, sort_keys=True)))
            return True
        return False

    def main_host_tags(self):
        """Return this season's Main hosts using configured and legacy assignments."""
        from utils.cwl_working_roster import working_accounts
        assignments = {}
        for account in working_accounts(self.db, self.sid).values():
            host = account['assigned_clan_tag']
            if host:
                assignments.setdefault(host, set()).add(account['pool'])
        hosts = set()
        for row in self.db.execute(
                'SELECT c.tag,COALESCE(r.pool,c.pool) pool,l.tag in_lineup FROM clans c '
                'LEFT JOIN lineup l ON l.tag=c.tag AND l.season_id=? '
                'LEFT JOIN lineup_rules r ON r.season_id=? AND r.tag=c.tag ORDER BY c.tag',
                (self.sid, self.sid)):
            assigned_pools = assignments.get(row['tag'], set())
            if (row['pool'] == 'main' and (row['in_lineup'] or 'main' in assigned_pools)
                    or row['pool'] is None and assigned_pools == {'main'}):
                hosts.add(row['tag'])
        return hosts

    def saved_groups(self, clan_tags):
        """Read selected hosts' saved groups once, before selecting war evidence."""
        tags = sorted(set(clan_tags))
        if not tags:
            return {}
        marks = ','.join('?' for _ in tags)
        return {row['clan_tag']: row for row in self.db.execute(
            'SELECT * FROM participation_group_observations '
            f'WHERE season_id=? AND cycle=? AND clan_tag IN ({marks})',
            (self.sid, self.cycle, *tags))}

    def saved_score_wars(self, war_tags):
        """Decode only the saved final scores referenced by selected groups."""
        tags = sorted(set(war_tags))
        if not tags:
            return {}
        marks = ','.join('?' for _ in tags)
        return {row['war_tag']: json.loads(row['evidence_json']) for row in self.db.execute(
            'SELECT war_tag,evidence_json FROM bonus_allowance_wars '
            f'WHERE season_id=? AND cycle=? AND war_tag IN ({marks}) ORDER BY war_tag',
            (self.sid, self.cycle, *tags))}

    def saved_war_sources(self, *, pool='main', clan_tag=None, groups=None, evidence=None, host_tags=None):
        """Read saved final wars referenced by this season's selected hosts."""
        if pool != 'main' or (clan_tag is not None and not _valid_tag(clan_tag)):
            raise ValueError('Select a valid Main CWL clan')
        hosts = self.main_host_tags() if host_tags is None else set(host_tags)
        if clan_tag is not None:
            hosts.intersection_update({clan_tag})
        if len(hosts) > 100:
            raise ValueError('Too many saved Main clans')
        if groups is None:
            groups = self.saved_groups(hosts)
        references = {}
        for host in sorted(hosts):
            group = groups.get(host)
            if group is None:
                continue
            try:
                rounds = json.loads(group['war_tags_json'])
            except (ValueError, TypeError):
                raise ValueError('Invalid saved Main league group') from None
            if (group['season'] != self.cycle or not isinstance(rounds, list)
                    or len(rounds) > 7 or any(not isinstance(row, list) or len(row) > 4
                                            for row in rounds)):
                raise ValueError('Invalid saved Main league group')
            values = [tag for row in rounds for tag in row if tag != '#0']
            if not all(_valid_tag(tag) for tag in values):
                raise ValueError('Invalid saved Main league war tags')
            tags = set(values)
            if len(tags) > 28:
                raise ValueError('Invalid saved Main league war tags')
            references[host] = tags
        if evidence is None:
            evidence = self.saved_score_wars(tag for tags in references.values() for tag in tags)
        selected = {}
        for host, tags in references.items():
            for war_tag in sorted(tags):
                value = evidence.get(war_tag)
                if value is None:
                    continue
                try:
                    pair = tuple(sorted(side['tag'] for side in value['sides']))
                    size = value['team_size']
                except (TypeError, KeyError):
                    raise ValueError('Invalid saved final war evidence') from None
                if (len(pair) != 2 or len(set(pair)) != 2
                        or not all(_valid_tag(tag) for tag in pair)
                        or type(size) is not int or size not in (15, 30)):
                    raise ValueError('Invalid saved final war evidence')
                if host not in pair:
                    continue
                source = {'side_tags': pair, 'team_size': size}
                item = selected.setdefault(war_tag, {**source, 'clan_tags': []})
                item['clan_tags'].append(host)
        return {tag: {**source, 'clan_tags': tuple(source['clan_tags'])}
                for tag, source in sorted(selected.items())}

    def existing_war_detail_tags(self):
        """Return every saved key, including rows whose contents need review."""
        return {row['war_tag'] for row in self.db.execute(
            'SELECT war_tag FROM bonus_main_war_details WHERE season_id=? AND cycle=?',
            (self.sid, self.cycle))}

    def validate_war_details(self, war_tag, war, *, expected_side_tags, expected_team_size=None):
        """Validate a complete capture against its saved war identity."""
        if (not _valid_tag(war_tag) or not isinstance(war, dict)
                or war.get('tag') != war_tag
                or war.get('season') not in (None, '', self.cycle)):
            raise ValueError('Fetched war identity does not match the selected season')
        details = final_war_details(war)
        if details is None or not details['complete']:
            raise ValueError('War details are not complete')
        sides = tuple(sorted(details[key]['tag'] for key in ('clan', 'opponent')))
        if sides != tuple(sorted(expected_side_tags)):
            raise ValueError('Fetched war sides do not match saved final evidence')
        if expected_team_size is not None and details['team_size'] != expected_team_size:
            raise ValueError('Fetched war team size does not match saved final evidence')
        return details

    def insert_war_details(self, war_tag, war, *, expected_side_tags, expected_team_size=None):
        """Insert one complete capture, preserving any existing row byte for byte."""
        details = self.validate_war_details(
            war_tag, war, expected_side_tags=expected_side_tags,
            expected_team_size=expected_team_size)
        result = self.db.execute(
            'INSERT INTO bonus_main_war_details VALUES (?,?,?,?) '
            'ON CONFLICT(season_id,cycle,war_tag) DO NOTHING',
            (self.sid, self.cycle, war_tag, json.dumps(details, sort_keys=True)))
        return result.rowcount == 1

    def grouped_war_detail_keys(self, clan_tags):
        """Return relevant group keys plus details absent from every saved group."""
        clans = set(clan_tags)
        if not clans:
            return set()
        grouped, selected = set(), set()
        for row in self.db.execute(
                'SELECT clan_tag,war_tags_json FROM participation_group_observations '
                'WHERE season_id=? AND cycle=?', (self.sid, self.cycle)):
            try:
                rounds = json.loads(row['war_tags_json'])
            except (ValueError, TypeError):
                continue
            if not isinstance(rounds, list) or any(not isinstance(tags, list) for tags in rounds):
                continue
            keys = {tag for tags in rounds for tag in tags if _valid_tag(tag)}
            grouped.update(keys)
            if row['clan_tag'] in clans:
                selected.update(keys)
        return selected | (self.existing_war_detail_tags() - grouped)

    def saved_war_details(self, sources=None, *, clan_tags=None, captured_clan_tags=None):
        """Read relevant group keys and ungrouped legacy details once.

        Legacy rows absent from every saved group retain their independent side
        identity. Their payloads determine the sides before lineup normalization.
        Saved scores and observation identities never prune these candidates.
        """
        result = {}
        tags = set(sources) if sources is not None else None
        clans = set(clan_tags) if clan_tags is not None else None
        if clans is not None:
            if not clans:
                return result
            if tags is None:
                tags = self.grouped_war_detail_keys(clans)
        conditions = ['season_id=?', 'cycle=?']
        parameters = [self.sid, self.cycle]
        if tags is not None:
            if not tags:
                return result
            tags = sorted(tags)
            conditions.append('war_tag IN (' + ','.join('?' for _ in tags) + ')')
            parameters.extend(tags)
        for row in self.db.execute(
                'SELECT war_tag,evidence_json FROM bonus_main_war_details WHERE '
                + ' AND '.join(conditions), parameters):
            try:
                decoded = json.loads(row['evidence_json'])
                if captured_clan_tags is not None:
                    captured_clan_tags.update(_evidence_clan_tags(decoded))
                if clans is not None:
                    actual_sides = {side['tag'] for key in ('clan', 'opponent')
                                    if isinstance(decoded, dict)
                                    and isinstance((side := decoded.get(key)), dict)
                                    and isinstance(side.get('tag'), str)}
                    if not clans.intersection(actual_sides):
                        continue
                details = final_war_details(decoded)
            except (ValueError, TypeError):
                continue
            if sources is not None:
                source = sources.get(row['war_tag'])
                if (source is None or details is None
                        or tuple(sorted(details[key]['tag'] for key in ('clan', 'opponent')))
                        != source['side_tags'] or details['team_size'] != source['team_size']):
                    continue
            if details is not None and details['complete']:
                result[row['war_tag']] = details
        return result

    def saved_score_clan_tags(self, clan_tags, *, score_evidence=None):
        """Keep ungrouped score evidence in the legacy first-war display proof."""
        clans = set(clan_tags)
        if not clans:
            return set()
        scores = score_evidence or {}
        keys = self.captured_wars()
        result = set()
        for tag in keys.intersection(scores):
            result.update(_evidence_clan_tags(scores[tag]))
        missing = sorted(keys - set(scores))
        if missing:
            marks = ','.join('?' for _ in missing)
            for row in self.db.execute(
                    'SELECT war_tag,evidence_json FROM bonus_allowance_wars '
                    f'WHERE season_id=? AND cycle=? AND war_tag IN ({marks})',
                    (self.sid, self.cycle, *missing)):
                try:
                    result.update(_evidence_clan_tags(json.loads(row['evidence_json'])))
                except (ValueError, TypeError):
                    continue
        return result.intersection(clans)

    def captured_wars(self):
        return {r['war_tag'] for r in self.db.execute(
            'SELECT war_tag FROM bonus_allowance_wars WHERE season_id=? AND cycle=?', (self.sid, self.cycle))}

    def complete_war_detail_tags(self):
        """Bind complete detail rows to their saved final score identity."""
        details = self.saved_war_details()
        result = set()
        for row in self.db.execute(
                'SELECT war_tag,evidence_json FROM bonus_allowance_wars WHERE season_id=? AND cycle=?',
                (self.sid, self.cycle)):
            detail = details.get(row['war_tag'])
            if detail is None:
                continue
            try:
                score = json.loads(row['evidence_json'])
                sides = sorted(side['tag'] for side in score['sides'])
                if (sides == sorted(detail[key]['tag'] for key in ('clan', 'opponent'))
                        and score['team_size'] == detail['team_size']):
                    result.add(row['war_tag'])
            except (ValueError, KeyError, TypeError):
                continue
        return result

    def view(self, clan_tag, *, groups=None, evidence=None):
        result = {'status': 'unavailable', 'total': None, 'base': None, 'wins': 0,
                  'completed_wars': 0, 'rounds': None, 'league': None, 'team_size': None,
                  'rules_version': RULES_VERSION, 'reason': ''}
        league = self.db.execute('SELECT league FROM bonus_allowance_leagues WHERE season_id=? AND cycle=? AND clan_tag=?',
                                 (self.sid, self.cycle, clan_tag)).fetchone()
        if league:
            result['league'] = league['league']
        group = (groups.get(clan_tag) if groups is not None else self.db.execute(
            'SELECT * FROM participation_group_observations WHERE season_id=? AND cycle=? AND clan_tag=?',
            (self.sid, self.cycle, clan_tag)).fetchone())
        if not group:
            result['reason'] = 'Refresh Clash results to check the allowance.'
            return result
        rounds = json.loads(group['war_tags_json'])
        result['rounds'] = len(rounds)
        if evidence is None:
            evidence = self.saved_score_wars(tag for tags in rounds for tag in tags)
        seen, sizes = set(), set()
        for tags in rounds:
            matches = [(tag, evidence[tag]) for tag in tags if tag in evidence and any(s['tag'] == clan_tag for s in evidence[tag]['sides'])]
            if len(matches) != 1 or matches[0][0] in seen:
                continue
            tag, war = matches[0]
            seen.add(tag)
            sizes.add(war['team_size'])
            ours = next(s for s in war['sides'] if s['tag'] == clan_tag)
            other = next(s for s in war['sides'] if s['tag'] != clan_tag)
            result['wins'] += int((ours['stars'], ours['destruction']) > (other['stars'], other['destruction']))
        result['completed_wars'] = len(seen)
        if len(sizes) == 1:
            result['team_size'] = next(iter(sizes))
        result['base'] = base_allowance(result['league'], result['team_size'], self.cycle)
        group_final = str(group['state']).upper().replace('_', '') == 'ENDED'
        if not group_final and clan_tag in self.main_host_tags():
            from utils.cwl_participation_status import saved_removed_group_wars
            group_final = bool(saved_removed_group_wars(
                self.db, self.sid, self.cycle, clan_tag, pool='main', score_evidence=evidence))
        if result['base'] is None:
            result['reason'] = 'Season league or supported war format was not captured. Confirm the total shown in Clash.'
        elif len(rounds) not in (5, 7) or len(seen) != len(rounds) or not group_final:
            result['status'] = 'pending'
            result['reason'] = 'Waiting for complete final CWL results. The bonus total is not final yet.'
        else:
            result.update(status='ready', total=result['base'] + result['wins'], reason='Calculated from the saved season league and final war results.')
        return result
