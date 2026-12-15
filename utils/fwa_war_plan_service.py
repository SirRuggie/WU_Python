"""One war-plan posting transaction; Discord transport is supplied by extensions."""

from utils.clan_directory import is_active_clan
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from utils import fwa_war_content
from utils.discord_components import safe
from utils.fwa_blacklist import add_blacklisted
from utils.fwa_war_plan_auto import WarPlanAutomationStore
from utils.fwa_war_plan_store import WarPlanStore, capture_binding, clan_tag, instant

from utils.constants import FWA_REP_ROLE_ID as REP_ROLE
REP_CHANNEL = 769131227029962762
GUILD = 644963518025826315
UNKNOWN = 'Auto-post status unknown, check the clan channel'
RECORD_FAILED = ('The message was posted, but its war plan record could not be saved. '
                 'Strikes use only saved, confirmed war plans. If no record is saved, the normal rules apply.')


BLACKLIST_UNREADABLE_NOTE = (
    "Could not read the current war. Nothing was added to the blacklist. "
    "Use /manage → FWA → Blacklist → Add clan."
)


async def add_war_opponent_to_blacklist(coc_client, mongo, clan, actor, actor_name,
                                       typed_opponent, *, binding=None):
    """Use the captured opponent after posting; legacy callers may capture once."""
    try:
        if binding is None:
            war = await coc_client.get_clan_war(clan_tag(clan))
            if war.state not in ('preparation', 'inWar'):
                return BLACKLIST_UNREADABLE_NOTE
            opponent = war.opponent
            end = getattr(getattr(war, 'end_time', None), 'time', None)
            binding = {'bound': True, 'opponent_tag': opponent.tag,
                       'opponent_name': opponent.name, 'war_end': end}
        if not binding.get('bound') or not binding.get('opponent_tag') or not binding.get('opponent_name'):
            return BLACKLIST_UNREADABLE_NOTE
        name = binding['opponent_name']
        supplied = ' '.join(typed_opponent.split()).casefold()
        matches = (clan_tag(supplied) == clan_tag(binding['opponent_tag'])
                   if supplied.startswith('#') else ' '.join(name.split()).casefold() == supplied)
        if not matches:
            return (f'Nothing was added to the blacklist. The current war opponent is "{name}", '
                    f'but you typed "{typed_opponent}". Use /manage → FWA → Blacklist → Add clan.')
        ended = binding.get('war_end')
        added = await add_blacklisted(mongo, binding['opponent_tag'], name, actor, actor_name,
            'war-plans', our_clan_tag=clan_tag(clan).lstrip('#'),
            war_end_time=ended.isoformat() if ended is not None else None)
        return f'Added {name} (#{added}) to the FWA blacklist.' if added else BLACKLIST_UNREADABLE_NOTE
    except Exception:
        return BLACKLIST_UNREADABLE_NOTE


def same_war(left, right):
    if not all(left.get(key) == right.get(key) for key in ('clan_tag', 'opponent_tag', 'bound')):
        return False
    try:
        before, after = left.get('preparation_start'), right.get('preparation_start')
        if before is None or after is None:
            return before is after
        return instant(before) == instant(after)
    except (TypeError, ValueError):
        return False


@dataclass
class PostResult:
    state: str
    copy: str = ''
    receipt: dict | None = None
    message_id: int | None = None
    review_note: str | None = None


class WarPlanPostingService:
    def __init__(self, mongo, coc, send, decorate):
        self.mongo, self.coc, self.send, self.decorate = mongo, coc, send, decorate
        self.store, self.claims = WarPlanStore(mongo), WarPlanAutomationStore(mongo)

    async def post(self, *, guild, clan, opponent, outcome, actor, actor_name,
                   expected, automatic=False, correction=None, operation_id=None):
        """Claims cover command, alert and auto paths; unknown sends stay claimed."""
        if outcome not in fwa_war_content.VARIANTS:
            raise ValueError('Select a war outcome.')
        # Do not trust role/channel IDs from autocomplete or persistent button data.
        raw = await self.mongo.clans.find_one({'tag': clan['tag']})
        if not is_active_clan(raw) or raw.get('type') != 'FWA' or not raw.get('role_id') or not raw.get('announcement_id'):
            raise ValueError('This FWA clan needs a role and an announcement channel.')
        if raw.get('guild_id') is not None and int(raw['guild_id']) != int(guild):
            raise ValueError('This clan belongs to another server.')
        # Internal callers already captured a bound opponent. Its display name
        # may start with '#'; revalidate the authoritative tag, retaining the
        # supplied-name check and exact-war comparison for stale/manual input.
        identity = opponent
        if expected.get('bound') and opponent == expected.get('opponent_name'):
            identity = expected['opponent_tag']
        binding = await capture_binding(self.coc, raw['tag'], identity)
        if not same_war(expected, binding):
            raise ValueError('The current war changed. Open a new plan.')
        if automatic and not binding.get('bound'):
            raise ValueError('Current war data not available.')
        if automatic and not (binding['preparation_start'] <= datetime.now(timezone.utc) < binding['war_end']):
            raise ValueError('Current war data not available.')
        if not binding.get('preparation_start'):
            if not operation_id:
                raise ValueError('Current war data not available.')
            binding['delivery_key'] = 'unbound:' + str(operation_id)
        # Validate/render before claiming: failures here cannot have sent anything.
        template = await fwa_war_content.load_template(self.mongo, int(guild), outcome)
        components, copy = fwa_war_content.render_template(template, opponent=opponent,
            author='Warriors United' if automatic else safe(actor_name, 32),
            clan_role_id=raw['role_id'], fwa_rep_role_id=REP_ROLE)
        components = self.decorate(components, binding)
        if automatic and (not await self.claims.auto_post_enabled() or not await self.claims.enabled(raw['tag'])):
            return PostResult('blocked', copy='Auto-post is off.')
        latest = await self.store.latest(guild, binding)
        if latest:
            if correction is None or int(latest['message_id']) != int(correction):
                return PostResult('existing', receipt=latest)
            await self.claims.seed_receipt(guild, binding, latest)
        elif correction is not None:
            raise ValueError('The saved plan changed. Open a new plan.')
        fresh = await self.mongo.clans.find_one({'tag': raw['tag']})
        if not is_active_clan(fresh) or fresh.get('type') != 'FWA':
            return PostResult('blocked', copy='This clan is paused. No plan was posted.')
        token = await self.claims.claim(guild, binding, outcome, actor, correction=correction, manual=not automatic)
        if not token:
            return PostResult('blocked', copy='A plan is already posted or its status is unknown. Check the clan channel.')
        # The claim stays durable on cancellation, timeout, receipt failure or crash.
        current = await capture_binding(self.coc, raw['tag'], identity)
        if not same_war(binding, current):
            await self.claims.finish(guild, binding, token, state='failed', detail='War changed before send', attempted=False)
            raise ValueError('The current war changed. Open a new plan.')
        if automatic:
            try:
                enabled = await self.claims.auto_post_enabled() and await self.claims.enabled(raw['tag'])
            except Exception:
                await self.claims.finish(guild, binding, token, state='idle',
                                         detail='Auto-post settings unavailable before send', attempted=False)
                raise ValueError('Auto-post settings are unavailable. Check the current setting.') from None
            if not enabled:
                await self.claims.finish(guild, binding, token, state='idle', detail='Auto-post disabled before send', attempted=False)
                return PostResult('blocked', copy='Auto-post is off.')
        try:
            posted = await self.send(channel=int(raw['announcement_id']), components=components,
                role_mentions=[int(raw['role_id'])], user_mentions=False, mentions_everyone=False,
                nonce='p' + token[:23])
        except Exception:
            # No distinction between a rejected request and an accepted timeout.
            return PostResult('unknown', copy='Message status unknown. Check the clan channel. Do not post again until checked.')
        try:
            posted_at = datetime.now(timezone.utc)
            if latest:
                # BSON dates have millisecond precision. A deliberate correction
                # must remain newer after storage, without weakening tie checks.
                posted_at = max(posted_at, instant(latest['posted_at']) + timedelta(milliseconds=1))
            await self.store.record(guild_id=guild, message_id=posted.id,
                channel_id=raw['announcement_id'], actor_id=actor, outcome=outcome,
                binding=binding, posted_at=posted_at,
                actor_name=actor_name, automatic=automatic)
        except Exception:
            return PostResult('unknown', copy=copy + '\n' + RECORD_FAILED, message_id=int(posted.id))
        review_note = None
        if outcome == 'blacklisted':
            note = await add_war_opponent_to_blacklist(self.coc, self.mongo, raw['tag'],
                actor, actor_name, identity, binding=binding)
            copy += '\n' + note
            if not note.startswith('Added '):
                review_note = 'Blacklist update needs review. Use /manage → FWA → Blacklist.'
        try:
            await self.claims.finish(guild, binding, token, state='sent',
                                     message_id=posted.id, detail=review_note)
        except Exception:
            # Message and receipt are already confirmed. Never turn a failed
            # delivery-state update into a failed-send report or another send.
            review_note = (review_note + ' ' if review_note else '') + 'Delivery status needs review.'
            copy += '\nThe message was posted. Its delivery status needs review.'
        return PostResult('partial' if review_note else 'sent', copy=copy,
                          message_id=int(posted.id), review_note=review_note)
