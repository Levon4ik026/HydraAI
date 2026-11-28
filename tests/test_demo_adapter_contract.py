import ast
import unittest
from pathlib import Path

class DemoAdapterContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (Path(__file__).resolve().parents[1] / "hydra_demo" / "pocket_option_demo.py").read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_uses_user_verified_storage_api(self):
        self.assertIn("MemoryDealsStorage(client)", self.source)
        self.assertIn("self.storage.open_deal(", self.source)
        self.assertIn("self.storage.check_deal_result(", self.source)

    def test_position_and_quote_subscriptions_are_registered_before_connect(self):
        self.assertLess(self.source.index("storage = MemoryDealsStorage(client)"), self.source.index("await client.connect("))
        self.assertIn("client.on.deals_update_opened(on_opened_snapshot)", self.source)
        self.assertIn("client.on.update_close_value(on_price_update)", self.source)
        self.assertIn("await client.emit.subscribe_to_asset(Asset.EURUSD)", self.source)
        self.assertIn("positions_verified", self.source)
        self.assertIn("expected_price", self.source)

    def test_does_not_use_client_deals_shortcut(self):
        self.assertNotIn("client.deals", self.source)
        self.assertNotIn("self.client.deals", self.source)

    def test_demo_eur_usd_guards(self):
        for token in ("is_demo=1", "Regions.DEMO", "Asset.EURUSD", "HYDRA_ACCOUNT_MODE", "HYDRA_ALLOW_OTC"):
            self.assertIn(token, self.source)

    def test_no_automatic_retry_on_ambiguous_order(self):
        self.assertIn("automatic retry is prohibited", self.source)
        self.assertIn("self._position_unresolved = True", self.source)

    def test_requires_explicit_opt_in_and_payout(self):
        self.assertIn('HYDRA_DEMO_AUTOTRADE', self.source)
        self.assertIn('HYDRA_DEMO_TEST_MODE', self.source)
        self.assertIn('payout < Decimal("0.92") and not test_mode', self.source)

if __name__ == "__main__":
    unittest.main()
