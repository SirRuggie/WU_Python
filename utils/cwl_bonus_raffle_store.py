"""SQLite owner for saved draws, review decisions and announcement receipts.

Uses the dashboard's existing transaction boundary; no network work occurs inside
a transaction. A draw is unique for a CWL month, pool and hosting clan, even when
staff create another dashboard season for the same month.
"""

import hashlib
import json
import re
import secrets
from datetime import datetime, timezone

from utils.constants import FWA_REP_ROLE_ID
from utils.cwl_participation_status import ended_group_clans
from utils.cwl_lazy_rule import RULE_SHORT
from utils import cwl_main_bonuses
from utils.cwl_bonus_raffle import announcement_pages, draw_accounts, eligibility, lazy_eligibility, LAZY_REVIEW_FLAGS

REP_NOTE_MAX = 40
# The FWA Clan Rep Discord role (same ID as FWA_WAR_PLANS_CONFIG
# "fwa_clan_rep_role_id"). Used only to help staff find rep accounts; the
# saved account list alone decides draw odds.
CLAN_REP_ROLE_ID = str(FWA_REP_ROLE_ID)

SCHEMA = """
CREATE TABLE IF NOT EXISTS bonus_main_settings (
 season_id INTEGER NOT NULL REFERENCES seasons(id), clan_tag TEXT NOT NULL,
 months INTEGER NOT NULL DEFAULT 2 CHECK(months BETWEEN 0 AND 6),
 channel_id TEXT NOT NULL DEFAULT '', updated_by TEXT NOT NULL, updated_at TEXT NOT NULL,
 PRIMARY KEY(season_id,clan_tag)
);
CREATE TABLE IF NOT EXISTS bonus_main_exclusions (
 season_id INTEGER NOT NULL REFERENCES seasons(id), tag TEXT NOT NULL,
 reason TEXT NOT NULL, updated_by TEXT NOT NULL, updated_at TEXT NOT NULL,
 PRIMARY KEY(season_id,tag)
);
CREATE TABLE IF NOT EXISTS bonus_main_draw_awards (
 draw_id INTEGER NOT NULL REFERENCES bonus_raffle_draws(id), tag TEXT NOT NULL,
 confirmation_id INTEGER NOT NULL REFERENCES bonus_confirmations(id),
 award_type TEXT NOT NULL CHECK(award_type IN ('top','draw')),
 PRIMARY KEY(draw_id,tag), UNIQUE(confirmation_id)
);
CREATE TABLE IF NOT EXISTS bonus_imported_winners (
 season_id INTEGER NOT NULL REFERENCES seasons(id), cycle TEXT NOT NULL,
 pool TEXT NOT NULL CHECK(pool='lazy'), player_tag TEXT NOT NULL, player_name TEXT NOT NULL,
 clan_tag TEXT NOT NULL, clan_name TEXT NOT NULL, source TEXT NOT NULL CHECK(source='import'),
 imported_by TEXT NOT NULL, imported_at TEXT NOT NULL,
 PRIMARY KEY(cycle,player_tag)
);
CREATE INDEX IF NOT EXISTS bonus_imported_winners_player ON bonus_imported_winners(player_tag,cycle);
CREATE TABLE IF NOT EXISTS bonus_raffle_policy (
 season_id INTEGER NOT NULL REFERENCES seasons(id), pool TEXT NOT NULL,
 minimum INTEGER NOT NULL CHECK(minimum BETWEEN 0 AND 7),
 PRIMARY KEY(season_id,pool)
);
CREATE TABLE IF NOT EXISTS bonus_raffle_settings (
 season_id INTEGER PRIMARY KEY REFERENCES seasons(id),
 representative_role_id TEXT NOT NULL,
 updated_by TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bonus_raffle_settings_audit (
 id INTEGER PRIMARY KEY, season_id INTEGER NOT NULL REFERENCES seasons(id),
 actor_id TEXT NOT NULL, before_json TEXT, after_json TEXT NOT NULL,
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bonus_raffle_rep_accounts (
 tag TEXT PRIMARY KEY, player_name TEXT NOT NULL, town_hall INTEGER, user_id TEXT,
 note TEXT NOT NULL DEFAULT '', revision INTEGER NOT NULL DEFAULT 1,
 created_by TEXT NOT NULL, created_at TEXT NOT NULL,
 updated_by TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bonus_raffle_rep_account_audit (
 id INTEGER PRIMARY KEY, tag TEXT NOT NULL, actor_id TEXT NOT NULL, action TEXT NOT NULL,
 before_json TEXT, after_json TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bonus_raffle_account_reviews (
 season_id INTEGER NOT NULL REFERENCES seasons(id), tag TEXT NOT NULL,
 flags_json TEXT NOT NULL DEFAULT '[]', override_reason TEXT NOT NULL DEFAULT '',
 revision INTEGER NOT NULL DEFAULT 1, updated_by TEXT NOT NULL, updated_at TEXT NOT NULL,
 PRIMARY KEY(season_id,tag)
);
CREATE TABLE IF NOT EXISTS bonus_raffle_review_audit (
 id INTEGER PRIMARY KEY, season_id INTEGER NOT NULL REFERENCES seasons(id),
 tag TEXT NOT NULL, actor_id TEXT NOT NULL, before_json TEXT, after_json TEXT NOT NULL,
 created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS bonus_raffle_review_audit_season ON bonus_raffle_review_audit(season_id,id);
CREATE TABLE IF NOT EXISTS bonus_raffle_candidate_review_links (
 season_id INTEGER NOT NULL REFERENCES seasons(id), tag TEXT NOT NULL,
 override_reason TEXT NOT NULL, PRIMARY KEY(season_id,tag)
);
CREATE TABLE IF NOT EXISTS bonus_raffle_manual_candidates (
 season_id INTEGER NOT NULL REFERENCES seasons(id), tag TEXT NOT NULL,
 player_name TEXT NOT NULL, town_hall INTEGER NOT NULL, user_id TEXT,
 clan_tag TEXT NOT NULL, clan_name TEXT NOT NULL, reason TEXT NOT NULL,
 created_by TEXT NOT NULL, created_at TEXT NOT NULL,
 updated_by TEXT NOT NULL, updated_at TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
 PRIMARY KEY(season_id,tag)
);
CREATE TABLE IF NOT EXISTS bonus_raffle_manual_candidate_audit (
 id INTEGER PRIMARY KEY, season_id INTEGER NOT NULL REFERENCES seasons(id),
 tag TEXT NOT NULL, actor_id TEXT NOT NULL, action TEXT NOT NULL,
 before_json TEXT, after_json TEXT, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS bonus_raffle_candidate_audit_season ON bonus_raffle_manual_candidate_audit(season_id,id);
CREATE TABLE IF NOT EXISTS bonus_raffle_draws (
 id INTEGER PRIMARY KEY, season_id INTEGER NOT NULL REFERENCES seasons(id),
 cycle TEXT NOT NULL, pool TEXT NOT NULL, clan_tag TEXT NOT NULL,
 snapshot_json TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
 approved_by TEXT, approved_at TEXT,
 cancelled_at TEXT, cancelled_by TEXT, cancel_reason TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS bonus_raffle_active
 ON bonus_raffle_draws(cycle,pool,clan_tag) WHERE cancelled_at IS NULL;
CREATE TABLE IF NOT EXISTS bonus_raffle_deliveries (
 draw_id INTEGER PRIMARY KEY REFERENCES bonus_raffle_draws(id),
 channel_id TEXT NOT NULL, requested_by TEXT NOT NULL, requested_at TEXT NOT NULL,
 status TEXT NOT NULL, failure TEXT
);
CREATE TABLE IF NOT EXISTS bonus_raffle_pages (
 draw_id INTEGER NOT NULL REFERENCES bonus_raffle_draws(id), page INTEGER NOT NULL,
 status TEXT NOT NULL, message_id TEXT,
 PRIMARY KEY(draw_id,page)
);
"""


# A hosting clan is Lazy for a season by its season pool (Build roster), falling back to the
# directory pool. A clan archived after the season still counts when it has assigned accounts.
SEASON_POOL_JOIN = 'LEFT JOIN lineup_rules r ON r.season_id=l.season_id AND r.tag=c.tag'
LAZY_SEASON_POOL = "COALESCE(r.pool,c.pool)='lazy'"
ACTIVE_IN_SEASON = '(c.archived=0 OR EXISTS (SELECT 1 FROM roster_entries e WHERE e.season_id=l.season_id AND e.assigned_clan_tag=c.tag))'


class RaffleConflict(ValueError):
    pass


class LazyPostConflict(RaffleConflict):
    def __init__(self, records):
        self.records = records
        self.sending = any(row['status'] == 'sending' for row in records)
        super().__init__('Another post is being sent. Check Discord.' if self.sending else
                         'This announcement was already posted. Check Discord before posting again.')


def now():
    return datetime.now(timezone.utc).isoformat()


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _main_reason_inputs(rows):
    # Human wording can contain a name. Codes and captured rule evidence decide.
    return sorted(({
        key: value for key, value in row.items() if key != 'message'
    } for row in rows or []), key=lambda row: json.dumps(row, sort_keys=True))


def main_approval_inputs(preview, *, saved=False):
    """Project rule evidence without rewriting a historical saved preview."""
    result = {key: preview.get(key) for key in (
        'season_id', 'cycle', 'clan_tag', 'rules_version', 'selection_rule',
        'minimum', 'slots', 'available', 'allowance_source', 'confirmed',
    )}
    if preview.get('rules_version') == 2:
        result['sit_out_months'] = preview.get('sit_out_months')
    allowance = preview.get('allowance') or {}
    if preview.get('allowance_source') == 'automatic':
        result['allowance'] = {'total': allowance.get('total')}
    for group in ('eligible', 'excluded'):
        for account in sorted(preview.get(group, []), key=lambda row: row['tag']):
            tag = account['tag']
            prefix = f'account {tag}'
            rules = account.get('main_rules') or {}
            fields = {
                'assignment': (account.get('pool'), account.get('assigned_clan_tag')),
                'attacks': (account.get('attacks'), rules.get('attacks')),
                'stars': (account.get('stars'), rules.get('stars')),
                'destruction': (account.get('destruction'), rules.get('destruction')),
                'eligibility': (group == 'eligible', rules.get('eligible')),
                'reasons': _main_reason_inputs(rules.get('reasons')),
                'failures': _main_reason_inputs(rules.get('failures')),
                'draw chance': (account.get('main_draw_chance') or {}).get('tickets'),
                'multiplier': account.get('multiplier'),
                'staff exclusion': (account.get('main_exclusion') or {}).get('reason'),
            }
            if preview.get('rules_version') == 2:
                fields['cooldown'] = (account.get('main_cooldown') or {}).get('three_cycle_cooldown')
            for field, value in fields.items():
                result[f'{prefix} {field}'] = value
    # Drawing adds resolved winners to top_three and tie_draws. Recover the
    # original deterministic preview groups for comparison with current rules.
    if saved:
        top, ties, pool = cwl_main_bonuses.selection(
            preview['eligible'], preview['available'],
            legacy=preview.get('rules_version') == 2,
        )
    else:
        top, ties, pool = (preview.get(key, []) for key in ('top_three', 'top_ties', 'draw_pool'))
    result['top_three'] = sorted(row['tag'] for row in top)
    result['top_ties'] = sorted(({
        'spots': tie.get('spots'), 'first_rank': tie.get('first_rank'),
        'accounts': sorted(row['tag'] for row in tie.get('accounts', [])),
    } for tie in ties), key=lambda row: json.dumps(row, sort_keys=True))
    result['draw_pool'] = sorted(row['tag'] for row in pool)
    return result


def main_approval_change(saved, current):
    before = main_approval_inputs(saved, saved=True)
    after = main_approval_inputs(current)
    fields = list(dict.fromkeys([*before, *after]))

    def message_priority(field):
        if not field.startswith('account '):
            return 5 if field in ('top_three', 'top_ties', 'draw_pool') else -1
        label = field.split(' ', 2)[2]
        if label in ('assignment', 'staff exclusion'):
            return ('assignment', 'staff exclusion').index(label)
        if label in ('attacks', 'stars', 'destruction'):
            old, fresh = before.get(field) or (), after.get(field) or ()
            if any(a is not None and b is not None and a != b for a, b in zip(old, fresh)):
                return 2
        return 3 if label == 'eligibility' else 4

    for field in sorted(fields, key=message_priority):
        if before.get(field) != after.get(field):
            if field.startswith('account '):
                _, tag, label = field.split(' ', 2)
                account = next((row for group in ('eligible', 'excluded')
                                for row in saved.get(group, []) if row['tag'] == tag), {})
                player = account.get('player_name') or tag
                return f'{label.capitalize()} changed for {player}. Load latest and review the saved draw'
            label = field.replace('_', ' ').capitalize()
            return f'{label} changed. Load latest and review the saved draw'
    return None


class RaffleStore:
    def __init__(self, db, season_id):
        self.db, self.sid = db, season_id

    def policies(self):
        policies, _ = self._effective_policies()
        return policies

    def policy_sources(self):
        """Name the inherited Main month without creating a season policy row."""
        _, sources = self._effective_policies()
        return sources

    def _effective_policies(self):
        rows = self.db.execute(
            'SELECT pool,minimum FROM bonus_raffle_policy WHERE season_id=?', (self.sid,))
        policies = {'main': None, 'lazy': None, **{row['pool']: row['minimum'] for row in rows}}
        sources = {'main': None, 'lazy': None}
        if policies['main'] is not None:
            return policies, sources
        # Results settings deliberately take precedence over the campaign month,
        # including an unresolved setting. Labels and creation IDs are not dates.
        season = self.db.execute(
            'SELECT s.status,s.history_only,CASE WHEN p.season_id IS NOT NULL '
            'THEN p.cycle ELSE b.cycle END cycle FROM seasons s '
            'LEFT JOIN participation_sync_settings p ON p.season_id=s.id '
            'LEFT JOIN manage_campaign_bindings b ON b.season_id=s.id WHERE s.id=?',
            (self.sid,)).fetchone()
        if (season is None or season['status'] != 'draft' or season['history_only']
                or not self._policy_cycle(season['cycle'])):
            return policies, sources
        candidates = self.db.execute(
            'SELECT policy.minimum,s.id,CASE WHEN p.season_id IS NOT NULL '
            'THEN p.cycle ELSE b.cycle END cycle FROM bonus_raffle_policy policy '
            'JOIN seasons s ON s.id=policy.season_id '
            'LEFT JOIN participation_sync_settings p ON p.season_id=s.id '
            'LEFT JOIN manage_campaign_bindings b ON b.season_id=s.id '
            "WHERE policy.pool='main' AND s.history_only=0 ORDER BY cycle DESC,s.id DESC")
        for candidate in candidates:
            cycle = candidate['cycle']
            if self._policy_cycle(cycle) and cycle < season['cycle']:
                policies['main'] = candidate['minimum']
                sources['main'] = cycle
                break
        return policies, sources

    @staticmethod
    def _policy_cycle(value):
        return isinstance(value, str) and re.fullmatch(r'20\d\d-(?:0[1-9]|1[0-2])', value) is not None

    # FWA Rep accounts are one family-wide list, not saved per season. Listed
    # accounts get two Lazy draw tickets. The per-season role tables above are
    # kept only to preserve earlier data; nothing reads them.
    def rep_accounts(self):
        return [dict(row) for row in self.db.execute(
            'SELECT tag,player_name,town_hall,user_id,note,revision,created_by,created_at,updated_by,updated_at '
            'FROM bonus_raffle_rep_accounts ORDER BY player_name COLLATE NOCASE,tag')]

    def rep_tags(self):
        return {row['tag'] for row in self.db.execute('SELECT tag FROM bonus_raffle_rep_accounts')}

    def _rep_row(self, tag):
        row = self.db.execute('SELECT * FROM bonus_raffle_rep_accounts WHERE tag=?', (tag,)).fetchone()
        return dict(row) if row else None

    @staticmethod
    def _rep_note(note):
        if not isinstance(note, str) or len(note.strip()) > REP_NOTE_MAX:
            raise RaffleConflict(f'Enter a note of up to {REP_NOTE_MAX} characters')
        return note.strip()

    def _rep_audit(self, tag, actor, action, before, after, stamp):
        public = lambda row: None if row is None else {k: row[k] for k in ('player_name', 'town_hall', 'user_id', 'note')}
        self.db.execute('INSERT INTO bonus_raffle_rep_account_audit(tag,actor_id,action,before_json,after_json,created_at) VALUES (?,?,?,?,?,?)',
                        (tag, actor, action, json.dumps(public(before)) if before else None,
                         json.dumps(public(after)) if after else None, stamp))

    def add_rep_account(self, identity, note, actor):
        note = self._rep_note(note)
        if self._rep_row(identity['tag']):
            raise RaffleConflict('This account is already an FWA Rep account')
        # 1 FWA Rep account per Discord member (237 D1); an unlinked account counts alone.
        if identity.get('user_id') and self.db.execute(
                'SELECT 1 FROM bonus_raffle_rep_accounts WHERE user_id=? LIMIT 1', (identity['user_id'],)).fetchone():
            raise RaffleConflict('This member already has an FWA Rep account. Remove it first.')
        stamp = now()
        self.db.execute('INSERT INTO bonus_raffle_rep_accounts(tag,player_name,town_hall,user_id,note,created_by,created_at,updated_by,updated_at) VALUES (?,?,?,?,?,?,?,?,?)',
                        (identity['tag'], identity['player_name'], identity.get('town_hall'), identity.get('user_id'), note, actor, stamp, actor, stamp))
        self._rep_audit(identity['tag'], actor, 'add', None, self._rep_row(identity['tag']), stamp)

    def _current_rep(self, tag, expected_revision):
        row = self._rep_row(tag)
        if not row:
            raise RaffleConflict('This account is no longer an FWA Rep account. Refresh the list')
        if row['revision'] != expected_revision:
            raise RaffleConflict('This FWA Rep account changed. Refresh the list')
        return row

    def update_rep_note(self, tag, note, expected_revision, actor):
        note = self._rep_note(note)
        before = self._current_rep(tag, expected_revision)
        if before['note'] == note:
            return
        stamp = now()
        self.db.execute('UPDATE bonus_raffle_rep_accounts SET note=?,revision=revision+1,updated_by=?,updated_at=? WHERE tag=?',
                        (note, actor, stamp, tag))
        self._rep_audit(tag, actor, 'note', before, self._rep_row(tag), stamp)

    def remove_rep_account(self, tag, expected_revision, actor):
        before = self._current_rep(tag, expected_revision)
        stamp = now()
        self.db.execute('DELETE FROM bonus_raffle_rep_accounts WHERE tag=?', (tag,))
        self._rep_audit(tag, actor, 'remove', before, None, stamp)

    def account_reviews(self):
        result = {}
        for row in self.db.execute('SELECT * FROM bonus_raffle_account_reviews WHERE season_id=?', (self.sid,)):
            result[row['tag']] = self._review_view(row)
        return result

    @staticmethod
    def _review_view(row=None):
        return {'flags': json.loads(row['flags_json']) if row else [],
                'override_reason': row['override_reason'] if row else '',
                'revision': row['revision'] if row else 0,
                'updated_by': row['updated_by'] if row else None,
                'updated_at': row['updated_at'] if row else None}

    def save_account_review(self, tag, flags, override_reason, actor, expected_revision=None):
        if not isinstance(tag, str) or not tag.startswith('#') or not 3 <= len(tag) <= 16:
            raise RaffleConflict('Choose a verified player tag')
        if not isinstance(flags, (list, tuple, set)) or any(flag not in LAZY_REVIEW_FLAGS for flag in flags):
            raise RaffleConflict('Choose valid Lazy eligibility flags')
        flags = sorted(set(flags))
        if not isinstance(override_reason, str) or len(override_reason.strip()) > 500:
            raise RaffleConflict('Override reason must be 500 characters or fewer')
        override_reason = override_reason.strip()
        prior = self.db.execute('SELECT * FROM bonus_raffle_account_reviews WHERE season_id=? AND tag=?', (self.sid, tag)).fetchone()
        old = self._review_view(prior)
        if expected_revision is not None and (type(expected_revision) is not int or expected_revision != old['revision']):
            raise RaffleConflict('Eligibility review changed. Refresh and try again')
        if old['flags'] == flags and old['override_reason'] == override_reason:
            return old
        stamp = now()
        revision = old['revision'] + 1
        self.db.execute('INSERT INTO bonus_raffle_account_reviews(season_id,tag,flags_json,override_reason,revision,updated_by,updated_at) VALUES (?,?,?,?,?,?,?) '
                        'ON CONFLICT(season_id,tag) DO UPDATE SET flags_json=excluded.flags_json,override_reason=excluded.override_reason,revision=excluded.revision,updated_by=excluded.updated_by,updated_at=excluded.updated_at',
                        (self.sid, tag, json.dumps(flags), override_reason, revision, actor, stamp))
        after = {'flags': flags, 'override_reason': override_reason}
        self.db.execute('INSERT INTO bonus_raffle_review_audit(season_id,tag,actor_id,before_json,after_json,created_at) VALUES (?,?,?,?,?,?)',
                        (self.sid, tag, actor, json.dumps({'flags': old['flags'], 'override_reason': old['override_reason']}), json.dumps(after), stamp))
        # An explicit account-review edit takes ownership of its override.
        self.db.execute('DELETE FROM bonus_raffle_candidate_review_links WHERE season_id=? AND tag=?', (self.sid, tag))
        return {**after, 'revision': revision, 'updated_by': actor, 'updated_at': stamp}

    def cwl_flag_intents(self, tag):
        """Recover post-release intent from the existing authoritative review audit."""
        from utils.cwl_strike_rollout import cwl_strikes_enabled_for
        current = self.account_reviews().get(tag, self._review_view())
        transitions = {}
        for row in self.db.execute(
                'SELECT before_json,after_json,created_at,actor_id FROM bonus_raffle_review_audit '
                'WHERE season_id=? AND tag=? ORDER BY id', (self.sid, tag)):
            before = json.loads(row['before_json'] or '{}').get('flags', [])
            after = json.loads(row['after_json']).get('flags', [])
            for flag in ('missed_sync', 'lingering'):
                if flag in after and flag not in before:
                    try:
                        occurred = datetime.fromisoformat(row['created_at'])
                    except (TypeError, ValueError):
                        continue
                    if cwl_strikes_enabled_for(occurred):
                        transitions.setdefault(flag, (row['created_at'], row['actor_id']))
        return {flag: {'enabled': flag in current['flags'],
                       'occurred_at': transitions[flag][0], 'actor_id': transitions[flag][1]}
                for flag in ('missed_sync', 'lingering')
                if flag in transitions}

    def add_manual_candidate(self, identity, clan_tag, reason, actor):
        """Add a verified non-signup Lazy account without changing its assignment."""
        if not isinstance(identity, dict):
            raise RaffleConflict('Choose a verified player identity')
        tag, name, th = identity.get('tag'), identity.get('player_name'), identity.get('town_hall')
        user_id = identity.get('user_id')
        if not isinstance(tag, str) or not tag.startswith('#') or not 3 <= len(tag) <= 16:
            raise RaffleConflict('Choose a verified player tag')
        if not isinstance(name, str) or not name.strip() or len(name) > 100:
            raise RaffleConflict('Choose a verified in-game name')
        if type(th) is not int or not 1 <= th <= 18:
            raise RaffleConflict('Choose a verified Town Hall level')
        if user_id is not None and (not isinstance(user_id, str) or not user_id.isdigit() or not 15 <= len(user_id) <= 22):
            raise RaffleConflict('Linked Discord identity is invalid')
        if not isinstance(clan_tag, str) or not clan_tag.startswith('#') or not 3 <= len(clan_tag) <= 16:
            raise RaffleConflict('Choose an active Lazy hosting clan')
        if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 500:
            raise RaffleConflict('Explain why this account is being added (up to 500 characters)')
        reason = reason.strip()
        host = self.db.execute(f'SELECT c.name FROM clans c JOIN lineup l ON l.tag=c.tag {SEASON_POOL_JOIN} WHERE l.season_id=? AND c.tag=? AND c.archived=0 AND {LAZY_SEASON_POOL}', (self.sid, clan_tag)).fetchone()
        if not host:
            raise RaffleConflict('Choose an active Lazy hosting clan in this season')
        signup = self.db.execute('SELECT s.pool,r.assigned_clan_tag FROM signups s LEFT JOIN roster_entries r ON r.season_id=s.season_id AND r.tag=s.tag WHERE s.season_id=? AND s.tag=?', (self.sid, tag)).fetchone()
        if signup:
            if signup['pool'] != 'lazy' or signup['assigned_clan_tag'] != clan_tag:
                raise RaffleConflict('This signup is assigned elsewhere. Reconcile its roster assignment before adding it')
            raise RaffleConflict('This account is already signed up and assigned to this clan')
        old_row = self.db.execute('SELECT * FROM bonus_raffle_manual_candidates WHERE season_id=? AND tag=?', (self.sid, tag)).fetchone()
        if old_row and old_row['clan_tag'] != clan_tag:
            raise RaffleConflict('This manual account is already assigned to another hosting clan')
        stamp = now()
        if old_row:
            before = {key: old_row[key] for key in ('tag','player_name','town_hall','user_id','clan_tag','clan_name','reason')}
            after = {**before, 'player_name': name.strip(), 'town_hall': th, 'user_id': user_id,
                     'clan_name': host['name'], 'reason': reason}
            if before == after:
                return {'tag': tag, 'revision': old_row['revision'], 'created_by': old_row['created_by'], 'created_at': old_row['created_at']}
            self.db.execute('UPDATE bonus_raffle_manual_candidates SET player_name=?,town_hall=?,user_id=?,clan_name=?,reason=?,updated_by=?,updated_at=?,revision=revision+1 WHERE season_id=? AND tag=?',
                            (after['player_name'], th, user_id, host['name'], reason, actor, stamp, self.sid, tag))
            action = 'updated'
            created_by, created_at, revision = old_row['created_by'], old_row['created_at'], old_row['revision'] + 1
        else:
            before = None
            after = {'tag': tag, 'player_name': name.strip(), 'town_hall': th, 'user_id': user_id,
                     'clan_tag': clan_tag, 'clan_name': host['name'], 'reason': reason}
            self.db.execute('INSERT INTO bonus_raffle_manual_candidates(season_id,tag,player_name,town_hall,user_id,clan_tag,clan_name,reason,created_by,created_at,updated_by,updated_at,revision) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1)',
                            (self.sid, tag, after['player_name'], th, user_id, clan_tag, host['name'], reason, actor, stamp, actor, stamp))
            action, created_by, created_at, revision = 'added', actor, stamp, 1
        self.db.execute('INSERT INTO bonus_raffle_manual_candidate_audit(season_id,tag,actor_id,action,before_json,after_json,created_at) VALUES (?,?,?,?,?,?,?)',
                        (self.sid, tag, actor, action, json.dumps(before, sort_keys=True) if before else None, json.dumps(after, sort_keys=True), stamp))
        saved_review = self.account_reviews().get(tag, self._review_view())
        linked = self.db.execute('SELECT override_reason FROM bonus_raffle_candidate_review_links WHERE season_id=? AND tag=?', (self.sid, tag)).fetchone()
        generated_review = bool(linked and saved_review['override_reason'] == linked['override_reason'])
        if not saved_review['override_reason'] or (generated_review and saved_review['override_reason'] != reason):
            created_review = self.save_account_review(tag, saved_review['flags'], reason, actor, saved_review['revision'])
            self.db.execute('INSERT INTO bonus_raffle_candidate_review_links(season_id,tag,override_reason) VALUES (?,?,?) ON CONFLICT(season_id,tag) DO UPDATE SET override_reason=excluded.override_reason',
                            (self.sid, tag, created_review['override_reason']))
        return {'tag': tag, 'revision': revision, 'created_by': created_by, 'created_at': created_at,
                'updated_by': actor, 'updated_at': stamp, 'clan_tag': clan_tag, 'reason': reason}

    def remove_manual_candidate(self, tag, actor):
        row = self.db.execute('SELECT * FROM bonus_raffle_manual_candidates WHERE season_id=? AND tag=?', (self.sid, tag)).fetchone()
        if not row:
            raise RaffleConflict('Manual candidate not found')
        before = {key: row[key] for key in ('tag','player_name','town_hall','user_id','clan_tag','clan_name','reason')}
        linked_review = self.db.execute('SELECT override_reason FROM bonus_raffle_candidate_review_links WHERE season_id=? AND tag=?', (self.sid, tag)).fetchone()
        if linked_review:
            review = self.account_reviews().get(tag, self._review_view())
            if review['override_reason'] == linked_review['override_reason']:
                self.save_account_review(tag, review['flags'], '', actor, review['revision'])
            self.db.execute('DELETE FROM bonus_raffle_candidate_review_links WHERE season_id=? AND tag=?', (self.sid, tag))
        stamp = now()
        self.db.execute('DELETE FROM bonus_raffle_manual_candidates WHERE season_id=? AND tag=?', (self.sid, tag))
        self.db.execute('INSERT INTO bonus_raffle_manual_candidate_audit(season_id,tag,actor_id,action,before_json,after_json,created_at) VALUES (?,?,?, ?,?,NULL,?)',
                        (self.sid, tag, actor, 'removed', json.dumps(before, sort_keys=True), stamp))
        return {'tag': tag, 'removed_by': actor, 'removed_at': stamp}

    def sit_out_settings(self):
        """Season hosting clans only; Main has no sit-out policy."""
        return [dict(row) for row in self.db.execute(
            f"SELECT c.tag,c.name,COALESCE(r.sit_out_months,3) AS months FROM clans c "
            f"JOIN lineup l ON l.tag=c.tag {SEASON_POOL_JOIN} "
            f"WHERE l.season_id=? AND {LAZY_SEASON_POOL} ORDER BY c.name COLLATE NOCASE,c.tag",
            (self.sid,))]

    def save_sit_out(self, clan_tag, months, actor):
        if type(months) is not int or not 0 <= months <= 6:
            raise RaffleConflict('Select a sit-out length of 0–6 months')
        before = next((row for row in self.sit_out_settings() if row['tag'] == clan_tag), None)
        if not before:
            raise RaffleConflict('Select a Lazy hosting clan in this season')
        if before['months'] == months:
            return
        self.db.execute('INSERT INTO lineup_rules(season_id,tag,sit_out_months) VALUES (?,?,?) '
                        'ON CONFLICT(season_id,tag) DO UPDATE SET sit_out_months=excluded.sit_out_months',
                        (self.sid, clan_tag, months))
        self.db.execute('INSERT INTO bonus_audit(season_id,actor_id,action,before_json,after_json,created_at) VALUES (?,?,?,?,?,?)',
                        (self.sid, actor, 'sit_out', json.dumps(before),
                         json.dumps({**before, 'months': months}), now()))

    @staticmethod
    def shift_cycle(cycle, months):
        try:
            parsed = datetime.strptime(cycle, '%Y-%m')
        except (ValueError, TypeError):
            return None
        ordinal = parsed.year * 12 + parsed.month - 1 + months
        year, month = divmod(ordinal, 12)
        return f'{year:04d}-{month + 1:02d}'

    @staticmethod
    def month_label(cycle):
        return datetime.strptime(cycle, '%Y-%m').strftime('%b %Y') if cycle else None

    def latest_lazy_win(self, tag, cycle):
        if not self.shift_cycle(cycle, 0):
            return None
        row = self.db.execute(
            "SELECT MAX(cycle) AS cycle FROM (SELECT cycle FROM bonus_confirmations "
            "WHERE tag=? AND pool='lazy' AND voided_at IS NULL AND cycle<? "
            "UNION ALL SELECT cycle FROM bonus_imported_winners WHERE player_tag=? AND cycle<?)",
            (tag, cycle, tag, cycle)).fetchone()
        return row['cycle']

    def sit_out(self, tag, cycle, months):
        latest = self.latest_lazy_win(tag, cycle)
        eligible = self.shift_cycle(latest, months + 1) if latest else None
        return {'prior_winner_cycle': latest, 'prior_winner_label': self.month_label(latest),
                'sit_out_months': months, 'eligible_again': eligible,
                'three_cycle_cooldown': bool(months and eligible and cycle < eligible)}

    def enrich_prior_winners(self, accounts, cycle):
        lengths = {row['tag']: row['months'] for row in self.sit_out_settings()}
        reviews = self.account_reviews()
        reps = self.rep_tags()
        prior = {row['tag']: row['cycle'] for row in self.db.execute(
            "SELECT tag,MAX(cycle) AS cycle FROM (SELECT tag,cycle FROM bonus_confirmations "
            "WHERE pool='lazy' AND voided_at IS NULL AND cycle<? "
            "UNION ALL SELECT player_tag AS tag,cycle FROM bonus_imported_winners WHERE cycle<?) "
            "GROUP BY tag", (cycle, cycle))} if self.shift_cycle(cycle, 0) else {}
        for account in accounts:
            if account.get('pool') != 'lazy':
                continue
            latest = prior.get(account['tag'])
            months = lengths.get(account.get('assigned_clan_tag'), 3)
            eligible = self.shift_cycle(latest, months + 1) if latest else None
            account.update(prior_winner_cycle=latest, prior_winner_label=self.month_label(latest),
                           sit_out_months=months, eligible_again=eligible,
                           three_cycle_cooldown=bool(months and eligible and cycle < eligible))
            # FWA Rep accounts on the list at evaluation time do not sit out (237 D2).
            account['sit_out_exempt'] = bool(account['three_cycle_cooldown'] and account['tag'] in reps)
            if account['sit_out_exempt']:
                account['three_cycle_cooldown'] = False
            account['sit_out_excluded'] = bool(account['three_cycle_cooldown'] and not
                str(reviews.get(account['tag'], {}).get('override_reason') or '').strip())
        return accounts

    def _has_three_cycle_cooldown(self, tag, cycle):
        # Compatibility for callers testing the former default rule.
        return self.sit_out(tag, cycle, 3)['three_cycle_cooldown']

    def winner_counts(self, cycle):
        """Count saved active awards by their recorded pool/clan, never today's roster."""
        return {(row['pool'], row['clan_tag']): row['winners'] for row in self.db.execute(
            "SELECT pool,clan_tag,COUNT(DISTINCT tag) AS winners FROM bonus_confirmations "
            "WHERE cycle=? AND voided_at IS NULL GROUP BY pool,clan_tag", (cycle,))}

    def lazy_winners(self, cycle):
        """Non-voided Lazy confirmations plus imported winners for one CWL month, one row per tag."""
        rows = {}
        for row in self.db.execute(
                "SELECT player_tag AS tag,player_name,clan_tag,clan_name FROM bonus_imported_winners WHERE cycle=? "
                "UNION ALL SELECT tag,player_name,clan_tag,clan_name FROM bonus_confirmations "
                "WHERE cycle=? AND pool='lazy' AND voided_at IS NULL", (cycle, cycle)):
            rows[row['tag']] = dict(row)
        return list(rows.values())

    def discord_users(self, tags):
        """Linked Discord user per player tag from stored signups and candidate lists; no Discord call."""
        found = {}
        for tag in set(tags):
            row = self.db.execute(
                "SELECT user_id FROM (SELECT user_id,updated_at AS at FROM signups WHERE tag=? "
                "UNION ALL SELECT user_id,updated_at FROM bonus_raffle_manual_candidates WHERE tag=? AND user_id IS NOT NULL "
                "UNION ALL SELECT user_id,updated_at FROM bonus_raffle_rep_accounts WHERE tag=? AND user_id IS NOT NULL) "
                "ORDER BY at DESC LIMIT 1", (tag, tag, tag)).fetchone()
            if row and row['user_id']:
                found[tag] = str(row['user_id'])
        return found

    def imported_winner_history(self):
        """Read import records without inventing batches or confirmation receipts."""
        return [{**dict(row), 'tag': row['player_tag'], 'source': 'import',
                 'record_type': 'imported_winner'} for row in self.db.execute(
            'SELECT * FROM bonus_imported_winners WHERE season_id=? ORDER BY cycle DESC,clan_tag,player_tag',
            (self.sid,))]

    def import_pool_conflicts(self, rows, seasons):
        """Return every distinct NEW-row conflict; never reinterpret a saved staff rule."""
        conflicts = {}
        for row in rows:
            if self.db.execute('SELECT 1 FROM bonus_imported_winners WHERE cycle=? AND player_tag=?',
                               (row['cycle'], row['player_tag'])).fetchone():
                continue
            sid = seasons.get(row['cycle'])
            if sid is None:
                continue
            rule = self.db.execute(
                'SELECT r.pool,c.name FROM lineup_rules r JOIN clans c ON c.tag=r.tag '
                'WHERE r.season_id=? AND r.tag=?', (sid, row['clan_tag'])).fetchone()
            if rule is not None and rule['pool'] != 'lazy':
                key = (row['cycle'], row['clan_tag'])
                conflicts[key] = {'cycle': row['cycle'], 'clan_tag': row['clan_tag'],
                                  'clan_name': rule['name'], 'existing_pool': rule['pool']}
        return [conflicts[key] for key in sorted(conflicts)]

    def ensure_import_seasons(self, rows, existing_seasons=None):
        """Called in the import's single transaction, before binding CWL months."""
        seasons = {}
        for cycle in sorted({row['cycle'] for row in rows}):
            existing = (existing_seasons or {}).get(cycle)
            if existing:
                seasons[cycle] = existing
            else:
                seasons[cycle] = self.db.execute(
                    "INSERT INTO seasons(label,status,signup_open,history_only) VALUES (?,'archived',0,1)", (cycle,)).lastrowid
        for row in rows:
            sid = seasons[row['cycle']]
            self.db.execute('INSERT OR IGNORE INTO clans(tag,name,archived) VALUES (?,?,1)',
                            (row['clan_tag'], row['clan_name']))
            self.db.execute('INSERT OR IGNORE INTO lineup(season_id,tag) VALUES (?,?)', (sid, row['clan_tag']))
            # Only a TSV hosting clan is added; never copy another month's lineup.
            self.db.execute("INSERT OR IGNORE INTO lineup_rules(season_id,tag,pool) VALUES (?,?,'lazy')",
                            (sid, row['clan_tag']))
        return seasons

    def import_winners(self, rows, seasons, actor):
        added = 0
        stamp = now()
        for row in rows:
            added += self.db.execute(
                "INSERT OR IGNORE INTO bonus_imported_winners(season_id,cycle,pool,player_tag,player_name,"
                "clan_tag,clan_name,source,imported_by,imported_at) VALUES (?,?,'lazy',?,?,?,?,'import',?,?)",
                (seasons[row['cycle']], row['cycle'], row['player_tag'], row['player_name'],
                 row['clan_tag'], row['clan_name'], actor, stamp)).rowcount
        return added

    def enrich_view(self, view, *, allowance=None, groups=None, score_wars=None, source_results=None):
        """Attach Lazy review state and persisted manual candidates to the preview view."""
        accounts = list(view.get('accounts') or [])
        by_tag = {account['tag']: account for account in accounts}
        reviews = self.account_reviews()
        cycle = view.get('cycle')
        sources = {}
        if cycle:
            from utils.cwl_participation_status import saved_removed_group_wars
            from utils.cwl_working_roster import account_token, working_accounts
            identities = working_accounts(self.db, self.sid)
            sources = source_results if source_results is not None else {
                row['tag']: row for row in self.db.execute(
                    'SELECT * FROM participation_source_results WHERE season_id=? AND cycle=?',
                    (self.sid, cycle))}
            no_show_sources = {tag: row for tag, row in sources.items()
                               if row['status'] == 'no_data' and row['attacks'] is None
                               and row['stars'] is None}
            removed_hosts = {}
            for account in accounts:
                if account.get('pool') != 'main' or account.get('source_no_show'):
                    continue
                identity = identities.get(account['tag'])
                source = no_show_sources.get(account['tag'])
                if (not identity or source is None
                        or source['roster_token'] != account_token(identity)):
                    continue
                host = identity['assigned_clan_tag']
                if host not in removed_hosts:
                    removed_hosts[host] = bool(saved_removed_group_wars(
                        self.db, self.sid, cycle, host, pool='main', score_evidence=score_wars))
                account['source_no_show'] = removed_hosts[host]
        active_hosts = {row['tag'] for row in self.db.execute(
            f"SELECT c.tag FROM clans c JOIN lineup l ON l.tag=c.tag {SEASON_POOL_JOIN} WHERE l.season_id=? AND {ACTIVE_IN_SEASON} AND {LAZY_SEASON_POOL}",
            (self.sid,),
        )}
        for account in accounts:
            account['host_valid'] = account.get('assigned_clan_tag') in active_hosts
        for account in accounts:
            # Preserve candidate-scoped override annotations if
            # the parent already enriched this view before calling preview.
            account['bonus_review'] = {**self._review_view(), **(account.get('bonus_review') or {}), **reviews.get(account['tag'], {})}
        for row in self.db.execute('SELECT * FROM bonus_raffle_manual_candidates WHERE season_id=?', (self.sid,)):
            tag = row['tag']
            current = by_tag.get(tag)
            if current:
                if current.get('pool') != 'lazy' or current.get('assigned_clan_tag') != row['clan_tag']:
                    conflicts = view.setdefault('manual_candidate_conflicts', [])
                    conflict = {'tag': tag, 'clan_tag': row['clan_tag'], 'reason': 'Signup is now assigned to a different pool or clan'}
                    if conflict not in conflicts:
                        conflicts.append(conflict)
                continue
            host_valid = row['clan_tag'] in active_hosts
            if not host_valid:
                conflicts = view.setdefault('manual_candidate_conflicts', [])
                conflict = {'tag': tag, 'clan_tag': row['clan_tag'], 'reason': 'Manual hosting clan is no longer an active Lazy clan in this season'}
                if conflict not in conflicts:
                    conflicts.append(conflict)
            source = sources.get(tag)
            identity = {'tag': tag, 'user_id': row['user_id'], 'pool': 'lazy', 'assigned_clan_tag': row['clan_tag']}
            from utils.cwl_working_roster import account_token
            if source and source['roster_token'] == account_token(identity):
                attacks, stars, status, complete, checked_at, warning = source['attacks'], source['stars'], source['status'], bool(source['complete']), source['checked_at'], source['warning']
            else:
                attacks = stars = checked_at = warning = None
                status, complete = 'unavailable', False
            manual = {
                'tag': tag, 'user_id': row['user_id'], 'player_name': row['player_name'], 'town_hall': row['town_hall'],
                'pool': 'lazy', 'assigned_clan_tag': row['clan_tag'], 'assigned_clan_name': row['clan_name'],
                'attacks': attacks, 'stars': stars, 'source_status': status, 'source_complete': complete,
                'source_no_show': status == 'no_data' and row['clan_tag'] in ended_group_clans(self.db, self.sid, cycle),
                'checked_at': checked_at, 'warning': warning, 'roster_changed': False,
                'in_current_roster': False, 'manual_candidate': True, 'manual_candidate_reason': row['reason'],
                'tag_valid': True, 'source': 'manual', 'candidate_source': 'manual', 'already_confirmed_this_cycle': any(c.get('tag') == tag for c in view.get('cycle_confirmed', [])),
                'season_rounds': None,
                'manual_host_valid': host_valid, 'host_valid': host_valid,
                'bonus_review': reviews.get(tag, self._review_view()),
            }
            accounts.append(manual)
            by_tag[tag] = manual
        view['accounts'] = accounts
        view['bonus_reviews'] = reviews
        view['lazy_hosts'] = [dict(row) for row in self.db.execute(f'SELECT c.tag,c.name FROM clans c JOIN lineup l ON l.tag=c.tag {SEASON_POOL_JOIN} WHERE l.season_id=? AND {ACTIVE_IN_SEASON} AND {LAZY_SEASON_POOL} ORDER BY c.name COLLATE NOCASE,c.tag', (self.sid,))]
        current_clans = {row.get('tag') for row in view.get('clans', [])}
        for candidate in self.db.execute(
            f"SELECT DISTINCT c.tag,c.name FROM bonus_raffle_manual_candidates m JOIN clans c ON c.tag=m.clan_tag JOIN lineup l ON l.tag=c.tag AND l.season_id=m.season_id {SEASON_POOL_JOIN} WHERE m.season_id=? AND {ACTIVE_IN_SEASON} AND {LAZY_SEASON_POOL}",
            (self.sid,),
        ):
            if candidate['tag'] not in current_clans:
                view.setdefault('clans', []).append({'tag': candidate['tag'], 'name': candidate['name']})
                current_clans.add(candidate['tag'])
        view['manual_candidates'] = [dict(row) for row in self.db.execute('SELECT tag,player_name,town_hall,user_id,clan_tag,clan_name,reason,created_by,created_at,updated_by,updated_at,revision FROM bonus_raffle_manual_candidates WHERE season_id=? ORDER BY created_at,tag', (self.sid,))]
        self.enrich_prior_winners(accounts, cycle)
        reps = self.rep_tags()
        for account in accounts:
            if account.get('pool') == 'lazy':
                listed = account['tag'] in reps
                account.update(is_representative=listed, representative_status='listed' if listed else 'not_listed',
                               multiplier=2 if listed else 1)
        view['rep_accounts'] = self.rep_accounts()
        view['sit_out_settings'] = self.sit_out_settings()
        view['main_settings'] = self.main_settings()
        view['main_rules_version'] = 5 if cwl_main_bonuses.applies(cycle) else 1
        if cwl_main_bonuses.applies(cycle):
            self.enrich_main(view, allowance=allowance, groups=groups, score_wars=score_wars)
        return view

    def main_settings(self):
        from utils.cwl_working_roster import working_accounts
        assignments = {}
        for account in working_accounts(self.db, self.sid).values():
            if account.get('assigned_clan_tag'):
                assignments.setdefault(account['assigned_clan_tag'], set()).add(account['pool'])
        rows = self.db.execute(
            "SELECT c.tag,c.name,COALESCE(m.months,2) AS months,COALESCE(m.channel_id,'') AS channel_id, "
            "COALESCE(r.pool,c.pool) AS pool,l.tag AS in_lineup FROM clans c "
            "LEFT JOIN lineup l ON l.tag=c.tag AND l.season_id=? "
            "LEFT JOIN lineup_rules r ON r.season_id=? AND r.tag=c.tag "
            "LEFT JOIN bonus_main_settings m ON m.season_id=? AND m.clan_tag=c.tag "
            "ORDER BY c.name COLLATE NOCASE,c.tag", (self.sid, self.sid, self.sid))
        settings = [{key: row[key] for key in ('tag', 'name', 'months', 'channel_id')}
                for row in rows if
                (row['pool'] == 'main' and (row['in_lineup'] or 'main' in assignments.get(row['tag'], set())))
                or (row['pool'] is None and assignments.get(row['tag']) == {'main'})]
        own = {row['clan_tag'] for row in self.db.execute(
            'SELECT clan_tag FROM bonus_main_settings WHERE season_id=?', (self.sid,))}
        season = self.db.execute(
            'SELECT s.status,CASE WHEN p.season_id IS NOT NULL THEN p.cycle ELSE b.cycle END cycle '
            'FROM seasons s LEFT JOIN participation_sync_settings p ON p.season_id=s.id '
            'LEFT JOIN manage_campaign_bindings b ON b.season_id=s.id WHERE s.id=?', (self.sid,)).fetchone()
        if season and season['status'] == 'draft' and self._policy_cycle(season['cycle']):
            prior = list(self.db.execute(
                'SELECT m.clan_tag,m.months,m.channel_id,CASE WHEN p.season_id IS NOT NULL '
                'THEN p.cycle ELSE b.cycle END cycle FROM bonus_main_settings m '
                'JOIN seasons s ON s.id=m.season_id '
                'LEFT JOIN participation_sync_settings p ON p.season_id=s.id '
                'LEFT JOIN manage_campaign_bindings b ON b.season_id=s.id '
                'WHERE s.history_only=0 ORDER BY cycle DESC,s.id DESC'))
            for setting in settings:
                if setting['tag'] in own:
                    continue
                source = next((row for row in prior if row['clan_tag'] == setting['tag']
                               and self._policy_cycle(row['cycle']) and row['cycle'] < season['cycle']), None)
                if source:
                    setting.update(months=source['months'], channel_id=source['channel_id'])
        return settings

    def save_main_settings(self, clan_tag, months, channel_id, actor):
        if not isinstance(channel_id, str) or (channel_id and not re.fullmatch(r'[1-9][0-9]{14,21}', channel_id)):
            raise RaffleConflict('Select a clan chat channel')
        before = next((row for row in self.main_settings() if row['tag'] == clan_tag), None)
        if before is None:
            raise RaffleConflict('Select a Main hosting clan in this season')
        months = before['months']
        if before['channel_id'] == channel_id:
            return
        self.db.execute(
            'INSERT INTO bonus_main_settings VALUES (?,?,?,?,?,?) ON CONFLICT(season_id,clan_tag) '
            'DO UPDATE SET months=excluded.months,channel_id=excluded.channel_id,'
            'updated_by=excluded.updated_by,updated_at=excluded.updated_at',
            (self.sid, clan_tag, months, channel_id, actor, now()))
        self.db.execute('INSERT INTO bonus_audit(season_id,actor_id,action,before_json,after_json,created_at) VALUES (?,?,?,?,?,?)',
                        (self.sid, actor, 'main_settings', json.dumps(before),
                         json.dumps({**before, 'months': months, 'channel_id': channel_id}), now()))

    def main_exclusions(self):
        return {row['tag']: {'reason': row['reason'], 'updated_by': row['updated_by'],
                             'updated_at': row['updated_at']} for row in self.db.execute(
            'SELECT * FROM bonus_main_exclusions WHERE season_id=?', (self.sid,))}

    def save_main_exclusion(self, view, tag, reason, actor):
        if not cwl_main_bonuses.applies(view.get('cycle')):
            raise RaffleConflict('Main exclusions apply from January 2027')
        account = next((row for row in view['accounts'] if row['tag'] == tag and row['pool'] == 'main'), None)
        if account is None:
            raise RaffleConflict('Select a Main account in this season')
        if not isinstance(reason, str) or len(reason.strip()) > 500:
            raise RaffleConflict('Give an exclusion reason of up to 500 characters')
        reason = reason.strip()
        if self.db.execute('SELECT 1 FROM bonus_raffle_draws WHERE cycle=? AND pool=\'main\' '
                           'AND clan_tag=? AND cancelled_at IS NULL',
                           (view['cycle'], account['assigned_clan_tag'])).fetchone():
            raise RaffleConflict('Cancel the saved draw before changing exclusions')
        before = self.main_exclusions().get(tag)
        if not reason:
            if before is None:
                raise RaffleConflict('Enter a reason to exclude this account')
            self.db.execute('DELETE FROM bonus_main_exclusions WHERE season_id=? AND tag=?', (self.sid, tag))
            after = None
        else:
            after = {'reason': reason, 'updated_by': actor, 'updated_at': now()}
            self.db.execute('INSERT INTO bonus_main_exclusions VALUES (?,?,?,?,?) '
                            'ON CONFLICT(season_id,tag) DO UPDATE SET reason=excluded.reason,'
                            'updated_by=excluded.updated_by,updated_at=excluded.updated_at',
                            (self.sid, tag, reason, actor, after['updated_at']))
        self.db.execute('INSERT INTO bonus_audit(season_id,actor_id,action,before_json,after_json,created_at) VALUES (?,?,?,?,?,?)',
                        (self.sid, actor, 'main_exclusion', json.dumps({'tag': tag, 'review': before}),
                         json.dumps({'tag': tag, 'review': after}), now()))

    def _legacy_main_sit_out(self, tag, cycle, months):
        row = self.db.execute(
            "SELECT MAX(d.cycle) AS cycle FROM bonus_main_draw_awards a "
            "JOIN bonus_raffle_draws d ON d.id=a.draw_id "
            "JOIN bonus_confirmations c ON c.id=a.confirmation_id "
            "WHERE a.tag=? AND a.award_type='draw' AND d.pool='main' "
            "AND d.approved_at IS NOT NULL AND d.cancelled_at IS NULL AND d.cycle<? "
            "AND c.voided_at IS NULL AND c.tag=a.tag AND c.pool='main' "
            "AND c.cycle=d.cycle AND c.season_id=d.season_id", (tag, cycle)).fetchone()
        latest = row['cycle']
        eligible = self.shift_cycle(latest, months + 1) if latest else None
        return {'prior_winner_cycle': latest, 'sit_out_months': months, 'eligible_again': eligible,
                'three_cycle_cooldown': bool(months and eligible and cycle < eligible)}

    def main_draw_chances(self, cycle):
        """Read prior draw wins for all accounts in this request once."""
        previous = [self.shift_cycle(cycle, -offset)
                    for offset in range(1, cwl_main_bonuses.MAIN_DRAW_REDUCTION_MONTHS + 1)]
        return {row['tag']: row['cycle'] for row in self.db.execute(
            "SELECT a.tag,MAX(d.cycle) AS cycle FROM bonus_main_draw_awards a "
            "JOIN bonus_raffle_draws d ON d.id=a.draw_id "
            "JOIN bonus_confirmations c ON c.id=a.confirmation_id "
            "WHERE a.award_type='draw' AND d.pool='main' "
            "AND d.approved_at IS NOT NULL AND d.cancelled_at IS NULL "
            "AND d.cycle IN (?,?) AND d.cycle>='2027-01' "
            "AND c.voided_at IS NULL AND c.tag=a.tag AND c.pool='main' "
            "AND c.cycle=d.cycle AND c.season_id=d.season_id GROUP BY a.tag", previous)}

    def main_draw_chance(self, tag, cycle):
        latest = self.main_draw_chances(cycle).get(tag)
        return {'tickets': 1 if latest else cwl_main_bonuses.MAIN_DRAW_TICKETS,
                'prior_winner_cycle': latest}

    def enrich_main(self, view, *, minimum=None, allowance=None, groups=None, score_wars=None):
        from collections import Counter
        from utils.cwl_bonus_allowance import AllowanceStore
        from utils.cwl_main_bonus_preview import preview_main_rules
        minimum = self.policies()['main'] if minimum is None else minimum
        exclusions = self.main_exclusions()
        settings = {row['tag']: row for row in self.main_settings()}
        cycle = view['cycle']
        progress = {}
        captured_side_tags = None
        owner = allowance or AllowanceStore(self.db, self.sid, cycle)
        main_hosts = owner.main_host_tags()
        if groups is None:
            groups = owner.saved_groups(settings)
        if score_wars is None:
            score_wars = owner.saved_score_wars(
                tag for group in groups.values() for tags in json.loads(group['war_tags_json'])
                for tag in tags)
        fetched_ended = {row['war_tag']: bool(row['ended']) for row in self.db.execute(
            'SELECT war_tag,ended FROM participation_war_fetches '
            'WHERE season_id=? AND cycle=?', (self.sid, cycle))}
        war_observations = {}
        for row in self.db.execute(
                'SELECT * FROM participation_war_observations WHERE season_id=? AND cycle=?',
                (self.sid, cycle)):
            war_observations.setdefault(row['clan_tag'], []).append(row)
        detail_clan_tags = set()
        saved_details = owner.saved_war_details(
            clan_tags=settings, captured_clan_tags=detail_clan_tags)
        chances = self.main_draw_chances(cycle)
        for clan_tag, setting in settings.items():
            group = groups.get(clan_tag)
            rounds = json.loads(group['war_tags_json']) if group else []
            clan_details = saved_details
            try:
                sources = owner.saved_war_sources(clan_tag=clan_tag, groups=groups, evidence=score_wars, host_tags=main_hosts)
                wars = {tag: war for tag, war in saved_details.items()
                        if tag in sources and tuple(sorted(war[side]['tag'] for side in ('clan', 'opponent'))) == sources[tag]['side_tags']
                        and war['team_size'] == sources[tag]['team_size']}
            except ValueError:
                sources, wars, clan_details = {}, {}, {}
            matches = [[tag for tag in tags if tag in sources] for tags in rounds]
            counts = Counter(tag for tags in matches for tag in tags)
            numbers = {tag: index for index, tags in enumerate(matches, 1)
                       for tag in tags if counts[tag] == 1}
            missing = [index for index, tags in enumerate(matches, 1)
                       if len(tags) != 1 or any(counts[tag] != 1 for tag in tags)]
            war_rows = war_observations.get(clan_tag, [])
            observations = {row['war_tag']: {'ended': bool(row['ended']),
                                           'members': json.loads(row['attacks_json'])}
                            for row in war_rows}
            from utils.cwl_participation_status import saved_removed_group_wars
            group_final = bool(group and (
                group['state'] == 'ENDED'
                or saved_removed_group_wars(self.db, self.sid, cycle, clan_tag, pool='main',
                                            score_evidence=score_wars)
            ))
            detail = preview_main_rules(
                season_id=self.sid, view={**view, 'policies': {**self.policies(), 'main': minimum}}, clan_tag=clan_tag,
                war_tags=list(sources), wars=wars, observations=observations,
                expected_wars=len(rounds) if group_final else 0,
                unavailable_wars=[], war_numbers=numbers, missing_rounds=missing)
            from utils.cwl_main_bonus_preview import _account, _public_account, main_outcome
            ended_tags = {tag for tag, row in observations.items() if row['ended']}
            ended_tags.update(sources)  # Score captures are validated final own-side evidence.
            outcome_wars = {tag: war for tag, war in clan_details.items()
                            if any(war[side]['tag'] == clan_tag for side in ('clan', 'opponent'))}
            ended_tags.update(outcome_wars)
            # These rows describe scan completion, not the actual two war sides.
            own_tags = set(sources) | set(observations)
            own_tags.update(outcome_wars)
            from utils.cwl_main_bonus_preview import saved_round_outcome_evidence
            ended_numbers, outcome_missing, completed, total_wars = saved_round_outcome_evidence(
                rounds, own_tags, ended_tags, fetched_ended)
            active = bool(group and group['season'] == cycle and not group_final
                          and str(group['state']).upper() in ('WAR', 'PREPARATION', 'PREPARATIONDAY', 'INWAR'))
            # A month with no captured group, wars or totals has not started.
            clan_accounts = [a for a in view['accounts']
                             if a['pool'] == 'main' and a['assigned_clan_tag'] == clan_tag]
            before_first = bool(cwl_main_bonuses.applies(cycle) and not group
                and not any(a.get('attacks') is not None or a.get('stars') is not None for a in clan_accounts)
                and not observations and not outcome_wars)
            if before_first:
                if captured_side_tags is None:
                    missing_groups = set(settings) - set(groups)
                    captured_side_tags = detail_clan_tags | owner.saved_score_clan_tags(
                        missing_groups, score_evidence=score_wars)
                before_first = clan_tag not in captured_side_tags
            if cwl_main_bonuses.applies(cycle) and (active or before_first):
                from utils.cwl_main_bonus_preview import main_progress
                progress[clan_tag] = main_progress(completed_wars=completed, total_wars=total_wars)
            rows = detail['top_three'] + detail['draw_pool'] + detail['failed_accounts'] + detail['incomplete_accounts']
            rows += [account for tie in detail['top_ties'] for account in tie['accounts']]
            by_tag = {row['tag']: row for row in rows}
            for account in view['accounts']:
                if account['pool'] != 'main' or account['assigned_clan_tag'] != clan_tag:
                    continue
                evidence = by_tag.get(account['tag'])
                # Ranking may be empty because allowance/minimum is absent. Evaluate
                # the detailed rule independently of those whole-clan blockers.
                if evidence is None:
                    from utils.cwl_main_bonus_preview import _account, _public_account
                    evidence = _public_account(_account(account, minimum, clan_tag,
                        list(sources), wars, observations, numbers, set(), missing))
                evidence = dict(evidence)
                if detail['blocking_reasons'] and any('round list' in line for line in detail['blocking_reasons']):
                    evidence['reasons'] = evidence['reasons'] + [{'code': 'rounds', 'message': 'Final CWL round list is not complete'}]
                    evidence['eligible'] = False
                outcome_evidence = evidence
                if active or cwl_main_bonuses.applies(cycle):
                    outcome_evidence = _public_account(_account(
                        account, minimum, clan_tag,
                        list(ended_numbers) if active else list(sources),
                        outcome_wars if active else wars, observations,
                        ended_numbers if active else numbers, set(), outcome_missing if active else missing,
                        remaining_wars=max(0, total_wars - completed) if active else None,
                        allow_missing_attacks=cwl_main_bonuses.applies(cycle)))
                    if not active and any(reason['code'] == 'rounds' for reason in evidence['reasons']):
                        outcome_evidence['reasons'] += [reason for reason in evidence['reasons'] if reason['code'] == 'rounds']
                        outcome_evidence['eligible'] = False
                if before_first:
                    outcome_evidence = {'failures': [], 'reasons': [], 'eligible': False}
                account['main_outcome'] = main_outcome(
                    outcome_evidence, completed_wars=completed, total_wars=total_wars,
                    in_progress=active or before_first)
                if cwl_main_bonuses.applies(cycle) and account.get('source_no_show'):
                    account.pop('main_outcome', None)
                exclusion = exclusions.get(account['tag'])
                if exclusion:
                    evidence['eligible'] = False
                    evidence['failures'] = evidence['failures'] + [{'code': 'staff_excluded', 'message': 'Excluded by staff'}]
                if account.get('already_confirmed_this_cycle'):
                    evidence['eligible'] = False
                    evidence['failures'] = evidence['failures'] + [{'code': 'already_selected', 'message': 'Already selected for a bonus this CWL month'}]
                account['main_rules'] = evidence
                account['exclusion'] = '; '.join(row['message'] for row in evidence['failures'] + evidence['reasons']) or None
                account['main_exclusion'] = exclusion
                latest = chances.get(account['tag'])
                account['main_draw_chance'] = {
                    'tickets': 1 if latest else cwl_main_bonuses.MAIN_DRAW_TICKETS,
                    'prior_winner_cycle': latest}
                account['multiplier'] = account['main_draw_chance']['tickets']
            if clan_tag in progress:
                progress[clan_tag]['results_missing'] = any(
                    account.get('main_outcome', {}).get('reasons') for account in clan_accounts
                    if not account.get('main_exclusion'))
        if cwl_main_bonuses.applies(cycle):
            view['main_progress'] = progress

    def main_preview(self, view, clan_tag, slots, *, ignore_draw_id=None, minimum=None, legacy=False):
        if minimum is not None:
            # Approval evaluates the immutable saved minimum, without changing policy.
            view = {**view, 'policies': {**self.policies(), 'main': minimum}}
        accounts = [row for row in view['accounts'] if row['pool'] == 'main' and row['assigned_clan_tag'] == clan_tag]
        setting = next((row for row in self.main_settings() if row['tag'] == clan_tag), None)
        blocks = []
        automatic = slots is None
        allowance = view.get('allowances', {}).get(clan_tag, {})
        if automatic:
            slots = allowance.get('total') if allowance.get('status') == 'ready' else 0
            if not slots:
                blocks.append(allowance.get('reason') or 'Automatic allowance is not available')
        if setting is None or not accounts:
            blocks.append('Select a Main hosting clan with assigned accounts')
        if view['active_other_cycles']:
            blocks.append('This season contains bonus decisions for a different CWL month')
        minimum = self.policies()['main'] if minimum is None else minimum
        if minimum is None:
            blocks.append('Save the minimum attacks for this CWL pool')
        eligible, excluded = [], []
        reserved_tags = set()
        for prior in self.db.execute('SELECT id,snapshot_json FROM bonus_raffle_draws '
                                     'WHERE cycle=? AND approved_at IS NULL AND cancelled_at IS NULL',
                                     (view['cycle'],)):
            if prior['id'] != ignore_draw_id:
                reserved_tags.update(row['tag'] for row in json.loads(prior['snapshot_json'])['winners'])
        for row in accounts:
            evidence = row.get('main_rules') or {}
            if row['tag'] in reserved_tags:
                evidence = {**evidence, 'eligible': False,
                            'failures': evidence.get('failures', []) +
                            [{'code': 'reserved', 'message': 'Reserved in another saved draw this CWL month'}]}
            if evidence.get('eligible'):
                eligible.append({**row, 'destruction': evidence['destruction']})
            else:
                reasons = evidence.get('reasons', []) + evidence.get('failures', [])
                excluded.append({**row, 'exclusion': '; '.join(reason['message'] for reason in reasons) or 'Results are not complete'})
                if evidence.get('reasons') and not row.get('source_no_show') and not row.get('main_exclusion'):
                    blocks.append('Resolve incomplete or changed account results before drawing')
        confirmed = sum(row['clan_tag'] == clan_tag for row in view['cycle_confirmed'])
        reserved = 0
        for row in self.db.execute('SELECT id,snapshot_json FROM bonus_raffle_draws WHERE cycle=? AND clan_tag=? '
                                   'AND approved_at IS NULL AND cancelled_at IS NULL', (view['cycle'], clan_tag)):
            if row['id'] != ignore_draw_id:
                reserved += len(json.loads(row['snapshot_json'])['winners'])
        available = max(0, slots - confirmed - reserved)
        if not available:
            blocks.append('No bonus slots remain after saved selections')
        if not eligible:
            blocks.append('No accounts qualify for this draw')
        if legacy:
            for account in eligible + excluded:
                account.pop('main_draw_chance', None)
                account.pop('multiplier', None)
                account['main_cooldown'] = self._legacy_main_sit_out(account['tag'], view['cycle'], setting['months'])
        top, ties, draw_pool = cwl_main_bonuses.selection(eligible, available, legacy=legacy)
        if not top and not ties and not draw_pool and eligible:
            blocks.append('No accounts qualify for this draw')
        clan = next((row for row in view['clans'] if row['tag'] == clan_tag), {})
        result = {'season_id': self.sid, 'cycle': view['cycle'], 'pool': 'main', 'clan_tag': clan_tag,
                  'clan_name': clan.get('name', clan_tag), 'minimum': minimum, 'rules_version': 2,
                  'sit_out_months': setting['months'] if setting else 2,
                  'channel_id': setting['channel_id'] if setting else '',
                  'slots': slots, 'available': available, 'confirmed': confirmed,
                  'allowance_source': 'automatic' if automatic else 'staff', 'allowance': allowance if automatic else None,
                  'eligible': eligible, 'excluded': excluded, 'top_three': top, 'top_ties': ties, 'draw_pool': draw_pool,
                  'publication_version': view['publication_version'], 'blocking_reasons': sorted(set(blocks))}
        if not legacy:
            result['rules_version'] = 5
            result['selection_rule'] = 'main_draw_chance_v1'
            result.pop('sit_out_months', None)
        result['fingerprint'] = fingerprint(result)
        return result

    def approve_main(self, draw, view, actor):
        snapshot = draw['snapshot']
        if view['cycle'] != snapshot['cycle']:
            raise RaffleConflict('The CWL month changed. Restore the original month before approving')
        minimum = self.policies()['main']
        self.enrich_main(view, minimum=minimum)
        current = self.main_preview(view, snapshot['clan_tag'],
                                    None if snapshot['allowance_source'] == 'automatic' else snapshot['slots'],
                                    ignore_draw_id=draw['id'], minimum=minimum,
                                    legacy=snapshot.get('rules_version') == 2)
        changed = main_approval_change(snapshot, current)
        if changed:
            raise RaffleConflict(changed)
        if current['blocking_reasons']:
            raise RaffleConflict('; '.join(current['blocking_reasons']))
        batch = self.db.execute('INSERT INTO bonus_batches(season_id,cycle,base_revision,fingerprint,snapshot_json,confirmed_by,confirmed_at) VALUES (?,?,?,?,?,?,?)',
                               (self.sid, snapshot['cycle'], view['revision'], fingerprint(snapshot), json.dumps(snapshot), actor, now())).lastrowid
        for account in snapshot['winners']:
            confirmation = self.db.execute('INSERT INTO bonus_confirmations(batch_id,season_id,cycle,publication_version,tag,player_name,pool,clan_tag,clan_name,attacks,stars,reason,warnings_json,confirmed_by,confirmed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (batch, self.sid, snapshot['cycle'], snapshot['publication_version'], account['tag'], account['player_name'],
                 'main', snapshot['clan_tag'], snapshot['clan_name'], account['attacks'], account['stars'],
                 'Main bonus for every eligible account' if account['award_type'] == 'everyone' else
                 ('Main Top 3' if account['award_type'] == 'top' else 'Main weighted draw'), '[]', actor, now())).lastrowid
            self.db.execute('INSERT INTO bonus_main_draw_awards VALUES (?,?,?,?)',
                            (draw['id'], account['tag'], confirmation,
                             'top' if account['award_type'] == 'everyone' else account['award_type']))
        self.db.execute('UPDATE bonus_raffle_draws SET approved_by=?,approved_at=? WHERE id=?', (actor, now(), draw['id']))
        return self.get(draw['id'])

    def save_policy(self, pool, minimum):
        self.db.execute('INSERT INTO bonus_raffle_policy VALUES (?,?,?) ON CONFLICT(season_id,pool) DO UPDATE SET minimum=excluded.minimum', (self.sid, pool, minimum))

    def draws(self):
        return [self.get(row['id']) for row in self.db.execute('SELECT id FROM bonus_raffle_draws WHERE season_id=? ORDER BY id DESC', (self.sid,)).fetchall()]

    def get(self, draw_id):
        row = self.db.execute('SELECT * FROM bonus_raffle_draws WHERE id=? AND season_id=?', (draw_id, self.sid)).fetchone()
        if not row:
            raise RaffleConflict('Saved draw not found for this season')
        delivery = self.db.execute('SELECT * FROM bonus_raffle_deliveries WHERE draw_id=?', (draw_id,)).fetchone()
        pages = [dict(r) for r in self.db.execute('SELECT page,status,message_id FROM bonus_raffle_pages WHERE draw_id=? ORDER BY page', (draw_id,))]
        snapshot = json.loads(row['snapshot_json'])
        metadata = {key: row[key] for key in row.keys() if key != 'snapshot_json'}
        messages = cwl_main_bonuses.announcement_pages(snapshot) if snapshot.get('rules_version') in (2, 5) and snapshot['pool'] == 'main' else announcement_pages(snapshot)
        return {**metadata, 'snapshot': snapshot, 'messages': messages,
                'delivery': {**dict(delivery), 'pages': pages} if delivery else None}

    def preview(self, view, pool, clan_tag, slots, *, enriched=False):
        if not enriched:
            view = self.enrich_view(view)
        if pool == 'main' and cwl_main_bonuses.applies(view.get('cycle')):
            return self.main_preview(view, clan_tag, slots)
        minimum = self.policies()[pool]
        automatic = slots is None
        allowance = view.get('allowances', {}).get(clan_tag, {})
        if automatic:
            slots = allowance.get('total') if allowance.get('status') == 'ready' else 0
        accounts = [a for a in view['accounts'] if a['pool'] == pool and a['assigned_clan_tag'] == clan_tag]
        eligible, excluded, blocks = [], [], []
        if automatic and allowance.get('status') != 'ready':
            blocks.append(allowance.get('reason') or 'Automatic allowance is not available. Confirm the in-game count.')
        if not view['cycle']:
            blocks.append('Select the CWL month in Results first')
        if view['active_other_cycles']:
            blocks.append('This season contains bonus decisions for a different CWL month')
        if pool == 'main' and minimum is None:
            blocks.append('Save the minimum attacks for this CWL pool')
        if not accounts:
            blocks.append('No current signups assigned to this clan and CWL pool')
        conflicts = [row for row in view.get('manual_candidate_conflicts', []) if row['clan_tag'] == clan_tag]
        if conflicts:
            blocks.append('A saved manual candidate is now signed up in a different pool or clan; reconcile the account first')
        main_reserved = set()
        for prior in self.db.execute("SELECT snapshot_json FROM bonus_raffle_draws WHERE cycle=? "
                                     "AND pool='main' AND approved_at IS NULL AND cancelled_at IS NULL", (view['cycle'],)):
            saved = json.loads(prior['snapshot_json'])
            if saved.get('rules_version') in (2, 5):
                main_reserved.update(row['tag'] for row in saved['winners'])
        for account in accounts:
            reason = lazy_eligibility(account) if pool == 'lazy' else eligibility(account, minimum)
            if account['tag'] in main_reserved:
                reason = 'Reserved in another saved draw this CWL month'
            if reason:
                excluded.append({**account, 'exclusion': reason})
                if pool == 'main' and reason in ('Roster changed; reconcile results before drawing', 'Results are not complete', 'Attack total is not available'):
                    blocks.append('Resolve incomplete or changed account results before drawing')
            else:
                if pool == 'lazy':
                    is_rep = account.get('is_representative')
                    if type(is_rep) is not bool or account.get('multiplier') != (2 if is_rep else 1):
                        blocks.append('Lazy FWA Rep odds are inconsistent')
                eligible.append(account)
        if not eligible:
            blocks.append('No accounts qualify for this draw')
        confirmed = sum(r['clan_tag'] == clan_tag for r in view['cycle_confirmed'])
        reserved = 0
        if view['cycle']:
            for row in self.db.execute('SELECT snapshot_json FROM bonus_raffle_draws WHERE cycle=? AND clan_tag=? AND approved_at IS NULL AND cancelled_at IS NULL', (view['cycle'], clan_tag)):
                reserved += len(json.loads(row['snapshot_json'])['winners'])
        available = max(0, slots - confirmed - reserved)
        if not available:
            blocks.append('No bonus slots remain after saved selections')
        clan = next((c for c in view['clans'] if c['tag'] == clan_tag), {})
        result = {'cycle': view['cycle'], 'pool': pool, 'clan_tag': clan_tag,
                  'clan_name': clan.get('name', clan_tag), 'minimum': minimum if pool == 'main' else None,
                  'rules_version': 4 if pool == 'lazy' else 1,
                  'sit_out_months': next((r['months'] for r in self.sit_out_settings() if r['tag'] == clan_tag), 3) if pool == 'lazy' else None,
                  'qualification_rule': RULE_SHORT if pool == 'lazy' else None,
                  'slots': slots, 'available': available, 'confirmed': confirmed,
                  'allowance_source': 'automatic' if automatic else 'staff',
                  'allowance': allowance if automatic else None,
                  'eligible': eligible, 'excluded': excluded,
                  'manual_candidate_conflicts': conflicts,
                  'publication_version': view['publication_version'],
                  'blocking_reasons': sorted(set(blocks))}
        result['draw_history'] = [dict(r) for r in self.db.execute('SELECT id,cancelled_at FROM bonus_raffle_draws WHERE cycle=? AND pool=? AND clan_tag=? ORDER BY id', (view['cycle'], pool, clan_tag))]
        result['fingerprint'] = fingerprint(result)
        return result

    def draw(self, view, pool, clan_tag, slots, expected, actor):
        prior = self.db.execute('SELECT id,season_id FROM bonus_raffle_draws WHERE cycle=? AND pool=? AND clan_tag=? AND cancelled_at IS NULL', (view['cycle'], pool, clan_tag)).fetchone()
        if prior:
            if prior['season_id'] != self.sid:
                raise RaffleConflict('This clan already has a saved draw in another dashboard season for this CWL month')
            return self.get(prior['id'])
        preview = self.preview(view, pool, clan_tag, slots)
        if preview['fingerprint'] != expected:
            raise RaffleConflict('Results or rules changed. Review the qualifying accounts again')
        if preview['blocking_reasons']:
            raise RaffleConflict('; '.join(preview['blocking_reasons']))
        if pool == 'main' and preview.get('rules_version') in (2, 5):
            top, ties, winners = cwl_main_bonuses.selection(preview['eligible'], preview['available'], resolve=True)
            snapshot = {**preview, 'winners': top + winners, 'top_three': top,
                        'tie_draws': ties, 'draw_winners': winners}
        else:
            snapshot = {**preview, 'winners': draw_accounts(preview['eligible'], preview['available'])}
        cursor = self.db.execute('INSERT INTO bonus_raffle_draws(season_id,cycle,pool,clan_tag,snapshot_json,created_by,created_at) VALUES (?,?,?,?,?,?,?)',
                                 (self.sid, view['cycle'], pool, clan_tag, json.dumps(snapshot), actor, now()))
        return self.get(cursor.lastrowid)

    def approve(self, draw_id, view, actor):
        view = self.enrich_view(view)
        draw = self.get(draw_id)
        if draw['cancelled_at']:
            raise RaffleConflict('This draw was cancelled. Use the current saved draw')
        if draw['approved_at']:
            return draw
        snapshot = draw['snapshot']
        winners = {row['tag'] for row in snapshot['winners']}
        for prior in self.db.execute('SELECT id,snapshot_json FROM bonus_raffle_draws WHERE cycle=? '
                                     'AND approved_at IS NULL AND cancelled_at IS NULL AND id<>?',
                                     (snapshot['cycle'], draw_id)):
            if winners.intersection(row['tag'] for row in json.loads(prior['snapshot_json'])['winners']):
                raise RaffleConflict('A winner is reserved in another saved draw this CWL month')
        if snapshot['pool'] == 'main' and snapshot.get('rules_version') in (2, 5):
            return self.approve_main(draw, view, actor)
        if snapshot['pool'] == 'lazy' and snapshot.get('rules_version') not in (3, 4):
            raise RaffleConflict('This saved Lazy draw uses an older rule set. Cancel and review it again before approval')
        if snapshot['pool'] == 'lazy' and snapshot.get('rules_version') == 4:
            length = next((r['months'] for r in self.sit_out_settings() if r['tag'] == snapshot['clan_tag']), 3)
            if snapshot.get('sit_out_months') != length:
                raise RaffleConflict('Rules changed · draw again')
        if snapshot['cycle'] != view['cycle']:
            raise RaffleConflict('The CWL month changed. Restore the original month before approving')
        if snapshot.get('allowance_source') == 'automatic':
            allowance = view.get('allowances', {}).get(snapshot['clan_tag'])
            if allowance != snapshot.get('allowance'):
                raise RaffleConflict('The calculated allowance changed. Review the draw before approval; winners have not been rerolled')
        # Revalidate relevant results/identity without rerolling saved winners.
        current = {a['tag']: a for a in view['accounts']}
        original = snapshot['eligible'] + snapshot['excluded']
        relevant = [a for a in view['accounts'] if a['pool'] == snapshot['pool'] and a['assigned_clan_tag'] == snapshot['clan_tag']]
        if {a['tag'] for a in original} != {a['tag'] for a in relevant}:
            raise RaffleConflict('The participating accounts changed after the draw. Reconcile results before approval')
        if snapshot['pool'] == 'lazy':
            compare_fields = ('pool', 'assigned_clan_tag', 'assigned_clan_name', 'attacks', 'stars',
                              'source_complete', 'source_status', 'roster_changed', 'in_current_roster',
                              'manual_candidate', 'manual_candidate_reason', 'manual_host_valid', 'host_valid',
                              'player_name', 'town_hall', 'user_id', 'tag_valid', 'three_cycle_cooldown',
                              'already_confirmed_this_cycle', 'bonus_review', 'representative_status',
                              'is_representative', 'multiplier')
        else:
            # Keep pre-Lazy-rule Main draws approvable: these snapshots predate
            # review, cooldown, and role-evidence fields.
            compare_fields = ('pool', 'assigned_clan_tag', 'attacks')
        for old in original:
            account = current.get(old['tag'])
            if snapshot['pool'] == 'lazy' and snapshot.get('rules_version') == 3 and account:
                # Pending v3 draws keep the former three-month confirmation-only rule.
                prior = [self.shift_cycle(view['cycle'], -n) for n in (1, 2, 3)]
                legacy = self.db.execute(
                    "SELECT 1 FROM bonus_confirmations WHERE tag=? AND pool='lazy' AND voided_at IS NULL AND cycle IN (?,?,?)",
                    (old['tag'], *prior)).fetchone()
                account = {**account, 'three_cycle_cooldown': bool(legacy), 'prior_winner_label': old.get('prior_winner_label')}
            if snapshot['pool'] == 'lazy' and snapshot.get('rules_version') == 4 and account and account.get('three_cycle_cooldown') != old.get('three_cycle_cooldown'):
                raise RaffleConflict('Rules changed · draw again')
            old_reason = lazy_eligibility(old) if snapshot['pool'] == 'lazy' else eligibility(old, snapshot['minimum'])
            current_reason = lazy_eligibility(account) if account and snapshot['pool'] == 'lazy' else (eligibility(account, snapshot['minimum']) if account else None)
            if (not account or any(account.get(k) != old.get(k) for k in compare_fields)
                    or current_reason != old_reason):
                raise RaffleConflict('Results, eligibility review, FWA Rep accounts, or roster changed since the draw. Review again; winners have not been rerolled')
            if snapshot['pool'] == 'lazy' and old.get('tag') in {row.get('tag') for row in view.get('cycle_confirmed', [])}:
                raise RaffleConflict('This account is already confirmed for this CWL month')
        confirmed = sum(r['clan_tag'] == snapshot['clan_tag'] for r in view['cycle_confirmed'])
        if confirmed + len(snapshot['winners']) > snapshot['slots']:
            raise RaffleConflict('Other bonus selections now use these slots. Review the existing selections')
        batch = self.db.execute('INSERT INTO bonus_batches(season_id,cycle,base_revision,fingerprint,snapshot_json,confirmed_by,confirmed_at) VALUES (?,?,?,?,?,?,?)',
                               (self.sid, snapshot['cycle'], view['revision'], fingerprint(snapshot), json.dumps(snapshot), actor, now())).lastrowid
        for account in snapshot['winners']:
            self.db.execute('INSERT INTO bonus_confirmations(batch_id,season_id,cycle,publication_version,tag,player_name,pool,clan_tag,clan_name,attacks,stars,reason,warnings_json,confirmed_by,confirmed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (batch, self.sid, snapshot['cycle'], snapshot['publication_version'], account['tag'], account['player_name'], snapshot['pool'], snapshot['clan_tag'], snapshot['clan_name'], account['attacks'], account['stars'], ('FWA Rep-weighted Lazy CWL raffle' if snapshot['pool'] == 'lazy' else 'Equal-chance account raffle'), '[]', actor, now()))
        self.db.execute('UPDATE bonus_raffle_draws SET approved_by=?,approved_at=? WHERE id=?', (actor, now(), draw_id))
        return self.get(draw_id)

    def cancel(self, draw_id, actor, reason):
        draw = self.get(draw_id)
        if draw['approved_at'] or draw['delivery']:
            raise RaffleConflict('An approved or announced draw cannot be cancelled')
        if not draw['cancelled_at']:
            self.db.execute('UPDATE bonus_raffle_draws SET cancelled_at=?,cancelled_by=?,cancel_reason=? WHERE id=?', (now(), actor, reason, draw_id))

    def main_delivery_attempt(self, draw_id):
        for row in self.db.execute(
                "SELECT after_json FROM bonus_audit WHERE season_id=? AND action IN ('main_delivery_claim','lazy_delivery_claim') ORDER BY id DESC",
                (self.sid,)):
            saved = json.loads(row['after_json'])
            if saved['draw_id'] == draw_id:
                return saved['attempt_id']
        return None

    def lazy_post_attempt(self, request_id):
        rows = self.db.execute(
            "SELECT after_json FROM bonus_audit WHERE season_id=? "
            "AND action='lazy_bonus_announcement' AND json_extract(after_json,'$.request_id')=? ORDER BY id",
            (self.sid, request_id))
        return [json.loads(row['after_json']) for row in rows]

    def lazy_post_records(self, cycle=None, clans=None):
        """Latest durable state for each shared Lazy announcement request."""
        records = {}
        for row in self.db.execute(
                "SELECT after_json,created_at FROM bonus_audit WHERE season_id=? "
                "AND action='lazy_bonus_announcement' ORDER BY id", (self.sid,)):
            record = json.loads(row['after_json'])
            if cycle is not None and record.get('cycle') != cycle:
                continue
            request_id = record.get('request_id')
            if not request_id or record.get('status') not in ('sending', 'sent', 'uncertain', 'failed'):
                continue
            records[request_id] = {**record, 'at': record.get('at') or row['created_at']}
        selected = records.values()
        if clans is not None:
            selected = [record for record in selected if set(record.get('clans') or []) & set(clans)]
        return sorted(selected, key=lambda record: (str(record['at']), record['request_id']), reverse=True)

    def lazy_post_coverage(self, cycle, clans, *, include_draws=False, draws=None):
        """One approval-bound overlap rule for shared and clan post paths."""
        clans = set(clans)
        draws = [draw for draw in (self.draws() if draws is None else draws) if draw['pool'] == 'lazy'
                 and draw['cycle'] == cycle and draw['approved_at'] and not draw['cancelled_at']]
        approved = {draw['clan_tag']: str(draw['approved_at']) for draw in draws}
        records = self.lazy_post_records(cycle, clans)
        if include_draws:
            for draw in draws:
                delivery = draw.get('delivery')
                if draw['clan_tag'] not in clans or not delivery:
                    continue
                ids = [page['message_id'] for page in delivery['pages'] if page.get('message_id')]
                records.append({'request_id': f"draw:{draw['id']}", 'scope': 'one',
                                'clans': [draw['clan_tag']], 'cycle': cycle,
                                'status': delivery['status'], 'at': delivery['requested_at'],
                                'channel_id': delivery['channel_id'], 'message_ids': ids,
                                'urls': [f"https://discord.com/channels/644963518025826315/{delivery['channel_id']}/{message}" for message in ids],
                                'failure': delivery.get('failure')})
        return sorted((record for record in records
                       if record['status'] == 'sending' or any(
                           tag in clans and tag in approved and str(record['at']) >= approved[tag]
                           for tag in record.get('clans') or [])),
                      key=lambda record: str(record['at']), reverse=True)

    def require_lazy_post_available(self, cycle, clans, *, repost=False, include_draws=False):
        records = self.lazy_post_coverage(cycle, clans, include_draws=include_draws)
        blocked = [row for row in records if row['status'] == 'sending'
                   or (row['status'] in ('sent', 'uncertain') and not repost)]
        if blocked:
            raise LazyPostConflict(blocked)

    def record_lazy_post(self, actor, record):
        self.db.execute(
            'INSERT INTO bonus_audit(season_id,actor_id,action,before_json,after_json,created_at) '
            'VALUES (?,?,?,NULL,?,?)',
            (self.sid, actor, 'lazy_bonus_announcement', json.dumps(record), now()))

    def interrupt_lazy_post(self, request_id, *, message_ids=()):
        prior = next((record for record in self.lazy_post_records()
                      if record['request_id'] == request_id), None)
        if prior is None or prior['status'] != 'sending':
            return False
        channel = str(prior.get('channel_id') or '')
        confirmed = list(dict.fromkeys(
            str(message) for message in [*(prior.get('message_ids') or []), *message_ids]
            if re.fullmatch(r'[1-9][0-9]{14,21}', str(message))))
        links = {}
        if re.fullmatch(r'[1-9][0-9]{14,21}', channel):
            links = {'message_ids': confirmed, 'urls': [
                f'https://discord.com/channels/644963518025826315/{channel}/{message}'
                for message in confirmed]}
        self.record_lazy_post('delivery-recovery', {
            **prior, **links, 'status': 'uncertain', 'recovered_at': now(),
            'failure': 'Delivery interrupted. Check Discord first. The post can be there.',
        })
        return True

    @staticmethod
    def pending_lazy_posts(db):
        """Read startup candidates before this runtime can accept a send."""
        seasons = db.execute(
            "SELECT DISTINCT season_id FROM bonus_audit WHERE action='lazy_bonus_announcement'")
        return [('lazy', row['season_id'], record['request_id']) for row in seasons
                for record in RaffleStore(db, row['season_id']).lazy_post_records()
                if record['status'] == 'sending']

    @staticmethod
    def recover_lazy_posts(db):
        """Close previous-runtime claims under the exclusive startup owner."""
        return sum(RaffleStore(db, sid).interrupt_lazy_post(request_id)
                   for _, sid, request_id in RaffleStore.pending_lazy_posts(db))

    def record_main_delivery_attempt(self, draw, channel_id, actor):
        if draw['pool'] != 'lazy' and (draw['pool'] != 'main' or draw['snapshot'].get('rules_version') not in (None, 1, 2, 5)):
            return
        self.db.execute('INSERT INTO bonus_audit(season_id,actor_id,action,before_json,after_json,created_at) VALUES (?,?,?,NULL,?,?)',
                        (self.sid, actor, 'lazy_delivery_claim' if draw['pool'] == 'lazy' else 'main_delivery_claim', json.dumps({
                            'draw_id': draw['id'], 'attempt_id': secrets.token_hex(16), 'channel_id': channel_id}), now()))

    def interrupt_main_delivery(self, draw_id, *, expected_attempt=None, page_results=()):
        """Close an interrupted supported draw receipt, preserving known page results."""
        draw = self.get(draw_id)
        if expected_attempt is not None and self.main_delivery_attempt(draw_id) != expected_attempt:
            return False
        if ((draw['pool'] != 'lazy' and (draw['pool'] != 'main' or draw['snapshot'].get('rules_version') not in (None, 1, 2, 5)))
                or not draw['delivery'] or draw['delivery']['status'] != 'sending'):
            return False
        for page, message in (page_results if draw['pool'] == 'lazy' else ()):
            if (isinstance(page, int) and not isinstance(page, bool)
                    and re.fullmatch(r'[1-9][0-9]{14,21}', str(message))):
                self.db.execute("UPDATE bonus_raffle_pages SET status='sent',message_id=? "
                                "WHERE draw_id=? AND page=? AND status='pending'",
                                (str(message), draw_id, page))
        pages = self.get(draw_id)['delivery']['pages']
        sent = draw['pool'] == 'main' and bool(pages) and all(page['status'] == 'sent' and page['message_id'] for page in pages)
        self.db.execute(
            "UPDATE bonus_raffle_deliveries SET status=?,failure=? WHERE draw_id=? AND status='sending'",
            ('sent' if sent else 'uncertain', None if sent else
             'Delivery interrupted. Check Discord and the saved receipts; this announcement will not resend automatically.', draw_id))
        return True

    @staticmethod
    def recover_main_deliveries(db):
        """Called only at exclusive production startup, before HTTP/workers.

        The existing database recovery lock proves the old worker is gone.
        Ordinary reads, background recovery and receipt age never call this.
        """
        pending = db.execute(
            'SELECT d.id,d.season_id FROM bonus_raffle_draws d '
            'JOIN bonus_raffle_deliveries r ON r.draw_id=d.id '
            "WHERE d.pool='main' AND r.status='sending'").fetchall()
        return sum(RaffleStore(db, row['season_id']).interrupt_main_delivery(row['id'])
                   for row in pending)

    @staticmethod
    def pending_lazy_draw_deliveries(db):
        return [('draw', row['season_id'], row['id'], None) for row in db.execute(
            'SELECT d.id,d.season_id FROM bonus_raffle_draws d '
            'JOIN bonus_raffle_deliveries r ON r.draw_id=d.id '
            "WHERE d.pool='lazy' AND r.status='sending'")]

    @staticmethod
    def recover_lazy_draw_deliveries(db):
        """The startup database owner excludes the previous HTTP worker."""
        return sum(RaffleStore(db, sid).interrupt_main_delivery(draw_id)
                   for _, sid, draw_id, _ in RaffleStore.pending_lazy_draw_deliveries(db))

    def require_confirmation_not_sending(self, confirmation_id):
        active = self.db.execute(
            'SELECT 1 FROM bonus_main_draw_awards a '
            'JOIN bonus_raffle_deliveries d ON d.draw_id=a.draw_id '
            "WHERE a.confirmation_id=? AND d.status='sending'", (confirmation_id,)).fetchone()
        if active:
            raise RaffleConflict('This winner announcement is being sent. Refresh its delivery status before voiding')

    def reserve_delivery(self, draw_id, channel_id, actor, *, retry=False):
        draw = self.get(draw_id)
        if not draw['approved_at']:
            raise RaffleConflict('Approve the winners before sending')
        if draw['pool'] == 'lazy':
            self.require_lazy_post_available(draw['cycle'], [draw['clan_tag']])
        if draw['delivery'] and not (retry and draw['delivery']['status'] == 'failed' and draw['delivery']['channel_id'] == channel_id):
            raise RaffleConflict('This announcement already has a delivery record. Refresh its status; do not send it again')
        if draw['pool'] == 'main' and draw['snapshot'].get('rules_version') in (2, 5):
            active = {row['tag'] for row in self.db.execute(
                'SELECT a.tag FROM bonus_main_draw_awards a JOIN bonus_confirmations c '
                'ON c.id=a.confirmation_id WHERE a.draw_id=? AND c.voided_at IS NULL '
                "AND c.tag=a.tag AND c.pool='main' AND c.season_id=? AND c.cycle=?",
                (draw_id, self.sid, draw['cycle']))}
            if active != {row['tag'] for row in draw['snapshot']['winners']}:
                raise RaffleConflict('A winner selection was voided. This announcement cannot be sent')
        # A legacy void invalidates approval for sending rather than advertising a voided winner.
        for account in draw['snapshot']['winners']:
            if not self.db.execute('SELECT 1 FROM bonus_confirmations WHERE season_id=? AND cycle=? AND tag=? AND voided_at IS NULL', (self.sid, draw['cycle'], account['tag'])).fetchone():
                raise RaffleConflict('A winner selection was voided. This announcement cannot be sent')
        if draw['snapshot'].get('rules_version') in (2, 5) and draw['pool'] == 'main':
            settings = next((row for row in self.main_settings() if row['tag'] == draw['clan_tag']), {})
            if not settings.get('channel_id'):
                raise RaffleConflict('Set the clan chat channel')
            if settings['channel_id'] != channel_id:
                raise RaffleConflict('Use the saved clan chat channel')
        if draw['delivery']:
            self.db.execute("UPDATE bonus_raffle_deliveries SET status='sending',failure=NULL WHERE draw_id=? AND status='failed'", (draw_id,))
            sent = {p['page'] for p in draw['delivery']['pages'] if p['status'] == 'sent'}
            self.record_main_delivery_attempt(draw, channel_id, actor)
            return [(i, message) for i, message in enumerate(draw['messages']) if i not in sent]
        self.db.execute("INSERT INTO bonus_raffle_deliveries VALUES (?,?,?,?,'sending',NULL)", (draw_id, channel_id, actor, now()))
        self.db.executemany("INSERT INTO bonus_raffle_pages VALUES (?,?,'pending',NULL)", [(draw_id, i) for i in range(len(draw['messages']))])
        self.record_main_delivery_attempt(draw, channel_id, actor)
        return list(enumerate(draw['messages']))

    def page_sent(self, draw_id, page, message_id):
        self.db.execute("UPDATE bonus_raffle_pages SET status='sent',message_id=? WHERE draw_id=? AND page=?", (message_id, draw_id, page))

    def finish_delivery(self, draw_id, status, failure=None):
        self.db.execute('UPDATE bonus_raffle_deliveries SET status=?,failure=? WHERE draw_id=?', (status, failure, draw_id))
