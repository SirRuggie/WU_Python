"""Storage boundaries for the January Main draw ticket history."""
import sqlite3
import unittest

from utils.cwl_bonus_raffle_store import RaffleStore


class TicketHistory(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
            CREATE TABLE bonus_main_draw_awards(draw_id,tag,confirmation_id,award_type);
            CREATE TABLE bonus_raffle_draws(id,season_id,cycle,pool,approved_at,cancelled_at);
            CREATE TABLE bonus_confirmations(id,season_id,cycle,pool,tag,voided_at);
        ''')
        self.owner = RaffleStore(self.db, 99)

    def tearDown(self):
        self.db.close()

    def award(self, cycle='2027-01', award='draw', pool='main', approved='yes', cancelled=None, voided=None):
        self.db.execute('INSERT INTO bonus_raffle_draws VALUES (1,1,?,?,?,?)', (cycle,pool,approved,cancelled))
        self.db.execute('INSERT INTO bonus_confirmations VALUES (1,1,?,?,?,?)', (cycle,pool,'#P2Y',voided))
        self.db.execute('INSERT INTO bonus_main_draw_awards VALUES (1,?,1,?)', ('#P2Y',award))

    def test_two_previous_calendar_months_and_other_clan_season(self):
        self.award()
        for month,tickets in [('2027-01',5),('2027-02',1),('2027-03',1),('2027-04',5)]:
            with self.subTest(month=month):
                self.assertEqual(self.owner.main_draw_chance('#P2Y',month)['tickets'],tickets)
        self.assertEqual(self.owner.main_draw_chance('#Q2Y','2027-02')['tickets'],5)

    def test_ignored_history_and_december_cutoff(self):
        cases=[{'award':'top'},{'pool':'lazy'},{'approved':None},{'cancelled':'yes'},
               {'voided':'yes'},{'cycle':'2026-12'}]
        for kwargs in cases:
            with self.subTest(kwargs=kwargs):
                self.award(**kwargs)
                self.assertEqual(self.owner.main_draw_chance('#P2Y','2027-02')['tickets'],5)
                for table in ('bonus_main_draw_awards','bonus_raffle_draws','bonus_confirmations'):
                    self.db.execute(f'DELETE FROM {table}')

    def test_two_wins_do_not_stack_and_mismatched_confirmation_does_not_count(self):
        self.award(cycle='2027-01')
        self.db.execute("INSERT INTO bonus_raffle_draws VALUES (2,2,'2027-02','main','yes',NULL)")
        self.db.execute("INSERT INTO bonus_confirmations VALUES (2,2,'2027-02','main','#P2Y',NULL)")
        self.db.execute("INSERT INTO bonus_main_draw_awards VALUES (2,'#P2Y',2,'draw')")
        self.assertEqual(self.owner.main_draw_chance('#P2Y','2027-03'),
                         {'tickets':1,'prior_winner_cycle':'2027-02'})
        self.db.execute("UPDATE bonus_confirmations SET tag='#Q2Y'")
        self.assertEqual(self.owner.main_draw_chance('#P2Y','2027-03')['tickets'],5)

    def test_query_is_read_only_and_year_rollover(self):
        self.award(cycle='2027-12')
        before=self.db.total_changes
        self.assertEqual(self.owner.main_draw_chance('#P2Y','2028-01'),
                         {'tickets':1,'prior_winner_cycle':'2027-12'})
        self.assertEqual(self.db.total_changes,before)
