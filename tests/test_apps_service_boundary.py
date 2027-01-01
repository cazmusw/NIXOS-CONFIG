"""Pure installed-policy contract. No authorization prompt and no root operation."""
import dataclasses
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools/mosaic-updater"))
try:
    import service_policy as policy
except ModuleNotFoundError:
    policy=None

class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(policy,"system boundary policy not implemented")
        self.base={"packages":{"viewer":{"source":"stable","group":"media"}}}
        self.proposed={"packages":{"viewer":{"source":"unstable","group":"media"}}}
        self.known=frozenset({"viewer"})
        self.evidence=policy.Evidence(
            profile_protected=True, approved_files=("settings/package-sources.json",),
            expected_snapshot="a"*64, independently_read_snapshot="a"*64,
            expected_derivation="/nix/store/"+"a"*32+"-system.drv",
            independently_evaluated_derivation="/nix/store/"+"a"*32+"-system.drv",
            expected_output="/nix/store/"+"b"*32+"-system",
            independently_realized_output="/nix/store/"+"b"*32+"-system",
            before_system_facets=tuple((x,"a"*64) for x in policy.PROTECTED_FACETS),
            after_system_facets=tuple((x,"a"*64) for x in policy.PROTECTED_FACETS))
    def assess(self,proposed=None,**change):
        return policy.assess(self.base,self.proposed if proposed is None else proposed,
               self.known,dataclasses.replace(self.evidence,**change))
    def test_bounded_data_delta_does_not_authorize_mutation(self):
        verdict=self.assess()
        self.assertEqual(verdict.classification,"ordinary-data")
        self.assertEqual(verdict.packages,("viewer",))
        self.assertFalse(verdict.may_activate)
    def test_changed_files_aliases_and_protected_roles_require_full_review(self):
        for d in ({"attribute":"otherApp"},{"command":"x"},{"role":"compositor"},{"type":"sourceOverride"}):
            self.assertEqual(self.assess({"packages":{"viewer":self.base["packages"]["viewer"]|d}}).classification,"full-project")
        self.assertEqual(self.assess({"packages":{"unknown":{"source":"stable"}}}).classification,"full-project")
        self.assertEqual(self.assess(approved_files=("settings/package-sources.json","flake.nix")).classification,"full-project")
    def test_no_trust_in_client_toplevel_hash_or_absent_facets(self):
        for patch in ({"profile_protected":False},{"independently_read_snapshot":"b"*64},
                      {"independently_realized_output":"/tmp/result"},{"independently_evaluated_derivation":"different"},
                      {"before_system_facets":()},{"after_system_facets":self.evidence.after_system_facets[:-1]}):
            self.assertEqual(self.assess(**patch).classification,"blocked")
    def test_any_system_facet_change_requires_administrative_review(self):
        for n in range(len(self.evidence.after_system_facets)):
            changed=list(self.evidence.after_system_facets)
            changed[n]=(changed[n][0],"b"*64)
            self.assertEqual(self.assess(after_system_facets=tuple(changed)).classification,"full-project")
    def test_no_effect_permit_and_malformed_footprint(self):
        self.assertEqual(self.assess(self.base).classification,"unchanged")
        self.assertEqual(self.assess(approved_files=("../flake.nix",)).classification,"blocked")
