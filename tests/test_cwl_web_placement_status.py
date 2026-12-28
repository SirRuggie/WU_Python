import unittest
import json
from pathlib import Path
from cwl_web.placement_status import explain

class PlacementStatusTests(unittest.TestCase):
    def test_weight_and_setup_reasons_are_specific(self):
        account={'pool':'lazy','prefer_crystal_1_or_lower':False,'effective_weight':159000}
        clan={'archived':False,'pool':'lazy','capacity':15,'min_weight':160000,'max_weight':174000}
        self.assertIn('159k',explain(account,[clan],'no_eligible_rule'))
        self.assertIn('160k–174k',explain(account,[clan],'no_eligible_rule'))
        self.assertNotIn('under',explain(account,[clan],'no_eligible_rule'))
        expected = json.loads((Path(__file__).parent / 'fixtures/ste158_capacity_note.json').read_text())['capacity_note']
        self.assertEqual(expected, 'Set Clan size to 15 or 30 in Clan settings.')
        self.assertEqual(explain(account,[clan|{'capacity':None}],'no_eligible_rule'), expected)
        self.assertIn('signup pool',explain(account,[],'no_eligible_rule'))
        self.assertIn('place manually',explain(account,[clan],'missing_weight'))
        self.assertIn('Preview and apply',explain(account,[clan],'ready'))

    def test_main_missing_weight_explains_the_remaining_range_limit(self):
        self.assertEqual(explain({'pool': 'main'}, [], 'missing_weight'),
                         'No weight available. Main clans with a weight range need one.')
        self.assertIn('place manually', explain({'pool': 'lazy'}, [], 'missing_weight'))
